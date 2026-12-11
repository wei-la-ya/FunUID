"""FunUID 商店命令：积分 / 功德都在这儿花。

| 命令 | 行为 |
| --- | --- |
| `#商店` | 看全部价目（积分价 / 功德价） |
| `#商店 材料` / `钥匙` / `券` / `道具` / `纪念` | 只看某一类 |
| `#购买 <商品> [数量] [功德]` | 买；默认用积分，带「功德」就用功德 |
| `#行囊` | 香、券、符、钥匙各有多少 |

**为什么购买命令叫「购买」不叫「买」**：``买鱼饵`` / ``买钥匙`` 是钓鱼模块里的
独立命令，``on_command`` 是前缀匹配，用「买」会把它们一起吃进来，造成一次下单买两份。
"""

import re

from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event

from ..utils.msg import btn, tip, cmd_text
from ..utils.shop import (
    my_bag,
    buy_item,
    shop_panel,
    shop_currency_of,
    normalize_category,
)
from ..utils.botfilter import FunSV
from ..utils.event_fields import gid

sv_shop: SV = FunSV("FunUID 商店", pm=6, priority=5)


@sv_shop.on_command(("商店", "杂货铺"))
async def funuid_shop(bot: Bot, ev: Event) -> None:
    """看价目；带分类就只看那一类。"""
    category = normalize_category(str(ev.text or ""))
    await bot.send(
        await shop_panel(str(ev.user_id), str(ev.bot_id), gid(ev), category)
    )


@sv_shop.on_command(("购买", "选购"))
async def funuid_buy(bot: Bot, ev: Event) -> None:
    """``#购买 3``（按编号买 1 个）/ ``#购买 3 5``（买 5 个）/ ``#购买 线香 2``。

    **编号优先**：开头是数字就当编号（图里最左边那个数字），后面的数字才是数量。
    这样最省事 —— 看一遍商店图，记个数字就能买。

    不用「买」当命令：``买鱼饵`` / ``买钥匙`` 是钓鱼模块的独立命令，
    ``on_command`` 走前缀匹配，用「买」会把它们连带触发，一次下单买两份。
    """
    raw = str(ev.text or "").strip()
    if not raw:
        await bot.send(
            tip(
                f"买什么？发 `{cmd_text('商店')}` 看价目图，然后按编号买：`{cmd_text('购买 3')}`。",
                [[btn("商店", "商店"), btn("回首页", "首页")]],
            )
        )
        return

    by_number = re.match(r"^(\d+)\s*(.*)$", raw)
    if by_number:
        keyword = by_number.group(1)
        tail = by_number.group(2)
        digits = "".join(ch for ch in tail if ch.isdigit())
        count = int(digits) if digits else 1
    else:
        digits = "".join(ch for ch in raw if ch.isdigit())
        count = int(digits) if digits else 1
        keyword = "".join(ch for ch in raw if not ch.isdigit())
        keyword = keyword.replace("功德", "").replace("积分", "").strip()
    currency = shop_currency_of(raw)

    await bot.send(
        await buy_item(
            str(ev.user_id),
            str(ev.bot_id),
            gid(ev),
            keyword,
            count,
            currency,
        )
    )


@sv_shop.on_fullmatch(("行囊", "我的行囊"), block=True)
async def funuid_bag(bot: Bot, ev: Event) -> None:
    """行囊速览：香、券、符、钥匙（``背包`` 已被仓库占用）。"""
    await bot.send(await my_bag(str(ev.user_id), str(ev.bot_id), gid(ev)))
