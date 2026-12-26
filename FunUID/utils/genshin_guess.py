import json
import random
import asyncio
import unicodedata
from typing import Set, Dict, List, Tuple, Optional, Sequence
from pathlib import Path
from datetime import datetime, timezone, timedelta
from dataclasses import field, dataclass

from gsuid_core.bot import Bot
from gsuid_core.logger import logger
from gsuid_core.models import Message

from . import gamestore as gs
from .msg import btn, tip, panel, inline, cmd_text, at_panel_head, text_image_panel
from .points import point_line, award_points
from .adapter import is_rich, can_buttons
from .cooldown import RoundCooldown
from .playstat import track
from .lifecycle import TaskGroup
from .event_fields import short_uid
from ..funuid_config import cfg_int, cfg_bool
from .database.models import FunGenshinGuessStat
from .genshin_guess_card import TableRow, table_image
from .resource.RESOURCE_PATH import PLUGIN_ROOT

DATA_PATH: Path = PLUGIN_ROOT / 'resources' / 'genshin_guess' / 'characters.json'
TRAVELER_BARE = {'旅行者', '空', '荧', '主角', 'traveler', 'aether', 'lumine'}
_INVISIBLE = frozenset(chr(code) for code in (0x200B, 0x200C, 0x200D, 0xFEFF))
_BJ_TZ = timezone(timedelta(hours=8))

_CHARS: List['Character'] = []
_BY_NAME: Dict[str, 'Character'] = {}
_ALIAS_FULL: Dict[str, Set[str]] = {}
_ALIAS_COMPACT: Dict[str, Set[str]] = {}
_CANON_FULL: Dict[str, str] = {}
_CANON_COMPACT: Dict[str, str] = {}
_NAME_ALIASES: Dict[str, Tuple[str, ...]] = {}
_LOADED = False
_LOAD_LOCK = asyncio.Lock()

ROUNDS: Dict[Tuple[str, str], 'Round'] = {}
ROUNDS_MAX = 500
COOLDOWN = RoundCooldown('genshin_guess_cooldown')
TASKS = TaskGroup('猜原神')


@dataclass(frozen=True)
class Character:
    name: str
    en: str
    region: str
    element: str
    weapon: str
    year: int
    month: int
    normal: str
    book: str
    aliases: Tuple[str, ...]


@dataclass(frozen=True)
class ResolveResult:
    kind: str  # ok / empty / traveler / ambiguous / invalid
    entry: Optional[Character] = None
    candidates: Tuple[Character, ...] = ()


@dataclass
class Round:
    key: Tuple[str, str]
    bot_id: str
    group_id: str
    group_chat: bool
    starter_id: str
    target: Character
    sample: Character
    attempts: int
    bot: Optional[Bot] = None
    guesses: List[str] = field(default_factory=list)
    participants: Dict[str, str] = field(default_factory=dict)
    task: Optional[asyncio.Task] = None


def _norm_full(text: str) -> str:
    raw = unicodedata.normalize('NFKC', str(text or '')).lower().replace('・', '·').replace('•', '·')
    return ''.join(ch for ch in raw if not ch.isspace() and ch not in _INVISIBLE)


def _norm_compact(text: str) -> str:
    return ''.join(ch for ch in _norm_full(text) if ch.isalnum())


def _build_index(entries: Sequence[Character]) -> None:
    global _CHARS, _BY_NAME, _ALIAS_FULL, _ALIAS_COMPACT, _CANON_FULL, _CANON_COMPACT, _NAME_ALIASES
    _CHARS = list(entries)
    _BY_NAME = {c.name: c for c in _CHARS}
    _CANON_FULL = {_norm_full(c.name): c.name for c in _CHARS}
    _CANON_COMPACT = {_norm_compact(c.name): c.name for c in _CHARS}
    _ALIAS_FULL = {}
    _ALIAS_COMPACT = {}
    _NAME_ALIASES = {}
    for c in _CHARS:
        merged: List[str] = []
        for alias in (c.name, c.en, *c.aliases):
            if not alias or alias in merged:
                continue
            merged.append(alias)
            kf = _norm_full(alias)
            kc = _norm_compact(alias)
            if kf:
                _ALIAS_FULL.setdefault(kf, set()).add(c.name)
            if kc:
                _ALIAS_COMPACT.setdefault(kc, set()).add(c.name)
        _NAME_ALIASES[c.name] = tuple(merged)


def _read_data() -> List[Character]:
    raw = json.loads(DATA_PATH.read_text(encoding='utf-8'))
    items = raw.get('characters') if isinstance(raw, dict) else None
    out: List[Character] = []
    for item in items or []:
        out.append(Character(
            name=str(item['name']),
            en=str(item.get('en', '')),
            region=str(item['region']),
            element=str(item['element']),
            weapon=str(item['weapon']),
            year=int(item['year']),
            month=int(item['month']),
            normal=str(item['normal']),
            book=str(item['book']),
            aliases=tuple(str(x) for x in item.get('aliases') or []),
        ))
    return out


async def characters() -> List[Character]:
    global _LOADED
    if _LOADED:
        return _CHARS
    async with _LOAD_LOCK:
        if _LOADED:
            return _CHARS
        entries = await asyncio.to_thread(_read_data)
        _build_index(entries)
        _LOADED = True
        logger.info(f'[FunUID] 猜原神题库已加载：{len(_CHARS)} 位角色')
    return _CHARS


def _edit_le1(a: str, b: str) -> bool:
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    if len(a) > len(b):
        a, b = b, a
    if len(a) == len(b):
        return sum(1 for x, y in zip(a, b) if x != y) == 1
    i = j = 0
    skipped = False
    while i < len(a) and j < len(b):
        if a[i] == b[j]:
            i += 1
            j += 1
        elif skipped:
            return False
        else:
            skipped = True
            j += 1
    return True


def resolve_name(text: str) -> ResolveResult:
    raw = str(text or '').strip()
    if not raw:
        return ResolveResult('empty')
    kf = _norm_full(raw)
    kc = _norm_compact(raw)
    if kc in TRAVELER_BARE or kf in TRAVELER_BARE:
        return ResolveResult('traveler')
    if kf in _CANON_FULL:
        return ResolveResult('ok', entry=_BY_NAME[_CANON_FULL[kf]])
    if kc in _CANON_COMPACT:
        return ResolveResult('ok', entry=_BY_NAME[_CANON_COMPACT[kc]])

    if len(kc) >= 2:
        name_hits = [c for c in _CHARS if kc in _norm_compact(c.name)]
        if len(name_hits) > 1:
            return ResolveResult('ambiguous', candidates=tuple(name_hits))

    exact: Set[str] = set()
    if kf in _ALIAS_FULL:
        exact |= _ALIAS_FULL[kf]
    if kc in _ALIAS_COMPACT:
        exact |= _ALIAS_COMPACT[kc]
    if exact:
        found = [_BY_NAME[n] for n in sorted(exact) if n in _BY_NAME]
        if len(found) == 1:
            return ResolveResult('ok', entry=found[0])
        return ResolveResult('ambiguous', candidates=tuple(found))

    if len(kc) >= 2:
        sub_names: Set[str] = set()
        for c in _CHARS:
            cn = _norm_compact(c.name)
            en_k = _norm_compact(c.en)
            if kc in cn:
                sub_names.add(c.name)
                continue
            if len(kc) >= 3 and kc.isascii() and en_k and kc in en_k:
                sub_names.add(c.name)
                continue
            if len(kc) >= 3:
                for alias in _NAME_ALIASES.get(c.name, ()):
                    ak = _norm_compact(alias)
                    min_len = 3 if ak.isascii() else 2
                    if len(ak) >= min_len and (ak in kc or (ak.isascii() and kc in ak)):
                        sub_names.add(c.name)
                        break
        if sub_names:
            found = [_BY_NAME[n] for n in sorted(sub_names) if n in _BY_NAME]
            if len(found) == 1:
                return ResolveResult('ok', entry=found[0])
            return ResolveResult('ambiguous', candidates=tuple(found))

    if len(kc) >= 4:
        fuzzy_names: Set[str] = set()
        for c in _CHARS:
            keys = {_norm_compact(c.name), _norm_compact(c.en)}
            for alias in _NAME_ALIASES.get(c.name, ()):
                keys.add(_norm_compact(alias))
            if any(len(k) >= 4 and _edit_le1(kc, k) for k in keys):
                fuzzy_names.add(c.name)
        if fuzzy_names:
            found = [_BY_NAME[n] for n in sorted(fuzzy_names) if n in _BY_NAME]
            if len(found) == 1:
                return ResolveResult('ok', entry=found[0])
            return ResolveResult('ambiguous', candidates=tuple(found))

    return ResolveResult('invalid')


def _cmp_num(val: int, target_val: int, suffix: str='') -> Tuple[str, str]:
    if val == target_val:
        return (f'{val}{suffix}', 'ok')
    arrow = '↑' if target_val > val else '↓'
    return (f'{val}{suffix} {arrow}', 'no')


def build_row(guessed: Character, target: Character, won: bool=False) -> TableRow:
    year_text, m_year = _cmp_num(guessed.year, target.year)
    month_text, m_month = _cmp_num(guessed.month, target.month, '月')
    marks = (
        'ok' if guessed.region == target.region else 'no',
        'ok' if guessed.element == target.element else 'no',
        'ok' if guessed.weapon == target.weapon else 'no',
        m_year,
        m_month,
        'ok' if guessed.normal == target.normal else 'no',
        'ok' if guessed.book == target.book else 'no',
    )
    return TableRow(
        name=guessed.name,
        region=guessed.region,
        element=guessed.element,
        weapon=guessed.weapon,
        year_text=year_text,
        month_text=month_text,
        normal=guessed.normal,
        book=guessed.book,
        marks=marks,
        won=won,
    )


def _max_attempts() -> int:
    return max(1, min(20, cfg_int('genshin_guess_attempts') or 10))


def _timeout_seconds() -> int:
    return max(0, cfg_int('genshin_guess_timeout'))


def _reward() -> int:
    return max(0, cfg_int('point_genshin_guess'))


def _key(bot_id: str, group_id: str, user_id: str) -> Tuple[str, str]:
    return (bot_id, group_id) if group_id else (bot_id, f'd:{user_id}')


def _today_beijing() -> str:
    return datetime.now(_BJ_TZ).strftime('%Y-%m-%d')


def _cancel(r: Round) -> None:
    gs.cancel(TASKS, r)


def _arm(r: Round) -> None:
    _cancel(r)
    secs = _timeout_seconds()
    if secs > 0:
        r.task = TASKS.schedule(_expire(r, secs))


def _finish(r: Round) -> None:
    gs.finish(TASKS, COOLDOWN, ROUNDS, r)


async def _record_stats(r: Round, winner_id: str='', won: bool=False) -> None:
    if not r.participants:
        return
    entries = list(r.participants.items())
    try:
        await FunGenshinGuessStat.record_round(r.bot_id, entries, winner_id=winner_id, won=won, day=_today_beijing())
    except Exception as exc:
        logger.warning(f'[FunUID] 猜原神战绩写入失败: {exc}')


async def _round_image(r: Round, win_last: bool=False, reveal: bool=False, badge: str='') -> Optional[bytes]:
    rows: List[TableRow] = []
    for index, name in enumerate(r.guesses):
        entry = _BY_NAME.get(name)
        if entry is not None:
            rows.append(build_row(entry, r.target, won=win_last and index == len(r.guesses) - 1))
    if reveal:
        rows.append(build_row(r.target, r.target, won=False))
    if not rows:
        return None
    try:
        return await table_image(rows, badge=badge)
    except Exception as exc:
        logger.warning(f'[FunUID] 猜原神出图失败: {exc}')
        return None


async def _expire(r: Round, seconds: float) -> None:
    await asyncio.sleep(seconds)
    if ROUNDS.get(r.key) is not r or r.task is not asyncio.current_task():
        return
    r.task = None
    _finish(r)
    await _record_stats(r, won=False)
    image = await _round_image(r, reveal=True, badge=f'答案 · {r.target.name}')
    body = '\n'.join(['## 🍪 猜原神', '', f'> {seconds} 秒未继续猜测，本局结束', f'> 答案是 **{r.target.name}**'])
    if r.bot is not None:
        try:
            msgs = text_image_panel(image, body, _again_rows(), user_id=r.starter_id, group_chat=r.group_chat)
            await r.bot.send(msgs)
        except Exception as exc:
            logger.warning(f'[FunUID] 猜原神超时结算发送失败: {exc}')


def _play_rows() -> List[List]:
    return [[btn('🎲 猜角色', '我猜原神是 ', enter=False), btn('🔚 结束', '结束猜原神'),
        btn('❓ 帮助', '猜原神帮助')]]


def _play_tip(body: str) -> List[Message]:
    return tip(body, [[
        btn('🎲 猜角色', '我猜原神是 ', enter=False),
        btn('🔚 结束', '结束猜原神'),
        btn('❓ 帮助', '猜原神帮助'),
    ]])


def _again_rows() -> List[List]:
    return [[btn('再来一局', '猜原神'), btn('猜鸣潮', '猜鸣潮'), btn('猜原神战绩', '猜原神战绩')],
        [btn('娱乐菜单', '娱乐菜单')]]


def _guess_inline(name: str) -> str:
    return inline(cmd_text(f'我猜原神是 {name}'), f'我猜原神是 {name}')


def _start_body(sample_name: str, attempts: int) -> str:
    if is_rich() and can_buttons():
        line = f'共 **{attempts}** 次有效机会。点「猜角色」填名字，也可以自己改名字猜'
    else:
        line = f"共 **{attempts}** 次有效机会，发 `{cmd_text('我猜原神是 角色名')}` 提交猜测"
    return '\n'.join(['## 🍪 猜原神', '', f'> {line}', '', f'示例猜测：{_guess_inline(sample_name)}'])


def _disabled(user_id: str, group_chat: bool) -> List[Message]:
    at, at_msgs = at_panel_head(user_id, group_chat)
    return at_msgs + tip(f'{at}猜原神功能未开启。', [[btn('娱乐菜单', '娱乐菜单')]])


def _no_round(user_id: str, group_chat: bool) -> List[Message]:
    at, at_msgs = at_panel_head(user_id, group_chat)
    body = f'{at}当前没有进行中的猜原神对局，发 `{cmd_text("猜原神")}` 开一局吧~'
    return at_msgs + tip(body, [[btn('开始游戏', '猜原神'), btn('玩法帮助', '猜原神帮助')]])


async def start(bot: Optional[Bot], bot_id: str, group_id: str, user_id: str, nickname: str='', group_chat: bool=True
    ) -> List[Message]:
    if not cfg_bool('genshin_guess_enable'):
        return _disabled(user_id, group_chat)
    key = _key(bot_id, group_id, user_id)
    running = ROUNDS.get(key)
    if running is not None:
        if bot is not None:
            running.bot = bot
        if not running.guesses:
            at, at_msgs = at_panel_head(user_id, group_chat)
            body = _start_body(running.sample.name, running.attempts)
            return at_msgs + _play_tip(f'{at}{body}')
        remaining = max(0, running.attempts - len(running.guesses))
        image = await _round_image(running, badge=f'剩余 {remaining} 次')
        body = '\n'.join(['## 🍪 猜原神', '', f'> 对局进行中，还剩 **{remaining}** 次机会'])
        return text_image_panel(image, body, _play_rows(), user_id=user_id, group_chat=group_chat)

    left = COOLDOWN.left(key)
    if left > 0:
        return gs.cooldown_tip('猜原神', left, user_id, group_chat)
    chars = await characters()
    if not chars:
        at, at_msgs = at_panel_head(user_id, group_chat)
        return at_msgs + tip(f'{at}角色题库为空，暂时开不了局。', [[btn('娱乐菜单', '娱乐菜单')]])

    running = Round(
        key=key,
        bot_id=bot_id,
        group_id=group_id,
        group_chat=group_chat,
        starter_id=user_id,
        target=random.choice(chars),
        sample=random.choice(chars),
        attempts=_max_attempts(),
        bot=bot,
    )
    running = gs.register(ROUNDS, _cancel, _arm, running, ROUNDS_MAX)
    await track('猜原神', bot_id)
    at, at_msgs = at_panel_head(user_id, group_chat)
    body = _start_body(running.sample.name, running.attempts)
    return at_msgs + _play_tip(f'{at}{body}')


async def guess(bot: Optional[Bot], user_id: str, nickname: str, bot_id: str, group_id: str, text: str,
    group_chat: bool=True) -> List[Message]:
    if not cfg_bool('genshin_guess_enable'):
        return _disabled(user_id, group_chat)
    key = _key(bot_id, group_id, user_id)
    running = ROUNDS.get(key)
    if running is None:
        return _no_round(user_id, group_chat)
    if bot is not None:
        running.bot = bot
    at, at_msgs = at_panel_head(user_id, group_chat)
    raw = str(text or '').strip()
    res = resolve_name(raw)

    if res.kind == 'empty':
        body = f'{at}想猜哪位角色？点「猜角色」填名字，或发 {cmd_text("我猜原神是 瑶瑶")}。'
        return at_msgs + _play_tip(body)
    if res.kind == 'traveler':
        body = f'{at}旅行者不在本题库里哦，换其他角色试试（本次不扣次数）~'
        return at_msgs + _play_tip(body)
    if res.kind == 'ambiguous':
        names = '、'.join(c.name for c in res.candidates[:8]) + (' 等' if len(res.candidates) > 8 else '')
        body = f'{at}「{raw}」可能指好几位：{names}。写全正式名再猜吧，本次不扣次数~'
        return at_msgs + _play_tip(body)
    if res.kind != 'ok' or res.entry is None:
        body = f'{at}没找到叫「{raw}」的角色，换个名字或别名试试（本次不扣次数）~'
        return at_msgs + _play_tip(body)

    entry = res.entry
    if entry.name in running.guesses:
        body = f'{at}「{entry.name}」已经猜过了，换一个角色试试（重复不扣次数）~'
        return at_msgs + _play_tip(body)

    running.guesses.append(entry.name)
    running.participants[user_id] = nickname or short_uid(user_id, '玩家')
    _arm(running)
    used = len(running.guesses)
    total_attempts = running.attempts

    if entry.name == running.target.name:
        _finish(running)
        gain, total_score = await award_points(user_id, bot_id, running.group_id, _reward(), nickname)
        await _record_stats(running, winner_id=user_id, won=True)
        image = await _round_image(running, win_last=True, badge='已猜中')
        body = '\n\n'.join([
            '🎉 猜对啦！',
            '\n'.join([f'> 答案：**{entry.name}** · 第 **{used}/{total_attempts}** 次猜中',
                f'> {point_line(gain, total_score)}']),
        ])
        return text_image_panel(image, body, _again_rows(), user_id=user_id, group_chat=group_chat)

    remaining = total_attempts - used
    if remaining <= 0:
        _finish(running)
        await _record_stats(running, won=False)
        image = await _round_image(running, reveal=True, badge=f'答案 · {running.target.name}')
        body = '\n'.join(['## 🍪 猜原神', '', '> 机会用完啦，看看答案吧',
            f'> 答案是 **{running.target.name}**，发 `{cmd_text("猜原神")}` 再来一局'])
        return text_image_panel(image, body, _again_rows(), user_id=user_id, group_chat=group_chat)

    image = await _round_image(running, badge=f'剩余 {remaining} 次')
    body = f'还差一点点～还剩 **{remaining}** 次机会，根据线索继续猜~'
    return text_image_panel(image, body, _play_rows(), user_id=user_id, group_chat=group_chat)


async def end(bot_id: str, group_id: str, user_id: str, group_chat: bool=True) -> List[Message]:
    if not cfg_bool('genshin_guess_enable'):
        return _disabled(user_id, group_chat)
    key = _key(bot_id, group_id, user_id)
    running = ROUNDS.get(key)
    if running is None:
        return _no_round(user_id, group_chat)
    _finish(running)
    await _record_stats(running, won=False)
    image = await _round_image(running, reveal=True, badge=f'答案 · {running.target.name}')
    body = '\n'.join(['## 🍪 猜原神', '', f'> 本局已结束，答案是 **{running.target.name}**',
        f'> 本局有效猜测 **{len(running.guesses)}/{running.attempts}** 次'])
    return text_image_panel(image, body, _again_rows(), user_id=user_id, group_chat=group_chat)


async def help_view(user_id: str='', group_chat: bool=False) -> List[Message]:
    content = '\n'.join([
        '## 🍪 猜原神帮助',
        '',
        f'> `{cmd_text("猜原神")}`：开始游戏，或对局中查看进度',
        f'> `{cmd_text("我猜原神是 角色名")}`：提交猜测，支持别名',
        f'> `{cmd_text("结束猜原神")}`：结束并揭晓答案',
        f'> `{cmd_text("猜原神战绩")}`：查看我的战绩',
        '',
        f'> 每次猜测比较角色的七项属性，**{_max_attempts()}** 次机会内猜出即可获胜',
        '> 🟩相同，🟥不同；↑答案更大，↓答案更小',
        '> 旅行者不在本题库中；无效、歧义与重复猜测不扣次数',
    ])
    at, at_msgs = at_panel_head(user_id, group_chat)
    return at_msgs + _play_tip(f'{at}{content}')


async def stats_view(bot_id: str, user_id: str, group_chat: bool=False) -> List[Message]:
    try:
        final_wins, join_wins, played, days = await FunGenshinGuessStat.get_summary(user_id, bot_id)
    except Exception as exc:
        logger.warning(f'[FunUID] 猜原神战绩读取失败: {exc}')
        return tip('战绩查询失败了，稍后再试试吧~', [[btn('猜原神战绩', '猜原神战绩'), btn('娱乐菜单', '娱乐菜单')]])
    lines = [
        '## 🍪 猜原神战绩',
        '',
        f'> 最终胜场：**{final_wins}**',
        f'> 参与胜场：**{join_wins}**',
        f'> 参与局数：**{played}**',
        f'> 活跃天数：**{days}** 天',
    ]
    if played == 0:
        lines.extend(['', f'> 还没有战绩，发 `{cmd_text("猜原神")}` 来一局吧'])
    at, at_msgs = at_panel_head(user_id, group_chat)
    body = '\n'.join(lines)
    return at_msgs + panel(f'{at}{body}', [[btn('玩法帮助', '猜原神帮助'), btn('娱乐菜单', '娱乐菜单')]])
