"""积分 / 功德商店：两套货币都能花，卖的是「别的玩法要用的东西」。

设计原则（与 ECOSYSTEM.md 一脉相承）：

- **不产货币**：商店不卖功德、不卖积分，只卖材料 / 一次性道具 / 纪念品。
  唯一的例外是「聚德铃」—— 那是明码标价的积分→功德，汇率固定且低于开箱返利。
- **价格锚在既有体系上**：钥匙 = 宝箱基准价；稀有券 = 钥匙价 × ``shop_ticket_markup``
  （很贵：开箱才是拿券的正道，买券只是"急着用"的代价）；香 = 上香的门票。
- **两币同价**：除聚德铃（只收积分）外，所有商品积分价与功德价一致
  （功德价再乘 ``key_price_merit / key_price_point`` 锚点）。
- **持有上限**：碎片这类有「每天掉一片」设计的材料，用背包上限挡住无限购买。
"""

import random
import asyncio
from typing import Dict, List, Tuple, Optional, Sequence
from dataclasses import dataclass

from gsuid_core.logger import logger
from gsuid_core.models import Message

from ..utils.msg import hr, btn, tip, panel, cmd_text, with_image
from ..utils.data import (
    ROD_TIERS,
    BAIT_TIERS,
    CHEST_TIERS,
    INCENSE_TIERS,
    tier_of,
    key_item,
    ticket_item,
)
from ..utils.logic import num, today_key
from ..funuid_config import cfg_int, cfg_bool, cfg_float
from ..utils.bag_card import bag_card, entries_of
from ..utils.list_card import Cell, grid_card
from ..utils.database.models import (
    FunItem,
    FunMerit,
    FunPoint,
    FunKeybox,
    FunFishStat,
)

# 同一玩家的购买串行化：复核限购/持有上限与发货之间不被并发插队（单进程 bot）
_BUY_LOCKS: Dict[Tuple[str, str], asyncio.Lock] = {}

# 商品分类（面板按这个顺序分组）
CATEGORY_ORDER: Sequence[str] = ("材料", "鱼竿", "钥匙", "抛竿券", "道具", "纪念")


@dataclass(frozen=True)
class ShopItem:
    """一件商品。

    - ``kind`` 决定买到手是「进背包 / 加鱼饵 / 加碎片 / 直接转成功德」
    - 价格分两种来源：``base``（写死的 ``base_point``）和 ``key`` / ``ticket``
      （跟着宝箱等级表 + 配置实时算，改配置立刻生效）
    """

    key: str
    name: str
    emoji: str
    category: str
    desc: str
    base_point: int = 0
    kind: str = "item"          # item | bait | piece | merit
    item: str = ""              # kind=item 时的 FunItem id
    count: int = 1
    hold_cap: int = 0           # >0：背包持有上限（含已有）
    need_owned: int = 0         # >0：已拥有就锁定（纪念品）
    merit_gain: int = 0         # kind=merit 时立即到账的功德
    merit_only: bool = False    # 只收积分（聚德铃）
    price_tier: str = ""        # 钥匙/券的等级 key
    price_kind: str = "base"    # base | key | ticket


def _merit_ratio() -> float:
    """功德价 / 积分价（默认 1.0 = 同价；``key_price_merit`` 调大就整体变贵）。"""
    point_anchor = max(1, cfg_int("key_price_point"))
    merit_anchor = max(1, cfg_int("key_price_merit"))
    return merit_anchor / point_anchor


def merit_price(points: int) -> int:
    """积分价 → 功德价（鱼饵/钥匙的老命令也走这个函数，免得两处报价不一样）。"""
    return max(1, int(round(points * _merit_ratio())))


def price_point_of(item: ShopItem) -> int:
    """这件商品的积分价（实时读配置，改完立刻生效）。"""
    if item.price_kind == "key":
        return max(1, tier_of(item.price_tier).price)
    if item.price_kind == "ticket":
        markup = cfg_float("shop_ticket_markup")
        return max(1, int(round(tier_of(item.price_tier).price * markup)))
    if item.price_kind == "bait":
        # 默认值在 config_default 里；管理员配 0 也生效（只保底 1，不白送）
        return max(1, cfg_int("fish_bait_price"))
    return item.base_point


def price_merit_of(item: ShopItem) -> int:
    """这件商品的功德价；``merit_only`` 的商品不收功德（返回 0）。

    **只有钥匙和抛竿券吃「功德锚点」**（``key_price_merit / key_price_point``）：
    那两样是把功德换成"开箱/抽卡"的唯一出口，需要让它明显更贵。
    鱼饵、香、鱼竿、符一律**与积分同价** —— 否则把锚点调成 4 倍，
    买一个鱼饵就要 60 功德，而钓一竿只给 2~3 功德，直接没人买了。
    """
    if item.merit_only:
        return 0
    point_price = price_point_of(item)
    if item.category in ("钥匙", "抛竿券"):
        return merit_price(point_price)
    return point_price


def _build_items() -> List[ShopItem]:
    """拼出完整商品表（钥匙/券按等级生成，价格实时算）。"""
    items: List[ShopItem] = [
        ShopItem(
            key="bait", name="鱼饵", emoji="🪱", category="材料",
            desc="抛一竿用掉一个；每天免费送 5 个，这是补货用的。",
            kind="bait", price_kind="bait",
        ),
        ShopItem(
            key="fragment", name="钥匙碎片", emoji="🧩", category="材料",
            desc="3 片合一把普通钥匙；每天自然只掉一片，背包最多存 2 片。",
            base_point=100, kind="piece", hold_cap=2,
        ),
    ]

    for incense in INCENSE_TIERS:
        items.append(
            ShopItem(
                key=incense.item, name=incense.name, emoji=incense.emoji,
                category="材料",
                desc=f"{incense.desc}（上香 1 次耗 1 支，香火值 +{incense.value}）",
                base_point=incense.price,
                item=incense.item,
            )
        )

    # 高级饵：进背包、按次消耗，稀有率 ×1.3（普通饵是每日免费配额，不走商店计数）
    plus_bait = BAIT_TIERS[1]
    items.append(
        ShopItem(
            key="bait_plus", name=f"{plus_bait.name}饵", emoji=plus_bait.emoji,
            category="材料",
            desc=f"{plus_bait.desc}（稀有率 ×{plus_bait.boost:g}，抛竿时自动使用）",
            base_point=plus_bait.price, item=plus_bait.item,
        )
    )

    # 鱼竿：稀有率加成 + 耐久（耐久就是背包里的数量）
    for rod in ROD_TIERS:
        items.append(
            ShopItem(
                key=rod.item, name=f"{rod.name}鱼竿", emoji=rod.emoji,
                category="鱼竿",
                desc=f"稀有率 ×{rod.boost:g}，可抛 {rod.durability} 竿，"
                     "耐久耗尽会断。买到即装备（同等级取最好的一根）。",
                base_point=rod.price, item=rod.item,
            )
        )

    for tier in CHEST_TIERS:
        items.append(
            ShopItem(
                key=key_item(tier), name=f"{tier.name}钥匙", emoji=tier.emoji,
                category="钥匙",
                desc=f"开{tier.name}宝箱用；箱子等级与图鉴品质同名。",
                item=key_item(tier),
                price_tier=tier.key, price_kind="key",
            )
        )

    for tier in CHEST_TIERS:
        items.append(
            ShopItem(
                key=ticket_item(tier),
                name=f"{tier.name}抛竿券",
                emoji="🎫",
                category="抛竿券",
                desc=f"下一竿稀有率 ×{tier.ticket_boost:g}；开箱有机会白拿，买券是急用钱。",
                item=ticket_item(tier),
                price_tier=tier.key, price_kind="ticket",
            )
        )

    items.extend(
        [
            ShopItem(
                key="charm_rare", name="渔汛符", emoji="🎏", category="道具",
                desc="下一竿稀有率再 ×3（与抛竿券、世界事件**乘算**）；抛竿时自动使用，"
                     f"卡片会写明，也可以发 `{cmd_text('用符')}` 手动烧。",
                base_point=250, item="charm_rare",
            ),
            ShopItem(
                key="charm_chest", name="探宝符", emoji="🧭", category="道具",
                desc="下一次开箱至少两件掉落（原本可能空手）。",
                base_point=300, item="charm_chest",
            ),
            ShopItem(
                key="bell_merit", name="聚德铃", emoji="🔔", category="道具",
                desc="买下即到账 **+100 功德**；只收积分，是两套账之间唯一明码的兑换。",
                base_point=400, kind="merit", merit_gain=100, merit_only=True,
            ),
            ShopItem(
                key="skin_knock", name="木鱼音效包", emoji="🎵", category="纪念",
                desc="敲木鱼的拟声词换成另一套（纯文案，永久，只能买一次）。",
                base_point=500, item="skin_knock", need_owned=1,
            ),
        ]
    )
    return items


# 商品表（进程内建一次，价格随配置在启动时定格）
SHOP_ITEMS: List[ShopItem] = _build_items()

# 查找别名：展示名 / key / 去掉「钥匙」的短名 / 旧档位名。
_ALIASES: Dict[str, str] = {}
for _item in SHOP_ITEMS:
    _ALIASES.setdefault(_item.name, _item.key)
    _ALIASES.setdefault(_item.key, _item.key)
    for _suffix in ("钥匙", "抛竿券"):
        if _item.name.endswith(_suffix):
            _ALIASES.setdefault(_item.name[: -len(_suffix)], _item.key)

# 旧档位名继续认：「木头钥匙」= 「普通钥匙」，老玩家不用改口
_LEGACY_TIER: Dict[str, Tuple[str, ...]] = {
    "wood": ("木头", "木"),
    "iron": ("铁",),
    "silver": ("银",),
    "gold": ("金", "黄金"),
    "mythic": ("秘银", "神话"),
}
for _tier in CHEST_TIERS:
    for _old in _LEGACY_TIER.get(_tier.key, ()):
        _ALIASES.setdefault(f"{_old}钥匙", key_item(_tier))
        _ALIASES.setdefault(f"{_old}券", ticket_item(_tier))
        _ALIASES.setdefault(_old, key_item(_tier))

# 「香」默认指最便宜的那款，别让玩家一句话买掉 1200 的龙涎香
_ALIASES.setdefault("香", "incense_line")


def find_item(text: str) -> Optional[ShopItem]:
    """按**编号** / 名字 / key / 短名找商品。

    编号就是商店面板图里最左边那个数字（``1`` ~ ``len(SHOP_ITEMS)``）。
    找不到或有歧义（例如只说「钥匙」）都返回 None，由调用方提示说具体点 ——
    宁可不卖，也别买错东西。
    """
    raw = text.strip().lstrip("#")
    if not raw:
        return None
    if raw.isdigit():
        index = int(raw) - 1
        if 0 <= index < len(SHOP_ITEMS):
            return SHOP_ITEMS[index]
        return None
    if raw in _ALIASES:
        return item_of(_ALIASES[raw])
    hits = [(len(item.name), item) for item in SHOP_ITEMS if raw in item.name]
    if not hits:
        return None
    longest = max(length for length, _item in hits)
    best = {item.key: item for length, item in hits if length == longest}
    if len(best) > 1:  # 「钥匙」这种说法同时命中好几个，按歧义处理
        return None
    return next(iter(best.values()))


def known_categories() -> Sequence[str]:
    """商店的分类名（面板/提示复用）。"""
    return CATEGORY_ORDER


def normalize_category(text: str) -> str:
    """把用户写的分类归一成 ``CATEGORY_ORDER`` 里的名字（认不出就返回空串）。

    券的类别叫「抛竿券」，因为「稀有券」现在是**第二档的正式名字**
    （普通/稀有/史诗/传说/珍品），当类别名会撞。
    """
    mapping = {
        "材料": "材料", "香": "材料", "线香": "材料", "鱼饵": "材料", "碎片": "材料",
        "鱼竿": "鱼竿", "竿": "鱼竿", "钓竿": "鱼竿",
        "钥匙": "钥匙",
        "券": "抛竿券", "抛竿券": "抛竿券", "稀有券": "抛竿券",
        "道具": "道具", "符": "道具", "铃": "道具",
        "纪念": "纪念", "皮肤": "纪念", "音效": "纪念",
    }
    return mapping.get(text.strip(), "")


def item_of(key: str) -> Optional[ShopItem]:
    """按稳定 key 取商品。"""
    for item in SHOP_ITEMS:
        if item.key == key:
            return item
    return None


async def _owned(user_id: str, bot_id: str, group_id: str, item: ShopItem) -> int:
    """这个商品玩家已经有多少（背包 / 碎片 / 无上限）→ 返回 -1 表示不适用。"""
    if item.kind == "item" and item.item:
        return await FunItem.get_count(user_id, bot_id, group_id, item.item)
    if item.kind == "piece":
        box = await FunKeybox.get_or_create(user_id, bot_id, group_id)
        return box.pieces
    return -1


def _price_of(item: ShopItem, currency: str) -> int:
    return price_merit_of(item) if currency == "merit" else price_point_of(item)


async def shop_panel(
    user_id: str, bot_id: str, group_id: str, category: str = ""
) -> List[Message]:
    """商店面板：按分类列价目，底部给余额与入口。"""
    if not cfg_bool("shop_enable"):
        return tip("商店未开启。", [[btn("回首页", "首页")]])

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
        price_text = (
            f"{num(point_price)} / {num(merit_price)}"
            if merit_price
            else f"{num(point_price)} / —"
        )
        cells.append((item.item or item.key, str(number), item.name, price_text))

    image = await grid_card(
        "杂货铺" if not category else f"杂货铺 · {category}",
        f"积分 {num(points)}　功德 {num(merit)}",
        cells,
        note="每格：编号 · 名称 · 积分价 / 功德价",
    )

    caption = "\n".join([
        f"> 积分 **{num(points)}**　功德 **{num(merit)}**　共 {len(shown)} 件",
        "",
        f"**按编号买**：`{cmd_text('购买 3')}`（不写数量默认买 1 个）",
        f"**要多个 / 用功德**：`{cmd_text('购买 3 5')}`、`{cmd_text('购买 3 1 功德')}`",
        f"**按名字也行**：`{cmd_text('购买 线香 2')}`",
    ])

    buttons = [
        [btn("材料", "商店 材料"), btn("鱼竿", "商店 鱼竿"), btn("钥匙", "商店 钥匙")],
        [btn("抛竿券", "商店 券"), btn("道具", "商店 道具"), btn("纪念", "商店 纪念")],
        [btn("行囊", "行囊"), btn("全部商品", "商店"), btn("回首页", "首页")],
    ]
    if image is None:  # 理论上 rows 不会为空
        return panel(caption, buttons)
    return with_image(image, panel(caption, buttons))


async def _grant(
    user_id: str, bot_id: str, group_id: str, item: ShopItem, count: int
) -> str:
    """发货，返回一句到账说明。"""
    if item.kind == "bait":
        stat = await FunFishStat.add_bait(
            user_id, bot_id, group_id, count, today_key(),
            max(0, cfg_int("fish_bait_daily")),
        )
        return f"鱼饵 +{count}（现有 {stat.bait}）"
    if item.kind == "piece":
        need = max(1, cfg_int("keybox_fragments"))
        _box, merged = await FunKeybox.add_pieces(
            user_id, bot_id, group_id, count, need
        )
        if merged:
            await FunItem.add(
                user_id, bot_id, group_id, key_item(CHEST_TIERS[0]), merged
            )
            return f"碎片 +{count}，凑够 {need} 片合成了 {merged} 把普通钥匙"
        _box2 = await FunKeybox.get_or_create(user_id, bot_id, group_id)
        return f"碎片 +{count}（现有 {_box2.pieces}/{need} 片）"
    if item.kind == "merit":
        gain = item.merit_gain * count
        row = await FunMerit.add_merit(user_id, bot_id, group_id, gain, today_key())
        return f"功德 +{num(gain)}（现有 {num(row.merit)}）"
    total = await FunItem.add(user_id, bot_id, group_id, item.item, count * item.count)
    return f"{item.name} +{count * item.count}（背包 ×{total}）"


async def buy_item(
    user_id: str,
    bot_id: str,
    group_id: str,
    keyword: str,
    count: int = 1,
    currency: str = "point",
) -> List[Message]:
    """买一件商品：同进程内按人串行，复核限购/上限与发货之间不被并发插队。"""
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


async def _buy_item_unlocked(
    user_id: str,
    bot_id: str,
    group_id: str,
    keyword: str,
    count: int = 1,
    currency: str = "point",
) -> List[Message]:
    """买一件商品：预检限购/上限 → 原子扣款 → 复核限购/上限（超限退款）→ 发货。"""
    if not cfg_bool("shop_enable"):
        return tip("商店未开启。", [[btn("回首页", "首页")]])

    item = find_item(keyword)
    if item is None:
        word = keyword.strip()
        if word in ("钥匙", "券", "符", "锁", "香料"):
            return tip(
                f"「{word}」有好几种，说具体点：`{cmd_text('购买 传说钥匙')}` / `{cmd_text('购买 线香 2')}`。"
                f"（`{cmd_text('商店')}` 有全表）",
                [[btn("商店", "商店"), btn("回首页", "首页")]],
            )
        return tip(
            f"商店里没有「{word}」。发 `{cmd_text('商店')}` 看价目表，例如 "
            f"`{cmd_text('购买 传说钥匙')}` / `{cmd_text('购买 线香 2')}`。",
            [[btn("商店", "商店"), btn("回首页", "首页")]],
        )

    count = max(1, min(99, count))
    unit = _price_of(item, currency)
    unit_name = "功德" if currency == "merit" else "积分"

    if unit <= 0:
        return tip(
            f"{item.name} 不收{unit_name}，换个币种试试。",
            [[btn("商店", "商店")]],
        )

    # 纪念品：买过就锁
    if item.need_owned:
        have = await _owned(user_id, bot_id, group_id, item)
        if have > 0:
            return tip(
                f"你已经买过{item.name}了，不用再买。",
                [[btn("商店", "商店"), btn("回首页", "首页")]],
            )
        count = 1

    # 持有上限（碎片这类，防止绕过「每天一片」）
    if item.hold_cap > 0:
        have = await _owned(user_id, bot_id, group_id, item)
        if have >= 0 and have + count > item.hold_cap:
            return tip(
                f"{item.name} 最多带 {item.hold_cap} 个（你现在 {have} 个）。"
                f"先合钥匙或者开箱用掉再来。",
                [[btn("合成钥匙", "合成钥匙"), btn("商店", "商店")]],
            )

    price = unit * count

    if currency == "merit":
        # 原子扣款：查余额和扣钱分两步时，并发购买都能过余额检查（双花）
        spent = await FunMerit.spend_merit(user_id, bot_id, group_id, price)
        if spent < price:
            row = await FunMerit.get_merit(user_id, bot_id, group_id)
            have = row.merit if row is not None else 0
            return tip(
                f"功德不够：{count} × {item.name} 要 {num(price)} 功德"
                f"（{num(unit)}/个，你有 {num(have)}）。",
                [[btn("敲木鱼", "木鱼"), btn("商店", "商店")]],
            )
    else:
        have = await FunPoint.total_of(user_id, bot_id)
        if have < price:
            return tip(
                f"积分不够：{count} × {item.name} 要 {num(price)} 积分"
                f"（{num(unit)}/个，你有 {num(have)}，还差 {num(price - have)}）。",
                [[btn("我的积分", "我的积分"), btn("商店", "商店")]],
            )
        spent = await FunPoint.spend_points(user_id, bot_id, group_id, price)
        if spent < price:  # 并发兜底：钱不够就把扣掉的还回去（不算进账）
            await FunPoint.refund_points(user_id, bot_id, group_id, spent)
            return tip(
                f"积分不够：{count} × {item.name} 要 {num(price)} 积分。",
                [[btn("我的积分", "我的积分"), btn("商店", "商店")]],
            )

    # 扣款成功后复核限购/持有上限：先查后买在并发下可绕过，超限就原路退款
    if item.need_owned or item.hold_cap > 0:
        have_now = await _owned(user_id, bot_id, group_id, item)
        over_owned = bool(item.need_owned) and have_now > 0
        over_cap = (
            item.hold_cap > 0 and have_now >= 0 and have_now + count > item.hold_cap
        )
        if over_owned or over_cap:
            if currency == "merit":
                await FunMerit.refund_merit(user_id, bot_id, group_id, price)
            else:
                await FunPoint.refund_points(user_id, bot_id, group_id, price)
            if over_owned:
                return tip(
                    f"你已经买过{item.name}了，不用再买。（{num(price)} {unit_name}已退回）",
                    [[btn("商店", "商店"), btn("回首页", "首页")]],
                )
            return tip(
                f"{item.name} 最多带 {item.hold_cap} 个（你现在 {have_now} 个）。"
                f"先合钥匙或者开箱用掉再来。（{num(price)} {unit_name}已退回）",
                [[btn("合成钥匙", "合成钥匙"), btn("商店", "商店")]],
            )

    detail = await _grant(user_id, bot_id, group_id, item, count)
    logger.info(
        f"[FunUID] {user_id} 买 {item.name} ×{count}，"
        f"{unit_name} -{price}（{detail}）"
    )

    merit_row = await FunMerit.get_merit(user_id, bot_id, group_id)
    point_row = await FunPoint.get_points(user_id, bot_id, group_id)
    tails = _TAILS.get(item.key)
    lines = [
        f"## {item.emoji} 买到了{item.name}",
        "",
        f"> 数量：**×{count}**",
        f"> 花费：**{num(price)}** {unit_name}（{num(unit)}/个）",
        "",
        f"> {detail}",
        "",
        hr(),
        f"> 现有 积分 **{num(point_row.score if point_row else 0)}**　"
        f"功德 **{num(merit_row.merit if merit_row else 0)}**",
    ]
    if tails:
        lines.append(f"> {random.choice(tails)}")
    usage = _USAGE.get(item.key)
    if usage:
        lines.append(f"> {usage}")
    return panel("\n".join(lines), [
        # 「购买 X」是完整命令（数量默认 1、默认用积分），点了直接下单 → enter=True
        [btn("再买一个", f"购买 {item.name}", enter=True), btn("商店", "商店")],
        [btn("回首页", "首页")],
    ])


# 买完的小尾巴（纯文案）
_TAILS: Dict[str, Sequence[str]] = {
    "incense_line": ("老板说这香放久了不潮，你放心烧。", "一包十支，别烧太快。"),
    "incense_aloe": ("木头味很正，值这个价。", "点之前先闻一下，别浪费。"),
    "incense_dragon": ("包在油纸里，摸起来有点凉。", "老板没多收钱，也没多问。"),
    "fragment": ("铁盒子里倒出来的，叮当响。", "碎片边缘有点毛，能拼上。"),
    "bait": ("活的，在袋子里拱来拱去。", "今天的饵比昨天肥。"),
    "charm_rare": ("画得挺潦草，但据说真管用。", "贴竿上，别沾水。"),
    "charm_chest": ("指针一直抖，说明下面有东西。", "按老规矩，开箱前晃三下。"),
    "skin_knock": ("说明书只有一句话：换个响法。", "装上去之后，木鱼听起来贵了。"),
    "bait_plus": ("腥味很冲，隔壁的猫都看了你一眼。", "小心别洒了。"),
    "rod_common": ("老板说这根他用了三年，你掂了掂，还行。",),
    "rod_rare": ("竿袋上绣着两条鱼。", "轻得有点不像话。"),
    "rod_epic": ("抽出来的时候「唰」的一声。",),
    "rod_legend": ("握把上有个浅浅的手印，不是你的。",),
    "rod_mythic": ("老板没报价，只是把手套戴上了。",),
}

# 买完给一句「怎么用」，只留能照着做的命令，不解释机制
_USAGE: Dict[str, str] = {
    "charm_rare": f"想指定哪一竿用就发 `{cmd_text('用符')}`。",
    "charm_chest": f"下次 `{cmd_text('开宝箱')}` 自动生效。",
    "skin_knock": "已永久生效。",
}


async def my_bag(user_id: str, bot_id: str, group_id: str) -> List[Message]:
    """行囊：**出图**展示（图标 + 名字 + 数量），图下面一行提示 + 按钮。"""
    inventory = await FunItem.list_of(user_id, bot_id, group_id)
    box = await FunKeybox.get_or_create(user_id, bot_id, group_id)
    stat = await FunFishStat.ensure_daily_bait(
        user_id, bot_id, group_id, today_key(), max(0, cfg_int("fish_bait_daily"))
    )
    need = max(1, cfg_int("keybox_fragments"))
    merit_row = await FunMerit.get_merit(user_id, bot_id, group_id)
    point_row = await FunPoint.get_points(user_id, bot_id, group_id)

    rows: List[Tuple[str, str, int]] = []
    for rod in ROD_TIERS:
        # 鱼竿的数量就是剩余耐久
        rows.append((rod.item, f"{rod.name}鱼竿", inventory.get(rod.item, 0)))
    for tier in CHEST_TIERS:
        rows.append((key_item(tier), f"{tier.name}钥匙", inventory.get(key_item(tier), 0)))
    for tier in CHEST_TIERS:
        rows.append(
            (ticket_item(tier), f"{tier.name}券", inventory.get(ticket_item(tier), 0))
        )
    for incense in INCENSE_TIERS:
        rows.append((incense.item, incense.name, inventory.get(incense.item, 0)))
    for entry in SHOP_ITEMS:
        if entry.key in ("charm_rare", "charm_chest", "skin_knock", "bait_plus"):
            rows.append((entry.item, entry.name, inventory.get(entry.item, 0)))
    rows.append(("bait", "鱼饵", stat.bait))
    rows.append(("fragment", "碎片", box.pieces))

    entries = entries_of(rows)
    caption = (
        f"> 功德 **{num(merit_row.merit if merit_row else 0)}**　"
        f"积分 **{num(point_row.score if point_row else 0)}**　"
        f"碎片 **{box.pieces}/{need}**"
    )
    if not entries:
        return panel(
            "## 🎒 行囊\n\n空空如也。\n\n"
            f"发 `{cmd_text('商店')}` 可以买香、钥匙、抛竿券和各种符。",
            [[btn("商店", "商店"), btn("回首页", "首页")]],
        )

    image = await bag_card("行囊", "打到的、买到的都在这", entries)
    if image is None:  # 理论上不会发生（entries 非空时一定出图）
        return panel("## 🎒 行囊\n\n> 图标生成失败了，先看文字版。", [[btn("商店", "商店")]])

    caption = "\n".join(
        [
            caption,
            "",
            f"> 卖东西用 `{cmd_text('出售')}`（在仓库里），买东西用 `{cmd_text('商店')}`。",
        ]
    )
    # 图和文字用 with_image 合成一条：markdown 段会被降级成 text，
    # 否则桥接端发图时会把正文吞掉
    return with_image(
        image,
        panel(
            caption,
            [
                [btn("商店", "商店"), btn("鱼竿", "鱼竿"), btn("仓库", "仓库")],
                [btn("钥匙", "钥匙"), btn("成就", "成就"), btn("回首页", "首页")],
            ],
        ),
    )


def shop_currency_of(text: str) -> str:
    """从命令文本里判断用哪套货币（含「功德」就用功德）。"""
    return "merit" if "功德" in text else "point"


def incense_shop_line() -> str:
    """上香提示里复用的香价目一行。"""
    return "　".join(
        f"{tier.emoji}{tier.name} {tier.price}" for tier in INCENSE_TIERS
    )
