"""FunUID 钓鱼：图鉴、抛竿、钓点。

原 Yunzai 版把图鉴与统计放在扁平 JSON 里，这里改成 SQLModel：
``FunFishRecord`` 存图鉴（每鱼一行），``FunFishStat`` 存当日/累计竿数、当前钓点、稀有券。
"""

import time
import base64
from typing import Dict, List, Optional, Sequence

from gsuid_core.logger import logger
from gsuid_core.models import Message

from ..utils.msg import tip, ActionResult, hr, btn, panel, tip, text_msg
from ..utils.dex_card import dex_card
from ..utils.points import award_points
from ..utils.data import (
    FISH,
    WATERS,
    TOTAL_FISH,
    CHEST_TIERS,
    ChestTier,
    FISH_BY_ID,
    SELL_PRICE,
    key_item,
    pool_of,
    rarity_of,
    tier_of,
    ticket_item,
)
from ..utils.logic import (
    num,
    md_table,
    fish_meta,
    roll_fish,
    today_key,
    cast_merit,
    event_line,
    merit_multiplier,
    dex_summary,
    multiplier_of,
    is_water_unlocked,
)
from ..funuid_config import cfg_int, cfg_bool
from ..utils.database.models import (
    FunItem,
    FunMerit,
    FunPoint,
    FunKeybox,
    FunFishStat,
    FunFishRecord,
)

# 稀有抛竿券的加成倍率（来自开箱奖励）
RARE_TICKET_BOOST = 5.0
_CAST_LAST: Dict[str, float] = {}

# 每种稀有度钓到后给的功德倍率
RARITY_MERIT = {"common": 1, "rare": 3, "epic": 8, "legend": 25, "treasure": 60}


def _merit_of(row: FunMerit | None) -> int:
    return row.merit if row is not None else 0


def _daily_bait() -> int:
    """每天送的鱼饵数量（= 每天能免费钓几竿）。"""
    return max(0, cfg_int("fish_bait_daily") or 5)


def _bait_price(currency: str = "point") -> int:
    """鱼饵价格：积分与功德同价。"""
    return max(1, cfg_int("fish_bait_price") or 50)


async def buy_bait(
    user_id: str, bot_id: str, group_id: str, count: int = 1, currency: str = "point"
) -> List[Message]:
    """买鱼饵：``currency`` 为 point（积分）或 merit（功德）。"""
    if not cfg_bool("fish_enable"):
        return tip("钓鱼功能未开启。", [[btn("娱乐菜单", "娱乐菜单"), btn("回首页", "首页")]])

    count = max(1, min(50, count))
    price = _bait_price(currency) * count
    today = today_key()
    daily_bait = _daily_bait()

    if currency == "merit":
        row = await FunMerit.get_merit(user_id, bot_id, group_id)
        if _merit_of(row) < price:
            return tip(f"功德不够：买 {count} 个鱼饵要 {price} 功德。", [[btn("敲木鱼", "木鱼"), btn("签到", "签到")]])
        await FunMerit.add_merit(user_id, bot_id, group_id, -price, today)
    else:
        spent = await FunPoint.spend_points(user_id, bot_id, group_id, price)
        if spent < price:
            return tip(f"积分不够：买 {count} 个鱼饵要 {price} 积分。", [[btn("签到", "签到"), btn("我的积分", "我的积分")]])

    stat = await FunFishStat.add_bait(
        user_id, bot_id, group_id, count, today, daily_bait
    )
    return panel(
        "\n".join(
            [
                "## 🪱 买了鱼饵",
                "",
                f"> 数量：**+{count}**　现有 **{stat.bait}** 个",
                f"> 花费：**{price}** {'功德' if currency == 'merit' else '积分'}",
                "",
                f"> 每天免费送 **{daily_bait}** 个；积分和功德同价，"
                f"一个 {_bait_price()}。",
                f"> 抛竿冷却 {max(0, cfg_int('fish_cooldown'))} 秒。",
            ]
        ),
        [
            [btn("抛竿", "抛竿"), btn("仓库", "仓库")],
            [btn("回首页", "首页")],
        ],
    )


async def _consume_best_ticket(
    user_id: str, bot_id: str, group_id: str
) -> Optional[ChestTier]:
    """从最高级往下找一张稀有券，扣掉并返回对应等级。"""
    for tier in reversed(CHEST_TIERS):
        _left, ok = await FunItem.spend(
            user_id, bot_id, group_id, ticket_item(tier), 1
        )
        if ok:
            return tier
    return None


def _ticket_summary(inventory: Dict[str, int]) -> str:
    """背包里的稀有券一览。"""
    parts = [
        f"{tier.name}×{inventory[ticket_item(tier)]}"
        for tier in CHEST_TIERS
        if inventory.get(ticket_item(tier))
    ]
    return "、".join(parts) if parts else "无"


async def _inventory(user_id: str, bot_id: str, group_id: str) -> Dict[str, int]:
    return await FunItem.list_of(user_id, bot_id, group_id)


async def do_cast(
    user_id: str,
    bot_id: str,
    group_id: str,
    nickname: str = "",
    force_ticket: bool = False,
) -> ActionResult:
    """抛一竿。``nickname`` 允许为空串（私聊 / 适配器没给昵称）。"""
    if not cfg_bool("fish_enable"):
        return ActionResult(tip("钓鱼功能未开启。", [[btn("娱乐菜单", "娱乐菜单"), btn("回首页", "首页")]]))

    cooldown_key = f"{bot_id}:{user_id}"
    now = time.monotonic()
    cooldown = max(0, cfg_int("fish_cooldown"))
    last_cast = _CAST_LAST.get(cooldown_key)
    left = cooldown - (now - last_cast) if last_cast is not None else 0
    if left > 0:
        return ActionResult(
            tip(
                f"⏳ 抛竿冷却中，还要等 {int(left) + 1} 秒。",
                [[btn("看钓点", "钓点"), btn("仓库", "仓库")], [btn("回首页", "首页")]],
            )
        )

    stat = await FunFishStat.get_or_create(user_id, bot_id, group_id)
    today = today_key()
    cap = cfg_int("fish_daily_cap")
    daily_bait = _daily_bait()

    if cap > 0 and stat.today_date == today and stat.today_casts >= cap:
        return ActionResult(tip(f"今天已经钓了 {cap} 竿，鱼也要休息。", [[btn("看图鉴", "图鉴"), btn("回首页", "首页")]]))

    water = stat.water if stat.water in WATERS else "pond"
    merit_row = await FunMerit.get_merit(user_id, bot_id, group_id)
    if not is_water_unlocked(water, _merit_of(merit_row)):
        return ActionResult(tip(
            f"{WATERS[water].name} 还没解锁，需要累计功德 {WATERS[water].unlock_merit}。",
            [[btn("换钓点", "钓点"), btn("敲木鱼攒功德", "木鱼")]],
        ))

    # 鱼饵：每天送 fixed 个，用完要买
    stat, has_bait = await FunFishStat.consume_bait(
        user_id, bot_id, group_id, today, daily_bait
    )
    if not has_bait:
        return ActionResult(
            tip(
                f"🎣 鱼饵用完了（每天送 {daily_bait} 个）。\n"
                f"发 `#买鱼饵` 用积分买，或 `买鱼饵 功德` 用功德买。",
                [[btn("买鱼饵", "买鱼饵"), btn("回首页", "首页")]],
            )
        )

    # DB 检查期间可能另一个请求已成功抛竿；在同步点再次确认避免并发双结算。
    last_cast = _CAST_LAST.get(cooldown_key)
    left = cooldown - (time.monotonic() - last_cast) if last_cast is not None else 0
    if left > 0:
        return ActionResult(
            tip(
                f"⏳ 抛竿冷却中，还要等 {int(left) + 1} 秒。",
                [[btn("看钓点", "钓点"), btn("仓库", "仓库")], [btn("回首页", "首页")]],
            )
        )
    _CAST_LAST[cooldown_key] = time.monotonic()
    if len(_CAST_LAST) > 3000:
        for stale_key, stamp in list(_CAST_LAST.items()):
            if now - stamp > 120:
                _CAST_LAST.pop(stale_key, None)

    # 稀有券：默认每竿自动用**最高级**一张；关掉自动后可用「#用券」手动指定
    used_ticket = None
    boost = multiplier_of("rare")
    want_ticket = force_ticket or cfg_bool("fish_ticket_auto")
    if want_ticket:
        used_ticket = await _consume_best_ticket(user_id, bot_id, group_id)
        if used_ticket is not None:
            boost *= used_ticket.ticket_boost

    fish = roll_fish(water, boost)
    if fish is None:
        return ActionResult(tip("这个钓点好像没有鱼……换个钓点看看。", [[btn("换钓点", "钓点")]]))

    record = await FunFishRecord.add_catch(user_id, bot_id, group_id, fish.id)
    is_new = record.count == 1
    stat = await FunFishStat.consume_cast(user_id, bot_id, group_id, today)

    gain = cast_merit(fish.rarity, merit_multiplier(), cfg_int("fish_merit"))
    merit_row = await FunMerit.add_merit(user_id, bot_id, group_id, gain, today, nickname=nickname)

    owned = len(await FunFishRecord.get_dex(user_id, bot_id, group_id))
    rarity = rarity_of(fish.rarity)

    lines = [
        "## 🎣 新鱼入图鉴！" if is_new else "## 🎣 钓鱼",
        "",
        f"> ～～～～～～ 🎣　{WATERS[water].name}",
        "",
        f"钓到：**{fish.emoji} {fish.name}**（{rarity.label} {rarity.stars}）",
        "",
        f"> {fish.desc}",
        "",
        hr(),
        f"今日第 **{stat.today_casts}** 竿　图鉴 **{owned} / {TOTAL_FISH}**",
        f"鱼饵 **{stat.bait}** 个　功德 **+{gain}**　当前 **{num(merit_row.merit)}**",
    ]

    if used_ticket is not None:
        lines.extend(["", f"🎫 用掉一张 **{used_ticket.name}稀有券**（稀有率 ×{used_ticket.ticket_boost:g}）"])

    lines.extend([
        "",
        "📖 **第一次钓到，已记入图鉴**" if is_new else f"这条你已经钓过 **{record.count}** 次了",
    ])

    logger.info(f"[FunUID] {user_id} 在 {water} 钓到 {fish.name}({fish.rarity})")

    return ActionResult(
        panel("\n".join(lines), [
            [btn("再抛一竿", "抛竿"), btn("换个钓点", "钓点"), btn("看图鉴", "图鉴")],
            [btn("买鱼饵", "买鱼饵"), btn("仓库", "仓库"), btn("钥匙", "钥匙")],
            [btn("回首页", "首页")],
        ]),
        succeeded=True,
    )


async def warehouse_panel(user_id: str, bot_id: str, group_id: str) -> List[Message]:
    """我的仓库：钓到的鱼 / 物品按稀有度列出可出售数量与回收价。"""
    if not cfg_bool("fish_enable"):
        return tip("钓鱼功能未开启。", [[btn("娱乐菜单", "娱乐菜单"), btn("回首页", "首页")]])

    stock = await FunFishRecord.warehouse(user_id, bot_id, group_id)
    if not stock:
        return panel(
            "## 🎒 我的仓库\n\n> 仓库是空的，先去抛几竿。\n\n"
            "> 钓到的鱼和物品会先进仓库，`#出售 <名字>` 能换积分。",
            [[btn("抛竿", "抛竿"), btn("图鉴", "图鉴")]],
        )

    rows: List[Sequence[str]] = []
    total_value = 0
    for fish_id, count in sorted(stock.items(), key=lambda item: -SELL_PRICE.get(FISH_BY_ID[item[0]].rarity, 1)):
        fish = FISH_BY_ID.get(fish_id)
        if fish is None:
            continue
        unit = SELL_PRICE.get(fish.rarity, 1)
        subtotal = unit * count
        total_value += subtotal
        rows.append([
            fish.name,
            rarity_of(fish.rarity).label,
            f"×{count}",
            f"{unit}",
            f"{subtotal}",
        ])

    content = "\n".join([
        "## 🎒 我的仓库",
        "",
        f"可出售总价值 **{num(total_value)}** 积分（与功德同价）",
        "",
        md_table(["物品", "稀有", "数量", "单价", "小计"], rows, ["left", "center", "right", "right", "right"]),
        "",
        hr(),
        "> `#出售 <名字> [数量]` 卖指定物品；`#出售 全部` 一键清仓。",
        "> 图鉴收集记录不会因为出售而消失。",
    ])

    return panel(content, [
        [btn("抛竿", "抛竿"), btn("图鉴", "图鉴")],
        [btn("全部出售", "出售 全部"), btn("回首页", "首页")],
    ])


async def sell_items(
    user_id: str, bot_id: str, group_id: str, keyword: str, amount: int = 1
) -> List[Message]:
    """出售仓库里的鱼 / 物品换积分。"""
    if not cfg_bool("fish_enable"):
        return tip("钓鱼功能未开启。", [[btn("娱乐菜单", "娱乐菜单"), btn("回首页", "首页")]])

    stock = await FunFishRecord.warehouse(user_id, bot_id, group_id)
    if not stock:
        return tip("仓库是空的，先去抛几竿。", [[btn("抛竿", "抛竿")]])

    keyword = keyword.strip()
    targets: List[str] = []
    if keyword in ("全部", "all", ""):
        targets = list(stock)
        amount = 10**9
    else:
        for fish_id, count in stock.items():
            fish = FISH_BY_ID.get(fish_id)
            if fish and (keyword == fish.name or keyword == fish.id or keyword in fish.name):
                targets.append(fish_id)
        if not targets:
            return tip(
                f"仓库里没有「{keyword}」。发 `#仓库` 看看有什么。",
                [[btn("仓库", "仓库"), btn("抛竿", "抛竿")]],
            )

    total_gain = 0
    total_sold = 0
    for fish_id in targets:
        fish = FISH_BY_ID[fish_id]
        sold, ok = await FunFishRecord.sell(user_id, bot_id, group_id, fish_id, amount)
        if not ok:
            continue
        total_sold += sold
        total_gain += SELL_PRICE.get(fish.rarity, 1) * sold

    if total_sold == 0:
        return tip("没卖出去，仓库里没有可卖的存量。", [[btn("仓库", "仓库")]])

    _gain, total_points = await award_points(
        user_id, bot_id, group_id, total_gain
    )
    return panel(
        "\n".join([
            "## 💰 出售完成",
            "",
            f"> 卖出 **{total_sold}** 件，获得 **+{total_gain}** 积分",
            f"> 当前积分 **{num(total_points)}**",
            "",
            "> 积分与功德同价：钓到同稀有度给的功德和这里的售价一致。",
        ]),
        [[btn("仓库", "仓库"), btn("抛竿", "抛竿")], [btn("回首页", "首页")]],
    )


async def water_list(user_id: str, bot_id: str, group_id: str) -> List[Message]:
    """钓点列表。"""
    if not cfg_bool("fish_enable"):
        return tip("钓鱼功能未开启。", [[btn("娱乐菜单", "娱乐菜单"), btn("回首页", "首页")]])
    merit_row = await FunMerit.get_merit(user_id, bot_id, group_id)
    merit = _merit_of(merit_row)
    dex = await FunFishRecord.get_dex(user_id, bot_id, group_id)
    owned_map: Dict[str, int] = {row.fish_id: row.count for row in dex}

    rows: List[Sequence[str]] = []
    for key, water in WATERS.items():
        owned = sum(1 for fish in pool_of(key) if owned_map.get(fish.id, 0) > 0)
        status = dex_summary(key, owned) if is_water_unlocked(key, merit) else f"🔒 {water.unlock_merit} 功德"
        rows.append([water.name, status, water.desc])

    content = "\n".join([
        "## 🗺️ 选择钓点",
        "",
        md_table(["钓点", "进度", "说明"], rows, ["left", "center", "left"]),
    ])

    return panel(content, [
        [btn("池塘", "切池塘"), btn("河湾", "切河湾"), btn("月牙湖", "切月牙湖")],
        [btn("外海", "切外海"), btn("温泉", "切温泉"), btn("雾泽", "切雾泽")],
        [btn("深渊", "切深渊"), btn("回首页", "首页")],
    ])


async def switch_water(user_id: str, bot_id: str, group_id: str, water_key: str) -> List[Message]:
    """切换钓点。"""
    if not cfg_bool("fish_enable"):
        return tip("钓鱼功能未开启。", [[btn("娱乐菜单", "娱乐菜单"), btn("回首页", "首页")]])
    if water_key not in WATERS:
        await FunFishStat.set_water(user_id, bot_id, group_id, "pond")
        return tip("已回到村口池塘。", [[btn("抛竿", "抛竿"), btn("钓点", "钓点")]])

    merit_row = await FunMerit.get_merit(user_id, bot_id, group_id)
    if not is_water_unlocked(water_key, _merit_of(merit_row)):
        return tip(
            f"{WATERS[water_key].name} 需要累计功德 {WATERS[water_key].unlock_merit}。",
            [[btn("换钓点", "钓点"), btn("敲木鱼攒功德", "木鱼")]],
        )

    await FunFishStat.set_water(user_id, bot_id, group_id, water_key)
    return tip(f"已切换到 {WATERS[water_key].name}。", [[btn("抛竿", "抛竿"), btn("钓点", "钓点")]])


async def dex_overview(user_id: str, bot_id: str, group_id: str) -> List[Message]:
    """图鉴总览。"""
    if not cfg_bool("fish_enable"):
        return tip("钓鱼功能未开启。", [[btn("娱乐菜单", "娱乐菜单"), btn("回首页", "首页")]])
    dex = await FunFishRecord.get_dex(user_id, bot_id, group_id)
    owned_ids = {row.fish_id for row in dex if row.count > 0}

    rows: List[Sequence[str]] = []
    for key, water in WATERS.items():
        owned = sum(1 for fish in pool_of(key) if fish.id in owned_ids)
        rows.append([water.name, dex_summary(key, owned)])

    legends = [fish for fish in FISH if fish.rarity == "legend"]
    legend_owned = sum(1 for fish in legends if fish.id in owned_ids)

    content = "\n".join([
        "## 📖 钓鱼图鉴",
        "",
        f"总收集 **{len(owned_ids)} / {TOTAL_FISH}**",
        "",
        md_table(["水域", "进度"], rows, ["left", "right"]),
        "",
        hr(),
        f"传说鱼 **{legend_owned} / {len(legends)}**",
        "",
        md_table(
            ["传说鱼", "状态"],
            [
                [
                    fish.name if fish.id in owned_ids else "🔒 ？？？",
                    "已收藏" if fish.id in owned_ids else "未发现",
                ]
                for fish in legends
            ],
            ["left", "center"],
        ),
        "",
        f"> {event_line()}",
    ])

    return panel(content, [
        [btn("池塘", "图鉴 池塘"), btn("河湾", "图鉴 河湾")],
        [btn("抛竿", "抛竿"), btn("回首页", "首页")],
    ])


async def dex_of_water(user_id: str, bot_id: str, group_id: str, water_key: str) -> List[Message]:
    """单个水域的图鉴（**出图**）：解锁的正常展示，未解锁只有黑色轮廓。"""
    if not cfg_bool("fish_enable"):
        return tip("钓鱼功能未开启。", [[btn("娱乐菜单", "娱乐菜单"), btn("回首页", "首页")]])
    if water_key not in WATERS:
        return await dex_overview(user_id, bot_id, group_id)

    dex = await FunFishRecord.get_dex(user_id, bot_id, group_id)
    owned_map = {row.fish_id: row.count for row in dex}
    pool = pool_of(water_key)

    entries = [
        (fish, owned_map.get(fish.id, 0) > 0, owned_map.get(fish.id, 0))
        for fish in pool
    ]
    owned = sum(1 for _fish, unlocked, _count in entries if unlocked)

    image = await dex_card(WATERS[water_key].name, entries, owned, len(pool))
    encoded = base64.b64encode(image).decode()
    caption = f"> 收集 **{owned} / {len(pool)}**　黑色轮廓是还没解锁的"
    return [
        Message(type="image", data=f"base64://{encoded}"),
        *panel(caption, [
            [btn("总览", "图鉴"), btn("抛竿", "抛竿")],
            [btn("换钓点", "钓点"), btn("回首页", "首页")],
        ]),
    ]


async def fish_panel(user_id: str, bot_id: str, group_id: str) -> List[Message]:
    """钓鱼主面板。"""
    if not cfg_bool("fish_enable"):
        return tip("钓鱼功能未开启。", [[btn("娱乐菜单", "娱乐菜单"), btn("回首页", "首页")]])

    stat = await FunFishStat.get_or_create(user_id, bot_id, group_id)
    merit_row = await FunMerit.get_merit(user_id, bot_id, group_id)
    dex = await FunFishRecord.get_dex(user_id, bot_id, group_id)
    inventory = await _inventory(user_id, bot_id, group_id)
    water = stat.water if stat.water in WATERS else "pond"
    owned = sum(1 for row in dex if row.count > 0)

    content = "\n".join([
        "## 🎣 钓鱼",
        "",
        md_table(
            ["项目", "数值"],
            [
                ["功德", f"**{num(_merit_of(merit_row))}**"],
                ["图鉴", f"**{owned} / {TOTAL_FISH}**"],
                ["累计抛竿", f"{num(stat.total_casts)} 竿"],
                ["当前钓点", WATERS[water].name],
                ["鱼饵", f"**{stat.bait}** 个（每天送 {_daily_bait()} 个）"],
                ["稀有券", _ticket_summary(inventory)],
            ],
            ["left", "right"],
        ),
        "",
        hr(),
        f"> {event_line()}",
    ])

    return panel(content, [
        [btn("抛竿", "抛竿"), btn("图鉴", "图鉴"), btn("换钓点", "钓点")],
        [btn("买鱼饵", "买鱼饵"), btn("用券", "用券"), btn("仓库", "仓库")],
        [btn("钥匙", "钥匙"), btn("回首页", "首页")],
    ])


async def keybox_panel(user_id: str, bot_id: str, group_id: str) -> List[Message]:
    """钥匙与碎片面板：按等级列出钥匙、稀有券，并给出合成/购买入口。"""
    need = max(1, cfg_int("keybox_fragments"))
    box = await FunKeybox.get_or_create(user_id, bot_id, group_id)
    inventory = await _inventory(user_id, bot_id, group_id)
    today = today_key()
    pieces = box.pieces
    bar = "🔑" * min(pieces, need) + "🔒" * max(0, need - pieces)

    key_rows = []
    for tier in CHEST_TIERS:
        count = inventory.get(key_item(tier), 0)
        key_rows.append([f"{tier.emoji} {tier.name}钥匙", f"**{num(count)}** 把"])

    ticket_rows = []
    for tier in CHEST_TIERS:
        count = inventory.get(ticket_item(tier), 0)
        if count:
            ticket_rows.append(
                [f"{tier.name}稀有券", f"**{count}** 张（×{tier.ticket_boost:g}）"]
            )

    lines = [
        "## 🗝️ 钥匙与宝箱",
        "",
        f"碎片　**{bar}**　{pieces} / {need}（{need} 片 = 1 把木头钥匙）",
        "",
        md_table(["钥匙", "数量"], key_rows, ["left", "right"]),
        "",
    ]

    if ticket_rows:
        lines.extend([md_table(["稀有券", "数量"], ticket_rows, ["left", "right"]), ""])

    if box.last_drop != today:
        lines.append("> 今天还有一片碎片没领 —— 去抛一竿，或者敲几下木鱼。")
    lines.append(f"> 累计开箱 **{num(box.opens)}** 次")

    lines.extend(
        [
            "",
            "**合成**：3 把低级钥匙 = 1 把高一级钥匙（`#合成钥匙 木头`）",
            "**购买**：`#买钥匙 铁 2` 用积分，`#买钥匙 铁 2 功德` 用功德",
        ]
    )

    rows = [
        [btn("开宝箱", "开宝箱"), btn("合成钥匙", "合成钥匙")],
        [btn("买钥匙", "买钥匙"), btn("抛一竿", "抛竿")],
        [btn("回首页", "首页")],
    ]
    return panel("\n".join(lines), rows)
