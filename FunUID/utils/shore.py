"""FunUID 找守岸人（按参考截图做的反应力小游戏）。

**规则（对齐截图）**

- 发 `#找守岸人` 后：**0～7 秒内**随机出现 9 个角色按钮（3×3）
- 本轮随机要求 **1500～2000 ms** 内点到「守岸人」
- 成功：**+5 守岸人战绩分**；失败（点错 / 太慢 / 没点 / 抢跑）：**-1 守岸人战绩分**（不低于 0）
- 每局结束进入 **60 秒冷却**，按钮「再来一次」= 再发一次 `#找守岸人`
- 文案照截图：`本轮回合要求：1610ms之内`、`预回合要求：1912ms / 1610ms`、
  `守岸人已经跑掉了，反应太慢啦~`

**实现说明**

- 9 个格子是 3×3 按钮，data 形如 `sk|sid|守岸人`；点下去会以文本回到正则触发器
- 出现时机与结算都在进程内存（一局十几秒）；积分与战绩落 `FunShoreScore`
- 「延迟出现」与「超时判负」各一个后台任务
"""

import time
import random
import asyncio
import secrets
from typing import Set, Dict, List, Tuple, Union, Literal, Optional
from dataclasses import field, dataclass

from gsuid_core.bot import Bot
from gsuid_core.logger import logger
from gsuid_core.models import Message

from ..utils.msg import btn, panel, text_msg, with_image
from ..utils.points import point_line, award_points
from ..funuid_config import cfg_int, cfg_bool
from ..utils.cooldown import master_exempt
from ..utils.lifecycle import track_tasks
from ..utils.rank_card import (
    RANK_LIMIT,
    RankRow,
    DualPanel,
    RankDelivery,
    my_rank_line,
    dual_rank_card,
)
from ..utils.event_fields import short_uid
from ..utils.database.models import FunPoint, FunShoreScore

TARGET = "守岸人"
GRID = 3
SLOTS = GRID * GRID

# 干扰项：鸣潮角色为主，掺几个一眼能认出来的其他作品角色（跟截图一样混着放）
DECOYS = [
    "今汐",
    "长离",
    "忌炎",
    "吟霖",
    "折枝",
    "相里要",
    "珂莱塔",
    "卡卡罗",
    "白芷",
    "鉴心",
    "秧秧",
    "丹瑾",
    "散华",
    "桃祈",
    "凌阳",
    "安可",
    "维里奈",
    "菲比",
    "布兰特",
    "洛可可",
    "夏空",
    "椿",
    "弗洛洛",
    "坎特蕾拉",
    "赞妮",
    "卡提希娅",
    "露帕",
    "尤诺",
    "爱弥斯",
    "涅缇娅",
    "芭卡洛儿",
    "冰帝",
    "伊德海莉",
    "拉姆",
    "博丽灵梦",
    "达妮娅",
    "无常·必安",
]


@dataclass
class Round:
    """一局找守岸人。"""

    sid: str
    user_id: str
    nickname: str
    bot_id: str
    group_id: str
    names: List[str]
    target_index: int
    delay: float
    appear_at: float
    deadline_ms: int
    bot: Optional[Bot] = None
    revealed: bool = False
    # 方格消息正在发送（可能已送达但 send 未返回）：此间的点击等锚点落定再判
    sending: bool = False
    done: bool = False
    # 一次性 nonce：拼进按钮 data，防止手打 `sk|sid|守岸人` 冒充点击
    nonce: str = ""
    # 本局发出去的消息 id（公告 + 方格），结算后要撤回
    message_ids: List[str] = field(default_factory=list)
    # 公告发出的墙钟时刻：适配器不给回执时按出站历史兜底找消息 id 用
    sent_wall: float = 0.0
    # 群聊：角色按钮用 permisson=0 + specify_user_ids 限定只有开局本人能点
    group_chat: bool = True
    tasks: List[asyncio.Task] = field(default_factory=list)
    # 方格交给发送队列的时刻；计时与超时都锚在它上面（确定性早于任何点击）
    reveal_event: asyncio.Event = field(default_factory=asyncio.Event)


ROUNDS: Dict[str, Round] = {}
USER_INDEX: Dict[str, str] = {}
TASKS: Set[asyncio.Task] = set()
track_tasks("shore", lambda: TASKS)
# 结算发出后多久再去撤回公告与方格（秒）：撤回排在结算之后，且不阻塞结算
_RECALL_DELAY = 1.0
# 静默超时的 sid -> (user_id, bot_id, 过期时刻)，用来给「迟到的点击」一句明确提示
EXPIRED: Dict[str, Tuple[str, str, float]] = {}
EXPIRED_TTL = 300.0


# ---------------- 参数 ----------------


def _cooldown_seconds() -> int:
    return 0 if master_exempt() else max(0, cfg_int("shore_cooldown"))


def _reward() -> int:
    return max(0, cfg_int("shore_reward"))


def _penalty() -> int:
    return max(0, cfg_int("shore_penalty"))


def _delay_max() -> int:
    return max(1, min(10, cfg_int("shore_delay_max")))


def _window() -> Tuple[int, int]:
    low = max(500, cfg_int("shore_min_ms"))
    high = max(low, cfg_int("shore_high_ms"))
    return low, high


def _user_key(bot_id: str, user_id: str) -> str:
    return f"{bot_id}:{user_id}"


def _fmt_ms(ms: int) -> str:
    return f"{max(0, ms)}ms"


def _label(name: str, limit: int = 5) -> str:
    """按钮上的名字：超过 ``limit`` 个字截断加省略号（data 里仍用全名）。"""
    return name if len(name) <= limit else f"{name[: limit - 1]}…"


# ---------------- 状态 ----------------


def _retire(task: asyncio.Task) -> None:
    TASKS.discard(task)
    if not task.cancelled():
        exc = task.exception()
        if exc is not None:
            logger.warning(f"[FunUID] 守岸人后台任务异常: {exc!r}")


def _schedule(coro) -> asyncio.Task:
    task = asyncio.create_task(coro)
    TASKS.add(task)
    task.add_done_callback(_retire)
    return task


def _drop(round_: Round) -> None:
    round_.done = True
    ROUNDS.pop(round_.sid, None)
    key = _user_key(round_.bot_id, round_.user_id)
    if USER_INDEX.get(key) == round_.sid:
        USER_INDEX.pop(key, None)
    current = asyncio.current_task()
    for task in round_.tasks:
        # 跳过「正在跑的那个任务」：超时任务自己也会调 _drop，
        # 取消自己的话下一次 await 立刻抛 CancelledError，结果消息永远发不出去。
        if task is not current and not task.done():
            task.cancel()


def _build_grid() -> Tuple[List[str], int]:
    """8 个干扰 + 1 个守岸人，洗牌后返回 (名字列表, 目标下标)。"""
    pool = [name for name in DECOYS if name != TARGET]
    decoys = random.sample(pool, SLOTS - 1)
    names = [*decoys, TARGET]
    random.shuffle(names)
    return names, names.index(TARGET)


def _grid_action() -> Literal[1, 2]:
    """格子按钮的 action（1 = 回调按钮，2 = 命令按钮）。

    与舒尔特一致，默认回调按钮，避免每次点击都在群里发一条 `#sk|...`。
    """
    return 1 if cfg_bool("grid_callback_button") else 2


def _grid_rows(round_: Round) -> List[List]:
    action = _grid_action()
    owner = round_.user_id if round_.group_chat else ""
    rows: List[List] = []
    for row_index in range(GRID):
        rows.append(
            [
                btn(
                    _label(round_.names[row_index * GRID + col]),
                    f"sk|{round_.sid}|{round_.nonce}|{round_.names[row_index * GRID + col]}",
                    action=action,
                    owner=owner,
                )
                for col in range(GRID)
            ]
        )
    return rows


async def _recall(round_: Round) -> None:
    """撤回公告与方格消息；失败（超时 / 无权限）不影响结算。

    消息 id 优先用 ``send(wait_recall=True)`` 的回执；适配器不给回执时
    退回到出站消息历史里按时间窗捞本局发出的消息 id。
    """
    bot = round_.bot
    if bot is None:
        return
    ids: List[Union[str, int]] = list(round_.message_ids)
    if not ids and round_.sent_wall > 0:
        try:
            from gsuid_core.message_history.cache import CoreMessageCache

            rows = await CoreMessageCache.select_recent(bot.session_id, 12)
            ids = [
                row.msg_id
                for row in rows
                if row.role != "user"
                and row.msg_id
                and row.timestamp >= round_.sent_wall - 0.5
                # 只撤本局文案：同会话窗口内的其它回复（签到等）不能误撤
                and "守岸人" in (row.content or "")
            ]
        except Exception as exc:  # noqa: BLE001 - 历史缓存不可用时放弃兜底
            logger.debug(f"[FunUID] 守岸人撤回兜底查询失败: {exc}")
    if not ids:
        logger.warning("[FunUID] 守岸人结算撤回跳过：适配器未返回消息 id 且出站历史无记录")
        return
    try:
        await bot.unsend(ids)
    except Exception as exc:  # noqa: BLE001 - 平台不支持撤回时只告警
        logger.warning(f"[FunUID] 守岸人撤回失败: {exc}")
    round_.message_ids.clear()


# 回调链路开销标定值（作者定案 1000ms）：实测回调段（QQ→adapter→Core）约 1.3-1.8s，
# 其中含玩家反应个体差异；作者取 1000ms 作为扣除标定。显示与判定同口径（都显示扣后值），
# 窗口保持 1500-2000 拼反应。锚点为确定性 send 起点，不受回执等待污染。
CALLBACK_COMP_MS = 1000


# ---------------- 冷却 ----------------


async def cooldown_left(user_id: str, bot_id: str) -> int:
    row = await FunShoreScore.get_score(user_id, bot_id)
    if row is None or row.last_at <= 0:
        return 0
    return max(0, _cooldown_seconds() - (int(time.time()) - row.last_at))


# ---------------- 后台任务 ----------------


async def _reveal(bot: Bot, sid: str) -> None:
    """延迟到点后把 9 个角色发出来。

    **计时锚点**：``appear_at`` 取 **send 调用起点**（消息交给发送队列的时刻）。
    该时刻确定性地早于任何点击，与撤回回执是否到达**无关**——旧实现把锚点放在
    send 返回处，而 send(wait_recall=True) 的返回裹着等回执的等待（桥接不回回执时
    干等 10s，连续零回执后 Core 又会 latch 成「不支持回执」立即返回），锚点语义
    随回执情况漂移，正是负值假成绩与口径忽松忽紧的根源。
    成绩 = 点击到达 - 锚点 = 全链路（发送 + 反应 + 回传），窗口按实测链路开销标定。

    send 期间置 ``sending`` 宽限态：消息可能已送达但 send 还没返回，
    此间的极速点击由 ``click()`` 等锚点落定再判，不误判抢跑；
    若这局在 send 期间被结算/顶掉，拿到消息 id 后立刻补撤回。
    """
    round_ = ROUNDS.get(sid)
    if round_ is None:
        return

    await asyncio.sleep(round_.delay)
    round_ = ROUNDS.get(sid)
    if round_ is None or round_.done:
        return

    target = round_
    target.sending = True
    # 锚点 = send 调用起点：确定性早于任何点击，不受回执等待影响（见 docstring）
    target.appear_at = time.monotonic()
    try:
        ids = await bot.send(
            panel("## 🔍 快速找出守岸人！", _grid_rows(target)),
            wait_recall=True,
        )
    except Exception as exc:  # noqa: BLE001 - 发送失败也要放行超时协程，别永久挂起
        logger.warning(f"[FunUID] 守岸人方格发送失败: {exc}")
        target.reveal_event.set()
        _drop(target)
        return
    finally:
        target.sending = False

    # 无论这局还在不在，消息 id 都要记下，保证任何路径都能撤回方格
    if ids:
        target.message_ids.extend(ids)

    round_ = ROUNDS.get(sid)
    if round_ is None or round_.done:
        # send 期间局已结束（结算时方格 id 还没拿到）：这里补撤回
        _schedule(_recall_later(target))
        return

    round_.revealed = True
    round_.reveal_event.set()


async def _timeout(bot: Bot, sid: str) -> None:
    """方格出现后**长时间没人点**才判超时发文案。

    窗口 = max(回合要求 + 0.2s, 静默超时配置)：点了但太慢的点击落在窗口内，
    走「太慢」结算（摆实际/要求对比），不会又叠一条超时文案；
    只有真的一直没操作才发「这局已经超时结束了」。
    """
    round_ = ROUNDS.get(sid)
    if round_ is None:
        return

    if not round_.revealed:
        await round_.reveal_event.wait()
    round_ = ROUNDS.get(sid)
    if round_ is None or round_.done or not round_.revealed:
        return

    idle = max(round_.deadline_ms / 1000 + 0.2, float(max(5, cfg_int("shore_idle_s"))))
    remaining = round_.appear_at + idle - time.monotonic()
    if remaining > 0:
        await asyncio.sleep(remaining)

    round_ = ROUNDS.get(sid)
    if round_ is None or round_.done:
        return

    # 一直没点：按「超时失败」结算发文案（原本文案，不带「实际 / 要求」对比），
    # 这样玩家知道这局已经结束了 —— 之前是静默撤回，很多人以为没反应。
    _drop(round_)
    image, messages = await _settle(
        round_, win=False, elapsed=round_.deadline_ms, reason="timeout"
    )
    bot_to_use = round_.bot or bot
    if messages:
        await bot_to_use.send(with_image(image, messages))
    EXPIRED[round_.sid] = (round_.user_id, round_.bot_id, time.monotonic() + EXPIRED_TTL)
    for stale in [sid for sid, item in EXPIRED.items() if item[2] < time.monotonic()]:
        EXPIRED.pop(stale, None)


# ---------------- 结算 ----------------


async def _recall_later(round_: Round) -> None:
    """等结算消息发出去之后再撤回公告与方格。"""
    await asyncio.sleep(_RECALL_DELAY)
    await _recall(round_)


async def _settle(
    round_: Round, win: bool, elapsed: int, reason: str, wrong_name: str = ""
) -> Tuple[Optional[bytes], List[Message]]:
    """写库、生成结算文案（成功失败都只发文字）；撤回排在结算之后异步做。"""
    _schedule(_recall_later(round_))
    row = await FunShoreScore.settle(
        round_.user_id,
        round_.bot_id,
        round_.nickname,
        win,
        elapsed,
        _reward(),
        _penalty(),
        int(time.time()),
    )

    cooldown = _cooldown_seconds()
    point_gain, point_total = 0, 0
    if win:
        point_gain, point_total = await award_points(
            round_.user_id,
            round_.bot_id,
            round_.group_id,
            cfg_int("point_shore"),
            round_.nickname,
        )
        headline = "🎉 找到守岸人了！"
    else:
        # 先取当前余额，再用积分账本统一扣款；实扣不会超过余额或配置值。
        before = await FunPoint.total_of(round_.user_id, round_.bot_id)
        point_row = await FunPoint.add_points(
            round_.user_id, round_.bot_id, round_.group_id, -_penalty()
        )
        # spent 是「累计消耗」，不是本次实扣；用余额差值算，别把历史总数显示给玩家
        actual_deduction = max(0, before - point_row.score)
        headline = "💨 找守岸人失败"
        if reason == "wrong" and wrong_name:
            hint = f"点错了，你点的是 **{wrong_name}**"
            requirement = f"当前回合要求：**{_fmt_ms(round_.deadline_ms)}**"
        elif reason == "early":
            hint = "守岸人还没出现就点了"
            requirement = f"当前回合要求：**{_fmt_ms(round_.deadline_ms)}**"
        elif reason == "slow":
            # 点了但超时：按参考截图那样把「实际 / 要求」摆出来
            hint = "守岸人已经跑掉了，反应太慢啦~"
            requirement = (
                f"回合要求：**{_fmt_ms(elapsed)} / {_fmt_ms(round_.deadline_ms)}**"
                f"（实际 / 要求）"
            )
        else:  # timeout：一直在等的那种，沿用原本文案
            hint = "守岸人已经跑掉了，反应太慢啦~"
            requirement = f"本轮回合要求：**{_fmt_ms(round_.deadline_ms)}** 之内"
        deduction_line = (
            f"扣除 **{actual_deduction}** 点积分"
            if actual_deduction
            else "积分不足，本次未扣除"
        )

    # 成功失败都只发 md 文字（成功不再出成绩卡图）
    if win:
        panel_lines = [
            f"> {headline}",
            f"> 本次用时 **{_fmt_ms(elapsed)}**（要求 {_fmt_ms(round_.deadline_ms)}）",
            f"> 守岸人战绩分 **+{_reward()}**，当前 **{row.score}**",
            f"> {point_line(point_gain, point_total)}",
            f"> 最快纪录：**{_fmt_ms(row.best_ms)}**" if row.best_ms else "> 最快纪录：本次刷新",
        ]
    else:
        panel_lines = [
            f"> {hint}",
            f"> {requirement}",
            f"> {deduction_line}",
            f"> 守岸人战绩分 **-{_penalty()}**，当前 **{row.score}**",
            f"> 冷却 {cooldown} 秒",
        ]

    messages = panel(
        "\n".join(panel_lines),
        [[btn("🏆 排行", "守岸人排行"), btn("再来一次", "找守岸人")]],
    )
    return None, messages


# ---------------- 对外接口 ----------------


async def start(
    bot: Optional[Bot],
    user_id: str,
    nickname: str,
    bot_id: str,
    group_id: str,
    group_chat: bool = True,
) -> List[Message]:
    """开始一局：先报本轮要求，0～7 秒后角色才出现。"""
    if not cfg_bool("shore_enable"):
        return panel("找守岸人未开启。", [[btn("回首页", "首页")]])

    left = await cooldown_left(user_id, bot_id)
    if left > 0:
        return panel(
            f"游戏冷却中，请等待 {left} 秒后再试。",
            [[btn("守岸人战绩", "守岸人战绩"), btn("回首页", "首页")]],
        )

    running = ROUNDS.get(USER_INDEX.get(_user_key(bot_id, user_id), ""))
    if running is not None:
        _drop(running)

    names, target_index = _build_grid()
    low, high = _window()
    sid = secrets.token_hex(4)
    round_ = Round(
        sid=sid,
        user_id=user_id,
        nickname=nickname,
        bot_id=bot_id,
        group_id=group_id,
        names=names,
        target_index=target_index,
        group_chat=group_chat,
        delay=random.uniform(0.0, float(_delay_max())),
        appear_at=0.0,
        deadline_ms=random.randint(low, high),
        bot=bot,
        nonce=secrets.token_hex(4),
    )
    ROUNDS[sid] = round_
    USER_INDEX[_user_key(bot_id, user_id)] = sid
    await FunShoreScore.mark_start(user_id, bot_id, nickname, int(time.time()))

    if bot is not None:
        round_.tasks.append(_schedule(_reveal(bot, sid)))
        round_.tasks.append(_schedule(_timeout(bot, sid)))

    # 公告照参考截图：一句普通文本气泡，不提前暴露本回合要求
    announcement = [
        text_msg(f"0 - {_delay_max()}秒内随机出现{SLOTS}名角色，"
            f"其中有一名守岸人，快速找到她并点击",
        )
    ]
    if bot is None:
        return announcement

    round_.sent_wall = time.time()
    ids = await bot.send(announcement, wait_recall=True)
    if ids:
        round_.message_ids.extend(ids)
    return []


async def click(
    sid: str,
    nonce: str,
    name: str,
    user_id: str,
    bot_id: str,
    enforce_owner: bool = True,
) -> Tuple[Optional[bytes], List[Message]]:
    """点角色：命中且够快算赢；点错 / 抢跑 / 太慢都算输。

    ``nonce`` 必须是本局生成的那个：手打 ``sk|sid|守岸人`` 猜不到 nonce，
    伪造 payload 会被静默忽略，不扣分也不加分。

    ``enforce_owner``：群聊里只允许开局本人点；**私聊不校验**。
    """
    # 点击到达本进程的时刻：宽限等待之前先记，成绩不算等待耗时
    arrival = time.monotonic()
    round_ = ROUNDS.get(sid)
    if round_ is None or round_.done:
        expired = EXPIRED.get(sid)
        if expired is not None and expired[2] >= time.monotonic():
            EXPIRED.pop(sid, None)
            # 超时已经判负并吃过冷却：这里不能再清冷却，
            # 否则点残留按钮就能绕过 60 秒冷却立刻再开
            return None, panel(
                "⏰ 这局已经超时结束了，守岸人早就跑了。\n\n发 `#找守岸人` 再来一次。",
                [[btn("🏆 排行", "守岸人排行"), btn("再来一次", "找守岸人")]],
            )
        return None, panel(
            "这局已经结束了，发 `#找守岸人` 再来一次。",
            [[btn("🏆 排行", "守岸人排行"), btn("再来一次", "找守岸人")]],
        )

    if not secrets.compare_digest(round_.nonce, nonce):
        return None, []

    # 重复投递（同一局已经结算过）静默忽略，不再重复扣分
    if round_.done:
        return None, []

    if enforce_owner and round_.user_id != user_id:
        return None, panel(
            f"⚠️ 这是 **{round_.nickname or short_uid(round_.user_id, '别人')}** 的回合，你不能替他点。",
            [[btn("找守岸人", "找守岸人")]],
        )

    if not round_.revealed and round_.sending:
        # 方格可能已送达但 bot.send 还没返回（无回执时桥接干等 10s）：
        # 宽限要盖过回执等待，等锚点落定再判，别把送达瞬间的极速点击误判成抢跑
        try:
            await asyncio.wait_for(round_.reveal_event.wait(), timeout=11.0)
        except asyncio.TimeoutError:
            pass
        round_ = ROUNDS.get(sid)
        if round_ is None or round_.done:
            return None, panel(
                "这局已经结束了，发 `#找守岸人` 再来一次。",
                [[btn("🏆 排行", "守岸人排行"), btn("再来一次", "找守岸人")]],
            )

    if not round_.revealed:
        if round_.sending:
            # 发送仍未落定：不判抢跑也不吞局，让玩家稍后再点
            return None, panel(
                "方格还在路上，稍等一秒再点。",
                [[btn("🏆 排行", "守岸人排行")]],
            )
        _drop(round_)
        image, messages = await _settle(round_, win=False, elapsed=0, reason="early")
        return image, messages

    elapsed = max(1, int((arrival - round_.appear_at) * 1000) - CALLBACK_COMP_MS)
    win = name == TARGET and elapsed <= round_.deadline_ms
    _drop(round_)

    return await _settle(
        round_,
        win=win,
        elapsed=elapsed,
        reason="wrong" if name != TARGET else "slow",
        wrong_name=name,
    )


async def rank_view(
    bot_id: str, user_id: str = "", nickname: str = ""
) -> RankDelivery:
    """守岸人全服榜（出图）：**左=战绩榜**（成功次数），**右=速度榜**（最快用时 ms）。"""
    if not cfg_bool("shore_enable"):
        return RankDelivery(
            None, panel("找守岸人未开启。", [[btn("回首页", "首页")]])
        )

    rows_db = await FunShoreScore.top_success(bot_id, RANK_LIMIT)
    speed_db = await FunShoreScore.top_speed(bot_id, RANK_LIMIT)
    if not rows_db and not speed_db:
        return RankDelivery(
            None,
            panel(
                "\n".join(
                    [
                        "## 🏆 守岸人排行榜",
                        "",
                        "还没有人成功找到守岸人。",
                        "",
                        "发 `#找守岸人` 抢先上榜。",
                    ]
                ),
                [[btn("找守岸人", "找守岸人")]],
            ),
        )

    def to_rows(source: List, use_speed: bool) -> List[RankRow]:
        out: List[RankRow] = []
        for row in source:
            name = row.nickname or short_uid(row.user_id, "选手")
            value = int(row.best_ms if use_speed else row.success)
            out.append(RankRow(row.user_id, name, value))
        return out

    left = DualPanel("🏆 战绩榜（成功次数）", to_rows(rows_db, False), "次")
    right = DualPanel("⚡ 速度榜（最快用时）", to_rows(speed_db, True), "ms")
    image = await dual_rank_card(
        "🏆 守岸人排行榜",
        f"全服 Top {RANK_LIMIT}　左：成功次数　右：最快用时",
        left,
        right,
        bot_id,
    )

    my_rank = await FunShoreScore.rank_of(user_id, bot_id) if user_id else 0
    my_value = 0
    my_best = 0
    if user_id:
        mine = await FunShoreScore.get_score(user_id, bot_id)
        my_value = int(mine.success) if mine is not None else 0
        my_best = int(mine.best_ms) if mine is not None else 0

    caption = my_rank_line(my_rank, my_value, "次", with_di=False, comma=False)
    if my_best:
        caption = f"{caption}\n> 我的最快用时：**{_fmt_ms(my_best)}**"

    return RankDelivery(
        image,
        panel(
            caption,
            [
                [btn("找守岸人", "找守岸人"), btn("我的战绩", "守岸人战绩")],
                [btn("回首页", "首页")],
            ],
        ),
    )


async def rank(bot_id: str, user_id: str = "", nickname: str = "") -> List[Message]:
    """文字兼容版：图 + 文案。"""
    delivery = await rank_view(bot_id, user_id, nickname)
    return delivery.messages if delivery.image is None else delivery.messages


async def stats(user_id: str, bot_id: str, nickname: str) -> List[Message]:
    """守岸人战绩分 / 成功 / 失败 / 最快。"""
    row = await FunShoreScore.get_score(user_id, bot_id)
    name = nickname or short_uid(user_id, "选手")
    if row is None:
        return panel(
            f"**{name}** 还没玩过找守岸人，发 `#找守岸人` 试试。",
            [[btn("找守岸人", "找守岸人"), btn("排行榜", "守岸人排行")]],
        )

    content = "\n".join(
        [
            f"## 🎯 {name} 的守岸人战绩",
            "",
            f"> 守岸人战绩分：**{row.score}**",
            f"> 成功：**{row.success}** 次　失败：**{row.failed}** 次",
            f"> 最快：**{_fmt_ms(row.best_ms)}**" if row.best_ms else "> 最快：暂无成功记录",
            "",
            f"> 冷却 {_cooldown_seconds()} 秒 / 局",
        ]
    )
    return panel(content, [
        [btn("找守岸人", "找守岸人"), btn("排行榜", "守岸人排行")],
    ])
