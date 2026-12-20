from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event

from ..utils.soup import ask, guess, hint, reveal, start
from ..utils.botfilter import FunSV
from ..utils.event_fields import gid, is_private

sv_soup: SV = FunSV('FunUID 海龟汤', pm=6, priority=5)
@sv_soup.on_fullmatch(('海龟汤', '开始海龟汤'), block=True)
async def soup_start(bot: Bot, ev: Event) -> None:
    await bot.send(await start(bot, str(ev.bot_id), str(ev.user_id), gid(ev), is_private(ev)))
@sv_soup.on_command('问汤', block=True)
async def soup_ask(bot: Bot, ev: Event) -> None:
    await bot.send(await ask(str(ev.bot_id), str(ev.user_id), gid(ev), str(ev.text or '')))
@sv_soup.on_command('猜汤底', block=True)
async def soup_guess(bot: Bot, ev: Event) -> None:
    await bot.send(await guess(str(ev.bot_id), str(ev.user_id), gid(ev), str(ev.text or '')))
@sv_soup.on_fullmatch(('海龟汤提示', '汤面提示'), block=True)
async def soup_hint(bot: Bot, ev: Event) -> None:
    await bot.send(await hint(str(ev.bot_id), str(ev.user_id), gid(ev)))
@sv_soup.on_command('揭晓海龟汤', block=True)
async def soup_reveal(bot: Bot, ev: Event) -> None:
    await bot.send(await reveal(str(ev.bot_id), str(ev.user_id), gid(ev), str(ev.text or '').strip()))
@sv_soup.on_fullmatch(('揭晓汤底', '结束海龟汤'), block=True)
async def soup_reveal_alias(bot: Bot, ev: Event) -> None:
    await bot.send(await reveal(str(ev.bot_id), str(ev.user_id), gid(ev)))
