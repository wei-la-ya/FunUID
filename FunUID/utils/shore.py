import time
import random
import asyncio
import secrets
from typing import Dict, List, Tuple, Union, Literal, Optional
from dataclasses import field, dataclass

from gsuid_core.bot import Bot
from gsuid_core.logger import logger
from gsuid_core.models import Message

from ..utils.msg import btn, panel, cmd_text, text_msg, with_image, at_panel_head
from ..utils.points import point_line, award_points
from ..utils.recall import recall
from ..funuid_config import cfg_int, cfg_bool
from ..utils.adapter import is_private_context
from ..utils.cooldown import master_exempt
from ..utils.lifecycle import TaskGroup
from ..utils.rank_card import RANK_LIMIT, RankRow, DualPanel, RankDelivery, my_rank_line, dual_rank_card
from ..utils.event_fields import short_uid
from ..utils.database.models import FunPoint, FunShoreScore

TARGET = '守岸人'
GRID = 3
SLOTS = GRID * GRID
DECOYS = ['今汐', '长离', '忌炎', '吟霖', '折枝', '相里要', '珂莱塔', '卡卡罗', '白芷', '鉴心', '秧秧', '丹瑾', '散华',
    '桃祈', '凌阳', '安可', '维里奈', '菲比', '布兰特', '洛可可', '夏空', '椿', '弗洛洛', '坎特蕾拉', '赞妮',
    '卡提希娅', '露帕', '尤诺', '爱弥斯', '涅缇娅', '芭卡洛儿', '冰帝', '伊德海莉', '拉姆', '博丽灵梦', '达妮娅',
    '无常·必安']

@dataclass
class Round:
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
    sending: bool = False
    done: bool = False
    nonce: str = ''
    message_ids: List[str] = field(default_factory=list)
    sent_wall: float = 0.0
    group_chat: bool = True
    tasks: List[asyncio.Task] = field(default_factory=list)
    reveal_event: asyncio.Event = field(default_factory=asyncio.Event)
ROUNDS: Dict[str, Round] = {}
USER_INDEX: Dict[str, str] = {}
TASKS = TaskGroup('守岸人')
_RECALL_DELAY = 1.0
EXPIRED: Dict[str, Tuple[str, str, float]] = {}
EXPIRED_TTL = 300.0

def _cooldown_seconds() -> int:
    return 0 if master_exempt() else max(0, cfg_int('shore_cooldown'))

def _reward() -> int:
    return max(0, cfg_int('shore_reward'))

def _penalty() -> int:
    return max(0, cfg_int('shore_penalty'))

def _delay_max() -> int:
    return max(1, min(10, cfg_int('shore_delay_max')))

def _window() -> Tuple[int, int]:
    low = max(500, cfg_int('shore_min_ms'))
    high = max(low, cfg_int('shore_high_ms'))
    return (low, high)

def _user_key(bot_id: str, user_id: str) -> str:
    return f'{bot_id}:{user_id}'

def _fmt_ms(ms: int) -> str:
    return f'{max(0, ms)}ms'

def _label(name: str, limit: int=5) -> str:
    return name if len(name) <= limit else f'{name[:limit - 1]}…'

def _drop(round_: Round) -> None:
    round_.done = True
    ROUNDS.pop(round_.sid, None)
    key = _user_key(round_.bot_id, round_.user_id)
    if USER_INDEX.get(key) == round_.sid:
        USER_INDEX.pop(key, None)
    current = asyncio.current_task()
    for task in round_.tasks:
        if task is not current and (not task.done()):
            task.cancel()

def _build_grid() -> Tuple[List[str], int]:
    pool = [name for name in DECOYS if name != TARGET]
    decoys = random.sample(pool, SLOTS - 1)
    names = [*decoys, TARGET]
    random.shuffle(names)
    return (names, names.index(TARGET))

def _grid_action() -> Literal[1, 2]:
    return 1 if cfg_bool('grid_callback_button') else 2

def _grid_rows(round_: Round) -> List[List]:
    action = _grid_action()
    owner = round_.user_id if round_.group_chat else ''
    rows: List[List] = []
    for row_index in range(GRID):
        rows.append([btn(_label(round_.names[row_index * GRID + col]),
            f'sk|{round_.sid}|{round_.nonce}|{round_.names[row_index * GRID + col]}', action=action, owner=owner) for
            col in range(GRID)])
    return rows

async def _recall(round_: Round) -> None:
    bot = round_.bot
    if bot is None:
        return
    ids: List[Union[str, int]] = list(round_.message_ids)
    if not ids and round_.sent_wall > 0:
        try:
            from gsuid_core.message_history.cache import CoreMessageCache
            rows = await CoreMessageCache.select_recent(bot.session_id, 12)
            ids = [row.msg_id for row in rows if row.role != 'user' and row.msg_id and (row.timestamp >= round_
                .sent_wall - 0.5) and ('守岸人' in (row.content or ''))]
        except Exception as exc:
            logger.debug(f'[FunUID] 守岸人撤回兜底查询失败: {exc}')
    if not ids:
        logger.warning('[FunUID] 守岸人结算撤回跳过：适配器未返回消息 id 且出站历史无记录')
        return
    round_.message_ids.clear()
    await recall(bot, ids, '守岸人')
CALLBACK_COMP_MS = 1000

async def cooldown_left(user_id: str, bot_id: str) -> int:
    row = await FunShoreScore.get_score(user_id, bot_id)
    if row is None or row.last_at <= 0:
        return 0
    return max(0, _cooldown_seconds() - (int(time.time()) - row.last_at))

async def _reveal(bot: Bot, sid: str) -> None:
    round_ = ROUNDS.get(sid)
    if round_ is None:
        return
    await asyncio.sleep(round_.delay)
    round_ = ROUNDS.get(sid)
    if round_ is None or round_.done:
        return
    target = round_
    target.sending = True
    target.appear_at = time.monotonic()
    at, at_msgs = at_panel_head(target.user_id, target.group_chat)
    try:
        ids = await bot.send(at_msgs + panel(f'{at}## 🔍 快速找出守岸人！', _grid_rows(target)), wait_recall=True)
    except Exception as exc:
        logger.warning(f'[FunUID] 守岸人方格发送失败: {exc}')
        target.reveal_event.set()
        _drop(target)
        return
    finally:
        target.sending = False
    if ids:
        target.message_ids.extend(ids)
    round_ = ROUNDS.get(sid)
    if round_ is None or round_.done:
        TASKS.schedule(_recall_later(target))
        return
    round_.revealed = True
    round_.reveal_event.set()

async def _timeout(bot: Bot, sid: str) -> None:
    round_ = ROUNDS.get(sid)
    if round_ is None:
        return
    if not round_.revealed:
        await round_.reveal_event.wait()
    round_ = ROUNDS.get(sid)
    if round_ is None or round_.done or (not round_.revealed):
        return
    idle = max(round_.deadline_ms / 1000 + 0.2, float(max(5, cfg_int('shore_idle_s'))))
    remaining = round_.appear_at + idle - time.monotonic()
    if remaining > 0:
        await asyncio.sleep(remaining)
    round_ = ROUNDS.get(sid)
    if round_ is None or round_.done:
        return
    _drop(round_)
    image, messages = await _settle(round_, win=False, elapsed=round_.deadline_ms, reason='timeout')
    bot_to_use = round_.bot or bot
    if messages:
        await bot_to_use.send(with_image(image, messages))
    EXPIRED[round_.sid] = (round_.user_id, round_.bot_id, time.monotonic() + EXPIRED_TTL)
    for stale in [sid for sid, item in EXPIRED.items() if item[2] < time.monotonic()]:
        EXPIRED.pop(stale, None)

async def _recall_later(round_: Round) -> None:
    await asyncio.sleep(_RECALL_DELAY)
    await _recall(round_)

async def _settle(round_: Round, win: bool, elapsed: int, reason: str, wrong_name: str='') -> Tuple[Optional[bytes],
    List[Message]]:
    TASKS.schedule(_recall_later(round_))
    row = await FunShoreScore.settle(round_.user_id, round_.bot_id, round_.nickname, win, elapsed, _reward(), _penalty(
        ), int(time.time()))
    cooldown = _cooldown_seconds()
    point_gain, point_total = (0, 0)
    if win:
        point_gain, point_total = await award_points(round_.user_id, round_.bot_id, round_.group_id, cfg_int(
            'point_shore'), round_.nickname)
        headline = '🎉 找到守岸人了！'
    else:
        before = await FunPoint.total_of(round_.user_id, round_.bot_id)
        point_row = await FunPoint.add_points(round_.user_id, round_.bot_id, round_.group_id, -_penalty())
        actual_deduction = max(0, before - point_row.score)
        headline = '💨 找守岸人失败'
        if reason == 'wrong' and wrong_name:
            hint = f'点错了，你点的是 **{wrong_name}**'
            requirement = f'当前回合要求：**{_fmt_ms(round_.deadline_ms)}**'
        elif reason == 'early':
            hint = '守岸人还没出现就点了'
            requirement = f'当前回合要求：**{_fmt_ms(round_.deadline_ms)}**'
        elif reason == 'slow':
            hint = '守岸人已经跑掉了，反应太慢啦~'
            requirement = f'回合要求：**{_fmt_ms(elapsed)} / {_fmt_ms(round_.deadline_ms)}**（实际 / 要求）'
        else:
            hint = '守岸人已经跑掉了，反应太慢啦~'
            requirement = f'本轮回合要求：**{_fmt_ms(round_.deadline_ms)}** 之内'
        deduction_line = f'扣除 **{actual_deduction}** 点积分' if actual_deduction else '积分不足，本次未扣除'
    if win:
        panel_lines = [f'> {headline}', f'> 本次用时 **{_fmt_ms(elapsed)}**（要求 {_fmt_ms(round_.deadline_ms)}）',
            f'> 守岸人战绩分 **+{_reward()}**，当前 **{row.score}**', f'> {point_line(point_gain, point_total)}',
            f'> 最快纪录：**{_fmt_ms(row.best_ms)}**' if row.best_ms else '> 最快纪录：本次刷新']
    else:
        panel_lines = [f'> {hint}', f'> {requirement}', f'> {deduction_line}',
            f'> 守岸人战绩分 **-{_penalty()}**，当前 **{row.score}**', f'> 冷却 {cooldown} 秒']
    at, at_msgs = at_panel_head(round_.user_id, round_.group_chat)
    messages = at_msgs + panel(f'{at}' + '\n'.join(panel_lines), [[btn('🏆 排行', '守岸人排行'), btn('再来一次',
        '找守岸人')]])
    return (None, messages)

async def start(bot: Optional[Bot], user_id: str, nickname: str, bot_id: str, group_id: str, group_chat: bool=True
    ) -> List[Message]:
    if not cfg_bool('shore_enable'):
        return panel('找守岸人未开启。', [[btn('回首页', '首页')]])
    left = await cooldown_left(user_id, bot_id)
    if left > 0:
        return panel(f'游戏冷却中，请等待 {left} 秒后再试。', [[btn('守岸人战绩', '守岸人战绩'), btn('回首页', '首页')]]
            )
    running = ROUNDS.get(USER_INDEX.get(_user_key(bot_id, user_id), ''))
    if running is not None:
        _drop(running)
    names, target_index = _build_grid()
    low, high = _window()
    sid = secrets.token_hex(4)
    round_ = Round(sid=sid, user_id=user_id, nickname=nickname, bot_id=bot_id, group_id=group_id, names=names,
        target_index=target_index, group_chat=group_chat, delay=random.uniform(0.0, float(_delay_max())), appear_at=0.0,
        deadline_ms=random.randint(low, high), bot=bot, nonce=secrets.token_hex(4))
    ROUNDS[sid] = round_
    USER_INDEX[_user_key(bot_id, user_id)] = sid
    await FunShoreScore.mark_start(user_id, bot_id, nickname, int(time.time()))
    if bot is not None:
        round_.tasks.append(TASKS.schedule(_reveal(bot, sid)))
        round_.tasks.append(TASKS.schedule(_timeout(bot, sid)))
    at, at_msgs = at_panel_head(user_id, group_chat)
    announcement = at_msgs + [text_msg(
        f'{at}0 - {_delay_max()}秒内随机出现{SLOTS}名角色，其中有一名守岸人，快速找到她并点击')]
    if bot is None:
        return announcement
    round_.sent_wall = time.time()
    ids = await bot.send(announcement, wait_recall=True)
    if ids:
        round_.message_ids.extend(ids)
    return []

async def click(sid: str, nonce: str, name: str, user_id: str, bot_id: str, enforce_owner: bool=True) -> Tuple[Optional[
    bytes], List[Message]]:
    arrival = time.monotonic()
    at, at_msgs = at_panel_head(user_id, not is_private_context())
    round_ = ROUNDS.get(sid)
    if round_ is None or round_.done:
        expired = EXPIRED.get(sid)
        if expired is not None and expired[2] >= time.monotonic():
            EXPIRED.pop(sid, None)
            return (None, at_msgs + panel(
                f"{at}⏰ 这局已经超时结束了，守岸人早就跑了。\n\n发 `{cmd_text('找守岸人')}` 再来一次。", [[btn(
                '🏆 排行', '守岸人排行'), btn('再来一次', '找守岸人')]]))
        return (None, at_msgs + panel(f"{at}这局已经结束了，发 `{cmd_text('找守岸人')}` 再来一次。", [[btn('🏆 排行',
            '守岸人排行'), btn('再来一次', '找守岸人')]]))
    if not secrets.compare_digest(round_.nonce, nonce):
        return (None, [])
    if round_.done:
        return (None, [])
    if enforce_owner and round_.user_id != user_id:
        return (None, at_msgs + panel(f'{at}⚠️ 这不是你的回合，你不能替他点。', [[btn('找守岸人', '找守岸人')]]))
    if not round_.revealed and round_.sending:
        try:
            await asyncio.wait_for(round_.reveal_event.wait(), timeout=11.0)
        except asyncio.TimeoutError:
            pass
        round_ = ROUNDS.get(sid)
        if round_ is None or round_.done:
            return (None, at_msgs + panel(f"{at}这局已经结束了，发 `{cmd_text('找守岸人')}` 再来一次。", [[btn(
                '🏆 排行', '守岸人排行'), btn('再来一次', '找守岸人')]]))
    if not round_.revealed:
        if round_.sending:
            return (None, at_msgs + panel(f'{at}方格还在路上，稍等一秒再点。', [[btn('🏆 排行', '守岸人排行')]]))
        _drop(round_)
        image, messages = await _settle(round_, win=False, elapsed=0, reason='early')
        return (image, messages)
    elapsed = max(1, int((arrival - round_.appear_at) * 1000) - CALLBACK_COMP_MS)
    win = name == TARGET and elapsed <= round_.deadline_ms
    _drop(round_)
    return await _settle(round_, win=win, elapsed=elapsed, reason='wrong' if name != TARGET else 'slow', wrong_name=name
        )

async def rank_view(bot_id: str, user_id: str='', nickname: str='') -> RankDelivery:
    if not cfg_bool('shore_enable'):
        return RankDelivery(None, panel('找守岸人未开启。', [[btn('回首页', '首页')]]))
    rows_db = await FunShoreScore.top_success(bot_id, RANK_LIMIT)
    speed_db = await FunShoreScore.top_speed(bot_id, RANK_LIMIT)
    if not rows_db and (not speed_db):
        return RankDelivery(None, panel('\n'.join(['## 🏆 守岸人排行榜', '', '还没有人成功找到守岸人。', '',
            f"发 `{cmd_text('找守岸人')}` 抢先上榜。"]), [[btn('找守岸人', '找守岸人')]]))

    def to_rows(source: List, use_speed: bool) -> List[RankRow]:
        out: List[RankRow] = []
        for row in source:
            name = row.nickname or short_uid(row.user_id, '选手')
            value = int(row.best_ms if use_speed else row.success)
            out.append(RankRow(row.user_id, name, value))
        return out
    left = DualPanel('🏆 战绩榜（成功次数）', to_rows(rows_db, False), '次')
    right = DualPanel('⚡ 速度榜（最快用时）', to_rows(speed_db, True), 'ms')
    image = await dual_rank_card('🏆 守岸人排行榜', f'全服 Top {RANK_LIMIT}\u3000左：成功次数\u3000右：最快用时', left,
        right, bot_id)
    my_rank = await FunShoreScore.rank_of(user_id, bot_id) if user_id else 0
    my_value = 0
    my_best = 0
    if user_id:
        mine = await FunShoreScore.get_score(user_id, bot_id)
        my_value = int(mine.success) if mine is not None else 0
        my_best = int(mine.best_ms) if mine is not None else 0
    caption = my_rank_line(my_rank, my_value, '次')
    if my_best:
        caption = f'{caption}\n> 我的最快用时：**{_fmt_ms(my_best)}**'
    return RankDelivery(image, panel(caption, [[btn('找守岸人', '找守岸人'), btn('我的战绩', '守岸人战绩')], [btn(
        '回首页', '首页')]]))

async def rank(bot_id: str, user_id: str='', nickname: str='') -> List[Message]:
    delivery = await rank_view(bot_id, user_id, nickname)
    return delivery.messages if delivery.image is None else delivery.messages

async def stats(user_id: str, bot_id: str, nickname: str) -> List[Message]:
    row = await FunShoreScore.get_score(user_id, bot_id)
    at, at_msgs = at_panel_head(user_id, not is_private_context())
    if row is None:
        return at_msgs + panel(f"{at}还没玩过找守岸人，发 `{cmd_text('找守岸人')}` 试试。", [[btn('找守岸人', '找守岸人'
            ), btn('排行榜', '守岸人排行')]])
    content = '\n'.join([f'{at}## 🎯 守岸人战绩', '', f'> 守岸人战绩分：**{row.score}**',
        f'> 成功：**{row.success}** 次\u3000失败：**{row.failed}** 次', f'> 最快：**{_fmt_ms(row.best_ms)}**' if row
        .best_ms else '> 最快：暂无成功记录', '', f'> 冷却 {_cooldown_seconds()} 秒 / 局'])
    return at_msgs + panel(content, [[btn('找守岸人', '找守岸人'), btn('排行榜', '守岸人排行')]])
