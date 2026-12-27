from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event

from ..utils.rps import play
from ..utils.botfilter import FunSV
from ..utils.event_fields import gid, is_private

sv_rps: SV = FunSV('FunUID 猜拳', pm=6, priority=5)
@sv_rps.on_command(('猜拳', '石头剪刀布'), block=True)
async def rps(bot: Bot, ev: Event) -> None:
    await bot.send(await play(str(ev.bot_id), str(ev.user_id), gid(ev), str(ev.text or ''), group_chat=not is_private(ev
        )), at_sender=not is_private(ev))
