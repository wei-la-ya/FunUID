"""FunUID 每日一题（代码输出选择题）——移植自 Yunzai example/daily-question.js。

| 命令 | 行为 |
| --- | --- |
| `#每日一题` / `#再来一题` | 出一题：JS/Python 代码 + A-D 四选项 |
| `#答A` ~ `#答D` | 作答（限时默认 120 秒） |

渲染为与排行榜同风格的纸感卡片（等宽字体保代码对齐），不依赖 puppeteer。
"""

from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event

from ..utils.msg import with_image
from ..utils.codequiz import start, answer
from ..utils.botfilter import FunSV

sv_quiz: SV = FunSV("FunUID 每日一题", pm=6, priority=5)


@sv_quiz.on_fullmatch(("每日一题", "再来一题"), block=True)
async def dailyquiz_start(bot: Bot, ev: Event) -> None:
    """出一题代码输出选择题。"""
    img, msgs = await start(str(ev.bot_id), str(ev.user_id))
    await bot.send(with_image(img, msgs))


@sv_quiz.on_regex(r"^答([A-Da-d])$", block=True)
async def dailyquiz_answer(bot: Bot, ev: Event) -> None:
    """作答：#答A ~ #答D。"""
    letter = (ev.regex_group[0] if ev.regex_group else ev.text).upper()
    img, msgs = await answer(str(ev.bot_id), str(ev.user_id), letter)
    await bot.send(with_image(img, msgs))
