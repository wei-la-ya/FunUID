"""FunUID 舒尔特方格（移植自 Philia093-root/elaina-plugins-schulte）。

**规则与原版一致**

- `#开始训练`：生成 5×5 随机数字，按 **1 → 25** 顺序点按钮
- 点错立刻结束：`应点击 X，你点了 Y`
- 点完 25 个：记录用时，写排行榜（**每人只留最快一次**）
- `#结束训练`：放弃当前局
- `#舒尔特排行`：全服 TOP10 + 你的最佳

**实现差异**

- 原版走 Elaina 的 ``INTERACTION_CREATE`` 回调；GsCore 的按钮是「点了就把 data 当消息发回来」，
  所以这里注册一条正则 ``^st\\|([0-9a-f]+)\\|(\\d+)$``，点格子的本质是发了一句 `st|sid|7`
- 对局状态在进程内存（一局几十秒，重启作废），成绩落 ``FunSchulteRecord``
- 方格 5 行 × 5 列占满 QQ 官方按钮的 5 行上限，所以「结束训练 / 排行」放在结果消息里
"""

import time
import asyncio
import secrets
from typing import Any, Set, Dict, List, Tuple, Literal, Optional
from dataclasses import field, dataclass

from gsuid_core.bot import Bot
from gsuid_core.logger import logger
from gsuid_core.models import Message

from ..utils.msg import btn, nav, tip, panel
from ..utils.card import ACCENT_SCHULTE, result_card
from ..utils.points import point_line, award_points
from ..funuid_config import cfg_int, cfg_bool
from ..utils.cooldown import master_exempt
from ..utils.lifecycle import track_tasks
from ..utils.rank_card import (
    RankRow,
    RankDelivery,
    rank_card,
    my_rank_line,
)
from ..utils.event_fields import short_uid
from ..utils.database.models import FunSchulteRecord

GRID = 5
TOTAL = GRID * GRID

# 结算发出后多久再去撤回方格（秒）：撤回排在结算之后，且不阻塞结算
_RECALL_DELAY = 1.0


@dataclass
class Session:
    """一局训练。"""

    sid: str
    user_id: str
    nickname: str
    bot_id: str
    group_id: str
    grid: List[int] = field(default_factory=list)
    next_num: int = 1
    # 群聊：格子按钮用 permisson=0 + specify_user_ids 限定只有开局本人能点
    group_chat: bool = True
    # 超时任务要发消息，所以留着 bot
    bot: Optional[Bot] = None
    started_at: float = 0.0
    # 一次性 nonce：拼进按钮 data，防止有人手打 `st|sid|数字` 冒充点击
    nonce: str = ""
    # 方格消息 id（wait_recall 回执）：对局结束就撤回，免得按钮还能接着点
    message_ids: List[Any] = field(default_factory=list)


# sid -> 对局（点击回调只带 sid，所以按 sid 索引）
SESSIONS: Dict[str, Session] = {}
# "bot:user" -> sid（用于「你已经有一局了」与结束训练）
USER_INDEX: Dict[str, str] = {}
# "bot:user" -> 上次开局时刻（monotonic），用于频率限制
LAST_START: Dict[str, float] = {}
# 超时任务必须持有引用，否则可能被 GC（与 xieyin.TASKS 同一套做法）
TASKS: Set[asyncio.Task] = set()
track_tasks("schulte", lambda: TASKS)
# 最近已结算的 sid -> 结算时刻（monotonic）。桥接端会把同一次点击投递两次，
# 第二次到达时对局已 drop，靠它识别「重复投递」并静默忽略，而不是误回
# 「这局已经结束了」。有界 + 短 TTL，只覆盖投递抖动的时间窗。
DONE_SIDS: Dict[str, float] = {}
_DONE_TTL = 60.0
_DONE_MAX = 64


def _retire(task: asyncio.Task) -> None:
    """任务收尾：移出集合，并把异常标记成「已取出」，避免无人消费的告警。"""
    TASKS.discard(task)
    if not task.cancelled():
        exc = task.exception()
        if exc is not None:
            logger.warning(f"[FunUID] 舒尔特后台任务异常: {exc!r}")


def _schedule(coro) -> None:
    task = asyncio.create_task(coro)
    TASKS.add(task)
    task.add_done_callback(_retire)


def _remember_done(sid: str) -> None:
    now = time.monotonic()
    DONE_SIDS[sid] = now
    if len(DONE_SIDS) > _DONE_MAX:
        for old_sid, stamp in list(DONE_SIDS.items()):
            if now - stamp > _DONE_TTL:
                DONE_SIDS.pop(old_sid, None)
        # TTL 清完仍超界（短时间内大量结算）就按插入序淘汰最旧的
        while len(DONE_SIDS) > _DONE_MAX:
            DONE_SIDS.pop(next(iter(DONE_SIDS)), None)


def _recently_done(sid: str) -> bool:
    stamp = DONE_SIDS.get(sid)
    return stamp is not None and time.monotonic() - stamp <= _DONE_TTL


def _user_key(bot_id: str, user_id: str) -> str:
    return f"{bot_id}:{user_id}"


def _shuffle_grid() -> List[int]:
    nums = list(range(1, TOTAL + 1))
    secrets.SystemRandom().shuffle(nums)
    return nums


def _session_of(user_id: str, bot_id: str) -> Optional[Session]:
    sid = USER_INDEX.get(_user_key(bot_id, user_id))
    if sid is None:
        return None
    return SESSIONS.get(sid)


def _drop(session: Session) -> None:
    SESSIONS.pop(session.sid, None)
    key = _user_key(session.bot_id, session.user_id)
    if USER_INDEX.get(key) == session.sid:
        USER_INDEX.pop(key, None)
    _remember_done(session.sid)


async def _recall(session: Session) -> None:
    """撤回方格消息：对局结束后按钮不该还能点。失败只告警，不影响结算。"""
    bot = session.bot
    ids = list(session.message_ids)
    session.message_ids.clear()
    if bot is None or not ids:
        return
    try:
        await bot.unsend(ids)
    except Exception as exc:  # noqa: BLE001 - 撤回失败不影响结算
        logger.warning(f"[FunUID] 舒尔特撤回失败: {exc}")


async def _recall_later(session: Session) -> None:
    """等结算消息发出去之后再撤回方格。"""
    await asyncio.sleep(_RECALL_DELAY)
    await _recall(session)


def _end(session: Session) -> None:
    """结束一局：把对局摘掉，并**异步**撤回方格。

    撤回排在结算之后、单独一个任务里跑：撤回失败或卡住都不影响结算。
    """
    _drop(session)
    _schedule(_recall_later(session))


def _fmt(ms: int) -> str:
    return f"{ms / 1000:.2f} 秒"


def _grid_action() -> Literal[1, 2]:
    """格子按钮的 action（1 = 回调按钮，2 = 命令按钮）。

    默认用回调按钮：点击不会在群里留下一条 `#st|...` 消息。
    之前「点一次就失效」不是按钮类型的问题，而是同一次点击被投递两次
    把对局判负了，已由 ``click()`` 里的幂等守卫修掉。
    """
    return 1 if cfg_bool("grid_callback_button") else 2


def _grid_rows(session: Session) -> List[List]:
    """5×5 按钮：data 是 ``st|sid|nonce|num``，点下去会以文本回到正则触发器。

    群聊时每个格子都带 ``permisson=0`` + ``specify_user_ids=[开局人]``，
    由客户端直接拦住别人的点击；私聊不加这个限制。
    """
    action = _grid_action()
    owner = session.user_id if session.group_chat else ""
    rows: List[List] = []
    for row_index in range(GRID):
        row = []
        for col_index in range(GRID):
            num = session.grid[row_index * GRID + col_index]
            row.append(
                btn(
                    str(num),
                    f"st|{session.sid}|{session.nonce}|{num}",
                    action=action,
                    owner=owner,
                )
            )
        rows.append(row)
    return rows


def _rank_limit() -> int:
    return max(3, min(20, cfg_int("schulte_rank_limit") or 10))


def _limit_seconds() -> int:
    return max(10, cfg_int("schulte_timeout") or 100)


def _limit_ms() -> int:
    return _limit_seconds() * 1000


def _elapsed_ms(session: Session) -> int:
    return max(0, int((time.monotonic() - session.started_at) * 1000))


async def _timeout(sid: str) -> None:
    """到点还没点完：作废，不计入排行。"""
    await asyncio.sleep(_limit_seconds() + 1)
    session = SESSIONS.get(sid)
    if session is None:
        return
    _end(session)
    if session.bot is not None:
        await session.bot.send(
            panel(
                f"⏰ {_limit_seconds()} 秒到，本局作废（不计入排行）。",
                [[btn("再来一局", "开始训练"), btn("排行榜", "舒尔特排行")]],
            )
        )


# ---------------- 命令 ----------------


def _cooldown_seconds() -> int:
    return 0 if master_exempt() else max(0, cfg_int("schulte_cooldown"))


def _cooldown_left(user_id: str, bot_id: str) -> float:
    """距下次能开局还有多少秒（0 表示可以开）。"""
    last = LAST_START.get(_user_key(bot_id, user_id))
    if last is None:
        return 0.0
    return max(0.0, _cooldown_seconds() - (time.monotonic() - last))


async def start(
    user_id: str,
    nickname: str,
    bot_id: str,
    group_id: str,
    group_chat: bool = True,
    bot: Optional[Bot] = None,
) -> List[Message]:
    """开始训练：有冷却；已有对局直接作废（与原版一致）。

    传入 ``bot`` 时由本函数直接发送方格消息（计时从发送完成后开始），
    返回空列表；``bot`` 为空时返回消息列表，由调用方自己发送。
    """
    if not cfg_bool("schulte_enable"):
        return tip("舒尔特方格未开启。", [[btn("娱乐菜单", "娱乐菜单"), btn("回首页", "首页")]])

    left = _cooldown_left(user_id, bot_id)
    if left > 0:
        return tip(
            f"⏳ 刚开过一局，{int(left) + 1} 秒后再来。",
            [[btn("排行榜", "舒尔特排行"), btn("回首页", "首页")]],
        )

    running = _session_of(user_id, bot_id)
    if running is not None:
        _end(running)

    LAST_START[_user_key(bot_id, user_id)] = time.monotonic()
    if len(LAST_START) > 3000:
        now = time.monotonic()
        for key, stamp in list(LAST_START.items()):
            if now - stamp > 600:
                LAST_START.pop(key, None)

    session = Session(
        sid=secrets.token_hex(4),
        user_id=user_id,
        nickname=nickname,
        bot_id=bot_id,
        group_id=group_id,
        grid=_shuffle_grid(),
        next_num=1,
        group_chat=group_chat,
        started_at=time.monotonic(),
        nonce=secrets.token_hex(4),
        bot=bot,
    )
    SESSIONS[session.sid] = session
    USER_INDEX[_user_key(bot_id, user_id)] = session.sid

    content = "\n".join(
        [
            "## 🎯 舒尔特方格训练",
            "",
            f"测试者：**{nickname or short_uid(user_id, '选手')}**",
            "",
            f"> 按 **1 → {TOTAL}** 的顺序点下面的数字按钮",
        ]
    )
    messages = panel(content, _grid_rows(session))
    if bot is None:
        # 没有 bot（测试 / 旧调用）：维持原接口，由调用方自己发送
        return messages

    # 计时起点 = 消息**发送完成**后，网络延迟不计入成绩。
    # 发送失败要把已登记的 session 清掉，不能留一局点不了的死局。
    try:
        ids = await bot.send(messages, wait_recall=True)
    except BaseException:
        _drop(session)
        raise
    if ids:
        session.message_ids.extend(ids)
    session.started_at = time.monotonic()
    _schedule(_timeout(session.sid))
    return []


async def click(
    sid: str,
    nonce: str,
    num: int,
    user_id: str,
    bot_id: str,
    enforce_owner: bool = True,
) -> Tuple[Optional[bytes], List[Message]]:
    """处理一次点击；返回 ``(可选成绩图, 消息)``，命令层分两条发。

    ``nonce`` 必须是本局生成的那个：手打 ``st|sid|数字`` 猜不到 nonce，
    伪造的 payload 会被静默忽略，既不推进也不判负。

    ``enforce_owner``：群聊里只允许开局本人点；**私聊不校验**
    （私聊只有一个人，且部分适配器回调里的 user_id 与开局时不一致）。
    """
    session = SESSIONS.get(sid)
    if session is None:
        # 刚结算的 sid 又收到点击 = 桥接端重复投递，静默忽略，
        # 不能回「这局已经结束了」打扰玩家。
        if _recently_done(sid):
            return None, []
        return None, panel(
            "这局已经结束了，发 `#开始训练` 再来一局。",
            [[btn("开始训练", "开始训练"), btn("舒尔特排行", "舒尔特排行")]],
        )

    if not secrets.compare_digest(session.nonce, nonce):
        return None, []

    if _elapsed_ms(session) > _limit_ms():
        _end(session)
        return None, panel(
            f"⏰ 超过 {_limit_seconds()} 秒没点完，本局作废（不计入排行）。",
            [[btn("再来一局", "开始训练"), btn("排行榜", "舒尔特排行")]],
        )

    if enforce_owner and session.user_id != user_id:
        return None, panel(
            f"⚠️ 这是 **{session.nickname or short_uid(session.user_id, '别人')}** 的训练方格，你不能替他点。",
            [[btn("开始训练", "开始训练")]],
        )

    # 同一次点击可能被桥接端投递两次（回调 + 命令），重复的先到者已经推进过，
    # 这里静默忽略，绝不能当成「点错」把对局判死。
    if num < session.next_num:
        return None, []

    if num != session.next_num:
        expected = session.next_num
        _end(session)
        return None, panel(
            "\n".join(
                [
                    "## 💥 测试结束",
                    "",
                    f"> 应点击：**{expected}**",
                    f"> 你点了：**{num}**",
                ]
            ),
            [[btn("再来一局", "开始训练"), btn("舒尔特排行", "舒尔特排行")]],
        )

    if num < TOTAL:
        session.next_num = num + 1
        # 中间步骤不回消息，避免刷屏；进度靠按钮本身推进
        return None, []

    _end(session)
    duration_ms = max(1, int((time.monotonic() - session.started_at) * 1000))
    await FunSchulteRecord.add_record(
        session.user_id,
        bot_id,
        session.group_id,
        session.nickname,
        duration_ms,
        int(time.time()),
    )

    # 完成即发积分，用时越长给得越少（每 10 秒 -1，最低 3）
    point_base = max(3, cfg_int("point_schulte") - duration_ms // 10000)
    point_gain, point_total = await award_points(
        session.user_id, bot_id, session.group_id, point_base, session.nickname
    )

    best = await FunSchulteRecord.best_of(session.user_id, bot_id)
    top = await FunSchulteRecord.top(bot_id, _rank_limit())
    place = next(
        (index + 1 for index, row in enumerate(top) if row.user_id == session.user_id),
        0,
    )
    played = await FunSchulteRecord.count_of(session.user_id, bot_id)

    lines = [
        f"本次用时：**{_fmt(duration_ms)}**",
        point_line(point_gain, point_total),
        f"个人最佳：**{_fmt(best.duration_ms) if best else _fmt(duration_ms)}**",
        f"完成次数：{played} 次",
    ]
    if place:
        lines.append(f"全服名次：第 **{place}** 名")

    image = await result_card(
        "🎯 舒尔特方格",
        f"恭喜完成 {GRID}×{GRID} 训练！",
        lines,
        ACCENT_SCHULTE,
        subtitle="按 1 → 25 顺序点击",
    )
    return image, panel(
        f"> 用时 **{_fmt(duration_ms)}**　个人最佳 **{_fmt(best.duration_ms) if best else _fmt(duration_ms)}**"
        f"\n> {point_line(point_gain, point_total)}",
        [[btn("再来一局", "开始训练"), btn("舒尔特排行", "舒尔特排行")]],
    )


async def stop(user_id: str, bot_id: str) -> List[Message]:
    """结束训练：放弃当前局。"""
    session = _session_of(user_id, bot_id)
    if session is None:
        return panel(
            "你现在没有正在进行的训练。",
            [[btn("开始训练", "开始训练"), btn("排行榜", "舒尔特排行")]],
        )
    _end(session)
    return panel(
        f"✅ 已结束当前训练（进度 {session.next_num - 1} / {TOTAL}）",
        [[btn("再来一局", "开始训练"), btn("排行榜", "舒尔特排行")]],
    )


async def rank_view(
    bot_id: str, user_id: str = "", group_id: str = ""
) -> RankDelivery:
    """舒尔特排行（出图）：``group_id`` 为空 = 全服，否则本群。"""
    if group_id:
        rows_db = await FunSchulteRecord.top_group(bot_id, group_id, _rank_limit())
        title = "🏆 本群舒尔特排行"
        subtitle = f"本群 Top {len(rows_db)}（按最快用时）"
    else:
        rows_db = await FunSchulteRecord.top(bot_id, _rank_limit())
        title = "🏆 舒尔特全服排行"
        subtitle = f"全服 Top {len(rows_db)}（按最快用时）"

    rows = [
        RankRow(row.user_id, row.nickname or short_uid(row.user_id, "选手"), row.duration_ms)
        for row in rows_db
    ]

    if not rows:
        where = "本群" if group_id else "全服"
        return RankDelivery(
            None,
            panel(
                f"{where}还没有人完成过训练，发 `#开始训练` 抢个第一。",
                nav(
                    [
                        [btn("开始训练", "开始训练"), btn("全服排行", "舒尔特排行")],
                        [btn("本群排行", "本群舒尔特排行"), btn("回首页", "首页")],
                    ]
                ),
            ),
        )

    image = await rank_card(title, subtitle, rows, bot_id)
    # 名次按全量算，图片只是固定前 50
    my_value = 0
    my_rank = 0
    if user_id:
        if group_id:
            group_best = await FunSchulteRecord.group_best_of(user_id, bot_id, group_id)
            my_value = group_best.duration_ms if group_best is not None else 0
            my_rank = await FunSchulteRecord.rank_group_of(user_id, bot_id, group_id)
        else:
            best = await FunSchulteRecord.best_of(user_id, bot_id)
            my_value = best.duration_ms if best is not None else 0
            my_rank = await FunSchulteRecord.rank_of(user_id, bot_id)

    return RankDelivery(
        image,
        panel(
            my_rank_line(my_rank, my_value, "ms"),
            nav(
                [
                    [btn("开始训练", "开始训练"), btn("全服排行", "舒尔特排行")],
                    [btn("本群排行", "本群舒尔特排行"), btn("回首页", "首页")],
                ]
            ),
        ),
    )


async def rank(bot_id: str, user_id: str, group_id: str = "") -> List[Message]:
    """文字版排行（兼容旧调用）。"""
    delivery = await rank_view(bot_id, user_id, group_id)
    return delivery.messages
