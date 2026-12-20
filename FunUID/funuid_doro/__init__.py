from gsuid_core.bot import Bot
from gsuid_core.models import Event
from gsuid_core.sv import SV

from ..utils.botfilter import FunSV
from ..utils.doro import sync_doro, today_doro

sv_doro: SV = FunSV('FunUID Doro结局', pm=6, priority=5)
sv_doro_admin: SV = FunSV('FunUID Doro资源管理', pm=0, priority=5)


@sv_doro.on_fullmatch(('今日Doro结局', '今日doro结局', 'Doro结局', 'doro结局'), block=True)
async def doro_today(bot: Bot, ev: Event) -> None:
    await bot.send(await today_doro(str(ev.bot_id), str(ev.user_id)))


@sv_doro_admin.on_fullmatch(('同步Doro资源', '同步Doro图片'), block=True)
async def doro_sync(bot: Bot, ev: Event) -> None:
    if ev.user_pm != 0:
        await bot.send('只有主人可以同步 Doro 资源。')
        return
    await bot.send(await sync_doro())
