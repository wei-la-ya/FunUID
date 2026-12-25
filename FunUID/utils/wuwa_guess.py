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
from gsuid_core.data_store import get_res_path

from . import gamestore as gs
from .msg import btn, tip, panel, inline, cmd_text, at_panel_head, text_image_panel
from .points import point_line, award_points
from .adapter import is_rich, can_buttons
from .cooldown import RoundCooldown
from .playstat import track
from .lifecycle import TaskGroup
from .event_fields import short_uid
from ..funuid_config import cfg_int, cfg_bool
from .database.models import FunWuwaGuessStat
from .wuwa_guess_card import TableRow, table_image
from .resource.RESOURCE_PATH import PLUGIN_ROOT

DATA_PATH: Path = PLUGIN_ROOT / 'resources' / 'wuwa_guess' / 'characters.json'
ROVER_BARE = {'漂泊者', 'rover', '主角', '男主', '女主', '男漂泊者', '女漂泊者', '男rover', '女rover'}
_BJ_TZ = timezone(timedelta(hours=8))

_INVISIBLE = frozenset(chr(code) for code in (0x200B, 0x200C, 0x200D, 0xFEFF))
_XW_DATA_DIR: Path = get_res_path() / 'XutheringWavesUID'
_XW_BASE_ALIAS_REL = ('resource', 'map', 'alias', 'char_alias.json')
_XW_CUSTOM_ALIAS_REL = ('alias', 'char_alias.json')
_XW_I18N_REL = ('resource', 'map', 'i18n', 'char_i18n.json')

_CHARS: List['Character'] = []
_BY_NAME: Dict[str, 'Character'] = {}
_ALIAS_FULL: Dict[str, Set[str]] = {}
_ALIAS_COMPACT: Dict[str, Set[str]] = {}
_NAME_ALIASES: Dict[str, Tuple[str, ...]] = {}
_EXT_ALIASES: Dict[str, List[str]] = {}
_XW_SIG: Optional[Tuple] = None
_ROVERS: List['Character'] = []
_LOADED = False
_LOAD_LOCK = asyncio.Lock()

ROUNDS: Dict[Tuple[str, str], 'Round'] = {}
ROUNDS_MAX = 500
COOLDOWN = RoundCooldown('wuwa_guess_cooldown')
TASKS = TaskGroup('猜鸣潮')


@dataclass(frozen=True)
class Character:
    name: str
    en: str
    star: int
    element: str
    weapon: str
    gender: str
    pos: Tuple[str, ...]
    feat: Tuple[str, ...]
    aliases: Tuple[str, ...]


@dataclass(frozen=True)
class ResolveResult:
    kind: str  # ok / empty / ambiguous / invalid
    entry: Optional[Character] = None
    candidates: Tuple[Character, ...] = ()
    rover_hint: bool = False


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


def _rebuild_alias_index() -> None:
    global _ALIAS_FULL, _ALIAS_COMPACT, _NAME_ALIASES
    _ALIAS_FULL = {}
    _ALIAS_COMPACT = {}
    _NAME_ALIASES = {}
    for c in _CHARS:
        merged: List[str] = []
        for alias in (c.name, c.en, *c.aliases, *_EXT_ALIASES.get(c.name, ())):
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


def _build_index(entries: Sequence[Character]) -> None:
    global _CHARS, _BY_NAME, _ROVERS, _EXT_ALIASES, _XW_SIG
    _CHARS = list(entries)
    _BY_NAME = {c.name: c for c in _CHARS}
    _EXT_ALIASES = {}
    _XW_SIG = None
    _rebuild_alias_index()
    _ROVERS = [c for c in _CHARS if c.name.startswith('漂泊者·')]


def _xw_alias_paths() -> Tuple[Path, Path, Path]:
    base_rel = Path(*_XW_BASE_ALIAS_REL)
    custom_rel = Path(*_XW_CUSTOM_ALIAS_REL)
    i18n_rel = Path(*_XW_I18N_REL)
    return (_XW_DATA_DIR / base_rel, _XW_DATA_DIR / custom_rel, _XW_DATA_DIR / i18n_rel)


def _read_json_dict(path: Path) -> Dict:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError) as exc:
        logger.warning(f'[FunUID] 读取 XWUID 别名文件失败 {path}: {exc}')
        return {}
    return data if isinstance(data, dict) else {}


def _map_xw_canonical(name: str) -> Optional[str]:
    clean = str(name or '').strip()
    if not clean:
        return None
    if clean in _BY_NAME:
        return clean
    names: Set[str] = set()
    names |= _ALIAS_FULL.get(_norm_full(clean), set())
    names |= _ALIAS_COMPACT.get(_norm_compact(clean), set())
    return next(iter(names)) if len(names) == 1 else None


def refresh_xw_aliases_sync() -> bool:
    global _EXT_ALIASES, _XW_SIG
    if not _BY_NAME:
        return False
    paths = _xw_alias_paths()
    enabled = cfg_bool('wuwa_guess_use_xw_alias')
    sig_parts = []
    for path in paths:
        try:
            st = path.stat()
            sig_parts.append((str(path), st.st_mtime_ns, st.st_size))
        except OSError:
            sig_parts.append((str(path), 0, 0))
    sig = (enabled, tuple(sig_parts))
    if sig == _XW_SIG:
        return False

    ext: Dict[str, List[str]] = {}
    merged: Set[str] = set()
    if enabled:
        base_map = _read_json_dict(paths[0])
        custom_map = _read_json_dict(paths[1])
        combined: Dict[str, List[str]] = {}
        for table in (base_map, custom_map):
            for key, values in table.items():
                if not isinstance(key, str) or not isinstance(values, list):
                    continue
                lst = combined.setdefault(key, [])
                for item in values:
                    clean = item.strip() if isinstance(item, str) else ''
                    if clean and clean not in lst:
                        lst.append(clean)

        i18n_map = _read_json_dict(paths[2])
        for key in set(combined) | set(i18n_map):
            canon = _map_xw_canonical(key)
            if not canon:
                continue
            target = ext.setdefault(canon, [])
            for alias in combined.get(key, ()):
                if alias not in target:
                    target.append(alias)
            trans = i18n_map.get(key)
            if isinstance(trans, dict):
                for value in trans.values():
                    val = value.strip() if isinstance(value, str) else ''
                    if val and val not in target:
                        target.append(val)
            if target:
                merged.add(canon)

    _EXT_ALIASES = ext
    _XW_SIG = sig
    _rebuild_alias_index()
    if merged:
        logger.info(f'[FunUID] 猜鸣潮已并入 XWUID 角色别名：{len(merged)} 位角色')
    return bool(merged)


async def _refresh_xw_aliases() -> None:
    await asyncio.to_thread(refresh_xw_aliases_sync)


def _read_data() -> List[Character]:
    raw = json.loads(DATA_PATH.read_text(encoding='utf-8'))
    items = raw.get('characters') if isinstance(raw, dict) else None
    out: List[Character] = []
    for item in items or []:
        out.append(Character(
            name=str(item['name']),
            en=str(item.get('en', '')),
            star=int(item['star']),
            element=str(item['element']),
            weapon=str(item['weapon']),
            gender=str(item['gender']),
            pos=tuple(str(x) for x in item.get('pos') or []),
            feat=tuple(str(x) for x in item.get('feat') or []),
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
        await _refresh_xw_aliases()
        logger.info(f'[FunUID] 猜鸣潮题库已加载：{len(_CHARS)} 位共鸣者')
    return _CHARS


def _edit_le1(a: str, b: str) -> bool:
    if a == b:
        return False
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) > len(b):
        a, b = b, a
    if len(a) == len(b):
        diffs = sum(1 for x, y in zip(a, b) if x != y)
        return diffs == 1
    # len(b) == len(a) + 1：允许少打一个字符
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
    if raw.startswith('是') and len(raw) > 1:
        raw = raw[1:].strip()
    if not raw:
        return ResolveResult('empty')
    kf = _norm_full(raw)
    kc = _norm_compact(raw)
    if kc in ROVER_BARE:
        rovers = tuple(_ROVERS)
        return ResolveResult('ambiguous', candidates=rovers, rover_hint=True)

    def to_entries(names: Set[str]) -> List[Character]:
        return [_BY_NAME[n] for n in sorted(names) if n in _BY_NAME]

    exact: Set[str] = set()
    if kf in _ALIAS_FULL:
        exact |= _ALIAS_FULL[kf]
    if kc in _ALIAS_COMPACT:
        exact |= _ALIAS_COMPACT[kc]
    if exact:
        found = to_entries(exact)
        if len(found) == 1:
            return ResolveResult('ok', entry=found[0])
        return ResolveResult('ambiguous', candidates=tuple(found))

    if len(kc) >= 2:
        sub_names: Set[str] = set()
        for c in _CHARS:
            cn = _norm_compact(c.name)
            if len(kc) >= 2 and kc in cn:
                sub_names.add(c.name)
                continue
            if len(kc) >= 3 and len(cn) >= 2 and cn in kc:
                sub_names.add(c.name)
                continue
            if len(kc) >= 3:
                for alias in _NAME_ALIASES.get(c.name, ()):
                    ak = _norm_compact(alias)
                    min_len = 3 if ak.isascii() else 2
                    if len(ak) >= min_len and ak in kc:
                        sub_names.add(c.name)
                        break
                    if ak.isascii() and len(ak) >= 3 and kc in ak:
                        sub_names.add(c.name)
                        break
        if sub_names:
            found = to_entries(sub_names)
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
            found = to_entries(fuzzy_names)
            if len(found) == 1:
                return ResolveResult('ok', entry=found[0])
            return ResolveResult('ambiguous', candidates=tuple(found))

    return ResolveResult('invalid')


def compare_tags(a: Sequence[str], b: Sequence[str]) -> str:
    sa, sb = set(a), set(b)
    if sa == sb:
        return 'ok'
    if sa & sb:
        return 'part'
    return 'no'


def build_row(guessed: Character, target: Character, won: bool=False) -> TableRow:
    marks = (
        'ok' if guessed.star == target.star else 'no',
        'ok' if guessed.element == target.element else 'no',
        'ok' if guessed.weapon == target.weapon else 'no',
        'ok' if guessed.gender == target.gender else 'no',
        compare_tags(guessed.pos, target.pos),
        compare_tags(guessed.feat, target.feat),
    )
    return TableRow(
        name=guessed.name,
        star=f'{guessed.star}★',
        element=guessed.element,
        weapon=guessed.weapon,
        gender=guessed.gender,
        pos=tuple(guessed.pos),
        feat=tuple(guessed.feat),
        marks=marks,
        won=won,
    )


def _max_attempts() -> int:
    return max(1, min(20, cfg_int('wuwa_guess_attempts') or 8))


def _timeout_seconds() -> int:
    return max(0, cfg_int('wuwa_guess_timeout'))


def _reward() -> int:
    return max(0, cfg_int('point_wuwa_guess'))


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
        await FunWuwaGuessStat.record_round(r.bot_id, entries, winner_id=winner_id, won=won, day=_today_beijing())
    except Exception as exc:
        logger.warning(f'[FunUID] 猜鸣潮战绩写入失败: {exc}')


async def _round_image(r: Round, win_last: bool=False, reveal: bool=False) -> Optional[bytes]:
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
        return await table_image(rows)
    except Exception as exc:
        logger.warning(f'[FunUID] 猜鸣潮出图失败: {exc}')
        return None


async def _expire(r: Round, seconds: float) -> None:
    await asyncio.sleep(seconds)
    if ROUNDS.get(r.key) is not r or r.task is not asyncio.current_task():
        return
    r.task = None
    _finish(r)
    await _record_stats(r, won=False)
    image = await _round_image(r, reveal=True)
    body = f'⏰ {seconds} 秒没人再猜，本局结束。答案是 **{r.target.name}**！'
    if r.bot is not None:
        try:
            msgs = text_image_panel(image, body, _again_rows(), user_id=r.starter_id, group_chat=r.group_chat)
            await r.bot.send(msgs)
        except Exception as exc:
            logger.warning(f'[FunUID] 猜鸣潮超时结算发送失败: {exc}')


def _play_rows() -> List[List]:
    return [[btn('🎯 猜一猜', '我猜鸣潮是 ', enter=False), btn('🛑 结束', '结束猜鸣潮'), btn('📖 帮助', '猜鸣潮帮助')]]


def _again_rows() -> List[List]:
    return [[btn('再来一局', '猜鸣潮'), btn('五子棋', '五子棋'), btn('猜鸣潮战绩', '猜鸣潮战绩')],
        [btn('娱乐菜单', '娱乐菜单')]]


def _guess_inline(name: str) -> str:
    return inline(cmd_text(f'我猜鸣潮是 {name}'), f'我猜鸣潮是 {name}')


def _start_body(sample_name: str, attempts: int) -> str:
    if is_rich() and can_buttons():
        line2 = '点击下方「猜一猜」，填上你猜的共鸣者名吧~'
    else:
        line2 = f"发 {cmd_text('我猜鸣潮是 角色名')} 提交猜测~"
    return '\n'.join([
        f'( •̀ ω •́ )✧ 猜鸣潮开始啦！共有{attempts}次机会~',
        line2,
        f'要不试试 {_guess_inline(sample_name)}?',
    ])


def _disabled(user_id: str, group_chat: bool) -> List[Message]:
    at, at_msgs = at_panel_head(user_id, group_chat)
    return at_msgs + tip(f'{at}猜鸣潮功能未开启。', [[btn('娱乐菜单', '娱乐菜单')]])


def _no_round(user_id: str, group_chat: bool) -> List[Message]:
    at, at_msgs = at_panel_head(user_id, group_chat)
    body = f'{at}当前没有进行中的猜鸣潮对局，发 `{cmd_text("猜鸣潮")}` 开一局吧~'
    return at_msgs + tip(body, [[btn('开始游戏', '猜鸣潮'), btn('玩法帮助', '猜鸣潮帮助')]])


async def start(bot: Optional[Bot], bot_id: str, group_id: str, user_id: str, nickname: str='', group_chat: bool=True
    ) -> List[Message]:
    if not cfg_bool('wuwa_guess_enable'):
        return _disabled(user_id, group_chat)
    key = _key(bot_id, group_id, user_id)
    running = ROUNDS.get(key)
    if running is not None:
        if bot is not None:
            running.bot = bot
        if not running.guesses:
            at, at_msgs = at_panel_head(user_id, group_chat)
            body = _start_body(running.sample.name, running.attempts)
            return at_msgs + tip(f'{at}{body}', [[
                btn('🎯 猜一猜', '我猜鸣潮是 ', enter=False),
                btn('🛑 结束', '结束猜鸣潮'),
                btn('📖 帮助', '猜鸣潮帮助'),
            ]])
        remaining = max(0, running.attempts - len(running.guesses))
        image = await _round_image(running)
        body = f'( •̀ ω •́ )✧ 对局进行中，还剩{remaining}次机会~'
        return text_image_panel(image, body, _play_rows(), user_id=user_id, group_chat=group_chat)

    left = COOLDOWN.left(key)
    if left > 0:
        return gs.cooldown_tip('猜鸣潮', left, user_id, group_chat)
    chars = await characters()
    await _refresh_xw_aliases()
    if not chars:
        at, at_msgs = at_panel_head(user_id, group_chat)
        return at_msgs + tip(f'{at}共鸣者题库为空，暂时开不了局。', [[btn('娱乐菜单', '娱乐菜单')]])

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
    await track('猜鸣潮', bot_id)
    at, at_msgs = at_panel_head(user_id, group_chat)
    return at_msgs + tip(f'{at}{_start_body(running.sample.name, running.attempts)}', [[
        btn('🎯 猜一猜', '我猜鸣潮是 ', enter=False),
        btn('🛑 结束', '结束猜鸣潮'),
        btn('📖 帮助', '猜鸣潮帮助'),
    ]])


async def guess(bot: Optional[Bot], user_id: str, nickname: str, bot_id: str, group_id: str, text: str,
    group_chat: bool=True) -> List[Message]:
    if not cfg_bool('wuwa_guess_enable'):
        return _disabled(user_id, group_chat)
    key = _key(bot_id, group_id, user_id)
    running = ROUNDS.get(key)
    if running is None:
        return _no_round(user_id, group_chat)
    if bot is not None:
        running.bot = bot
    await _refresh_xw_aliases()
    at, at_msgs = at_panel_head(user_id, group_chat)
    raw = str(text or '').strip()
    res = resolve_name(raw)

    if res.kind == 'empty':
        body = f'{at}想猜哪位共鸣者？点「猜一猜」填上名字，或发 {cmd_text("我猜鸣潮是 椿")}。'
        return at_msgs + tip(body, [[
        btn('🎯 猜一猜', '我猜鸣潮是 ', enter=False),
        btn('🛑 结束', '结束猜鸣潮'),
        btn('📖 帮助', '猜鸣潮帮助'),
    ]])
    if res.kind == 'ambiguous':
        names = '、'.join(c.name for c in res.candidates[:8]) + (' 等' if len(res.candidates) > 8 else '')
        if res.rover_hint:
            body = f'{at}漂泊者按属性分别猜，要带属性才作数：{names}（如 漂泊者(气动) / 风主 / 暗主）。不扣次数~'
        else:
            body = f'{at}「{raw}」可能是好几位：{names}。写全正式名再提交吧，不扣次数~'
        return at_msgs + tip(body, [[
        btn('🎯 猜一猜', '我猜鸣潮是 ', enter=False),
        btn('🛑 结束', '结束猜鸣潮'),
        btn('📖 帮助', '猜鸣潮帮助'),
    ]])
    if res.kind != 'ok' or res.entry is None:
        body = f'{at}没找到叫「{raw}」的共鸣者，换个名字、别名或英文名试试（不扣次数）~'
        return at_msgs + tip(body, [[
        btn('🎯 猜一猜', '我猜鸣潮是 ', enter=False),
        btn('🛑 结束', '结束猜鸣潮'),
        btn('📖 帮助', '猜鸣潮帮助'),
    ]])

    entry = res.entry
    if entry.name in running.guesses:
        body = f'{at}「{entry.name}」已经猜过啦，换一个共鸣者试试（重复不扣次数）~'
        return at_msgs + tip(body, [[
        btn('🎯 猜一猜', '我猜鸣潮是 ', enter=False),
        btn('🛑 结束', '结束猜鸣潮'),
        btn('📖 帮助', '猜鸣潮帮助'),
    ]])

    running.guesses.append(entry.name)
    running.participants[user_id] = nickname or short_uid(user_id, '玩家')
    _arm(running)
    used = len(running.guesses)
    total_attempts = running.attempts

    if entry.name == running.target.name:
        _finish(running)
        gain, total_score = await award_points(user_id, bot_id, running.group_id, _reward(), nickname)
        await _record_stats(running, winner_id=user_id, won=True)
        image = await _round_image(running, win_last=True)
        body = '\n'.join([
            '(^▽^) 🎉猜对啦！',
            f'答案是 **{entry.name}**，用了 **{used}/{total_attempts}** 次机会',
            point_line(gain, total_score),
        ])
        return text_image_panel(image, body, _again_rows(), user_id=user_id, group_chat=group_chat)

    remaining = total_attempts - used
    if remaining <= 0:
        _finish(running)
        await _record_stats(running, won=False)
        image = await _round_image(running, reveal=True)
        body = f'✧ 次数用完啦，答案是 **{running.target.name}**！\n发 {cmd_text("猜鸣潮")} 可以再来一局~'
        return text_image_panel(image, body, _again_rows(), user_id=user_id, group_chat=group_chat)

    image = await _round_image(running)
    body = f'( •̀ ω •́ )✧ 还剩{remaining}次机会，继续加油~'
    return text_image_panel(image, body, _play_rows(), user_id=user_id, group_chat=group_chat)


async def end(bot_id: str, group_id: str, user_id: str, group_chat: bool=True) -> List[Message]:
    if not cfg_bool('wuwa_guess_enable'):
        return _disabled(user_id, group_chat)
    key = _key(bot_id, group_id, user_id)
    running = ROUNDS.get(key)
    if running is None:
        return _no_round(user_id, group_chat)
    _finish(running)
    await _record_stats(running, won=False)
    image = await _round_image(running, reveal=True)
    body = f'本局已结束，答案是 **{running.target.name}**（共猜了 {len(running.guesses)}/{running.attempts} 次）'
    return text_image_panel(image, body, _again_rows(), user_id=user_id, group_chat=group_chat)


async def help_view(user_id: str='', group_chat: bool=False) -> List[Message]:
    content = '\n'.join([
        '🎮 猜鸣潮帮助来啦~',
        f'{cmd_text("猜鸣潮")}：开始游戏',
        f'{cmd_text("我猜鸣潮是")} 角色名：提交猜测',
        f'{cmd_text("结束猜鸣潮")}：结束并揭晓答案',
        f'{cmd_text("猜鸣潮战绩")}：查看我的战绩',
        f'🧩 每局{_max_attempts()}次机会，漂泊者按属性分别猜',
        '🟩相同，🟨部分重合，🟥不同，灰色未知',
    ])
    at, at_msgs = at_panel_head(user_id, group_chat)
    return at_msgs + tip(f'{at}{content}', [
        [btn('🎯 猜一猜', '我猜鸣潮是 ', enter=False), btn('🛑 结束', '结束猜鸣潮'), btn('📖 帮助', '猜鸣潮帮助')],
    ])


async def stats_view(bot_id: str, user_id: str, group_chat: bool=False) -> List[Message]:
    try:
        final_wins, join_wins, played, days = await FunWuwaGuessStat.get_summary(user_id, bot_id)
    except Exception as exc:
        logger.warning(f'[FunUID] 猜鸣潮战绩读取失败: {exc}')
        return tip('战绩查询失败了，稍后再试试吧~', [[btn('猜鸣潮战绩', '猜鸣潮战绩'), btn('娱乐菜单', '娱乐菜单')]])
    lines = [
        '🌊 猜鸣潮战绩',
        f'最终胜场：**{final_wins}**',
        f'参与胜场：**{join_wins}**',
        f'参与局数：**{played}**',
        f'活跃天数：**{days}** 天',
    ]
    if played == 0:
        lines.append(f'还没有战绩，发 {cmd_text("猜鸣潮")} 来一局吧~')
    at, at_msgs = at_panel_head(user_id, group_chat)
    body = '\n'.join(lines)
    return at_msgs + panel(f'{at}{body}', [[btn('玩法帮助', '猜鸣潮帮助'), btn('娱乐菜单', '娱乐菜单')]])
