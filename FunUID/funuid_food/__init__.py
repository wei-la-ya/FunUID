"""FunUID 今天吃什么（移植自 chi-plugin）。"""

from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event

from ..utils.food import by_name, all_names, categories, random_dish

sv_food: SV = SV("FunUID 吃什么", pm=6, priority=5)

CATEGORY_WORDS = ("分类", "列表", "菜单")


@sv_food.on_fullmatch(("今天吃什么", "随机菜谱"))
async def food_random(bot: Bot, ev: Event) -> None:
    """随机推荐一道菜。"""
    await bot.send(await random_dish())


@sv_food.on_command("吃什么", block=True)
async def food_with_arg(bot: Bot, ev: Event) -> None:
    """``吃什么 分类`` / ``吃什么 肉菜`` / ``吃什么 宫保鸡丁``。"""
    arg = str(ev.text or "").strip()
    if not arg:
        await bot.send(await random_dish())
        return
    if arg in CATEGORY_WORDS:
        await bot.send(await categories())
        return
    if arg in ("全部", "全部菜名"):
        await bot.send(await all_names())
        return

    dishes_msg = await random_dish(arg)
    # 分类抽不到时 random_dish 会返回「没有这个分类」，此时按菜名查
    first = dishes_msg[0]
    if first.type == "text" and "没有" in str(first.data):
        await bot.send(await by_name(arg))
        return
    await bot.send(dishes_msg)
