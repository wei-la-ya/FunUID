import random
import asyncio
from typing import Dict, List, Tuple, Optional, Sequence
from dataclasses import dataclass

from gsuid_core.logger import logger
from gsuid_core.models import Message

from ..utils.msg import hr, btn, tip, panel, cmd_text, with_image
from ..utils.data import ROD_TIERS, BAIT_TIERS, CHEST_TIERS, INCENSE_TIERS, tier_of, key_item, ticket_item
from ..utils.logic import num, today_key
from ..funuid_config import cfg_int, cfg_bool, cfg_float
from ..utils.bag_card import bag_card, entries_of
from ..utils.playstat import track
from ..utils.list_card import Cell, grid_card
from ..utils.database.models import FunItem, FunMerit, FunPoint, FunKeybox, FunFishStat

_BUY_LOCKS: Dict[Tuple[str, str], asyncio.Lock] = {}
CATEGORY_ORDER: Sequence[str] = ('材料', '鱼竿', '钥匙', '抛竿券', '道具', '纪念')

@dataclass(frozen=True)
class ShopItem:
    key: str
    name: str
    emoji: str
    category: str
    desc: str
    base_point: int = 0
    kind: str = 'item'
    item: str = ''
    count: int = 1
    hold_cap: int = 0
    need_owned: int = 0
    merit_gain: int = 0
    merit_only: bool = False
    price_tier: str = ''
    price_kind: str = 'base'
def _merit_ratio() -> float:
    point_anchor = max(1, cfg_int('key_price_point'))
    merit_anchor = max(1, cfg_int('key_price_merit'))
    return merit_anchor / point_anchor
def merit_price(points: int) -> int:
    return max(1, int(round(points * _merit_ratio())))
def price_point_of(item: ShopItem) -> int:
    if item.price_kind == 'key':
        return max(1, tier_of(item.price_tier).price)
    if item.price_kind == 'ticket':
        markup = cfg_float('shop_ticket_markup')
        return max(1, int(round(tier_of(item.price_tier).price * markup)))
    if item.price_kind == 'bait':
        return max(1, cfg_int('fish_bait_price'))
    return item.base_point
def price_merit_of(item: ShopItem) -> int:
    if item.merit_only:
        return 0
    point_price = price_point_of(item)
    if item.category in ('钥匙', '抛竿券'):
        return merit_price(point_price)
    return point_price
def _build_items() -> List[ShopItem]:
    items: List[ShopItem] = [ShopItem(key='bait', name='鱼饵', emoji='🪱', category='材料', desc=
        '抛一竿用掉一个；每天免费送 5 个，这是补货用的。', kind='bait', price_kind='bait'), ShopItem(key='fragment',
        name='钥匙碎片', emoji='🧩', category='材料', desc='3 片合一把普通钥匙；每天自然只掉一片，背包最多存 2 片。',
        base_point=100, kind='piece', hold_cap=2)]
    for incense in INCENSE_TIERS:
        items.append(ShopItem(key=incense.item, name=incense.name, emoji=incense.emoji, category='材料', desc=
            f'{incense.desc}（上香 1 次耗 1 支，香火值 +{incense.value}）', base_point=incense.price, item=incense.item)
            )
    plus_bait = BAIT_TIERS[1]
    items.append(ShopItem(key='bait_plus', name=f'{plus_bait.name}饵', emoji=plus_bait.emoji, category='材料', desc=
        f'{plus_bait.desc}（稀有率 ×{plus_bait.boost:g}，抛竿时自动使用）', base_point=plus_bait.price, item=plus_bait
        .item))
    for rod in ROD_TIERS:
        items.append(ShopItem(key=rod.item, name=f'{rod.name}鱼竿', emoji=rod.emoji, category='鱼竿', desc=
            f'稀有率 ×{rod.boost:g}，可抛 {rod.durability}' f' 竿，耐久耗尽会断。买到即装备（同等级取最好的一根）。',
            base_point=rod.price, item=rod.item))
    for tier in CHEST_TIERS:
        items.append(ShopItem(key=key_item(tier), name=f'{tier.name}钥匙', emoji=tier.emoji, category='钥匙', desc=
            f'开{tier.name}宝箱用；箱子等级与图鉴品质同名。', item=key_item(tier), price_tier=tier.key, price_kind='key'
            ))
    for tier in CHEST_TIERS:
        items.append(ShopItem(key=ticket_item(tier), name=f'{tier.name}抛竿券', emoji='🎫', category='抛竿券', desc=
            f'下一竿稀有率 ×{tier.ticket_boost:g}；开箱有机会白拿，买券是急用钱。', item=ticket_item(tier), price_tier=
            tier.key, price_kind='ticket'))
    items.extend([ShopItem(key='charm_rare', name='渔汛符', emoji='🎏', category='道具', desc=
        f"下一竿稀有率再 ×3（与抛竿券、世界事件**乘算**）；抛竿时自动使用，卡片会写明，也可以发 `"
        f"{cmd_text('用符')}` 手动烧。", base_point=250, item='charm_rare'), ShopItem(key='charm_chest', name='探宝符',
        emoji='🧭', category='道具', desc='下一次开箱至少两件掉落（原本可能空手）。', base_point=300, item='charm_chest'
        ), ShopItem(key='bell_merit', name='聚德铃', emoji='🔔', category='道具', desc=
        '买下即到账 **+100 功德**；只收积分，是两套账之间唯一明码的兑换。', base_point=400, kind='merit', merit_gain=
        100, merit_only=True), ShopItem(key='skin_knock', name='木鱼音效包', emoji='🎵', category='纪念', desc=
        '敲木鱼的拟声词换成另一套（纯文案，永久，只能买一次）。', base_point=500, item='skin_knock', need_owned=1)])
    return items
SHOP_ITEMS: List[ShopItem] = _build_items()
_ALIASES: Dict[str, str] = {}
for _item in SHOP_ITEMS:
    _ALIASES.setdefault(_item.name, _item.key)
    _ALIASES.setdefault(_item.key, _item.key)
    for _suffix in ('钥匙', '抛竿券'):
        if _item.name.endswith(_suffix):
            _ALIASES.setdefault(_item.name[:-len(_suffix)], _item.key)
_LEGACY_TIER: Dict[str, Tuple[str, ...]] = {'wood': ('木头', '木'), 'iron': ('铁',), 'silver': ('银',), 'gold': ('金',
    '黄金'), 'mythic': ('秘银', '神话')}
for _tier in CHEST_TIERS:
    for _old in _LEGACY_TIER.get(_tier.key, ()):
        _ALIASES.setdefault(f'{_old}钥匙', key_item(_tier))
        _ALIASES.setdefault(f'{_old}券', ticket_item(_tier))
        _ALIASES.setdefault(_old, key_item(_tier))
_ALIASES.setdefault('香', 'incense_line')
def find_item(text: str) -> Optional[ShopItem]:
    raw = text.strip().lstrip('#')
    if not raw:
        return None
    if raw.isascii() and raw.isdigit() and len(raw) <= 9:
        index = int(raw) - 1
        if 0 <= index < len(SHOP_ITEMS):
            return SHOP_ITEMS[index]
        return None
    if raw in _ALIASES:
        return item_of(_ALIASES[raw])
    hits = [(len(item.name), item) for item in SHOP_ITEMS if raw in item.name]
    if not hits:
        return None
    longest = max((length for length, _item in hits))
    best = {item.key: item for length, item in hits if length == longest}
    if len(best) > 1:
        return None
    return next(iter(best.values()))
def known_categories() -> Sequence[str]:
    return CATEGORY_ORDER
def normalize_category(text: str) -> str:
    mapping = {'材料': '材料', '香': '材料', '线香': '材料', '鱼饵': '材料', '碎片': '材料', '鱼竿': '鱼竿',
        '竿': '鱼竿', '钓竿': '鱼竿', '钥匙': '钥匙', '券': '抛竿券', '抛竿券': '抛竿券', '稀有券': '抛竿券',
        '道具': '道具', '符': '道具', '铃': '道具', '纪念': '纪念', '皮肤': '纪念', '音效': '纪念'}
    return mapping.get(text.strip(), '')
def item_of(key: str) -> Optional[ShopItem]:
    for item in SHOP_ITEMS:
        if item.key == key:
            return item
    return None
async def _owned(user_id: str, bot_id: str, group_id: str, item: ShopItem) -> int:
    if item.kind == 'item' and item.item:
        return await FunItem.get_count(user_id, bot_id, group_id, item.item)
    if item.kind == 'piece':
        box = await FunKeybox.get_or_create(user_id, bot_id, group_id)
        return box.pieces
    return -1
def _price_of(item: ShopItem, currency: str) -> int:
    return price_merit_of(item) if currency == 'merit' else price_point_of(item)
async def shop_panel(user_id: str, bot_id: str, group_id: str, category: str='') -> List[Message]:
    if not cfg_bool('shop_enable'):
        return tip('商店未开启。', [[btn('回首页', '首页')]])
    merit_row = await FunMerit.get_merit(user_id, bot_id, group_id)
    merit = merit_row.merit if merit_row is not None else 0
    point_row = await FunPoint.get_points(user_id, bot_id, group_id)
    points = point_row.score if point_row is not None else 0
    if category and category in CATEGORY_ORDER:
        shown = [item for item in SHOP_ITEMS if item.category == category]
    else:
        shown = list(SHOP_ITEMS)
    cells: List[Cell] = []
    for item in shown:
        number = SHOP_ITEMS.index(item) + 1
        point_price = price_point_of(item)
        merit_price = price_merit_of(item)
        price_text = f'{num(point_price)} / {num(merit_price)}' if merit_price else f'{num(point_price)} / —'
        cells.append((item.item or item.key, str(number), item.name, price_text))
    image = await grid_card('杂货铺' if not category else f'杂货铺 · {category}',
        f'积分 {num(points)}\u3000功德 {num(merit)}', cells, note='每格：编号 · 名称 · 积分价 / 功德价')
    caption = '\n'.join([f'> 积分 **{num(points)}**\u3000功德 **{num(merit)}**\u3000共 {len(shown)} 件', '',
        f"**按编号买**：`{cmd_text('购买 3')}`（不写数量默认买 1 个）",
        f"**要多个 / 用功德**：`{cmd_text('购买 3 5')}`、`{cmd_text('购买 3 1 功德')}`",
        f"**按名字也行**：`{cmd_text('购买 线香 2')}`"])
    buttons = [[btn('材料', '商店 材料'), btn('鱼竿', '商店 鱼竿'), btn('钥匙', '商店 钥匙')], [btn('抛竿券', '商店 券'
        ), btn('道具', '商店 道具'), btn('纪念', '商店 纪念')], [btn('行囊', '行囊'), btn('全部商品', '商店'), btn(
        '回首页', '首页')]]
    if image is None:
        return panel(caption, buttons)
    return with_image(image, panel(caption, buttons))
async def _grant(user_id: str, bot_id: str, group_id: str, item: ShopItem, count: int) -> str:
    if item.kind == 'bait':
        stat = await FunFishStat.add_bait(user_id, bot_id, group_id, count, today_key(), max(0, cfg_int(
            'fish_bait_daily')))
        return f'鱼饵 +{count}（现有 {stat.bait}）'
    if item.kind == 'piece':
        need = max(1, cfg_int('keybox_fragments'))
        _box, merged = await FunKeybox.add_pieces(user_id, bot_id, group_id, count, need)
        if merged:
            await FunItem.add(user_id, bot_id, group_id, key_item(CHEST_TIERS[0]), merged)
            return f'碎片 +{count}，凑够 {need} 片合成了 {merged} 把普通钥匙'
        _box2 = await FunKeybox.get_or_create(user_id, bot_id, group_id)
        return f'碎片 +{count}（现有 {_box2.pieces}/{need} 片）'
    if item.kind == 'merit':
        gain = item.merit_gain * count
        row = await FunMerit.add_merit(user_id, bot_id, group_id, gain, today_key())
        return f'功德 +{num(gain)}（现有 {num(row.merit)}）'
    total = await FunItem.add(user_id, bot_id, group_id, item.item, count * item.count)
    return f'{item.name} +{count * item.count}（背包 ×{total}）'
async def buy_item(user_id: str, bot_id: str, group_id: str, keyword: str, count: int=1, currency: str='point') -> List[
    Message]:
    async with _buy_lock(user_id, bot_id):
        return await _buy_item_unlocked(user_id, bot_id, group_id, keyword, count, currency)
def _buy_lock(user_id: str, bot_id: str) -> asyncio.Lock:
    key = (user_id, bot_id)
    lock = _BUY_LOCKS.get(key)
    if lock is None:
        if len(_BUY_LOCKS) > 2000:
            _BUY_LOCKS.clear()
        lock = _BUY_LOCKS[key] = asyncio.Lock()
    return lock
async def _buy_item_unlocked(user_id: str, bot_id: str, group_id: str, keyword: str, count: int=1, currency: str='point'
    ) -> List[Message]:
    if not cfg_bool('shop_enable'):
        return tip('商店未开启。', [[btn('回首页', '首页')]])
    item = find_item(keyword)
    if item is None:
        word = keyword.strip()
        if word in ('钥匙', '券', '符', '锁', '香料'):
            return tip(f"「{word}」有好几种，说具体点：`{cmd_text('购买 传说钥匙')}` / `{cmd_text('购买 线香 2')}`。（`"
                f"{cmd_text('商店')}` 有全表）", [[btn('商店', '商店'), btn('回首页', '首页')]])
        return tip(f"商店里没有「{word}」。发 `{cmd_text('商店')}` 看价目表，例如 `{cmd_text('购买 传说钥匙')}` / `"
            f"{cmd_text('购买 线香 2')}`。", [[btn('商店', '商店'), btn('回首页', '首页')]])
    count = max(1, min(99, count))
    unit = _price_of(item, currency)
    unit_name = '功德' if currency == 'merit' else '积分'
    if unit <= 0:
        return tip(f'{item.name} 不收{unit_name}，换个币种试试。', [[btn('商店', '商店')]])
    if item.need_owned:
        have = await _owned(user_id, bot_id, group_id, item)
        if have > 0:
            return tip(f'你已经买过{item.name}了，不用再买。', [[btn('商店', '商店'), btn('回首页', '首页')]])
        count = 1
    if item.hold_cap > 0:
        have = await _owned(user_id, bot_id, group_id, item)
        if have >= 0 and have + count > item.hold_cap:
            return tip(f'{item.name} 最多带 {item.hold_cap} 个（你现在 {have} 个）。先合钥匙或者开箱用掉再来。', [[btn(
                '合成钥匙', '合成钥匙'), btn('商店', '商店')]])
    price = unit * count
    if currency == 'merit':
        spent = await FunMerit.spend_merit(user_id, bot_id, group_id, price)
        if spent < price:
            row = await FunMerit.get_merit(user_id, bot_id, group_id)
            have = row.merit if row is not None else 0
            return tip(f'功德不够：{count} × {item.name} 要 {num(price)} 功德（{num(unit)}/个，你有 {num(have)}）。', [[
                btn('敲木鱼', '木鱼'), btn('商店', '商店')]])
    else:
        have = await FunPoint.total_of(user_id, bot_id)
        if have < price:
            return tip(f'积分不够：{count} × {item.name} 要 {num(price)} 积分（{num(unit)}/个，你有 {num(have)}，还差 '
                f'{num(price - have)}）。', [[btn('我的积分', '我的积分'), btn('商店', '商店')]])
        spent = await FunPoint.spend_points(user_id, bot_id, group_id, price)
        if spent < price:
            await FunPoint.refund_points(user_id, bot_id, group_id, spent)
            return tip(f'积分不够：{count} × {item.name} 要 {num(price)} 积分。', [[btn('我的积分', '我的积分'), btn(
                '商店', '商店')]])
    if item.need_owned or item.hold_cap > 0:
        have_now = await _owned(user_id, bot_id, group_id, item)
        over_owned = bool(item.need_owned) and have_now > 0
        over_cap = item.hold_cap > 0 and have_now >= 0 and (have_now + count > item.hold_cap)
        if over_owned or over_cap:
            if currency == 'merit':
                await FunMerit.refund_merit(user_id, bot_id, group_id, price)
            else:
                await FunPoint.refund_points(user_id, bot_id, group_id, price)
            if over_owned:
                return tip(f'你已经买过{item.name}了，不用再买。（{num(price)} {unit_name}已退回）', [[btn('商店',
                    '商店'), btn('回首页', '首页')]])
            return tip(f'{item.name} 最多带 {item.hold_cap} 个（你现在 {have_now} 个）。先合钥匙或者开箱用掉再来。（'
                f'{num(price)} {unit_name}已退回）', [[btn('合成钥匙', '合成钥匙'), btn('商店', '商店')]])
    detail = await _grant(user_id, bot_id, group_id, item, count)
    await track('商店', bot_id)
    logger.info(f'[FunUID] {user_id} 买 {item.name} ×{count}，{unit_name} -{price}（{detail}）')
    merit_row = await FunMerit.get_merit(user_id, bot_id, group_id)
    point_row = await FunPoint.get_points(user_id, bot_id, group_id)
    tails = _TAILS.get(item.key)
    lines = [f'## {item.emoji} 买到了{item.name}', '', f'> 数量：**×{count}**',
        f'> 花费：**{num(price)}** {unit_name}（{num(unit)}/个）', '', f'> {detail}', '', hr(),
        f'> 现有 积分 **{num(point_row.score if point_row else 0)}**\u3000功德 **'
        f'{num(merit_row.merit if merit_row else 0)}**']
    if tails:
        lines.append(f'> {random.choice(tails)}')
    usage = _USAGE.get(item.key)
    if usage:
        lines.append(f'> {usage}')
    return panel('\n'.join(lines), [[btn('再买一个', f'购买 {item.name}', enter=True), btn('商店', '商店')], [btn(
        '回首页', '首页')]])
_TAILS: Dict[str, Sequence[str]] = {'incense_line': ('老板说这香放久了不潮，你放心烧。', '一包十支，别烧太快。'),
    'incense_aloe': ('木头味很正，值这个价。', '点之前先闻一下，别浪费。'), 'incense_dragon': (
    '包在油纸里，摸起来有点凉。', '老板没多收钱，也没多问。'), 'fragment': ('铁盒子里倒出来的，叮当响。',
    '碎片边缘有点毛，能拼上。'), 'bait': ('活的，在袋子里拱来拱去。', '今天的饵比昨天肥。'), 'charm_rare': (
    '画得挺潦草，但据说真管用。', '贴竿上，别沾水。'), 'charm_chest': ('指针一直抖，说明下面有东西。',
    '按老规矩，开箱前晃三下。'), 'skin_knock': ('说明书只有一句话：换个响法。', '装上去之后，木鱼听起来贵了。'),
    'bait_plus': ('腥味很冲，隔壁的猫都看了你一眼。', '小心别洒了。'), 'rod_common': (
    '老板说这根他用了三年，你掂了掂，还行。',), 'rod_rare': ('竿袋上绣着两条鱼。', '轻得有点不像话。'), 'rod_epic': (
    '抽出来的时候「唰」的一声。',), 'rod_legend': ('握把上有个浅浅的手印，不是你的。',), 'rod_mythic': (
    '老板没报价，只是把手套戴上了。',)}
_USAGE: Dict[str, str] = {'charm_rare': f"想指定哪一竿用就发 `{cmd_text('用符')}`。",
    'charm_chest': f"下次 `{cmd_text('开宝箱')}` 自动生效。", 'skin_knock': '已永久生效。'}
async def my_bag(user_id: str, bot_id: str, group_id: str) -> List[Message]:
    inventory = await FunItem.list_of(user_id, bot_id, group_id)
    box = await FunKeybox.get_or_create(user_id, bot_id, group_id)
    stat = await FunFishStat.ensure_daily_bait(user_id, bot_id, group_id, today_key(), max(0, cfg_int('fish_bait_daily')
        ))
    need = max(1, cfg_int('keybox_fragments'))
    merit_row = await FunMerit.get_merit(user_id, bot_id, group_id)
    point_row = await FunPoint.get_points(user_id, bot_id, group_id)
    rows: List[Tuple[str, str, int]] = []
    for rod in ROD_TIERS:
        rows.append((rod.item, f'{rod.name}鱼竿', inventory.get(rod.item, 0)))
    for tier in CHEST_TIERS:
        rows.append((key_item(tier), f'{tier.name}钥匙', inventory.get(key_item(tier), 0)))
    for tier in CHEST_TIERS:
        rows.append((ticket_item(tier), f'{tier.name}券', inventory.get(ticket_item(tier), 0)))
    for incense in INCENSE_TIERS:
        rows.append((incense.item, incense.name, inventory.get(incense.item, 0)))
    for entry in SHOP_ITEMS:
        if entry.key in ('charm_rare', 'charm_chest', 'skin_knock', 'bait_plus'):
            rows.append((entry.item, entry.name, inventory.get(entry.item, 0)))
    rows.append(('bait', '鱼饵', stat.bait))
    rows.append(('fragment', '碎片', box.pieces))
    entries = entries_of(rows)
    caption = (f'> 功德 **{num(merit_row.merit if merit_row else 0)}**\u3000积分 **'
        f'{num(point_row.score if point_row else 0)}**\u3000碎片 **{box.pieces}/{need}**')
    if not entries:
        return panel(f"## 🎒 行囊\n\n空空如也。\n\n发 `{cmd_text('商店')}` 可以买香、钥匙、抛竿券和各种符。", [[btn(
            '商店', '商店'), btn('回首页', '首页')]])
    image = await bag_card('行囊', '打到的、买到的都在这', entries)
    if image is None:
        return panel('## 🎒 行囊\n\n> 图标生成失败了，先看文字版。', [[btn('商店', '商店')]])
    caption = '\n'.join([caption, '', f"> 卖东西用 `{cmd_text('出售')}`（在仓库里），买东西用 `{cmd_text('商店')}`。"])
    return with_image(image, panel(caption, [[btn('商店', '商店'), btn('鱼竿', '鱼竿'), btn('仓库', '仓库')], [btn(
        '钥匙', '钥匙'), btn('成就', '成就'), btn('回首页', '首页')]]))
def shop_currency_of(text: str) -> str:
    return 'merit' if '功德' in text else 'point'
def incense_shop_line() -> str:
    return '\u3000'.join((f'{tier.emoji}{tier.name} {tier.price}' for tier in INCENSE_TIERS))
