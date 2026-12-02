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
    current_bot_id,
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
_WRAPPED: dict[int, Callable[..., Any]] = {}

# 命令模块 → 功能名（「功能会话范围」配置按功能名限制群聊/私聊）
_FEATURE_OF_MODULE = {
    "funuid_fish": "钓鱼",
    "funuid_woodfish": "木鱼",
    "funuid_pig": "小猪",
    "funuid_xieyin": "抢答",
    "funuid_schulte": "舒尔特",
    "funuid_shore": "守岸人",
    "funuid_superpower": "超能力",
    "funuid_food": "菜谱",
    "funuid_daily": "每日密码",
    "funuid_shop": "商店",
    "funuid_sign": "签到",
    "funuid_hub": "主页",
    "funuid_help": "菜单",
}

# 超能力审核：设计上固定私聊推送给主人，主人也能在群里审，
# 因此不受 only_group / 功能会话范围限制。
_REVIEW_ALWAYS = frozenset(
    {
        "superpower_contact_master",
        "superpower_review",
        "superpower_pass_all",
        "superpower_pending",
        "superpower_review_pm",
        "superpower_pending_pm",
    }
)

_SCOPE_CACHE: dict[str, str] = {}
_SCOPE_RAW: str | None = None


def _scope_table(raw: str) -> dict[str, str]:
    """解析「功能会话范围」：每行 ``功能=群聊|私聊``，配置变了才重算。"""
    global _SCOPE_CACHE, _SCOPE_RAW
    if raw == _SCOPE_RAW:
        return _SCOPE_CACHE
    table: dict[str, str] = {}
    for line in str(raw or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        for sep in ("=", ":", "："):
            if sep in line:
                name, _, value = line.partition(sep)
                break
        else:
            continue
        name, value = name.strip(), value.strip()
        if value in ("群聊", "group"):
            table[name] = "group"
        elif value in ("私聊", "direct"):
            table[name] = "direct"
    _SCOPE_CACHE = table
    _SCOPE_RAW = raw
    return table


def _feature_of(func: Callable[..., Any]) -> str:
    return _FEATURE_OF_MODULE.get(func.__module__.rsplit(".", 1)[-1], "")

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
    # 档案钩子是全量 on_message 旁路记录：不能包拦截层，否则 only_group 开启时
    # 每条私聊消息都会收到一句「仅限群聊」，且私聊头像/昵称永远不落库。
    if "funuid_profile" in func.__module__:
        return func

    # 同一函数重复注册时返回同一个 wrapper，保证每个入口都走冷却/拦截层；
    # 缓存持有 wrapper（闭包引用 func），也避免 id 复用误判
    cached = _WRAPPED.get(id(func))
    if cached is not None:
        return cached

    @functools.wraps(func)
    async def wrapper(*args: Any, **kwargs: Any) -> Any:
        ev = _find_event(args, kwargs)
        bot = args[0] if args else kwargs.get("bot")
        if ev is None:
            return await func(*args, **kwargs)

        set_current_bot_id(str(ev.bot_id or ""))
        set_current_private(str(ev.user_type or "") == "direct")

        # 会话限制：全局 only_group（默认关）+ 按功能的「功能会话范围」。
        # 审核命令豁免（固定私聊推送、群里也能审）；档案钩子根本不包这层。
        from ..funuid_config import cfg_bool, cfg_str

        private = str(ev.user_type or "") == "direct"
        if func.__name__ not in _REVIEW_ALWAYS:
            if private and cfg_bool("only_group"):
                await _warn_scope(bot, "本插件仅限群聊使用，请到群里再试。")
                return None
            feature = _feature_of(func)
            scope = _scope_table(cfg_str("feature_scope")).get(feature, "")
            if scope == "group" and private:
                await _warn_scope(bot, f"「{feature}」仅限群聊使用，请到群里再试。")
                return None
            if scope == "direct" and not private:
                await _warn_scope(bot, f"「{feature}」仅限私聊使用，请私聊机器人。")
                return None

        command = str(ev.command or "")
        left = cooldown.remaining(str(ev.user_id), str(ev.bot_id), command)
        if left > 0:
            await _warn_cooldown(bot, command, left)
            return None

        result = await func(*args, **kwargs)
        cooldown.mark(str(ev.user_id), str(ev.bot_id), command)
        await _ensure_member(ev)
        return result

    _WRAPPED[id(func)] = wrapper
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
    """冷却提示：只给一句 + 一个回菜单的按钮。发送失败不影响命令主流程。"""
    if bot is None or not hasattr(bot, "send"):
        return
    from .msg import btn, tip

    try:
        await bot.send(
            tip(
                f"⏳ {command} 冷却中，还要等 {int(left) + 1} 秒。",
                [[btn("娱乐菜单", "娱乐菜单")]],
            )
        )
    except Exception as exc:  # noqa: BLE001 - 风控/网络导致发送失败只告警
        logger.warning(f"[FunUID] 冷却提示发送失败: {exc}")


async def _warn_scope(bot: Any, text: str) -> None:
    """会话范围拦截提示。发送失败只告警，不抛。"""
    if bot is None or not hasattr(bot, "send"):
        return
    from .msg import tip

    try:
        await bot.send(tip(text))
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"[FunUID] 会话范围提示发送失败: {exc}")


def _patch_send() -> None:
    from gsuid_core.bot import Bot

    if getattr(Bot, _PATCH_MARK, False):
        return

    original = Bot.send

    @functools.wraps(original)
    async def send(self: Any, message: Any, *args: Any, **kwargs: Any) -> Any:
        try:
            # 优先按 Bot 自身的 bot_id 判定平台：后台任务/其他插件路径里
            # contextvar 可能是空的或串台的，只作兜底。
            bot_id = str(getattr(self, "bot_id", "") or "") or current_bot_id()
            if not is_rich(bot_id):
                message = degrade(message)
            return await original(self, message, *args, **kwargs)
        except Exception as exc:  # noqa: BLE001 - 风控/网络导致发送失败只告警
            logger.warning(f"[FunUID] 消息发送失败（不影响命令主流程）: {exc}")
            return None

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
