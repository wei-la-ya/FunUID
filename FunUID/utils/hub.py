"""FunUID 串联层：钱包、开箱、系统主页。

四个玩法各自独立时只是玩具。这一层把它们接成一条线：

    木鱼敲 ─┐
    开箱   ─┼→ 功德账本─┬→ 解锁水域 → 钓鱼
    开箱   ─┘                  └→ 上香

    钓鱼/木鱼 → 碎片 → 钥匙 → 开箱 → 稀有券 → 钓鱼
    世界事件（渔汛/月圆/热潮/寒潮）→ 影响功德与稀有鱼概率，积分保持独立
"""

import random
from typing import Dict, List

from gsuid_core.logger import logger
from gsuid_core.models import Message

from ..utils.msg import hr, btn, panel, tip, text_msg
from ..utils.data import (
    WATERS,
    CHEST_TIERS,
    TOTAL_FISH,
    key_item,
    next_tier,
    tier_of,
    ticket_item,
)
from ..utils.logic import num, md_table, today_key, event_line, merit_multiplier
from ..utils.points import point_title
from ..funuid_config import cfg_int, cfg_str, cfg_bool
from ..utils.pig_resource import catalog as pig_catalog
from ..utils.database.models import (
    FunItem,
    FunMerit,
    FunPoint,
    FunKeybox,
    FunFishStat,
    FunFishRecord,
    FunXieyinScore,
    FunPigCollection,
)


async def wallet(user_id: str, bot_id: str, group_id: str) -> List[Message]:
    """钱包：一屏看完所有进度，这是「一个系统」的门面。"""
    merit_row = await FunMerit.get_merit(user_id, bot_id, group_id)
    merit = merit_row.merit if merit_row is not None else 0
    today_merit = merit_row.today_merit if merit_row is not None and merit_row.today_date == today_key() else 0

    dex = await FunFishRecord.get_dex(user_id, bot_id, group_id)
    owned = sum(1 for row in dex if row.count > 0)
    stat = await FunFishStat.get_or_create(user_id, bot_id, group_id)
    box = await FunKeybox.get_or_create(user_id, bot_id, group_id)

    today = today_key()
    pieces = box.pieces
    need = max(1, cfg_int("keybox_fragments"))
    water = stat.water if stat.water in WATERS else "pond"
    unlocked = sum(1 for key in WATERS if merit >= WATERS[key].unlock_merit)

    # 移植玩法也进同一张进度表：谐音梗积分、猪圈收藏率
    xieyin_row = await FunXieyinScore.get_score(user_id, bot_id, group_id)
    xieyin_score = xieyin_row.score if xieyin_row is not None else 0
    pig_rows = await FunPigCollection.list_all(user_id, bot_id)
    pig_total = len(pig_catalog())
    point_row = await FunPoint.get_points(user_id, bot_id, group_id)
    point_score = point_row.score if point_row is not None else 0

    lines = [
        f"## {cfg_str('prefix_hint')} 我的进度",
        "",
        md_table(
            ["项目", "数值"],
            [
                ["功德", f"**{num(merit)}**"],
                ["今日功德", f"+{num(today_merit)}"],
                ["钓鱼图鉴", f"**{owned} / {TOTAL_FISH}**"],
                ["累计抛竿", f"{num(stat.total_casts)} 竿"],
                ["钥匙", f"🗝️ ×{box.keys}" if box.keys else "无"],
                ["已解锁钓点", f"{unlocked} / {len(WATERS)}"],
                ["当前钓点", WATERS[water].name],
                ["谐音梗答对", f"**{num(xieyin_score)}** 题"],
                ["猪圈", f"**{len(pig_rows)} / {pig_total}**"],
                ["积分", f"**{num(point_score)}**（{point_title(point_score)}）"],
            ],
            ["left", "right"],
        ),
        "",
        hr(),
    ]

    if box.keys > 0:
        lines.append(f"**🗝️ 你有 {box.keys} 把钥匙**　随时可以开箱")
    elif pieces >= need:
        lines.append("**🔑 钥匙已集齐**")
    elif box.last_drop != today:
        lines.append(f"**{'🔒' * need}**　今天还有一片没领，去抛一竿")
    else:
        lines.append(f"**{'🔑' * pieces}{'🔒' * (need - pieces)}**　今天的碎片到手了，还差 {need - pieces} 片")

    if cfg_bool("hub_show_event"):
        lines.extend(["", f"> {event_line()}"])

    return panel("\n".join(lines), [
        [btn("抛竿", "抛竿"), btn("图鉴", "图鉴"), btn("换钓点", "钓点")],
        [btn("敲木鱼", "木鱼"), btn("签到", "签到"), btn("开箱", "开宝箱")],
        [btn("谐音梗", "谐音梗"), btn("今日小猪", "今日小猪"), btn("猪圈", "猪圈")],
        [btn("舒尔特", "开始训练"), btn("守岸人", "找守岸人"), btn("守岸人榜", "守岸人排行"), btn("我的积分", "我的积分")],
        [btn("今日超能力", "今日超能力"), btn("吃什么", "吃什么"), btn("每日密码", "每日密码")],
    ])


async def maybe_drop_fragment(user_id: str, bot_id: str, group_id: str) -> str:
    """尝试掉一片钥匙碎片；集齐自动合成**木头钥匙**。"""
    if not cfg_bool("keybox_enable"):
        return ""

    today = today_key()
    need = max(1, cfg_int("keybox_fragments"))
    box, dropped, earned = await FunKeybox.add_fragment(
        user_id, bot_id, group_id, today, need
    )
    if not dropped:
        return ""
    if earned:
        await FunItem.add(
            user_id, bot_id, group_id, key_item(CHEST_TIERS[0]), 1
        )
        return "\n\n🗝️ **碎片集齐，合成了一把木头钥匙！** 发 `#开宝箱` 打开它。"

    return f"\n\n🔑 掉了一片钥匙碎片（{box.pieces}/{need}）"


def _tier_merit(tier) -> tuple[int, int]:
    """该等级宝箱的功德区间：**按钥匙价格的三到八成**给。

    早先固定 300~1200，而木头钥匙只要 100 功德，等于「买钥匙 → 开箱」
    无限刷功德。现在功德只是部分返现，宝箱的真正价值在稀有券。
    """
    base = max(1, tier.price)
    return int(base * 0.3), int(base * 0.8)


async def open_box(
    user_id: str,
    bot_id: str,
    group_id: str,
    nickname: str = "",
    tier_key: str = "wood",
) -> List[Message]:
    """按等级开箱：消耗对应钥匙，功德 / 稀有券 / 附赠都按等级放大。"""
    if not cfg_bool("keybox_enable"):
        return tip("钥匙宝箱未开启。", [[btn("娱乐菜单", "娱乐菜单"), btn("回首页", "首页")]])

    tier = tier_of(tier_key)
    left, ok = await FunItem.spend(
        user_id, bot_id, group_id, key_item(tier), 1
    )
    if not ok:
        return panel(
            "\n".join(
                [
                    f"## 🎁 {tier.name}宝箱",
                    "",
                    f"> 你没有 **{tier.name}钥匙**。",
                    "",
                    "每天抛一竿或敲一下会掉碎片，碎片合成木头钥匙；"
                    "`#合成钥匙` 能把低级钥匙升一级，`#买钥匙` 也能直接买。",
                ]
            ),
            [[btn("买钥匙", "买钥匙"), btn("看钥匙", "钥匙")]],
        )

    low, high = _tier_merit(tier)
    merit_gain = random.randint(low, high) if high > low else low
    merit_gain = max(1, int(round(merit_gain * merit_multiplier())))

    ticket_count = random.randint(1, 3)
    await FunItem.add(
        user_id, bot_id, group_id, ticket_item(tier), ticket_count
    )
    await FunMerit.add_merit(
        user_id, bot_id, group_id, merit_gain, today_key(), nickname=nickname
    )
    await FunKeybox.add_open(user_id, bot_id, group_id)

    extras = _roll_chest_extras(tier)
    pieces = extras.pop("__pieces__", 0)
    points = extras.pop("__points__", 0)
    for item_id, amount in extras.items():
        await FunItem.add(user_id, bot_id, group_id, item_id, amount)
    if pieces:
        await FunKeybox.add_pieces(user_id, bot_id, group_id, pieces)
    if points:
        await FunPoint.add_points(user_id, bot_id, group_id, points)

    logger.info(
        f"[FunUID] {user_id} 开{tier.name}箱：功德 {merit_gain}，"
        f"{tier.name}券 {ticket_count}，附赠 {extras}"
    )

    reward_rows = [
        ["功德", f"**+{num(merit_gain)}**"],
        [f"{tier.name}稀有券", f"**{ticket_count} 张**"],
    ]
    for item_id, amount in extras.items():
        reward_rows.append([_item_label(item_id), f"**+{amount}**"])
    if pieces:
        reward_rows.append(["钥匙碎片", f"**+{pieces}** 片"])
    if points:
        reward_rows.append(["积分", f"**+{points}**"])

    merit_row = await FunMerit.get_merit(user_id, bot_id, group_id)
    lines = [
        f"## 🎁 {tier.emoji} {tier.name}宝箱开启！",
        "",
        "> 箱子发出一声闷响，里面是——",
        "",
        md_table(["奖励", "数量"], reward_rows, ["left", "right"]),
        "",
        hr(),
        f"剩余 {tier.name}钥匙 **{num(left)}** 把　当前功德 **{num(merit_row.merit if merit_row else 0)}**",
        "",
        f"> {tier.name}稀有券：下一竿自动使用，稀有率 ×{tier.ticket_boost:g}。",
    ]

    return panel("\n".join(lines), [
        [btn("去钓鱼", "抛竿"), btn("再开一个", "开宝箱"), btn("回首页", "首页")],
    ])


# 宝箱附赠池
CHEST_EXTRAS = ("ticket", "pieces", "key", "points")


def _item_label(item_id: str) -> str:
    """物品 id → 中文名。"""
    if item_id.startswith("key_"):
        return f"{tier_of(item_id[4:]).name}钥匙"
    if item_id.startswith("ticket_"):
        return f"{tier_of(item_id[7:]).name}稀有券"
    return item_id


def _roll_chest_extras(tier) -> Dict[str, int]:
    """随机抽 1～2 种附赠：同级券 / 碎片 / 同级钥匙 / 积分。"""
    picked = random.sample(CHEST_EXTRAS, k=random.randint(1, 2))
    extras: Dict[str, int] = {}
    for kind in picked:
        if kind == "ticket":
            extras[ticket_item(tier)] = random.randint(1, 2)
        elif kind == "pieces":
            extras["__pieces__"] = random.randint(1, 3)
        elif kind == "key":
            extras[key_item(tier)] = 1
        else:
            extras["__points__"] = random.randint(5, 20) * tier.level
    return extras


async def buy_key(
    user_id: str,
    bot_id: str,
    group_id: str,
    count: int = 1,
    currency: str = "point",
    tier_key: str = "wood",
) -> List[Message]:
    """用积分 / 功德买指定等级的钥匙。"""
    if not cfg_bool("keybox_enable"):
        return tip("钥匙宝箱未开启。", [[btn("娱乐菜单", "娱乐菜单"), btn("回首页", "首页")]])

    tier = tier_of(tier_key)
    count = max(1, min(20, count))
    unit = tier.price
    price = unit * count
    today = today_key()

    if currency == "merit":
        row = await FunMerit.get_merit(user_id, bot_id, group_id)
        have = row.merit if row is not None else 0
        if have < price:
            return tip(f"功德不够：{count} 把{tier.name}钥匙要 {price} 功德（你有 {have}）。", [[btn("敲木鱼", "木鱼"), btn("签到", "签到")]])
        await FunMerit.add_merit(user_id, bot_id, group_id, -price, today)
    else:
        spent = await FunPoint.spend_points(user_id, bot_id, group_id, price)
        if spent < price:
            return tip(f"积分不够：{count} 把{tier.name}钥匙要 {price} 积分（只扣到 {spent}）。", [[btn("签到", "签到"), btn("我的积分", "我的积分")]])

    total = await FunItem.add(
        user_id, bot_id, group_id, key_item(tier), count
    )
    return panel(
        "\n".join(
            [
                f"## {tier.emoji} 买到了{tier.name}钥匙",
                "",
                f"> 数量：**+{count}**　现有 **{num(total)}** 把",
                f"> 花费：**{num(price)}** {'功德' if currency == 'merit' else '积分'}",
                "",
                f"> 发 `#开宝箱 {tier.name}` 就能用掉一把。",
            ]
        ),
        [[btn("开宝箱", "开宝箱"), btn("回首页", "首页")]],
    )


async def craft_key(
    user_id: str, bot_id: str, group_id: str, tier_key: str = "wood", times: int = 1
) -> List[Message]:
    """低级钥匙 ×3 → 高一级钥匙 ×1（一级一级升）。"""
    if not cfg_bool("keybox_enable"):
        return tip("钥匙宝箱未开启。", [[btn("娱乐菜单", "娱乐菜单"), btn("回首页", "首页")]])

    tier = tier_of(tier_key)
    upper = next_tier(tier)
    if upper is None:
        return tip(f"{tier.name}钥匙已经是最高级，没法再合。", [[btn("钥匙", "钥匙"), btn("回首页", "首页")]])

    times = max(1, min(10, times))
    need = 3 * times
    left, ok = await FunItem.spend(user_id, bot_id, group_id, key_item(tier), need)
    if not ok:
        return tip(f"{tier.name}钥匙不够：合 {times} 把{upper.name}钥匙要 {need} 把（现有 {left}）。", [[btn("买钥匙", "买钥匙"), btn("看钥匙", "钥匙")]])

    total = await FunItem.add(
        user_id, bot_id, group_id, key_item(upper), times
    )
    return panel(
        "\n".join(
            [
                f"## ⚒️ 合成成功",
                "",
                f"> {tier.name}钥匙 **-{need}**（剩 {left}）",
                f"> {upper.name}钥匙 **+{times}**（现有 {total}）",
                "",
                f"> 发 `#开宝箱 {upper.name}` 打开{upper.name}宝箱。",
            ]
        ),
        [[btn("开宝箱", "开宝箱"), btn("看钥匙", "钥匙")]],
    )


async def event_panel() -> List[Message]:
    """世界事件面板：当前事件 + 剩余时间 + 下一场预告。

    事件不是随机触发的，也不是管理员手动开的：全服按 **90 分钟一个时间槽**
    用时间戳哈希决定，每 3 个槽插一个「平静」，所以同一条时间线上
    所有群、所有机器看到的事件完全一致。
    """
    from ..utils.logic import (
        current_event,
        next_event,
        format_left,
        event_left_seconds,
    )

    now_event = current_event()
    upcoming = next_event()
    left = event_left_seconds()

    lines = [
        "## 🌍 世界事件",
        "",
        f"> 当前：**{now_event.name}**（{format_left(left)}）",
        f"> 效果：{now_event.effect}",
        "",
        hr(),
        f"> 下一场：**{upcoming.name}**（{upcoming.effect}）",
        "",
        "**怎么来的**",
        "",
        "- 全服统一按 90 分钟一个时间槽，用时间戳哈希选事件，**不是随机触发**",
        "- 每 3 个槽会插一个「☁️ 平静」，所以加成有起伏",
        "- 倍率只作用于对应玩法：`rare` 影响钓鱼稀有率，`merit`/`night` 影响功德收益",
    ]

    return panel("\n".join(lines), [
        [btn("去钓鱼", "抛竿"), btn("敲木鱼", "木鱼")],
        [btn("回首页", "首页")],
    ])


async def home(user_id: str, bot_id: str, group_id: str) -> List[Message]:
    """系统主页。"""
    return await wallet(user_id, bot_id, group_id)
