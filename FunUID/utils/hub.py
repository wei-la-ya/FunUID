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
from ..utils.points import point_line
from ..utils.shop import merit_price
from ..utils.water import unlocked_waters
from ..utils.logic import is_water_unlocked
from ..utils.achievements import achievement_lines, check_achievements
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
    # 解锁进度看**已买断的钓点凭证**（消耗制：功德或积分付一次，永久有效）
    unlocked_set = await unlocked_waters(user_id, bot_id, group_id)
    dex = await FunFishRecord.get_dex(user_id, bot_id, group_id)
    owned = sum(1 for row in dex if row.count > 0)
    stat = await FunFishStat.get_or_create(user_id, bot_id, group_id)
    box = await FunKeybox.get_or_create(user_id, bot_id, group_id)
    # 钥匙只认 FunItem（按等级分开存），FunKeybox.keys 是历史遗留计数
    inventory = await FunItem.list_of(user_id, bot_id, group_id)
    keys = sum(count for item_id, count in inventory.items() if item_id.startswith("key_"))

    today = today_key()
    pieces = box.pieces
    need = max(1, cfg_int("keybox_fragments"))
    water = stat.water if stat.water in WATERS else "pond"
    unlocked = sum(1 for key in WATERS if is_water_unlocked(key, unlocked_set))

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
                ["今日获得", f"+{num(today_merit)}"],
                ["累计获得", f"{num(merit_row.earned if merit_row is not None else 0)}"],
                ["钓鱼图鉴", f"**{owned} / {TOTAL_FISH}**"],
                ["累计抛竿", f"{num(stat.total_casts)} 竿"],
                ["钥匙", f"🗝️ ×{keys}" if keys else "无"],
                ["已解锁钓点", f"{unlocked} / {len(WATERS)}（买断）"],
                ["当前钓点", WATERS[water].name],
                ["谐音梗答对", f"**{num(xieyin_score)}** 题"],
                ["猪圈", f"**{len(pig_rows)} / {pig_total}**"],
                ["积分", f"**{num(point_score)}**"],
            ],
            ["left", "right"],
        ),
        "",
        hr(),
    ]

    if keys > 0:
        lines.append(f"**🗝️ 你有 {keys} 把钥匙**　随时可以开箱")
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
        [btn("舒尔特", "开始训练"), btn("守岸人", "找守岸人"), btn("鱼竿", "鱼竿"), btn("商店", "商店")],
        [btn("我的积分", "我的积分"), btn("成就", "成就"), btn("今日超能力", "今日超能力"), btn("吃什么", "吃什么"), btn("每日密码", "每日密码")],
    ])


async def maybe_drop_fragment(user_id: str, bot_id: str, group_id: str) -> str:
    """尝试掉一片钥匙碎片；集齐自动合成**木头钥匙**。"""
    if not cfg_bool("keybox_enable"):
        return ""

    today = today_key()
    need = max(1, cfg_int("keybox_fragments"))
    box, dropped, earned = await FunKeybox.add_fragment(
        user_id, bot_id, group_id, today, need,
        key_item=key_item(CHEST_TIERS[0]),
    )
    if not dropped:
        return ""
    if earned:
        # 合成出的钥匙已在 add_fragment 的同一事务里进背包，不要再单独 add
        return "\n\n🗝️ **碎片集齐，合成了一把普通钥匙！** 发 `#开宝箱` 打开它。"

    return f"\n\n🔑 掉了一片钥匙碎片（{box.pieces}/{need}）"


def _tier_merit(tier) -> tuple[int, int]:
    """该等级宝箱的功德区间：**按钥匙价格的三到八成**给。

    早先固定 300~1200，而普通钥匙只要 200 功德，等于「买钥匙 → 开箱」
    无限刷功德。现在功德只是部分返现，宝箱的真正价值在抛竿券。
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
                    "每天抛一竿或敲一下会掉碎片，碎片合成普通钥匙；"
                    "`#合成钥匙` 能把低级钥匙升一级，`#买钥匙` 也能直接买。",
                ]
            ),
            [[btn("买钥匙", "买钥匙"), btn("看钥匙", "钥匙")]],
        )

    low, high = _tier_merit(tier)
    merit_gain = random.randint(low, high) if high > low else low
    merit_gain = max(1, int(round(merit_gain * merit_multiplier())))
    # 世界事件（热潮 ×1.5）也不许把返还顶到钥匙价之上：
    # 否则「买钥匙 → 开箱」在加成期间就变成正收益，成了无限刷功德
    merit_gain = min(merit_gain, max(1, tier.price))

    # 探宝符：用掉一张，这次至少两件掉落（符本身不保证出好东西）
    _left_charm, charm_used = await FunItem.spend(
        user_id, bot_id, group_id, "charm_chest", 1
    )

    # 箱子里的东西是**抽**出来的：可能空箱，也可能一次三件
    loot = _roll_chest_loot(tier, force_two=charm_used)

    await FunMerit.add_merit(
        user_id, bot_id, group_id, merit_gain, today_key(), nickname=nickname
    )
    await FunKeybox.add_open(user_id, bot_id, group_id)
    loot_rows, merged_keys = await _apply_chest_loot(
        user_id, bot_id, group_id, tier, loot
    )

    logger.info(
        f"[FunUID] {user_id} 开{tier.name}箱：功德 {merit_gain}，"
        f"掉落 {loot or '空箱'}，合成钥匙 {merged_keys}，附赠符={charm_used}"
    )

    merit_row = await FunMerit.get_merit(user_id, bot_id, group_id)
    reward_rows = [["💰 功德（保底返现）", f"**+{num(merit_gain)}**"], *loot_rows]
    lines = [
        f"## 🎁 {tier.emoji} {tier.name}宝箱开启！",
        "",
        f"> {_chest_intro(tier)}",
        "",
        md_table(["奖励", "数量"], reward_rows, ["left", "right"]),
        "",
        hr(),
        f"剩余 {tier.name}钥匙 **{num(left)}** 把　当前功德 **{num(merit_row.merit if merit_row else 0)}**",
        "",
        "> 功德是保底返现（钥匙价的 30%~80%）；箱子里的东西是抽的，可能空手。",
    ]
    if not loot:
        lines.append(f"> {random.choice(CHEST_EMPTY_TAILS)}")
    if charm_used:
        lines.append("> 🧭 探宝符生效：本次至少两件掉落（符已用掉）。")
    lines.append(f"> {_chest_tail()}")
    lines.extend(
        achievement_lines(
            await check_achievements(user_id, bot_id, group_id)
        )
    )

    return panel("\n".join(lines), [
        [btn("去钓鱼", "抛竿"), btn("再开一个", "开宝箱"), btn("回首页", "首页")],
    ])


# 箱子里的东西是抽出来的：这里定义「出几件」和「每件是什么」。
# 件数按等级抬升：木头箱大概率空手，秘银箱经常两三件。
# 权重顺序 = 空 / 1 件 / 2 件 / 3 件
CHEST_LOOT_COUNT: Dict[int, tuple] = {
    1: (40, 45, 12, 3),
    2: (32, 45, 17, 6),
    3: (24, 40, 26, 10),
    4: (15, 35, 32, 18),
    5: (8, 27, 38, 27),
}

# 每件掉落抽一次：`(权重, 类型, 参数)`
# - ticket      同级稀有券 ×n
# - ticket_lower 降一档的稀有券（高级箱子才可能出）
# - piece       钥匙碎片 ×1~2
# - points      积分 ×(10~30) × 等级
# - key         同级钥匙 ×1（很轻，算是回本）
CHEST_LOOT_POOL: tuple = (
    (50, "ticket", (1,)),
    (12, "ticket", (2,)),
    (18, "piece", (1, 2)),
    (14, "points", (10, 30)),
    (4, "key", (1,)),
    (2, "ticket_lower", (1,)),
)

# 空箱时的自嘲（功德返现照给，所以不至于真的一无所有）
CHEST_EMPTY_TAILS = (
    "箱子是空的，只有一层灰和箱底的碎银子。",
    "你把手伸进去摸了半天，只摸到一根木刺。",
    "箱底刻着一行小字：下次一定。",
    "空的。连蜘蛛都搬走了。",
    "有人先你一步，只留下两根草绳。",
)


def _lower_tier(tier):
    """降一档的宝箱等级；本来就是木头就返回自己。"""
    index = CHEST_TIERS.index(tier)
    return CHEST_TIERS[index - 1] if index > 0 else tier


def _roll_loot_count(tier, force_two: bool = False) -> int:
    """这次出几件（0~3）。探宝符至少两件。"""
    level = max(1, min(len(CHEST_LOOT_COUNT), tier.level))
    weights = list(CHEST_LOOT_COUNT[level])
    count = random.choices([0, 1, 2, 3], weights=weights, k=1)[0]
    if force_two and count < 2:
        count = 2
    return count


def _roll_one_loot(tier) -> tuple:
    """抽一件掉落，返回 ``(类型, 数量)``。``ticket_lower`` 已换算成具体张数。"""
    weights = [row[0] for row in CHEST_LOOT_POOL]
    _weight, kind, params = random.choices(CHEST_LOOT_POOL, weights=weights, k=1)[0]
    if kind == "ticket":
        return "ticket", params[0]
    if kind == "ticket_lower":
        return "ticket_lower", _lower_tier(tier), params[0]
    if kind == "piece":
        return "piece", random.randint(params[0], params[1])
    if kind == "points":
        return "points", random.randint(params[0], params[1]) * tier.level
    return "key", params[0]


def _roll_chest_loot(tier, force_two: bool = False) -> List[tuple]:
    """整箱掉落：件数先掷，再逐件抽。返回 ``[(类型, 数量[, 等级]), ...]``。"""
    count = _roll_loot_count(tier, force_two=force_two)
    return [_roll_one_loot(tier) for _ in range(count)]


async def _apply_chest_loot(
    user_id: str, bot_id: str, group_id: str, tier, loot: List[tuple]
) -> tuple[List[List[str]], int]:
    """发货并把掉落整理成表格行，返回 ``(表格行, 合成出的木头钥匙数)``。

    同一种东西合并成一行（掉落一把钥匙 + 碎片又合出一把 → 显示「+2 把」）。
    """
    agg: Dict[tuple, int] = {}

    def tally(label: str, unit: str, amount: int) -> None:
        key = (label, unit)
        agg[key] = agg.get(key, 0) + amount

    merged_keys = 0
    for entry in loot:
        kind = entry[0]
        if kind == "ticket":
            count = entry[1]
            await FunItem.add(user_id, bot_id, group_id, ticket_item(tier), count)
            tally(f"{tier.name}抛竿券", f"张（×{tier.ticket_boost:g}）", count)
        elif kind == "ticket_lower":
            lower, count = entry[1], entry[2]
            await FunItem.add(user_id, bot_id, group_id, ticket_item(lower), count)
            tally(f"{lower.name}抛竿券", f"张（×{lower.ticket_boost:g}）", count)
        elif kind == "piece":
            pieces = entry[1]
            need = max(1, cfg_int("keybox_fragments"))
            _box, merged = await FunKeybox.add_pieces(
                user_id, bot_id, group_id, pieces, need
            )
            tally("钥匙碎片", "片", pieces)
            if merged:
                await FunItem.add(
                    user_id, bot_id, group_id, key_item(CHEST_TIERS[0]), merged
                )
                merged_keys += merged
                tally("🗝️ 普通钥匙", "把（碎片凑齐）", merged)
        elif kind == "points":
            points = entry[1]
            await FunPoint.add_points(user_id, bot_id, group_id, points)
            tally("积分", "", points)
        else:  # key
            count = entry[1]
            await FunItem.add(user_id, bot_id, group_id, key_item(tier), count)
            tally(f"{tier.name}钥匙", "把", count)

    if not agg:
        return [["箱内掉落", "**空的**"]], merged_keys
    rows = [
        [label, f"**+{amount}** {unit}".rstrip()]
        for (label, unit), amount in agg.items()
    ]
    return rows, merged_keys


# 开箱文案：按等级给画面感，纯文本，不参与任何数值
CHEST_INTRO: Dict[str, tuple] = {
    "wood": (
        "箱子发出一声闷响，木头渣子掉了一地。",
        "盖子有点卡，你用脚踩了一下才开。",
        "一打开就有股陈年木头的味道。",
        "里面铺着一层干草，压出了一道印子。",
        "锁扣早锈了，其实一掰就断。",
    ),
    "iron": (
        "铁扣弹开时「铮」了一声，手指有点麻。",
        "箱壁冰凉，敲一下能听见回声。",
        "合页响得像老门，开了半天才到位。",
        "里面还有上一层留下的锈迹。",
        "你数了数铆钉，决定不去想它们是谁钉的。",
        "铁箱比看上去沉，你换了个角度才掀开。",
    ),
    "silver": (
        "银面上映出你的脸，被拉得有点长。",
        "盖子滑开毫无声响，像本来就是开着的。",
        "箱里铺的绒布已经旧了，但还很软。",
        "光从缝里漏出来，你眯了一下眼。",
        "闩一碰就退开，像在等你。",
    ),
    "gold": (
        "箱体一亮，整个屋子都染上了金色。",
        "金边压手，你几乎要以为它自己会开。",
        "第一下没打开，第二下它自己弹了。",
        "里面那层衬布，摸起来像没沾过灰。",
        "你听见很轻的一声，像有人在很远的地方笑。",
    ),
    "mythic": (
        "光线先是从缝隙渗出来，然后箱子才开。",
        "你确定自己关过门，但它就是自己开了。",
        "里面没有任何东西在反光，却亮得刺眼。",
        "金属表面浮着一层看不懂的纹路，正在慢慢退去。",
        "有那么一瞬间，你忘了自己是来拿东西的。",
    ),
}

CHEST_TAILS = (
    "开完箱记得去抛一竿，券放着不会自己咬钩。",
    "把钥匙花在这上面，值不值？你心里大概有数。",
    "碎片还会再掉，一天一片，不着急。",
    "有人在旁边看了一眼，然后默默也去开了箱。",
    "赚了还是亏了，看你打算怎么用。",
    "箱子盖扣回去，还能听见里面空空的回响。",
)


def _chest_intro(tier) -> str:
    """按宝箱等级随机挑一句开箱描写。"""
    pool = CHEST_INTRO.get(tier.key) or CHEST_INTRO["wood"]
    return random.choice(pool)


def _chest_tail() -> str:
    """开箱结尾那句小字。"""
    return random.choice(CHEST_TAILS)


def _key_unit_price(tier, currency: str = "point") -> int:
    """一把钥匙的单价（和商店同源，改配置两处一起变）。

    - 积分价 = 宝箱等级基准价（``data.CHEST_TIERS[].price``）
    - 功德价 = 积分价 × ``key_price_merit / key_price_point``（默认 1:1 同价）

    开箱返还的功德只有基准价的 30%~80%，所以「买钥匙 → 开箱」无论如何都是亏的：
    宝箱真正的价值是同等级稀有券，不是功德。
    """
    base = max(1, tier.price)
    if currency != "merit":
        return base
    return merit_price(base)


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
    unit = _key_unit_price(tier, currency)
    price = unit * count
    unit_name = "功德" if currency == "merit" else "积分"

    if currency == "merit":
        # 原子扣款：查余额和扣钱分两步时，并发购买都能过余额检查（双花）
        spent = await FunMerit.spend_merit(user_id, bot_id, group_id, price)
        if spent < price:
            row = await FunMerit.get_merit(user_id, bot_id, group_id)
            have = row.merit if row is not None else 0
            return tip(
                f"功德不够：{count} 把{tier.name}钥匙要 {price} 功德"
                f"（{unit}/把，你有 {have}）。",
                [[btn("敲木鱼", "木鱼"), btn("签到", "签到")]],
            )
    else:
        # 先查余额再扣：spend_points 扣到 0 为止，直接扣会「钱没了、钥匙没到」
        have = await FunPoint.total_of(user_id, bot_id)
        if have < price:
            return tip(
                f"积分不够：{count} 把{tier.name}钥匙要 {price} 积分"
                f"（{unit}/把，你有 {have}，还差 {price - have}）。",
                [[btn("签到", "签到"), btn("我的积分", "我的积分")]],
            )
        spent = await FunPoint.spend_points(user_id, bot_id, group_id, price)
        if spent < price:  # 并发兜底：钱不够就把扣掉的还回去（不算进账）
            await FunPoint.refund_points(user_id, bot_id, group_id, spent)
            return tip(
                f"积分不够：{count} 把{tier.name}钥匙要 {price} 积分。",
                [[btn("签到", "签到"), btn("我的积分", "我的积分")]],
            )

    total = await FunItem.add(
        user_id, bot_id, group_id, key_item(tier), count
    )
    hints = [
        f"> 发 `#开宝箱 {tier.name}` 就能用掉一把。",
        "> 开箱的功德只按钥匙价的三到八成返还，图的是同档位的抛竿券。",
    ]
    merit_unit = _key_unit_price(tier, "merit")
    if merit_unit != unit:
        hints.append(f"> 积分价 {unit}/把，功德价 {merit_unit}/把 —— 用积分买更划算。")
    return panel(
        "\n".join(
            [
                f"## {tier.emoji} 买到了{tier.name}钥匙",
                "",
                f"> 数量：**+{count}**　现有 **{num(total)}** 把",
                f"> 花费：**{num(price)}** {unit_name}（{unit}/把）",
                "",
                *hints,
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
        return tip(
            f"{tier.name}钥匙不够：合 {times} 把{upper.name}钥匙要 {need} 把"
            f"（现有 {left}）。",
            [[btn("买钥匙", "买钥匙"), btn("看钥匙", "钥匙")]],
        )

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
        multiplier_of,
        night_multiplier,
        event_left_seconds,
    )

    now_event = current_event()
    upcoming = next_event()
    left = event_left_seconds()

    rare = multiplier_of("rare")
    gain = multiplier_of("merit") * night_multiplier()

    # 给一句「现在该干嘛」，别让玩家自己算倍率
    if rare > 1:
        advice = "**抛竿**——稀有鱼概率翻倍，手上的券也跟着放大"
    elif gain > 1:
        advice = "**敲木鱼 / 开宝箱**——功德加成正在生效"
    elif now_event.id == "moon":
        advice = "月圆只在 **20:00–03:00** 生效，白天先攒鱼饵"
    elif rare < 1:
        advice = "先攒着——寒潮里抛竿不太划算，敲木鱼不受影响"
    else:
        advice = "随便玩，加成很平，正好清清鱼饵"

    lines = [
        "## 🌍 世界事件",
        "",
        f"> 当前：**{now_event.name}**（{format_left(left)}）",
        f"> 效果：{now_event.effect}",
        "",
        md_table(
            ["现在生效", "倍率"],
            [
                ["钓鱼稀有率", f"×{rare:g}"],
                ["功德收益（已含夜间）", f"×{gain:g}"],
            ],
            ["left", "right"],
        ),
        "",
        hr(),
        f"> 下一场：**{upcoming.name}**（{upcoming.effect}）",
        "",
        "**它是怎么转的**",
        "",
        "- 全服统一按 90 分钟一档，所有群看到的事件完全一样，不是随机抽的",
        "- 每三档会插一个「☁️ 平静」，所以加成有起有伏，不会一直高",
        "- 加成只作用于对应玩法：渔汛/寒潮管钓鱼稀有度，月圆管夜间功德，热潮管所有功德",
        f"- 现在最划算：{advice}",
    ]

    return panel("\n".join(lines), [
        [btn("去钓鱼", "抛竿"), btn("敲木鱼", "木鱼")],
        [btn("回首页", "首页")],
    ])


async def home(user_id: str, bot_id: str, group_id: str) -> List[Message]:
    """系统主页。"""
    return await wallet(user_id, bot_id, group_id)
