"""用户档案缓存：把适配器上报的头像 **URL** 与昵称记进 ``FunUserProfile``。

为什么只存 URL、不存图片文件：

- 榜单固定展示前 50 名，但任何用户都可能随时查榜；如果渲染时才去猜头像号，
  一次查询就是 50 个 HTTP 请求，openid 这类非 QQ 号还必然失败。
- 但把图片落盘也不合适：几万个用户的头像会把 ``data/`` 撑爆。
  所以**只缓存 URL**（几十字节一行），渲染时再按 URL 拉图
  （core 的 sget 自带磁盘缓存，插件内不做进程内图片缓存）。

写入节流：内存里记一份「上次落库的值」，没变就整条跳过。
"""

from typing import Dict, Tuple

from gsuid_core.models import Event

from ..utils.database.models import FunUserProfile
from ..utils.event_fields import gid, sender_name, sender_avatar

# f"{bot_id}:{user_id}" -> 上次落库的 (avatar_url, nickname)
_SEEN: Dict[str, Tuple[str, str]] = {}


async def remember(ev: Event) -> None:
    """记下这条消息发送者的头像 URL 与昵称（无变化时不写库）。"""
    user_id = str(ev.user_id or "")
    bot_id = str(ev.bot_id or "")
    if not user_id or not bot_id:
        return

    url = sender_avatar(ev)
    name = sender_name(ev)
    if not url and not name:
        return

    key = f"{bot_id}:{user_id}"
    if _SEEN.get(key) == (url, name):
        return

    await FunUserProfile.touch(
        user_id, bot_id, gid(ev), name, url
    )

    _SEEN[key] = (url, name)
    if len(_SEEN) > 5000:
        _SEEN.clear()


async def profile_map(bot_id: str, user_ids: list[str]) -> Dict[str, Tuple[str, str]]:
    """批量取 ``{user_id: (avatar_url, nickname)}``，渲染榜单用。"""
    return await FunUserProfile.profile_map(bot_id, user_ids)
