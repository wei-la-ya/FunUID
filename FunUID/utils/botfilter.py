"""FunUID handler 守卫层：冷却 / 功能会话范围 / 适配器上下文 / 群成员登记。

**不修改任何框架类。** 旧实现全局 patch ``SV.on_*`` 与 ``Bot.send``：
热重载/卸载摘不掉、会吞掉其他插件的发送异常、还会按硬编码白名单改写
其他插件的消息形态（审核 P0-1）。现在：

- ``FunSV`` 子类只包装**本插件注册**的 handler，框架 ``SV`` 行为不变；
- 消息降级在 ``utils/msg.py`` 构造出口按 contextvar 适配器判定，
  只影响本插件构造的消息；
- ``on_message`` 旁路（用户档案）继承框架原样行为，不包守卫层。

``FunSV`` 刻意**不覆盖** ``__init__`` / ``__new__``：框架用调用栈解析
插件归属（sv.py 的 ``traceback.extract_stack``），多包一层会移帧深度。
"""

import functools
from typing import Set, Dict, List, Tuple, Union, Callable, Optional, Protocol, Awaitable, runtime_checkable

from gsuid_core.sv import SV
from gsuid_core.logger import logger
from gsuid_core.models import Event

from . import cooldown
from .adapter import adapter_context


@runtime_checkable
class _Sender(Protocol):
    """「能发消息」的鸭子类型：框架 Bot 与测试 FakeBot 都满足。"""

    def send(self, message: object) -> Awaitable[object]: ...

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
# 因此不受「功能会话范围」限制。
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

_SCOPE_CACHE: Dict[str, str] = {}
_SCOPE_RAW: Optional[str] = None


def _scope_table(raw: str) -> Dict[str, str]:
    """解析「功能会话范围」：每行 ``功能=群聊|私聊``，配置变了才重算。"""
    global _SCOPE_CACHE, _SCOPE_RAW
    if raw == _SCOPE_RAW:
        return _SCOPE_CACHE
    table: Dict[str, str] = {}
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


def _feature_of(func: Callable) -> str:
    return _FEATURE_OF_MODULE.get(func.__module__.rsplit(".", 1)[-1], "")


# 已经登记过群名的 (bot, group, user)，避免每条命令都写库
_MEMBER_SEEN: Set[Tuple[str, str, str]] = set()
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


# 已经包过的函数（用 id 记录，避免往函数对象上挂标记）。
# 注册边界沿用框架自身的 bare Callable 约定（sv.py 的 deco 同样如此），
# 内部取值一律 isinstance 收窄，不做 getattr 兜底。
_WRAPPED: Dict[int, Callable] = {}


def _remember_adapter(func: Callable) -> Callable:
    # 档案钩子是全量 on_message 旁路记录：不能包拦截层，否则功能被限制时
    # 每条私聊消息都会收到一句拦截提示，且私聊头像/昵称永远不落库。
    if "funuid_profile" in func.__module__:
        return func

    # 同一函数重复注册时返回同一个 wrapper，保证每个入口都走冷却/拦截层；
    # 缓存持有 wrapper（闭包引用 func），也避免 id 复用误判
    cached = _WRAPPED.get(id(func))
    if cached is not None:
        return cached

    @functools.wraps(func)
    async def wrapper(*args: object, **kwargs: object) -> object:
        ev = _find_event(args, kwargs)
        bot = args[0] if args else kwargs.get("bot")
        if ev is None:
            return await func(*args, **kwargs)

        # 上下文进出成对：handler 结束（含拦截分支）即复原，不泄漏到同任务
        # 后续代码；handler 里创建的后台任务在创建时拷贝上下文，不受复原影响。
        private = str(ev.user_type or "") == "direct"
        with adapter_context(
            str(ev.bot_id or ""),
            private,
            pm=int(ev.user_pm) if ev.user_pm is not None else 6,
        ):
            # 会话限制：按功能的「功能会话范围」（没列出的功能群聊/私聊都能用）。
            # 审核命令豁免（固定私聊推送、群里也能审）；档案钩子根本不包这层。
            from ..funuid_config import cfg_str

            if func.__name__ not in _REVIEW_ALWAYS:
                feature = _feature_of(func)
                scope = _scope_table(cfg_str("feature_scope")).get(feature, "")
                if scope == "group" and private:
                    await _warn_scope(bot, f"「{feature}」仅限群聊使用，请到群里再试。")
                    return None
                if scope == "direct" and not private:
                    await _warn_scope(bot, f"「{feature}」仅限私聊使用，请私聊机器人。")
                    return None

            command = str(ev.command or "")
            left = 0.0 if cooldown.master_exempt() else cooldown.remaining(
                str(ev.user_id), str(ev.bot_id), command
            )
            if left > 0:
                await _warn_cooldown(bot, command, left)
                return None

            result = await func(*args, **kwargs)
            if not cooldown.master_exempt():
                cooldown.mark(str(ev.user_id), str(ev.bot_id), command)
            await _ensure_member(ev)
            return result

    _WRAPPED[id(func)] = wrapper
    return wrapper


def _find_event(args: Tuple[object, ...], kwargs: Dict[str, object]) -> Optional[Event]:
    """从 handler 入参里找出 Event（按类型判断，不做属性探测）。"""
    candidate = kwargs.get("ev")
    if isinstance(candidate, Event):
        return candidate
    for item in args:
        if isinstance(item, Event):
            return item
    return None


async def _warn_cooldown(bot: object, command: str, left: float) -> None:
    """冷却提示：只给一句 + 一个回菜单的按钮。发送失败不影响命令主流程。"""
    if not isinstance(bot, _Sender):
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


async def _warn_scope(bot: object, text: str) -> None:
    """会话范围拦截提示。发送失败只告警，不抛。"""
    if not isinstance(bot, _Sender):
        return
    from .msg import tip

    try:
        await bot.send(tip(text))
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"[FunUID] 会话范围提示发送失败: {exc}")


class FunSV(SV):
    """本插件专用 SV：注册的 handler 自动加守卫层（冷却/范围/上下文/成员）。

    只覆盖本插件用到的注册入口；``on_message``（档案旁路）与 ``on_file``
    继承框架原样行为。其他插件的 SV 完全不受影响。
    """

    def on_fullmatch(
        self,
        keyword: Union[str, Tuple[str, ...]],
        block: bool = False,
        to_me: bool = False,
        prefix: bool = True,
        to_ai: str = "",
        covers: Optional[List[str]] = None,
        aliases: Optional[List[str]] = None,
        aside: Optional[bool] = None,
        timeout: Optional[float] = 60.0,
        background: bool = False,
        background_grace: float = 5.0,
    ) -> Callable:
        return self._guard(
            super().on_fullmatch(
                keyword,
                block=block,
                to_me=to_me,
                prefix=prefix,
                to_ai=to_ai,
                covers=covers,
                aliases=aliases,
                aside=aside,
                timeout=timeout,
                background=background,
                background_grace=background_grace,
            )
        )

    def on_command(
        self,
        keyword: Union[str, Tuple[str, ...]],
        block: bool = False,
        to_me: bool = False,
        prefix: bool = True,
        to_ai: str = "",
        covers: Optional[List[str]] = None,
        aliases: Optional[List[str]] = None,
        aside: Optional[bool] = None,
        timeout: Optional[float] = 60.0,
        background: bool = False,
        background_grace: float = 5.0,
    ) -> Callable:
        return self._guard(
            super().on_command(
                keyword,
                block=block,
                to_me=to_me,
                prefix=prefix,
                to_ai=to_ai,
                covers=covers,
                aliases=aliases,
                aside=aside,
                timeout=timeout,
                background=background,
                background_grace=background_grace,
            )
        )

    def on_regex(
        self,
        keyword: Union[str, Tuple[str, ...]],
        block: bool = False,
        to_me: bool = False,
        prefix: bool = True,
        to_ai: str = "",
        covers: Optional[List[str]] = None,
        aliases: Optional[List[str]] = None,
        aside: Optional[bool] = None,
        timeout: Optional[float] = 60.0,
        background: bool = False,
        background_grace: float = 5.0,
    ) -> Callable:
        return self._guard(
            super().on_regex(
                keyword,
                block=block,
                to_me=to_me,
                prefix=prefix,
                to_ai=to_ai,
                covers=covers,
                aliases=aliases,
                aside=aside,
                timeout=timeout,
                background=background,
                background_grace=background_grace,
            )
        )

    def on_prefix(
        self,
        keyword: Union[str, Tuple[str, ...]],
        block: bool = False,
        to_me: bool = False,
        prefix: bool = True,
        to_ai: str = "",
        covers: Optional[List[str]] = None,
        aliases: Optional[List[str]] = None,
        aside: Optional[bool] = None,
        timeout: Optional[float] = 60.0,
        background: bool = False,
        background_grace: float = 5.0,
    ) -> Callable:
        return self._guard(
            super().on_prefix(
                keyword,
                block=block,
                to_me=to_me,
                prefix=prefix,
                to_ai=to_ai,
                covers=covers,
                aliases=aliases,
                aside=aside,
                timeout=timeout,
                background=background,
                background_grace=background_grace,
            )
        )

    def on_suffix(
        self,
        keyword: Union[str, Tuple[str, ...]],
        block: bool = False,
        to_me: bool = False,
        prefix: bool = True,
        to_ai: str = "",
        covers: Optional[List[str]] = None,
        aliases: Optional[List[str]] = None,
        aside: Optional[bool] = None,
        timeout: Optional[float] = 60.0,
        background: bool = False,
        background_grace: float = 5.0,
    ) -> Callable:
        return self._guard(
            super().on_suffix(
                keyword,
                block=block,
                to_me=to_me,
                prefix=prefix,
                to_ai=to_ai,
                covers=covers,
                aliases=aliases,
                aside=aside,
                timeout=timeout,
                background=background,
                background_grace=background_grace,
            )
        )

    def on_keyword(
        self,
        keyword: Union[str, Tuple[str, ...]],
        block: bool = False,
        to_me: bool = False,
        prefix: bool = True,
        to_ai: str = "",
        covers: Optional[List[str]] = None,
        aliases: Optional[List[str]] = None,
        aside: Optional[bool] = None,
        timeout: Optional[float] = 60.0,
        background: bool = False,
        background_grace: float = 5.0,
    ) -> Callable:
        return self._guard(
            super().on_keyword(
                keyword,
                block=block,
                to_me=to_me,
                prefix=prefix,
                to_ai=to_ai,
                covers=covers,
                aliases=aliases,
                aside=aside,
                timeout=timeout,
                background=background,
                background_grace=background_grace,
            )
        )

    @staticmethod
    def _guard(deco: Callable) -> Callable:
        def outer(func: Callable) -> Callable:
            return deco(_remember_adapter(func))

        return outer


__all__: List[str] = ["FunSV"]
