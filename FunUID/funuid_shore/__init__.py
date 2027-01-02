from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event

from ..utils.msg import btn as btn, panel as panel, with_image
from ..utils.shore import click, start, stats, rank_view
from ..utils.adapter import can_buttons, button_only_tip
from ..utils.botfilter import FunSV
from ..utils.rank_card import send_rank
from ..utils.event_fields import gid, is_private, sender_name

sv_shore: SV = FunSV('FunUID 找守岸人', pm=6, priority=5)
@sv_shore.on_fullmatch(('找守岸人', '守岸人'), block=True)
async def shore_start(bot: Bot, ev: Event) -> None:
    if not can_buttons(str(ev.bot_id)):
        await bot.send(button_only_tip())
        return
    messages = await start(bot, str(ev.user_id), sender_name(ev), str(ev.bot_id), gid(ev), group_chat=not is_private(ev)
        )
    if messages:
        await bot.send(messages)
@sv_shore.on_regex('^#?sk\\|([0-9a-f]+)\\|([0-9a-f]+)\\|(.+)$', block=True)
async def shore_click(bot: Bot, ev: Event) -> None:
    if len(ev.regex_group) < 3:
        return
    sid = str(ev.regex_group[0] or '')
    nonce = str(ev.regex_group[1] or '')
    name = str(ev.regex_group[2] or '').strip()
    if not sid or not nonce or not name:
        return
    image, messages = await click(sid, nonce, name, str(ev.user_id), str(ev.bot_id), enforce_owner=not is_private(ev),
        group_id=gid(ev))
    if image is not None or messages:
        await bot.send(with_image(image, messages or []), at_sender=not is_private(ev))
@sv_shore.on_fullmatch(('守岸人战绩', '找守岸人战绩'), block=True)
async def shore_stats(bot: Bot, ev: Event) -> None:
    await bot.send(await stats(str(ev.user_id), str(ev.bot_id), sender_name(ev)), at_sender=not is_private(ev))
@sv_shore.on_fullmatch(('守岸人排行', '守岸人排行榜', '守岸人榜', '找守岸人排行'), block=True)
async def shore_rank(bot: Bot, ev: Event) -> None:
    await send_rank(bot, await rank_view(str(ev.bot_id), str(ev.user_id), sender_name(ev)))
