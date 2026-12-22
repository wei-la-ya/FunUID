import time
import asyncio
import secrets
from typing import Dict, List, Tuple, Literal, Optional
from dataclasses import field, dataclass

from gsuid_core.bot import Bot
from gsuid_core.models import Message

from ..utils.msg import btn, tip, panel, cmd_text, at_panel_head as _at_head
from ..utils.points import point_line, award_points
from ..utils.recall import MsgId, recall
from ..funuid_config import cfg_int, cfg_bool
from ..utils.cooldown import master_exempt
from ..utils.playstat import track
from ..utils.lifecycle import TaskGroup
from ..utils.rank_card import RANK_LIMIT, RankDelivery, record_rank_view
from ..utils.database.models import FunSchulteRecord

GRID = 5
TOTAL = GRID * GRID
_RECALL_DELAY = 1.0

@dataclass
class Session:
    sid: str
    user_id: str
    nickname: str
    bot_id: str
    group_id: str
    grid: List[int] = field(default_factory=list)
    next_num: int = 1
    group_chat: bool = True
    bot: Optional[Bot] = None
    started_at: float = 0.0
    nonce: str = ''
    message_ids: List[MsgId] = field(default_factory=list)
    pending: Dict[int, float] = field(default_factory=dict)
    first_click_at: float = 0.0
    done: bool = False
SESSIONS: Dict[str, Session] = {}
USER_INDEX: Dict[str, str] = {}
LAST_START: Dict[str, float] = {}
TASKS = TaskGroup('舒尔特')
DONE_SIDS: Dict[str, float] = {}
_DONE_TTL = 60.0
_DONE_MAX = 64
def _remember_done(sid: str) -> None:
    now = time.monotonic()
    DONE_SIDS[sid] = now
    if len(DONE_SIDS) > _DONE_MAX:
        for old_sid, stamp in list(DONE_SIDS.items()):
            if now - stamp > _DONE_TTL:
                DONE_SIDS.pop(old_sid, None)
        while len(DONE_SIDS) > _DONE_MAX:
            DONE_SIDS.pop(next(iter(DONE_SIDS)), None)
def _recently_done(sid: str) -> bool:
    stamp = DONE_SIDS.get(sid)
    return stamp is not None and time.monotonic() - stamp <= _DONE_TTL
def _user_key(bot_id: str, user_id: str) -> str:
    return f'{bot_id}:{user_id}'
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
    session.done = True
    SESSIONS.pop(session.sid, None)
    key = _user_key(session.bot_id, session.user_id)
    if USER_INDEX.get(key) == session.sid:
        USER_INDEX.pop(key, None)
    _remember_done(session.sid)
async def _recall(session: Session) -> None:
    ids = list(session.message_ids)
    session.message_ids.clear()
    await recall(session.bot, ids, '舒尔特')
async def _recall_later(session: Session) -> None:
    await asyncio.sleep(_RECALL_DELAY)
    await _recall(session)
def _end(session: Session) -> None:
    _drop(session)
    TASKS.schedule(_recall_later(session))
def _fmt(ms: int) -> str:
    return f'{ms / 1000:.2f} 秒'
def _grid_action() -> Literal[1, 2]:
    return 1 if cfg_bool('grid_callback_button') else 2
def _grid_rows(session: Session) -> List[List]:
    action = _grid_action()
    owner = session.user_id if session.group_chat else ''
    rows: List[List] = []
    for row_index in range(GRID):
        row = []
        for col_index in range(GRID):
            num = session.grid[row_index * GRID + col_index]
            row.append(btn(str(num), f'st|{session.sid}|{session.nonce}|{num}', action=action, owner=owner))
        rows.append(row)
    return rows
def _limit_seconds() -> int:
    return max(10, cfg_int('schulte_timeout') or 100)
def _limit_ms() -> int:
    return _limit_seconds() * 1000
def _elapsed_ms(session: Session) -> int:
    return max(0, int((time.monotonic() - session.started_at) * 1000))
def _reorder_s() -> float:
    return max(0, min(1000, cfg_int('schulte_reorder_ms') or 0)) / 1000
def _drain(session: Session) -> Optional[float]:
    finish: Optional[float] = None
    while session.next_num <= TOTAL and session.next_num in session.pending:
        arrived = session.pending.pop(session.next_num)
        if not session.first_click_at:
            session.first_click_at = arrived
        if session.next_num < TOTAL:
            session.next_num += 1
        else:
            session.next_num = TOTAL + 1
            finish = arrived
    return finish
def _start_base(session: Session) -> float:
    if session.first_click_at and session.first_click_at < session.started_at:
        return session.first_click_at
    return session.started_at
async def _timeout(sid: str) -> None:
    await asyncio.sleep(_limit_seconds() + 1)
    session = SESSIONS.get(sid)
    if session is None:
        return
    _end(session)
    if session.bot is not None:
        at, at_msgs = _at_head(session.user_id, session.group_chat)
        await session.bot.send(at_msgs + panel(
            f'{at}## ⏰ 测试作废\n\n> {_limit_seconds()} 秒到，本局作废（不计入排行）。', [[btn('再来一局', '开始训练'),
            btn('排行榜', '舒尔特排行')]]))
def _cooldown_seconds() -> int:
    return 0 if master_exempt() else max(0, cfg_int('schulte_cooldown'))
def _cooldown_left(user_id: str, bot_id: str) -> float:
    last = LAST_START.get(_user_key(bot_id, user_id))
    if last is None:
        return 0.0
    return max(0.0, _cooldown_seconds() - (time.monotonic() - last))
async def start(user_id: str, nickname: str, bot_id: str, group_id: str, group_chat: bool=True, bot: Optional[Bot]=None
    ) -> List[Message]:
    if not cfg_bool('schulte_enable'):
        return tip('舒尔特方格未开启。', [[btn('娱乐菜单', '娱乐菜单'), btn('回首页', '首页')]])
    left = _cooldown_left(user_id, bot_id)
    if left > 0:
        return tip(f'⏳ 刚开过一局，{int(left) + 1} 秒后再来。', [[btn('排行榜', '舒尔特排行'), btn('回首页', '首页')]])
    running = _session_of(user_id, bot_id)
    if running is not None:
        _end(running)
    LAST_START[_user_key(bot_id, user_id)] = time.monotonic()
    if len(LAST_START) > 3000:
        now = time.monotonic()
        for key, stamp in list(LAST_START.items()):
            if now - stamp > 600:
                LAST_START.pop(key, None)
    session = Session(sid=secrets.token_hex(4), user_id=user_id, nickname=nickname, bot_id=bot_id, group_id=group_id,
        grid=_shuffle_grid(), next_num=1, group_chat=group_chat, started_at=time.monotonic(), nonce=secrets.token_hex(4
        ), bot=bot)
    SESSIONS[session.sid] = session
    USER_INDEX[_user_key(bot_id, user_id)] = session.sid
    at, at_msgs = _at_head(user_id, group_chat)
    content = f'{at}## 🎯 舒尔特方格训练\n\n> 按 **1 → {TOTAL}** 的顺序点下面的数字按钮'
    messages = at_msgs + panel(content, _grid_rows(session))
    if bot is None:
        return messages
    try:
        ids = await bot.send(messages, wait_recall=True)
    except BaseException:
        _drop(session)
        raise
    if ids:
        session.message_ids.extend(ids)
    if session.done:
        await _recall(session)
        return []
    ready = time.monotonic()
    session.started_at = min(ready, session.first_click_at) if session.first_click_at else ready
    TASKS.schedule(_timeout(session.sid))
    return []
async def click(sid: str, nonce: str, num: int, user_id: str, bot_id: str, enforce_owner: bool=True) -> Tuple[Optional[
    bytes], List[Message]]:
    session = SESSIONS.get(sid)
    if session is None:
        if _recently_done(sid):
            return (None, [])
        return (None, panel(f"这局已经结束了，发 `{cmd_text('开始训练')}` 再来一局。", [[btn('开始训练', '开始训练'),
            btn('舒尔特排行', '舒尔特排行')]]))
    if not secrets.compare_digest(session.nonce, nonce):
        return (None, [])
    if _elapsed_ms(session) > _limit_ms():
        _end(session)
        at, at_msgs = _at_head(session.user_id, session.group_chat)
        return (None, at_msgs + panel(
            f'{at}## ⏰ 测试作废\n\n> 超过 {_limit_seconds()} 秒没点完，本局作废（不计入排行）。', [[btn('再来一局',
            '开始训练'), btn('排行榜', '舒尔特排行')]]))
    if enforce_owner and session.user_id != user_id:
        at, at_msgs = _at_head(user_id, session.group_chat)
        return (None, at_msgs + panel(f'{at}⚠️ 这不是你的训练方格，你不能替他点。', [[btn('开始训练', '开始训练')]]))
    if num < session.next_num or num in session.pending:
        return (None, [])
    session.pending[num] = time.monotonic()
    finish_at = _drain(session)
    wrong: Optional[Tuple[int, int]] = None
    if finish_at is None and num in session.pending:
        grace = _reorder_s()
        if grace > 0:
            await asyncio.sleep(grace)
        cur = SESSIONS.get(sid)
        if cur is None or cur.done:
            return (None, [])
        session = cur
        finish_at = _drain(session)
        if finish_at is None and num in session.pending:
            wrong = (session.next_num, min(session.pending))
    if wrong is not None:
        _end(session)
        expected, clicked = wrong
        await track('舒尔特方格', bot_id)
        at, at_msgs = _at_head(session.user_id, session.group_chat)
        return (None, at_msgs + panel(f'{at}## 💥 测试结束\n\n> 应点击：**{expected}**\n> 你点了：**{clicked}**', [[btn(
            '再来一局', '开始训练'), btn('舒尔特排行', '舒尔特排行')]]))
    if finish_at is None:
        return (None, [])
    _end(session)
    duration_ms = max(1, int((finish_at - _start_base(session)) * 1000))
    await FunSchulteRecord.add_record(session.user_id, bot_id, session.group_id, session.nickname, duration_ms, int(time
        .time()))
    await track('舒尔特方格', bot_id)
    point_base = max(3, cfg_int('point_schulte') - duration_ms // 10000)
    point_gain, point_total = await award_points(session.user_id, bot_id, session.group_id, point_base, session.nickname
        )
    best = await FunSchulteRecord.best_of(session.user_id, bot_id)
    top = await FunSchulteRecord.top(bot_id, RANK_LIMIT)
    place = next((index + 1 for index, row in enumerate(top) if row.user_id == session.user_id), 0)
    played = await FunSchulteRecord.count_of(session.user_id, bot_id)
    lines = [f'> 本次用时：**{_fmt(duration_ms)}**', f'> {point_line(point_gain, point_total)}',
        f'> 个人最佳：**{(_fmt(best.duration_ms) if best else _fmt(duration_ms))}**', f'> 完成次数：{played} 次']
    if place:
        lines.append(f'> 全服名次：第 **{place}** 名')
    at, at_msgs = _at_head(session.user_id, session.group_chat)
    return (None, at_msgs + panel(f'{at}## 🎯 测试完成\n\n' + '\n'.join(lines), [[btn('再来一局', '开始训练'), btn(
        '舒尔特排行', '舒尔特排行')]]))
async def stop(user_id: str, bot_id: str) -> List[Message]:
    session = _session_of(user_id, bot_id)
    if session is None:
        return panel('你现在没有正在进行的训练。', [[btn('开始训练', '开始训练'), btn('排行榜', '舒尔特排行')]])
    _end(session)
    at, at_msgs = _at_head(session.user_id, session.group_chat)
    return at_msgs + panel(f'{at}## ✅ 已结束训练\n\n> 进度 **{session.next_num - 1} / {TOTAL}**', [[btn('再来一局',
        '开始训练'), btn('排行榜', '舒尔特排行')]])
async def rank_view(bot_id: str, user_id: str='', group_id: str='') -> RankDelivery:
    return await record_rank_view(FunSchulteRecord, bot_id, user_id, group_id, 'duration_ms', (
        '🏆 本群舒尔特排行', '🏆 舒尔特全服排行'), '按最快用时', '', '选手',
        f"还没有人完成过训练，发 `{cmd_text('开始训练')}` 抢个第一。", [[btn('开始训练', '开始训练'), btn('全服排行',
        '舒尔特排行')], [btn('本群排行', '本群舒尔特排行'), btn('回首页', '首页')]], fmt_value=_fmt)
async def rank(bot_id: str, user_id: str, group_id: str='') -> List[Message]:
    delivery = await rank_view(bot_id, user_id, group_id)
    return delivery.messages
