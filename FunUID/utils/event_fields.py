"""FunUID 的 Event 取值适配层。

为什么需要这一层：
GsCore 的 ``Event`` 是 msgspec Struct，字段是**固定**的；**用户名不在 Event 上**，
只存在于 ``ev.sender`` 这个 ``Dict[str, Any]`` 里。而不同适配器给的键不一样：

- 群聊：常见 ``card``（群名片）+ ``nickname``
- 私聊：可能只有 ``nickname``
- 个别平台 / 特殊场景：两者都没有，甚至是空 dict

所以「取昵称」这件事必须做兼容，且要覆盖五种异常输入：
sender 不是 dict、键缺失、值是 None、值不是 str、值是空白串。

业务代码一律走这里，不要直接摸 ``ev.sender``，
否则漏一个分支就是 AttributeError / KeyError。
"""

from typing import Final

from gsuid_core.models import Event

from .namefilter import mask_name

# 取昵称的候选键，按优先级：群名片 > 昵称
_NAME_KEYS: Final[tuple[str, ...]] = ("card", "nickname")


_GROUP_NAME_KEYS: Final[tuple[str, ...]] = ("group_name", "group")


def group_name(ev: Event) -> str:
    """从 ``ev.sender`` 取群名，取不到返回空串。

    目前只有部分适配器会上报（QQBot 走 ``/v2/groups/{openid}/info`` 补的
    ``group_name``），所以调用方一律当「可能为空」处理，不要拿它做条件分支。
    """
    sender = ev.sender
    if not isinstance(sender, dict):
        return ""
    for key in _GROUP_NAME_KEYS:
        value = sender.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def sender_name(ev: Event) -> str:
    """从 ``ev.sender`` 取显示名，取不到返回空串（不抛异常）。

    :param ev: 框架事件对象
    :return: 去掉首尾空白后的昵称；任何异常输入都回落到 ``""``
    """
    sender = ev.sender
    if not isinstance(sender, dict):
        return ""

    for key in _NAME_KEYS:
        if key not in sender:
            continue
        value = sender[key]
        if not isinstance(value, str):
            continue
        name = value.strip()
        if name:
            # 昵称里的违禁词一律屏蔽，文案与榜单都不出现
            return mask_name(name)

    return ""


def gid(ev: Event) -> str:
    """群号；私聊/频道取不到时返回空串。

    直接用 ``str(ev.group_id)`` 会把 ``None`` 变成字符串 ``"None"``，
    私聊数据就全被记到一个叫 None 的伪群里去了。
    """
    return str(ev.group_id) if ev.group_id else ""


def is_private(ev: Event) -> bool:
    """是否私聊。私聊只有一个人，格子类玩法不再校验「是不是本人点的」。"""
    return str(ev.user_type or "") == "direct"


def short_uid(user_id: str, prefix: str = "用户") -> str:
    """没有昵称时用 ID 尾号区分人。

    :param user_id: 平台用户 ID
    :param prefix: 前缀，抢答用「选手」、木鱼用「施主」
    :return: 形如 ``用户1234``；ID 为空时只返回前缀
    """
    uid = str(user_id) if user_id is not None else ""
    return f"{prefix}{uid[-4:]}" if uid else prefix


def sender_avatar(ev: Event) -> str:
    """从 ``ev.sender`` 取头像 URL，取不到返回空串。

    对应原版 ``safeImageUrl``：**只接受 http(s)**，其余一律当没有。
    GsCore 的 ``get_qq_avatar(avatar_url=...)`` 对空串/坏 URL 会自己回落，
    所以这里返回空串是安全的。
    """
    sender = ev.sender
    if not isinstance(sender, dict):
        return ""
    if "avatar" not in sender:
        return ""
    value = sender["avatar"]
    if not isinstance(value, str):
        return ""
    url = value.strip()
    if url.startswith(("http://", "https://")):
        return url
    return ""
