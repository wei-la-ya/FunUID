from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event

from ..utils.msg import btn, tip, panel, cmd_text
from ..utils.g2048 import play, rank_view
from ..utils.adapter import is_rich, button_only_tip
from ..utils.botfilter import FunSV
from ..utils.rank_card import send_rank
from ..utils.event_fields import gid, is_private, sender_name

sv_g2048: SV = FunSV('FunUID 2048', pm=6, priority=5)

@sv_g2048.on_command('2048', block=True)
async def g2048(bot: Bot, ev: Event) -> None:
    if not is_private(ev):
        await bot.send(tip('2048 群聊使用过于刷屏，请私聊使用。', [[btn('回首页', '首页')]]))
        return
    if not is_rich(str(ev.bot_id)):
        await bot.send(button_only_tip())
        return
    await play(bot, str(ev.bot_id), str(ev.user_id), str(ev.text or ''), group_chat=not is_private(ev), group_id=gid(ev
        ), nickname=sender_name(ev))

@sv_g2048.on_fullmatch(('2048排行', '2048排行榜'), block=True)
async def g2048_rank(bot: Bot, ev: Event) -> None:
    await send_rank(bot, await rank_view(str(ev.bot_id), str(ev.user_id)))

@sv_g2048.on_fullmatch(('本群2048排行',), block=True)
async def g2048_rank_group(bot: Bot, ev: Event) -> None:
    if is_private(ev):
        await bot.send(panel(f"私聊没有本群排行，发 `{cmd_text('2048排行')}` 看全服榜。", [[btn('全服排行', '2048排行'),
            btn('开始游戏', '2048')]]))
        return
    await send_rank(bot, await rank_view(str(ev.bot_id), str(ev.user_id), gid(ev)))
