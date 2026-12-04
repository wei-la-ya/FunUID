"""FunUID 每日签到命令。

| 命令 | 行为 |
| --- | --- |
| `#签到` / `#打卡` | 每天一次，+5 积分；连签 10/20/30 天有额外奖励 |
"""

from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event

from ..utils.signin import sign_in
from ..utils.botfilter import FunSV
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
