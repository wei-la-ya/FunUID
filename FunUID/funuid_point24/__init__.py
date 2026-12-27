from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event

from ..utils.msg import btn, panel, cmd_text
from ..utils.point24 import answer, new_round, rank_view
from ..utils.botfilter import FunSV
from ..utils.rank_card import send_rank
from ..utils.event_fields import gid, is_private, sender_name

sv_point24: SV = FunSV('FunUID 24点', pm=6, priority=5)
@sv_point24.on_fullmatch(('24点', '24点出题'), block=True)
async def point24_new(bot: Bot, ev: Event) -> None:
    msgs = await new_round(bot, str(ev.bot_id), gid(ev), user_id=str(ev.user_id), group_chat=not is_private(ev))
    await bot.send(msgs, at_sender=not is_private(ev))
@sv_point24.on_command('24点答', block=True)
async def point24_answer(bot: Bot, ev: Event) -> None:
    messages = await answer(bot, str(ev.user_id), sender_name(ev), str(ev.bot_id), gid(ev), ev.text, group_chat=not
        is_private(ev))
    if messages:
        await bot.send(messages, at_sender=not is_private(ev))
@sv_point24.on_fullmatch(('24点排行', '24点排行榜'), block=True)
async def point24_rank(bot: Bot, ev: Event) -> None:
    await send_rank(bot, await rank_view(str(ev.bot_id), str(ev.user_id)))
@sv_point24.on_fullmatch(('本群24点排行',), block=True)
async def point24_rank_group(bot: Bot, ev: Event) -> None:
    if is_private(ev):
        await bot.send(panel(f"私聊没有本群排行，发 `{cmd_text('24点排行')}` 看全服榜。", [[btn('全服排行', '24点排行'),
            btn('24点', '24点')]]))
        return
    await send_rank(bot, await rank_view(str(ev.bot_id), str(ev.user_id), gid(ev)))
