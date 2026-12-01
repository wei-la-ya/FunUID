"""运行时适配器适配：一条代码，QQ Bot 发按钮，OneBot 等发纯文本。

这里做两件事，都是「一次安装、全局生效」，命令层不用改：

1. 在 ``SV.on_*`` 注册层包一层，触发时把 ``ev.bot_id`` 记进 contextvar；
2. 包一层 ``Bot.send``，当前适配器不支持 markdown/按钮时自动降级成纯文本。

这样同一套玩法：QQ 群触发就正常发按钮，OneBot 触发就走文本 + 命令提示。
"""

import functools
from typing import Any, Callable, List

from gsuid_core.logger import logger
from gsuid_core.models import Event

from . import cooldown
from .adapter import (
    degrade,
    is_rich,
    set_current_bot_id,
    set_current_private,
)

_HOOK_NAMES = (
    "on_fullmatch",
    "on_command",
    "on_prefix",
    "on_suffix",
    "on_keyword",
    "on_regex",
    "on_message",
    "on_file",
)

_PATCH_MARK = "_funuid_adapter_installed"

# 已经包过的函数（用 id 记录，避免往函数对象上挂标记）
_WRAPPED: set[int] = set()

# 已经登记过群名的 (bot, group, user)，避免每条命令都写库
_MEMBER_SEEN: set[tuple[str, str, str]] = set()
_MEMBER_SEEN_MAX = 20000


async def _ensure_member(ev: Event) -> None:
    """群聊里触发过就算本群的人（本群榜的名额来源）。"""
    group_id = str(ev.group_id or "")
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


def _is_our_func(func: Callable[..., Any]) -> bool:
    return "FunUID" in func.__module__


def _remember_adapter(func: Callable[..., Any]) -> Callable[..., Any]:
    if id(func) in _WRAPPED:
        return func

    @functools.wraps(func)
    async def wrapper(*args: Any, **kwargs: Any) -> Any:
        ev = _find_event(args, kwargs)
        bot = args[0] if args else kwargs.get("bot")
        if ev is None:
            return await func(*args, **kwargs)

        set_current_bot_id(str(ev.bot_id or ""))
        set_current_private(str(ev.user_type or "") == "direct")

        command = str(ev.command or "")
        left = cooldown.remaining(str(ev.user_id), str(ev.bot_id), command)
        if left > 0:
            await _warn_cooldown(bot, command, left)
            return None

        result = await func(*args, **kwargs)
        cooldown.mark(str(ev.user_id), str(ev.bot_id), command)
        await _ensure_member(ev)
        return result

    _WRAPPED.add(id(wrapper))
    return wrapper


def _find_event(args: tuple[Any, ...], kwargs: dict[str, Any]) -> Any:
    """从 handler 入参里找出 Event（按类型判断，不做属性探测）。"""
    candidate = kwargs.get("ev")
    if isinstance(candidate, Event):
        return candidate
    for item in args:
        if isinstance(item, Event):
            return item
    return None


async def _warn_cooldown(bot: Any, command: str, left: float) -> None:
    """冷却提示：只给一句 + 一个回菜单的按钮。"""
    if bot is None or not hasattr(bot, "send"):
        return
    from .msg import btn, tip

    await bot.send(
        tip(
            f"⏳ {command} 冷却中，还要等 {int(left) + 1} 秒。",
            [[btn("娱乐菜单", "娱乐菜单")]],
        )
    )


def _patch_send() -> None:
    from gsuid_core.bot import Bot

    if getattr(Bot, _PATCH_MARK, False):
        return

    original = Bot.send

    @functools.wraps(original)
    async def send(self: Any, message: Any, *args: Any, **kwargs: Any) -> Any:
        if not is_rich():
            message = degrade(message)
        return await original(self, message, *args, **kwargs)

    setattr(Bot, "send", send)
    setattr(Bot, _PATCH_MARK, True)
    logger.debug("[FunUID] 已安装 Bot.send 适配器降级")


def install() -> None:
    """给 SV.on_* 与 Bot.send 各套一层，全插件自动生效。"""
    from gsuid_core.sv import SV

    if not getattr(SV, _PATCH_MARK, False):
        for name in _HOOK_NAMES:
            original = getattr(SV, name, None)
            if original is None:
                continue

            def make(orig: Callable[..., Any]) -> Callable[..., Any]:
                @functools.wraps(orig)
                def patched(self: Any, *args: Any, **kwargs: Any) -> Any:
                    decorator = orig(self, *args, **kwargs)

                    def outer(func: Callable[..., Any]) -> Callable[..., Any]:
                        if _is_our_func(func):
                            func = _remember_adapter(func)
                        return decorator(func)

                    return outer

                return patched

            setattr(SV, name, make(original))

        setattr(SV, _PATCH_MARK, True)

    _patch_send()


__all__: List[str] = ["install"]
