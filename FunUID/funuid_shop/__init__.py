import re

from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event

from ..utils.msg import btn, tip, cmd_text
from ..utils.shop import my_bag, buy_item, shop_panel, shop_currency_of, normalize_category
from ..utils.botfilter import FunSV
from ..utils.event_fields import gid

sv_shop: SV = FunSV('FunUID 商店', pm=6, priority=5)
@sv_shop.on_command(('商店', '杂货铺'))
async def funuid_shop(bot: Bot, ev: Event) -> None:
    category = normalize_category(str(ev.text or ''))
    await bot.send(await shop_panel(str(ev.user_id), str(ev.bot_id), gid(ev), category))
@sv_shop.on_command(('购买', '选购'))
async def funuid_buy(bot: Bot, ev: Event) -> None:
    raw = str(ev.text or '').strip()
    if not raw:
        await bot.send(tip(f"买什么？发 `{cmd_text('商店')}` 看价目图，然后按编号买：`{cmd_text('购买 3')}`。", [[btn(
            '商店', '商店'), btn('回首页', '首页')]]))
        return
    by_number = re.match('^(\\d+)\\s*(.*)$', raw)
    if by_number:
        keyword = by_number.group(1)[:18]
        tail = by_number.group(2)
        digits = ''.join((ch for ch in tail if ch.isascii() and ch.isdigit()))[:9]
        count = int(digits) if digits else 1
    else:
        digits = ''.join((ch for ch in raw if ch.isascii() and ch.isdigit()))[:9]
        count = int(digits) if digits else 1
        keyword = ''.join((ch for ch in raw if not (ch.isascii() and ch.isdigit())))
        keyword = keyword.replace('功德', '').replace('积分', '').strip()
    currency = shop_currency_of(raw)
    await bot.send(await buy_item(str(ev.user_id), str(ev.bot_id), gid(ev), keyword, count, currency))
@sv_shop.on_fullmatch(('行囊', '我的行囊'), block=True)
async def funuid_bag(bot: Bot, ev: Event) -> None:
    await bot.send(await my_bag(str(ev.user_id), str(ev.bot_id), gid(ev)))
