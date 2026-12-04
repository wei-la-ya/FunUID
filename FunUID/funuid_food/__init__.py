"""FunUID 今天吃什么（移植自 chi-plugin）。"""

from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event

from ..utils.food import by_name, all_names, categories, random_dish, category_names
from ..utils.botfilter import FunSV

sv_food: SV = FunSV("FunUID 吃什么", pm=6, priority=5)

CATEGORY_WORDS = ("分类", "列表", "菜单")


@sv_food.on_fullmatch(("今天吃什么", "随机菜谱"))
async def food_random(bot: Bot, ev: Event) -> None:
    """随机推荐一道菜。"""
    await bot.send(await random_dish())


@sv_food.on_command("吃什么", block=True)
async def food_with_arg(bot: Bot, ev: Event) -> None:
    """``吃什么 分类`` / ``吃什么 肉菜``（按分类抽）/ ``吃什么 宫保鸡丁``（按菜名查）。

    参数先按**分类名**匹配，匹配不上才当菜名 —— 之前是先按分类抽、失败后再当菜名，
    但"没有这个分类"返回的是 markdown 提示，命令层拿 ``type == "text"`` 判断永远不成立，
    所以 ``#吃什么 牛排`` 一直只会回一句"没有这个分类"。
    """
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

    if arg in await category_names():
        await bot.send(await random_dish(arg))
        return

    await bot.send(await by_name(arg))
