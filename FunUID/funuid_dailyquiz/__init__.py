from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event

from ..utils.msg import with_image
from ..utils.codequiz import start, answer, start_formula
from ..utils.botfilter import FunSV

sv_quiz: SV = FunSV('FunUID 每日一题', pm=6, priority=5)
@sv_quiz.on_fullmatch(('每日一题', '再来一题'), block=True)
async def dailyquiz_start(bot: Bot, ev: Event) -> None:
    img, msgs = await start(str(ev.bot_id), str(ev.user_id))
    await bot.send(with_image(img, msgs))
@sv_quiz.on_fullmatch(('每日一题公式', '公式题'), block=True)
async def dailyquiz_formula_start(bot: Bot, ev: Event) -> None:
    img, msgs = await start_formula(str(ev.bot_id), str(ev.user_id))
    await bot.send(with_image(img, msgs))
@sv_quiz.on_regex('^答([A-Da-d])$', block=True)
async def dailyquiz_answer(bot: Bot, ev: Event) -> None:
    letter = (ev.regex_group[0] if ev.regex_group else ev.text).upper()
    img, msgs = await answer(str(ev.bot_id), str(ev.user_id), letter)
    await bot.send(with_image(img, msgs))
