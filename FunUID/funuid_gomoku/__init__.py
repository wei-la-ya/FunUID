from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event

from ..utils.gomoku import play
from ..utils.botfilter import FunSV
from ..utils.event_fields import gid, is_private

sv_gomoku: SV = FunSV('FunUID 五子棋', pm=6, priority=5)
@sv_gomoku.on_command('五子棋', block=True)
async def gomoku(bot: Bot, ev: Event) -> None:
    await play(bot, str(ev.bot_id), str(ev.user_id), str(ev.text or ''), group_chat=not is_private(ev),
        group_id=gid(ev))
