"""运行时适配器适配：一条代码，QQ Bot 发按钮，OneBot 等发纯文本。

这里做两件事，都是「一次安装、全局生效」，命令层不用改：

1. 在 ``SV.on_*`` 注册层包一层，触发时把 ``ev.bot_id`` 记进 contextvar；
2. 包一层 ``Bot.send``，当前适配器不支持 markdown/按钮时自动降级成纯文本。

这样同一套玩法：QQ 群触发就正常发按钮，OneBot 触发就走文本 + 命令提示。
"""

import functools
from typing import Any, Callable, List

from gsuid_core.logger import logger

from . import cooldown
from .adapter import degrade, is_rich, set_current_bot_id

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


def _is_our_func(func: Callable[..., Any]) -> bool:
    return "FunUID" in getattr(func, "__module__", "")


def _remember_adapter(func: Callable[..., Any]) -> Callable[..., Any]:
    if getattr(func, "_funuid_adapter_wrapped", False):
        return func

    @functools.wraps(func)
    async def wrapper(*args: Any, **kwargs: Any) -> Any:
        ev = kwargs.get("ev")
        if ev is None:
            for item in args:
                if hasattr(item, "bot_id") and hasattr(item, "user_id"):
                    ev = item
                    break
        bot = args[0] if args else kwargs.get("bot")
        if ev is not None:
            set_current_bot_id(str(getattr(ev, "bot_id", "") or ""))

            command = str(getattr(ev, "command", "") or "")
            left = cooldown.remaining(
                str(getattr(ev, "user_id", "")),
                str(getattr(ev, "bot_id", "")),
                command,
            )
            if left > 0:
                await _warn_cooldown(bot, command, left)
                return None

            result = await func(*args, **kwargs)
            cooldown.mark(
                str(getattr(ev, "user_id", "")),
                str(getattr(ev, "bot_id", "")),
                command,
            )
            return result
        return await func(*args, **kwargs)

    wrapper._funuid_adapter_wrapped = True  # type: ignore[attr-defined]
    return wrapper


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
