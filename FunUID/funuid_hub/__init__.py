from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event

from ..utils.hub import home, wallet, event_panel
from ..utils.points import my_points, rank_view
from ..utils.playstat import play_stat_panel
from ..utils.botfilter import FunSV
from ..utils.msg import btn, panel, cmd_text
from ..utils.rank_card import send_rank
from ..utils.event_fields import gid, is_private, sender_name

sv_hub: SV = FunSV('FunUID 主页', pm=6, priority=5)
sv_hub_admin: SV = FunSV('FunUID 统计', pm=0, priority=5)
@sv_hub.on_fullmatch(('首页', '娱乐', '我的进度'), block=True)
async def hub_home(bot: Bot, ev: Event) -> None:
    await bot.send(await home(str(ev.user_id), str(ev.bot_id), gid(ev)))
@sv_hub.on_fullmatch(('世界事件', '当前事件', '事件'))
async def hub_event(bot: Bot, ev: Event) -> None:
    await bot.send(await event_panel())
@sv_hub.on_fullmatch('钱包')
async def hub_wallet(bot: Bot, ev: Event) -> None:
    await bot.send(await wallet(str(ev.user_id), str(ev.bot_id), gid(ev)))
@sv_hub.on_fullmatch(('积分榜', '积分排行'), block=True)
async def hub_point_rank(bot: Bot, ev: Event) -> None:
    await send_rank(bot, await rank_view(str(ev.bot_id), str(ev.user_id), nickname=sender_name(ev)))
@sv_hub.on_fullmatch(('本群积分榜', '本群积分排行'), block=True)
async def hub_point_rank_group(bot: Bot, ev: Event) -> None:
    if is_private(ev):
        await bot.send(panel(f"私聊没有本群排行，发 `{cmd_text('积分榜')}` 看全服榜。", [[btn('全服积分榜', '积分榜'),
            btn('我的积分', '我的积分')]]))
        return
    await send_rank(bot, await rank_view(str(ev.bot_id), str(ev.user_id), group_id=gid(ev), nickname=sender_name(ev)))
@sv_hub.on_fullmatch(('我的积分', '查积分'), block=True)
async def hub_my_points(bot: Bot, ev: Event) -> None:
    await bot.send(await my_points(str(ev.user_id), str(ev.bot_id), gid(ev), sender_name(ev)))
@sv_hub_admin.on_fullmatch(('功能统计', '游玩统计'), block=True)
async def hub_play_stat(bot: Bot, ev: Event) -> None:
    await bot.send(await play_stat_panel(str(ev.bot_id)))
