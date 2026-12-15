from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event

from ..utils.profiles import remember
from ..utils.botfilter import FunSV

sv_profile: SV = FunSV('FunUID 用户档案', pm=6, priority=99)

@sv_profile.on_message()
async def funuid_profile(bot: Bot, ev: Event) -> None:
    await remember(ev)
