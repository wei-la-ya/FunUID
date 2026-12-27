from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event

from ..utils.msg import btn, panel, cmd_text
from ..utils.idiom import end, hint, join, start, rank_view
from ..utils.botfilter import FunSV
from ..utils.rank_card import send_rank
from ..utils.event_fields import gid, is_private, sender_name

sv_idiom: SV = FunSV('FunUID 成语接龙', pm=6, priority=5)
@sv_idiom.on_fullmatch(('成语接龙', '开始接龙'), block=True)
async def idiom_start(bot: Bot, ev: Event) -> None:
    await bot.send(await start(bot, str(ev.bot_id), gid(ev), str(ev.user_id), sender_name(ev), group_chat=not
        is_private(ev)), at_sender=not is_private(ev))
@sv_idiom.on_command('接龙', block=True)
async def idiom_join(bot: Bot, ev: Event) -> None:
    await bot.send(await join(str(ev.user_id), sender_name(ev), str(ev.bot_id), gid(ev), str(ev.text or ''), group_chat=
        not is_private(ev)), at_sender=not is_private(ev))
@sv_idiom.on_fullmatch(('接龙提示',), block=True)
async def idiom_hint(bot: Bot, ev: Event) -> None:
    await bot.send(await hint(str(ev.bot_id), gid(ev), str(ev.user_id), group_chat=not is_private(ev)), at_sender=not
        is_private(ev))
@sv_idiom.on_fullmatch(('结束接龙', '结束成语接龙'), block=True)
async def idiom_end(bot: Bot, ev: Event) -> None:
    await bot.send(await end(str(ev.bot_id), gid(ev), str(ev.user_id), group_chat=not is_private(ev)), at_sender=not
        is_private(ev))
@sv_idiom.on_fullmatch(('成语接龙排行', '成语接龙排行榜'), block=True)
async def idiom_rank(bot: Bot, ev: Event) -> None:
    await send_rank(bot, await rank_view(str(ev.bot_id), str(ev.user_id), nickname=sender_name(ev)))
@sv_idiom.on_fullmatch(('本群成语接龙排行', '本群成语接龙排行榜'), block=True)
async def idiom_rank_group(bot: Bot, ev: Event) -> None:
    if is_private(ev):
        await bot.send(panel(f"私聊没有本群排行，发 `{cmd_text('成语接龙排行')}` 看全服榜。", [[btn('全服排行',
            '成语接龙排行'), btn('成语接龙', '成语接龙')]]))
        return
    await send_rank(bot, await rank_view(str(ev.bot_id), str(ev.user_id), gid(ev), sender_name(ev)))
