from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event

from ..utils.msg import btn, panel, cmd_text
from ..utils.mine import flag, play, rank_view
from ..utils.botfilter import FunSV
from ..utils.rank_card import send_rank
from ..utils.event_fields import gid, is_private, sender_name

sv_mine: SV = FunSV('FunUID 扫雷', pm=6, priority=5)
@sv_mine.on_command('扫雷', block=True)
async def mine(bot: Bot, ev: Event) -> None:
    await play(bot, str(ev.bot_id), str(ev.user_id), str(ev.text or ''), group_chat=not is_private(ev), nickname=
        sender_name(ev), group_id=gid(ev))
@sv_mine.on_command('标旗', block=True)
async def mine_flag(bot: Bot, ev: Event) -> None:
    await flag(bot, str(ev.bot_id), str(ev.user_id), str(ev.text or ''), group_chat=not is_private(ev),
        group_id=gid(ev))
@sv_mine.on_fullmatch(('扫雷排行', '扫雷排行榜'), block=True)
async def mine_rank(bot: Bot, ev: Event) -> None:
    await send_rank(bot, await rank_view(str(ev.bot_id), str(ev.user_id)))
@sv_mine.on_fullmatch(('本群扫雷排行',), block=True)
async def mine_rank_group(bot: Bot, ev: Event) -> None:
    if is_private(ev):
        await bot.send(panel(f"私聊没有本群排行，发 `{cmd_text('扫雷排行')}` 看全服榜。", [[btn('全服排行', '扫雷排行'),
            btn('扫雷开局', '扫雷')]]))
        return
    await send_rank(bot, await rank_view(str(ev.bot_id), str(ev.user_id), gid(ev)))
