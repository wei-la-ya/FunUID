from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event

from ..utils.signin import sign_in, rank_total_view, rank_streak_view
from ..utils.botfilter import FunSV
from ..utils.rank_card import send_rank
from ..utils.event_fields import gid, is_private, sender_name

sv_sign: SV = FunSV('FunUID 签到', pm=6, priority=5)
@sv_sign.on_fullmatch(('签到', '打卡', '每日签到'), block=True)
async def funuid_sign(bot: Bot, ev: Event) -> None:
    msgs = await sign_in(str(ev.user_id), str(ev.bot_id), gid(ev), sender_name(ev))
    await bot.send(msgs, at_sender=not is_private(ev))
@sv_sign.on_fullmatch(('签到排行', '累计签到排行'), block=True)
async def sign_rank_total(bot: Bot, ev: Event) -> None:
    await send_rank(bot, await rank_total_view(str(ev.bot_id), str(ev.user_id)))
@sv_sign.on_fullmatch(('连续签到排行', '连签排行'), block=True)
async def sign_rank_streak(bot: Bot, ev: Event) -> None:
    await send_rank(bot, await rank_streak_view(str(ev.bot_id), str(ev.user_id)))
