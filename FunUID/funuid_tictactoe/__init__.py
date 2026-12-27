from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event

from ..utils.botfilter import FunSV
from ..utils.tictactoe import play
from ..utils.event_fields import gid, is_private

sv_tictactoe: SV = FunSV('FunUID 井字棋', pm=6, priority=5)
@sv_tictactoe.on_command('井字棋', block=True)
async def tictactoe(bot: Bot, ev: Event) -> None:
    messages, at_sender = await play(bot, str(ev.bot_id), str(ev.user_id), str(ev.text or ''),
        group_chat=not is_private(ev), group_id=gid(ev))
    await bot.send(messages, at_sender=at_sender)
