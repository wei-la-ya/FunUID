"""FunUID 系统主页：把五个玩法串成一屏。"""

from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event

from ..utils.hub import home, wallet, event_panel
from ..utils.points import my_points, rank_view
from ..utils.botfilter import FunSV
from ..utils.rank_card import send_rank
from ..utils.event_fields import gid, sender_name

sv_hub: SV = FunSV("FunUID 主页", pm=6, priority=5)


@sv_hub.on_fullmatch(("首页", "娱乐", "我的进度"), block=True)
async def hub_home(bot: Bot, ev: Event) -> None:
    """系统主页：一屏看完所有进度。

    命令用「首页」而不是「钓鱼首页」：``#钓鱼`` 走的 on_fullmatch 更严格，
    但为免用户混淆，主页与钓鱼面板用完全不同的词。
    """
    await bot.send(await home(str(ev.user_id), str(ev.bot_id), gid(ev)))


@sv_hub.on_fullmatch(("世界事件", "当前事件", "事件"))
async def hub_event(bot: Bot, ev: Event) -> None:
    """看当前世界事件、剩余时间与下一场预告。"""
    await bot.send(await event_panel())


@sv_hub.on_fullmatch("钱包")
async def hub_wallet(bot: Bot, ev: Event) -> None:
    """我的进度（主页同款）。"""
    await bot.send(await wallet(str(ev.user_id), str(ev.bot_id), gid(ev)))


@sv_hub.on_fullmatch(("积分榜", "积分排行"), block=True)
async def hub_point_rank(bot: Bot, ev: Event) -> None:
    """全服积分榜（出图 + 图下「你的排名」）。"""
    await send_rank(
        bot,
        await rank_view(
            str(ev.bot_id),
            str(ev.user_id),
            nickname=sender_name(ev),
        ),
    )


@sv_hub.on_fullmatch(("本群积分榜", "本群积分排行"), block=True)
async def hub_point_rank_group(bot: Bot, ev: Event) -> None:
    """本群积分榜（出图）。"""
    await send_rank(
        bot,
        await rank_view(
            str(ev.bot_id),
            str(ev.user_id),
            group_id=gid(ev),
            nickname=sender_name(ev),
        ),
    )


@sv_hub.on_fullmatch(("我的积分", "查积分"), block=True)
async def hub_my_points(bot: Bot, ev: Event) -> None:
    """我的积分与称号。"""
    await bot.send(
        await my_points(
            str(ev.user_id), str(ev.bot_id), gid(ev), sender_name(ev)
        )
    )
