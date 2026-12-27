from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event

from ..utils.chiral import start, answer
from ..utils.botfilter import FunSV
from ..utils.event_fields import gid, is_private

sv_chiral: SV = FunSV('FunUID 手性碳', pm=6, priority=5)
@sv_chiral.on_fullmatch(('手性碳', '手性碳挑战', '手性碳出题'), block=True)
async def chiral_start(bot: Bot, ev: Event) -> None:
    messages, at_sender = await start(bot, str(ev.bot_id), gid(ev), str(ev.user_id))
    await bot.send(messages, at_sender=at_sender)
@sv_chiral.on_command(('手性碳答', '手性碳回答'), block=True)
async def chiral_answer(bot: Bot, ev: Event) -> None:
    await bot.send(await answer(bot, str(ev.bot_id), gid(ev), str(ev.user_id), ev.text), at_sender=not is_private(ev))
