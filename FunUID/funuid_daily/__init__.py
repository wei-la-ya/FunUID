from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event

from ..utils.playstat import track
from ..utils.botfilter import FunSV
from ..utils.dailycode import daily_password

sv_daily: SV = FunSV('FunUID 每日密码', pm=6, priority=5)
@sv_daily.on_fullmatch(('每日密码', '三角洲每日密码', '行动门密码', 'sjz密码'))
async def daily_code(bot: Bot, ev: Event) -> None:
    await track('每日密码', str(ev.bot_id))
    await bot.send(await daily_password())
