from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event

from ..utils.msg import with_image
from ..utils.codequiz import start, answer, start_formula
from ..utils.botfilter import FunSV
from ..utils.event_fields import gid, is_private

sv_quiz: SV = FunSV('FunUID 每日一题', pm=6, priority=5)
@sv_quiz.on_fullmatch(('每日一题', '再来一题'), block=True)
async def dailyquiz_start(bot: Bot, ev: Event) -> None:
    img, msgs = await start(str(ev.bot_id), str(ev.user_id), group_id=gid(ev))
    await bot.send(with_image(img, msgs), at_sender=not is_private(ev))
@sv_quiz.on_fullmatch(('每日一题公式', '公式题'), block=True)
async def dailyquiz_formula_start(bot: Bot, ev: Event) -> None:
    img, msgs = await start_formula(str(ev.bot_id), str(ev.user_id), group_id=gid(ev))
    await bot.send(with_image(img, msgs), at_sender=not is_private(ev))
@sv_quiz.on_regex('^答([A-Da-d])(?:\\s+(\\d+))?$', block=True)
async def dailyquiz_answer(bot: Bot, ev: Event) -> None:
    groups = ev.regex_group or ()
    letter = str(groups[0] if groups else ev.text).upper()
    rid = int(groups[1]) if len(groups) > 1 and groups[1] else None
    img, msgs = await answer(str(ev.bot_id), str(ev.user_id), letter, rid, group_id=gid(ev))
    await bot.send(with_image(img, msgs), at_sender=not is_private(ev))
