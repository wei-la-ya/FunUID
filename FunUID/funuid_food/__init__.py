from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event

from ..utils.food import by_name, all_names, categories, random_dish, category_names
from ..utils.playstat import track
from ..utils.botfilter import FunSV

sv_food: SV = FunSV('FunUID 吃什么', pm=6, priority=5)
CATEGORY_WORDS = ('分类', '列表', '菜单')
@sv_food.on_fullmatch(('今天吃什么', '随机菜谱'))
async def food_random(bot: Bot, ev: Event) -> None:
    await track('今天吃什么', str(ev.bot_id))
    await bot.send(await random_dish())
@sv_food.on_command('吃什么', block=True)
async def food_with_arg(bot: Bot, ev: Event) -> None:
    arg = str(ev.text or '').strip()
    if not arg:
        await track('今天吃什么', str(ev.bot_id))
        await bot.send(await random_dish())
        return
    if arg in CATEGORY_WORDS:
        await bot.send(await categories())
        return
    if arg in ('全部', '全部菜名'):
        await bot.send(await all_names())
        return
    if arg in await category_names():
        await track('今天吃什么', str(ev.bot_id))
        await bot.send(await random_dish(arg))
        return
    await track('今天吃什么', str(ev.bot_id))
    await bot.send(await by_name(arg))
