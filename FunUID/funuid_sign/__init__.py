"""FunUID 每日签到命令。

| 命令 | 行为 |
| --- | --- |
| `#签到` / `#打卡` | 每天一次，+5 积分；连签 10/20/30 天有额外奖励 |
| `#签到排行` | 累计签到天数全服榜（出图） |
| `#连续签到排行` | 当前连续签到天数全服榜（出图） |
"""

from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event

from ..utils.signin import sign_in, rank_total_view, rank_streak_view
from ..utils.botfilter import FunSV
from ..utils.rank_card import send_rank
from ..utils.event_fields import gid, sender_name

sv_sign: SV = FunSV("FunUID 签到", pm=6, priority=5)


@sv_sign.on_fullmatch(("签到", "打卡", "每日签到"), block=True)
async def funuid_sign(bot: Bot, ev: Event) -> None:
    """签到：一天一次，连签有额外奖励。"""
    await bot.send(
        await sign_in(
            str(ev.user_id),
            str(ev.bot_id),
            gid(ev),
            sender_name(ev),
        )
    )


@sv_sign.on_fullmatch(("签到排行", "累计签到排行"), block=True)
async def sign_rank_total(bot: Bot, ev: Event) -> None:
    """累计签到榜：全服 Top 50，图下带「你的排名」。"""
    await send_rank(bot, await rank_total_view(str(ev.bot_id), str(ev.user_id)))


@sv_sign.on_fullmatch(("连续签到排行", "连签排行"), block=True)
async def sign_rank_streak(bot: Bot, ev: Event) -> None:
    """连续签到榜：当前连续天数全服 Top 50。"""
    await send_rank(bot, await rank_streak_view(str(ev.bot_id), str(ev.user_id)))
