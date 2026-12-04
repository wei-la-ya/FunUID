"""FunUID 用户档案钩子：任何消息都顺手缓存发送者的头像 URL 与昵称。

机制与之前一致（``profiles.remember`` 内部去重）：

- 内存里记「上次落库的 (url, nickname)」，**没变化就整条跳过**，不会每条消息都写库；
- 头像 URL 换了才更新那一行；
- 写库失败只打 debug 日志，不影响正常回复。

有了这条钩子，所有玩法（钓鱼 / 木鱼 / 签到 / 榜单 / 谐音梗…）里的用户都会被缓存，
榜单出图时直接按 URL 取头像，不用再靠 QQ 号去猜。
"""

from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event

from ..utils.profiles import remember
from ..utils.botfilter import FunSV

# 优先级放最低：不参与命令匹配，只做旁路记录
sv_profile: SV = FunSV("FunUID 用户档案", pm=6, priority=99)


@sv_profile.on_message()
async def funuid_profile(bot: Bot, ev: Event) -> None:
    """每条消息记一次头像 URL / 昵称（内部去重）。"""
    await remember(ev)
