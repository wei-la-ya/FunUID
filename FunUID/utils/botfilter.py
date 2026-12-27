import inspect
import functools
from typing import Set, Dict, List, Tuple, Union, Callable, Optional, Protocol, Awaitable, runtime_checkable

from gsuid_core.sv import SV
from gsuid_core.logger import logger
from gsuid_core.models import Event

from . import cooldown
from .adapter import adapter_context


@runtime_checkable
class _Sender(Protocol):
    def send(self, message: object) -> Awaitable[object]:
        ...
_FEATURE_OF_MODULE = {'funuid_fish': '钓鱼', 'funuid_woodfish': '木鱼', 'funuid_pig': '小猪', 'funuid_xieyin': '抢答',
    'funuid_schulte': '舒尔特', 'funuid_shore': '守岸人', 'funuid_tictactoe': '井字棋', 'funuid_gomoku': '五子棋',
    'funuid_rps': '猜拳', 'funuid_chiral': '手性碳', 'funuid_dailyquiz': '每日一题', 'funuid_g2048': '2048',
    'funuid_mine': '扫雷', 'funuid_point24': '24点', 'funuid_idiom': '成语接龙', 'funuid_superpower': '超能力',
    'funuid_food': '菜谱', 'funuid_daily': '每日密码', 'funuid_shop': '商店', 'funuid_sign': '签到',
    'funuid_hub': '主页', 'funuid_help': '菜单', 'funuid_doro': 'Doro结局', 'funuid_quiz': '趣味测试',
    'funuid_minigame': '小游戏菜单', 'funuid_wuwa_guess': '猜鸣潮', 'funuid_genshin_guess': '猜原神'}
_REVIEW_ALWAYS = frozenset({'superpower_contact_master', 'superpower_review', 'superpower_pass_all',
    'superpower_pending', 'superpower_review_pm', 'superpower_pending_pm', 'superpower_refresh_today'})
_SCOPE_CACHE: Dict[str, str] = {}
_SCOPE_RAW: Optional[str] = None
def _scope_table(raw: str) -> Dict[str, str]:
    global _SCOPE_CACHE, _SCOPE_RAW
    if raw == _SCOPE_RAW:
        return _SCOPE_CACHE
    table: Dict[str, str] = {}
    for line in str(raw or '').splitlines():
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        for sep in ('=', '：', ':', '＝'):
            if sep in line:
                name, _, value = line.partition(sep)
                break
        else:
            continue
        name, value = (name.strip(), value.strip())
        if value in ('群聊', 'group'):
            table[name] = 'group'
        elif value in ('私聊', 'direct'):
            table[name] = 'direct'
    _SCOPE_CACHE = table
    _SCOPE_RAW = raw
    return table
def _feature_of(func: Callable) -> str:
    return _FEATURE_OF_MODULE.get(func.__module__.rsplit('.', 1)[-1], '')
_MEMBER_SEEN: Set[Tuple[str, str, str]] = set()
_MEMBER_SEEN_MAX = 20000
async def _ensure_member(ev: Event) -> None:
    from .event_fields import gid
    group_id = gid(ev)
    if not group_id:
        return
    key = (str(ev.bot_id), group_id, str(ev.user_id))
    if key in _MEMBER_SEEN:
        return
    if len(_MEMBER_SEEN) > _MEMBER_SEEN_MAX:
        _MEMBER_SEEN.clear()
    _MEMBER_SEEN.add(key)
    from .database.models import FunMerit, FunPoint
    await FunMerit.ensure_member(str(ev.user_id), str(ev.bot_id), group_id)
    await FunPoint.ensure_member(str(ev.user_id), str(ev.bot_id), group_id)
_WRAPPED: Dict[Tuple[int, bool], Callable] = {}
def _remember_adapter(func: Callable, is_regex: bool=False) -> Callable:
    if 'funuid_profile' in func.__module__:
        return func
    cache_key = (id(func), is_regex)
    cached = _WRAPPED.get(cache_key)
    if cached is not None:
        return cached
    @functools.wraps(func)
    async def wrapper(*args: object, **kwargs: object) -> object:
        ev = _find_event(args, kwargs)
        bot = args[0] if args else kwargs.get('bot')
        if ev is None:
            return await func(*args, **kwargs)
        private = str(ev.user_type or '') == 'direct'
        with adapter_context(str(ev.bot_id or ''), private, pm=int(ev.user_pm) if ev.user_pm is not None else 6,
            ws_bot_id=str(getattr(ev, 'WS_BOT_ID', '') or '')):
            from ..funuid_config import cfg_str
            if func.__name__ not in _REVIEW_ALWAYS:
                feature = _feature_of(func)
                scope = _scope_table(cfg_str('feature_scope')).get(feature, '')
                if scope == 'group' and private:
                    await _warn_scope(bot, f'「{feature}」仅限群聊使用，请到群里再试。')
                    return None
                if scope == 'direct' and (not private):
                    await _warn_scope(bot, f'「{feature}」仅限私聊使用，请私聊机器人。')
                    return None
            if not is_regex and str(ev.command or '').strip():
                command = str(ev.command).strip()
            else:
                from .msg import strip_prefix
                raw = strip_prefix(str(ev.raw_text or ev.text or ''))
                keys = sorted(cooldown.table().keys(), key=len, reverse=True)
                matched_key = next((k for k in keys if k and raw.startswith(k)), '')
                if matched_key:
                    command = matched_key
                else:
                    tokens = raw.split()
                    command = tokens[0] if tokens else str(ev.command or '')
            if not cooldown.master_exempt():
                # 同步查后立即标记（中间不 await），避免同一用户并发两条消息同时穿过冷却检查
                left = cooldown.remaining(str(ev.user_id), str(ev.bot_id), command)
                if left > 0:
                    await _warn_cooldown(bot, command, left)
                    return None
                cooldown.mark(str(ev.user_id), str(ev.bot_id), command)
            result = await func(*args, **kwargs)
            await _ensure_member(ev)
            return result
    _WRAPPED[cache_key] = wrapper
    return wrapper
def _find_event(args: Tuple[object, ...], kwargs: Dict[str, object]) -> Optional[Event]:
    candidate = kwargs.get('ev')
    if isinstance(candidate, Event):
        return candidate
    for item in args:
        if isinstance(item, Event):
            return item
    return None
async def _warn_cooldown(bot: object, command: str, left: float) -> None:
    if not isinstance(bot, _Sender):
        return
    from .msg import btn, tip
    try:
        await bot.send(tip(f'⏳ {command} 冷却中，还要等 {int(left) + 1} 秒。', [[btn('娱乐菜单', '娱乐菜单')]]))
    except Exception as exc:
        logger.warning(f'[FunUID] 冷却提示发送失败: {exc}')
async def _warn_scope(bot: object, text: str) -> None:
    if not isinstance(bot, _Sender):
        return
    from .msg import tip
    try:
        await bot.send(tip(text))
    except Exception as exc:
        logger.warning(f'[FunUID] 会话范围提示发送失败: {exc}')
_EXTRA_KWARGS_CACHE: Dict[str, Optional[frozenset]] = {}
def _extra_kwargs(method_name: str, covers: Optional[List[str]], aliases: Optional[List[str]], aside: Optional[
    bool]) -> Dict[str, object]:
    extra: Dict[str, object] = {}
    for key, value in (('covers', covers), ('aliases', aliases), ('aside', aside)):
        if value is not None:
            extra[key] = value
    if not extra:
        return {}
    if method_name not in _EXTRA_KWARGS_CACHE:
        allowed: Optional[frozenset] = None
        try:
            target = getattr(SV, method_name, None)
            if target is None:
                allowed = frozenset()
            else:
                params = inspect.signature(target).parameters
                if not any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
                    allowed = frozenset(params.keys())
        except (AttributeError, TypeError, ValueError):
            allowed = frozenset()
        _EXTRA_KWARGS_CACHE[method_name] = allowed
    allowed = _EXTRA_KWARGS_CACHE[method_name]
    if allowed is not None:
        extra = {k: v for k, v in extra.items() if k in allowed}
    return extra
class FunSV(SV):
    def _base_kwargs(self, method_name: str, block: bool, to_me: bool, prefix: bool, to_ai: str, covers: Optional[
        List[str]], aliases: Optional[List[str]], aside: Optional[bool]) -> Dict[str, object]:
        kwargs: Dict[str, object] = {'block': block, 'to_me': to_me, 'prefix': prefix, 'to_ai': to_ai}
        kwargs.update(_extra_kwargs(method_name, covers, aliases, aside))
        return kwargs
    def on_fullmatch(self, keyword: Union[str, Tuple[str, ...]], block: bool=False, to_me: bool=False, prefix: bool=
        True, to_ai: str='', covers: Optional[List[str]]=None, aliases: Optional[List[str]]=None, aside: Optional[bool]=
        None) -> Callable:
        return self._guard(super().on_fullmatch(keyword, **self._base_kwargs('on_fullmatch', block, to_me, prefix,
            to_ai, covers, aliases, aside)))
    def on_command(self, keyword: Union[str, Tuple[str, ...]], block: bool=False, to_me: bool=False, prefix: bool=True,
        to_ai: str='', covers: Optional[List[str]]=None, aliases: Optional[List[str]]=None, aside: Optional[bool]=None
        ) -> Callable:
        return self._guard(super().on_command(keyword, **self._base_kwargs('on_command', block, to_me, prefix, to_ai,
            covers, aliases, aside)))
    def on_regex(self, keyword: Union[str, Tuple[str, ...]], block: bool=False, to_me: bool=False, prefix: bool=True,
        to_ai: str='', covers: Optional[List[str]]=None, aliases: Optional[List[str]]=None, aside: Optional[bool]=None
        ) -> Callable:
        return self._guard(super().on_regex(keyword, **self._base_kwargs('on_regex', block, to_me, prefix, to_ai,
            covers, aliases, aside)), is_regex=True)
    def on_prefix(self, keyword: Union[str, Tuple[str, ...]], block: bool=False, to_me: bool=False, prefix: bool=True,
        to_ai: str='', covers: Optional[List[str]]=None, aliases: Optional[List[str]]=None, aside: Optional[bool]=None
        ) -> Callable:
        return self._guard(super().on_prefix(keyword, **self._base_kwargs('on_prefix', block, to_me, prefix, to_ai,
            covers, aliases, aside)))
    def on_suffix(self, keyword: Union[str, Tuple[str, ...]], block: bool=False, to_me: bool=False, prefix: bool=True,
        to_ai: str='', covers: Optional[List[str]]=None, aliases: Optional[List[str]]=None, aside: Optional[bool]=None
        ) -> Callable:
        return self._guard(super().on_suffix(keyword, **self._base_kwargs('on_suffix', block, to_me, prefix, to_ai,
            covers, aliases, aside)))
    def on_keyword(self, keyword: Union[str, Tuple[str, ...]], block: bool=False, to_me: bool=False, prefix: bool=True,
        to_ai: str='', covers: Optional[List[str]]=None, aliases: Optional[List[str]]=None, aside: Optional[bool]=None
        ) -> Callable:
        return self._guard(super().on_keyword(keyword, **self._base_kwargs('on_keyword', block, to_me, prefix, to_ai,
            covers, aliases, aside)))
    @staticmethod
    def _guard(deco: Callable, is_regex: bool=False) -> Callable:
        def outer(func: Callable) -> Callable:
            return deco(_remember_adapter(func, is_regex=is_regex))
        return outer
__all__: List[str] = ['FunSV']
