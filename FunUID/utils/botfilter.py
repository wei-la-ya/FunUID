"""适配器过滤：``only_qqbot`` 的真实实现。

面板/按钮走的是 QQ 官方机器人的 markdown + keyboard 能力，别的适配器收到
会是一堆裸 JSON 或根本不渲染。所以给所有命令挂一层入口守卫：

- ``only_qqbot = True``（默认）→ 只放行 QQBot 系适配器（``qqgroup`` / ``qqguild`` …）
- ``only_qqbot = False`` → 不拦截，交给各适配器自行降级

守卫是在 ``SV.on_*`` 的注册层注入的（见 ``install``），所以每个命令都不用
自己写判断，也不会漏掉新加的命令。
"""

import functools
from typing import Any, Callable, List

from gsuid_core.logger import logger

# QQ 官方机器人适配器的 bot_id
QQ_BOT_IDS: tuple[str, ...] = ("qqgroup", "qqguild", "qqchannel", "qqbot")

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

_PATCH_MARK = "_funuid_guard_installed"


def allow_bot(ev: Any) -> bool:
    """当前事件是否允许被本插件处理。"""
    from ..funuid_config import cfg_bool

    if not cfg_bool("only_qqbot"):
        return True

    bot_id = str(getattr(ev, "bot_id", "") or "")
    if bot_id in QQ_BOT_IDS:
        return True

    logger.debug(f"[FunUID] 跳过非 QQBot 适配器：{bot_id}")
    return False


def _is_our_func(func: Callable[..., Any]) -> bool:
    module = getattr(func, "__module__", "")
    return "FunUID" in module


def _guard(func: Callable[..., Any]) -> Callable[..., Any]:
    if getattr(func, "_funuid_guarded", False):
        return func

    @functools.wraps(func)
    async def wrapper(*args: Any, **kwargs: Any) -> Any:
        ev = kwargs.get("ev")
        if ev is None:
            for item in args:
                if hasattr(item, "bot_id") and hasattr(item, "user_id"):
                    ev = item
                    break
        if ev is not None and not allow_bot(ev):
            return None
        return await func(*args, **kwargs)

    wrapper._funuid_guarded = True  # type: ignore[attr-defined]
    return wrapper


def install() -> None:
    """给 ``SV.on_*`` 套一层装饰器，自动给本插件注册的命令加守卫。"""
    from gsuid_core.sv import SV

    if getattr(SV, _PATCH_MARK, False):
        return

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
                        func = _guard(func)
                    return decorator(func)

                return outer

            return patched

        setattr(SV, name, make(original))

    setattr(SV, _PATCH_MARK, True)
    logger.debug("[FunUID] 已安装适配器入口守卫")


__all__: List[str] = ["QQ_BOT_IDS", "allow_bot", "install"]
