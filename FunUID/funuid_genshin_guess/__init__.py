from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event

from ..utils.botfilter import FunSV
from ..utils.event_fields import gid, is_private, sender_name
from ..utils.genshin_guess import end, guess, start, help_view, stats_view

sv_genshin_guess: SV = FunSV('FunUID 猜原神', pm=6, priority=5)


@sv_genshin_guess.on_fullmatch('猜原神', block=True)
async def genshin_guess_start(bot: Bot, ev: Event) -> None:
    await bot.send(await start(bot, str(ev.bot_id), gid(ev), str(ev.user_id), sender_name(ev),
        group_chat=not is_private(ev)), at_sender=not is_private(ev))


@sv_genshin_guess.on_command('我猜原神是', block=True)
async def genshin_guess_answer(bot: Bot, ev: Event) -> None:
    await bot.send(await guess(bot, str(ev.user_id), sender_name(ev), str(ev.bot_id), gid(ev), str(ev.text or ''),
        group_chat=not is_private(ev)), at_sender=not is_private(ev))


@sv_genshin_guess.on_fullmatch('结束猜原神', block=True)
async def genshin_guess_end(bot: Bot, ev: Event) -> None:
    await bot.send(await end(str(ev.bot_id), gid(ev), str(ev.user_id), group_chat=not is_private(ev)),
        at_sender=not is_private(ev))


@sv_genshin_guess.on_fullmatch('猜原神帮助', block=True)
async def genshin_guess_help(bot: Bot, ev: Event) -> None:
    await bot.send(await help_view(str(ev.user_id), group_chat=not is_private(ev)), at_sender=not is_private(ev))


@sv_genshin_guess.on_fullmatch('猜原神战绩', block=True)
async def genshin_guess_stats(bot: Bot, ev: Event) -> None:
    await bot.send(await stats_view(str(ev.bot_id), str(ev.user_id), group_chat=not is_private(ev)),
        at_sender=not is_private(ev))
