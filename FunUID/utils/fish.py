"""FunUID 钓鱼：图鉴、抛竿、钓点。

原 Yunzai 版把图鉴与统计放在扁平 JSON 里，这里改成 SQLModel：
``FunFishRecord`` 存图鉴（每鱼一行），``FunFishStat`` 存当日/累计竿数、当前钓点、稀有券。
"""

import io
import time
import base64
import random
import asyncio
from typing import Dict, List, Tuple, Optional, Sequence

from gsuid_core.logger import logger
from gsuid_core.models import Message

from ..utils.msg import ActionResult, hr, btn, tip, panel, with_image
from ..utils.data import (
    FISH,
    WATERS,
    ROD_TIERS,
    BAIT_TIERS,
    FISH_BY_ID,
    SELL_PRICE,
    TOTAL_FISH,
    CHEST_TIERS,
    RodTier,
    ChestTier,
    pool_of,
    key_item,
    rarity_of,
    water_item,
    ticket_item,
)
from ..utils.logic import (
    num,
    md_table,
    roll_fish,
    today_key,
    cast_merit,
    event_line,
    dex_summary,
    multiplier_of,
    merit_multiplier,
    is_water_unlocked,
)
from ..utils.water import unlocked_waters
from ..utils.points import award_points
from ..funuid_config import cfg_int, cfg_bool, cfg_float
from ..utils.sprites import strip as sprite_strip
from ..utils.cooldown import master_exempt
from ..utils.dex_card import RARITY_ORDER, dex_card, group_by_rarity
from ..utils.list_card import Row, list_card, section_card
from ..utils.achievements import achievement_lines, check_achievements
from ..utils.database.models import (
    FunItem,
    FunMerit,
    FunPoint,
    FunKeybox,
    FunFishStat,
    FunFishRecord,
    FunMeritWallet,
)

# 稀有抛竿券的加成倍率（来自开箱奖励）
RARE_TICKET_BOOST = 5.0
# 渔汛符（商店道具）：一次性 ×3 稀有率，与券、世界事件**乘算**
CHARM_RARE_BOOST = 3.0
# 稀有率倍率的硬上限：正常玩法最高 ×72（渔汛 ×2 × 秘银券 ×12 × 符 ×3），
# 这里留一截余量，防的是以后加新道具把数值叠爆
RARE_BOOST_CAP = 80.0
_CAST_LAST: Dict[str, float] = {}

# 今日钓鱼功德（进程级软上限记账）：key = (user, bot, 日期)。
# 只是防脚本无限刷的软闸，重启清零可接受；精确账本仍在 FunMerit。
_FISH_MERIT_TODAY: Dict[Tuple[str, str, str], int] = {}

# 每种稀有度钓到后给的功德倍率
RARITY_MERIT = {"common": 1, "rare": 3, "epic": 8, "legend": 25, "treasure": 60}

# 上钩那一瞬间的画面感：按稀有度分池，纯文案，不参与任何数值
CAST_FLAVOR: Dict[str, Tuple[str, ...]] = {
    "common": (
        "浮漂抖了两下就沉了，没什么悬念。",
        "拉力很轻，你甚至能单手收线。",
        "提上来的时候它还在甩尾巴，很有精神。",
        "水面连圈都没起几个，就这么上来了。",
        "手感像挂了一袋湿毛巾。",
        "你叹了口气：又是它。",
    ),
    "rare": (
        "线一下子绷紧，你差点把手里的杯子掉了。",
        "它先往深处钻，再猛地横切，绕了两圈才服气。",
        "水花炸开的一瞬间，隔壁钓位的人抬起头看你。",
        "你收线收了半分钟，胳膊开始有点酸。",
        "它出水的样子比你想的好看很多。",
        "竿尖几乎是折着的，好在没断。",
    ),
    "epic": (
        "水下像有东西在拽着你走，你被迫往前挪了两步。",
        "竿身弯成一张弓，你听见线在耳边唱歌。",
        "它浮上来时，水面像被人从底下顶开了一瞬。",
        "整片水域静了一下，然后才开始翻腾。",
        "你下意识压低了重心，像在跟它摔跤。",
        "拉锯了两分钟，最后是它先放弃。",
    ),
    "legend": (
        "水面先是一点涟漪，接着是一整圈往外推的浪。",
        "有那么三秒，你怀疑自己钓到了水底本身。",
        "竿子几乎要脱手，你换了个姿势才稳住。",
        "它出现时，周围的鱼都不动了。",
        "你听见自己的心跳，比收线声还响。",
        "这一竿，回去能讲一整年。",
    ),
    "treasure": (
        "钩子像是勾住了某段不属于这条河的历史。",
        "出水时它在光里反了一下，你没看清是什么。",
        "沉甸甸的，不像活物，但你也不敢松手。",
        "水面泛起一层不正常的微光，很快又暗下去。",
        "你把它捧在手里，忽然觉得有点凉。",
        "这玩意儿……应该不是第一次被人钓到。",
    ),
}


# 空军（什么都钓不到）的文案
MISS_LINES = [
    "浮漂动了一下，又不动了。你等了很久，什么都没发生。",
    "收线的时候轻得像没挂东西——确实没有。",
    "钩子回来的时候，饵没了，鱼也没了。",
    "水面很平静，平静得像在嘲笑你。",
    "你换了个姿势，又等了十分钟。还是空的。",
    "旁边的人钓上来第三条了，你还在第一竿。",
    "这一竿只钓上来一点水。",
    "线松了。你叹了口气，重新挂饵。",
]


def _cast_flavor(rarity: str) -> str:
    """按稀有度随机挑一句上钩描写。"""
    pool = CAST_FLAVOR.get(rarity) or CAST_FLAVOR["common"]
    return random.choice(pool)


def _merit_of(row: FunMeritWallet | None) -> int:
    return row.merit if row is not None else 0


def _daily_bait() -> int:
    """每天送的鱼饵数量（= 每天能免费钓几竿）。"""
    return max(0, cfg_int("fish_bait_daily"))


def _bait_price(currency: str = "point") -> int:
    """鱼饵价格。**积分价与功德价一致**（钓一竿只回 15~18 积分、2~3 功德，
    功德再乘锚点就没人买得起了）。

    和商店同源，免得「#买鱼饵 功德」比「#购买 鱼饵 功德」报价不一样。
    """
    return max(1, cfg_int("fish_bait_price"))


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
        # 原子扣款：余额不足一分不扣；实扣不足直接拒绝发货
        spent = await FunMerit.spend_merit(user_id, bot_id, group_id, price)
        if spent < price:
            row = await FunMerit.get_merit(user_id, bot_id, group_id)
            return tip(
                f"功德不够：买 {count} 个鱼饵要 {price} 功德（你有 {_merit_of(row)}）。",
                [[btn("敲木鱼", "木鱼"), btn("签到", "签到")]],
            )
    else:
        # 先查余额再扣：spend_points 是「扣到 0 为止」，
        # 直接扣会出现「积分被扣光、鱼饵没到手」（见 ECOSYSTEM.md 的结算约定）
        have = await FunPoint.total_of(user_id, bot_id)
        if have < price:
            return tip(
                f"积分不够：买 {count} 个鱼饵要 {price} 积分（你有 {have}，还差 {price - have}）。",
                [[btn("签到", "签到"), btn("我的积分", "我的积分")]],
            )
        spent = await FunPoint.spend_points(user_id, bot_id, group_id, price)
        if spent < price:  # 并发兜底：钱不够就把扣掉的还回去（退款不算进账）
            await FunPoint.refund_points(user_id, bot_id, group_id, spent)
            return tip(
                f"积分不够：买 {count} 个鱼饵要 {price} 积分。",
                [[btn("签到", "签到"), btn("我的积分", "我的积分")]],
            )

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
                "> 一竿期望卖价约 15~18 积分，买饵大致回本，不是印钞机（稀有鱼才是利润）。",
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


async def _take_rod(
    user_id: str, bot_id: str, group_id: str
) -> tuple[Optional[RodTier], int]:
    """取背包里档位最高的一根鱼竿并扣 1 点耐久，返回 ``(鱼竿, 剩余耐久)``。

    耐久直接就是 ``FunItem.count``：买到手 = 满耐久，抛一竿 -1，扣光即断（count=0）。
    没有竿就是「徒手」，加成 1.0，不阻塞玩法。
    """
    for rod in reversed(ROD_TIERS):
        if await FunItem.get_count(user_id, bot_id, group_id, rod.item) <= 0:
            continue
        left, ok = await FunItem.spend(user_id, bot_id, group_id, rod.item, 1)
        if ok:
            return rod, left
    return None, 0


def _bait_label(used_plus: bool) -> str:
    """卡片上那行鱼饵说明。"""
    if used_plus:
        return f"**高级饵**（×{BAIT_TIERS[1].boost:g}）"
    return "普通饵"


def _rod_label(rod: Optional[RodTier], left: int, broken: bool) -> str:
    """卡片上那行鱼竿说明。"""
    if rod is None:
        return "徒手（无加成，`#商店 鱼竿` 有卖）"
    if broken:
        return f"**{rod.name}鱼竿断了**（耐久耗尽，`#商店 鱼竿` 换一根）"
    return f"{rod.name}鱼竿（×{rod.boost:g}，剩 **{left}** 竿）"


async def do_cast(
    user_id: str,
    bot_id: str,
    group_id: str,
    nickname: str = "",
    force_ticket: bool = False,
    force_charm: bool = False,
) -> ActionResult:
    """抛一竿。``nickname`` 允许为空串（私聊 / 适配器没给昵称）。

    稀有效率加成是**乘算**：世界事件 × 稀有券 × 渔汛符，上限 ``RARE_BOOST_CAP``。
    ``force_ticket`` / ``force_charm`` 对应 `#用券` / `#用符` 的手动用法。
    """
    if not cfg_bool("fish_enable"):
        return ActionResult(tip("钓鱼功能未开启。", [[btn("娱乐菜单", "娱乐菜单"), btn("回首页", "首页")]]))

    # `#用符` 但没符：先说清楚，别把鱼饵和冷却一起搭进去
    if force_charm:
        charm_left = await FunItem.get_count(user_id, bot_id, group_id, "charm_rare")
        if charm_left <= 0:
            return ActionResult(
                tip(
                    "🎏 你手上没有渔汛符，用不了这一竿。`#商店 道具` 里 250 积分一张。",
                    [[btn("商店 道具", "商店 道具"), btn("抛竿", "抛竿")]],
                )
            )

    cooldown_key = f"{bot_id}:{user_id}"
    now = time.monotonic()
    cooldown = 0 if master_exempt() else max(0, cfg_int("fish_cooldown"))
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
        return ActionResult(
            tip(f"今天已经钓了 {cap} 竿，鱼也要休息。", [[btn("看图鉴", "图鉴"), btn("回首页", "首页")]])
        )

    water = stat.water if stat.water in WATERS else "pond"
    unlocked = await unlocked_waters(user_id, bot_id, group_id)
    if not is_water_unlocked(water, unlocked):
        return ActionResult(tip(
            f"{WATERS[water].name} 还没解锁：`#解锁钓点 {WATERS[water].name.split(' ')[-1]}` "
            f"花 {WATERS[water].unlock_merit} 功德或积分买断。",
            [[btn("换钓点", "钓点"), btn("敲木鱼攒功德", "木鱼")]],
        ))

    # DB 检查期间可能另一个请求已成功抛竿；在**扣饵之前**再次确认并立刻占位：
    # 既避免并发双结算，也避免「饵先扣、再被冷却拦下」白扣鱼饵。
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

    # 鱼饵：先看有没有高级饵（自动优先用），没有再吃每天的普通饵配额
    used_plus_bait = False
    if cfg_bool("fish_plus_bait_auto"):
        _left_plus, used_plus_bait = await FunItem.spend(
            user_id, bot_id, group_id, "bait_plus", 1
        )
    if used_plus_bait:
        # 高级饵也是"一竿一次"，但要保证展示用的普通饵配额已经刷新
        stat = await FunFishStat.ensure_daily_bait(
            user_id, bot_id, group_id, today, daily_bait
        )
    else:
        stat, has_bait = await FunFishStat.consume_bait(
            user_id, bot_id, group_id, today, daily_bait
        )
        if not has_bait:
            # 没扣到饵就不该占冷却：回滚占位，否则 2 秒内重试变「冷却中」而非「鱼饵用完」
            _CAST_LAST.pop(cooldown_key, None)
            return ActionResult(
                tip(
                    f"🎣 鱼饵用完了（每天送 {daily_bait} 个）。\n"
                    f"发 `#买鱼饵` 用积分买，高级饵在 `#商店 材料`。",
                    [[btn("买鱼饵", "买鱼饵"), btn("商店 材料", "商店 材料")]],
                )
            )

    # 鱼竿：自动用背上档位最高的那根，每抛一竿扣 1 点耐久，扣光就断
    rod, rod_left = await _take_rod(user_id, bot_id, group_id)
    rod_broken = rod is not None and rod_left <= 0

    # 空军：这一竿什么都没钓到。**先判空军再碰券/符**，
    # 否则运气背的时候会白白吃掉一张稀有券和一张渔汛符（只耗鱼饵）。
    miss_chance = max(0.0, min(0.9, cfg_float("fish_miss_chance")))
    if miss_chance > 0 and random.random() < miss_chance:
        # 手动 `#用符` / `#用券` 是玩家主动指定的：就算空军，也已经"用掉了"，
        # 不然玩家会觉得按钮没生效。自动模式则不吃（运气差不该扣东西）。
        miss_charm = False
        miss_ticket = None
        if force_charm:
            _charm_left, miss_charm = await FunItem.spend(
                user_id, bot_id, group_id, "charm_rare", 1
            )
        if force_ticket:
            miss_ticket = await _consume_best_ticket(user_id, bot_id, group_id)
        stat = await FunFishStat.consume_cast(user_id, bot_id, group_id, today)
        merit_row = await FunMerit.get_merit(user_id, bot_id, group_id)
        # 文案按实际消耗分支：手动用掉的券/符要如实说，不能再写"不消耗"
        used_parts = []
        if miss_ticket is not None:
            used_parts.append(f"{miss_ticket.name}抛竿券")
        if miss_charm:
            used_parts.append("渔汛符")
        if used_parts:
            miss_note = (
                f"> 手动指定的 **{'、'.join(used_parts)}** 这一竿已经用掉，空军不退；"
                "自动模式的空军才不吃券符。"
            )
        else:
            miss_note = "> 空军只吃鱼饵、只磨鱼竿，不消耗稀有券和渔汛符。"
        dex_owned = len(await FunFishRecord.get_dex(user_id, bot_id, group_id))
        lines = [
            "## 🎣 空军",
            "",
            f"> {random.choice(MISS_LINES)}",
            "",
            hr(),
            f"今日第 **{stat.today_casts}** 竿　图鉴 **{dex_owned} / {TOTAL_FISH}**",
            f"鱼饵 {_bait_label(used_plus_bait)}　鱼竿 {_rod_label(rod, rod_left, rod_broken)}",
            f"功德 **{num(_merit_of(merit_row))}**",
            "",
            miss_note,
        ]
        return ActionResult(
            panel("\n".join(lines), [
                [btn("再抛一竿", "抛竿"), btn("换个钓点", "钓点"), btn("鱼竿", "鱼竿")],
                [btn("商店", "商店"), btn("成就", "成就"), btn("回首页", "首页")],
            ]),
            succeeded=True,
        )

    # 稀有券：默认每竿自动用**最高级**一张；关掉自动后可用「#用券」手动指定
    used_ticket = None
    boost = multiplier_of("rare")
    if used_plus_bait:
        boost *= BAIT_TIERS[1].boost
    if rod is not None:
        boost *= rod.boost
    want_ticket = force_ticket or cfg_bool("fish_ticket_auto")
    if want_ticket:
        used_ticket = await _consume_best_ticket(user_id, bot_id, group_id)
        if used_ticket is not None:
            boost *= used_ticket.ticket_boost

    # 渔汛符（商店道具）：默认**不自动吃** —— 它是强化卡，该由玩家挑一竿用。
    # 想自动就开配置 `fish_charm_auto`，或者发 `#用符` 手动指定这一竿。
    used_charm = False
    if force_charm or cfg_bool("fish_charm_auto"):
        _charm_left, used_charm = await FunItem.spend(
            user_id, bot_id, group_id, "charm_rare", 1
        )
        if used_charm:
            boost *= CHARM_RARE_BOOST

    # 世界事件 × 券 × 符 全部相乘，但要有个天花板
    boost = min(boost, RARE_BOOST_CAP)

    fish = roll_fish(water, boost)
    if fish is None:
        return ActionResult(tip("这个钓点好像没有鱼……换个钓点看看。", [[btn("换钓点", "钓点")]]))

    record = await FunFishRecord.add_catch(user_id, bot_id, group_id, fish.id)
    is_new = record.count == 1
    stat = await FunFishStat.consume_cast(user_id, bot_id, group_id, today)

    gain = cast_merit(fish.rarity, merit_multiplier(), cfg_int("fish_merit"))
    # 钓鱼功德每日软上限：防脚本无限刷绕过木鱼的每日上限（重启清零可接受）
    merit_cap = cfg_int("fish_merit_daily_cap")
    capped = False
    if merit_cap > 0:
        cap_key = (user_id, bot_id, today)
        got = _FISH_MERIT_TODAY.get(cap_key, 0)
        if got + gain > merit_cap:
            gain = max(0, merit_cap - got)
            capped = True
        _FISH_MERIT_TODAY[cap_key] = got + gain
        if len(_FISH_MERIT_TODAY) > 5000:
            for stale_key in [k for k in _FISH_MERIT_TODAY if k[2] != today]:
                _FISH_MERIT_TODAY.pop(stale_key, None)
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
        f"> {_cast_flavor(fish.rarity)}",
        f"> {fish.desc}",
        "",
        hr(),
        f"今日第 **{stat.today_casts}** 竿　图鉴 **{owned} / {TOTAL_FISH}**",
        f"鱼饵 {_bait_label(used_plus_bait)}　鱼竿 {_rod_label(rod, rod_left, rod_broken)}",
        f"功德 **+{gain}**　当前 **{num(merit_row.merit)}**",
    ]
    if capped:
        lines.append(
            f"🪷 今日钓鱼功德已到上限 **{merit_cap}**，超出部分不再发放（与木鱼上限分开计）。"
        )

    if used_ticket is not None:
        lines.extend(["", f"🎫 用掉一张 **{used_ticket.name}抛竿券**（稀有率 ×{used_ticket.ticket_boost:g}）"])
    if used_charm:
        lines.extend(["", f"🎏 **渔汛符**生效：这竿稀有率再 ×{CHARM_RARE_BOOST:g}"])
    if boost > 1:
        lines.append(f"🎯 这一竿稀有率合计 **×{boost:g}**")
    if rod_broken and rod is not None:
        lines.extend(["", f"💔 **{rod.name}鱼竿耐久耗尽，断了。** 去 `#商店 鱼竿` 换一根。"])

    # 攒着符没用的玩家，顺着卡片提醒一句（只在没自动用的时候说）
    if not used_charm and not cfg_bool("fish_charm_auto"):
        charm_left = await FunItem.get_count(user_id, bot_id, group_id, "charm_rare")
        if charm_left > 0:
            lines.extend(
                ["", f"🎏 你还压着 **{charm_left}** 张渔汛符，发 `#用符` 能让下一竿稀有率再 ×{CHARM_RARE_BOOST:g}。"]
            )

    lines.extend([
        "",
        "📖 **第一次钓到，已记入图鉴**" if is_new else f"这条你已经钓过 **{record.count}** 次了",
    ])

    # 成就：抛竿是主要触发点（图鉴 / 传说 / 竿数都在这里涨）
    lines.extend(achievement_lines(await check_achievements(user_id, bot_id, group_id)))

    logger.info(f"[FunUID] {user_id} 在 {water} 钓到 {fish.name}({fish.rarity})")

    messages = panel("\n".join(lines), [
        [btn("再抛一竿", "抛竿"), btn("换个钓点", "钓点"), btn("看图鉴", "图鉴")],
        [btn("鱼竿", "鱼竿"), btn("商店", "商店"), btn("仓库", "仓库")],
        [btn("钥匙", "钥匙"), btn("回首页", "首页")],
    ])

    # 钓到的那条鱼：裁掉透明边后按宽度贴（横图，不会把消息撑高）。
    # PIL 裁剪 + PNG 编码是同步 CPU 活，丢线程里跑，别卡事件循环。
    picture_data = await asyncio.to_thread(_strip_png, fish.id)
    if picture_data is not None:
        messages = with_image(picture_data, messages)

    return ActionResult(messages, succeeded=True)


def _strip_png(fish_id: str) -> Optional[bytes]:
    """同步裁剪 + PNG 编码（供 ``asyncio.to_thread`` 调用）。"""
    picture = sprite_strip(fish_id, max_width=240)
    if picture is None:
        return None
    buffer = io.BytesIO()
    picture.save(buffer, format="PNG")
    return buffer.getvalue()


async def rod_panel(user_id: str, bot_id: str, group_id: str) -> List[Message]:
    """鱼竿面板：当前在用哪根、各档还剩多少耐久、下一根多少钱。"""
    inventory = await FunItem.list_of(user_id, bot_id, group_id)
    rows: List[Sequence[str]] = []
    current = ""
    for rod in reversed(ROD_TIERS):
        have = inventory.get(rod.item, 0)
        if have > 0 and not current:
            current = f"{rod.emoji} {rod.name}鱼竿（剩 **{have}** / {rod.durability} 竿，×{rod.boost:g}）"
        rows.append([
            f"{rod.emoji} {rod.name}鱼竿",
            f"×{rod.boost:g}",
            f"{rod.durability} 竿",
            f"**{have}**" if have else "—",
            f"{rod.price}",
        ])

    if not current:
        current = "徒手（没有加成，`#商店 鱼竿` 买一根）"

    content = "\n".join([
        "## 🎣 我的鱼竿",
        "",
        f"> 当前：{current}",
        "",
        md_table(
            ["鱼竿", "稀有率", "耐久", "剩余", "价格"],
            rows,
            ["left", "right", "right", "right", "right"],
        ),
        "",
        hr(),
        "> 每抛一竿扣 1 点耐久，扣光就断；耐久就是背包里的数量。",
        "> 多根竿可以同时持有，**自动用档位最高的那根**（有耐久的）。",
    ])
    return panel(content, [
        [btn("商店 鱼竿", "商店 鱼竿"), btn("抛一竿", "抛竿")],
        [btn("回首页", "首页")],
    ])


async def achievement_panel(user_id: str, bot_id: str, group_id: str) -> List[Message]:
    """成就面板：拿到几个、还差什么。"""
    from ..utils.achievements import ACHIEVEMENTS, achievement_panel as build

    got, rows = await build(user_id, bot_id, group_id)
    content = "\n".join([
        f"## 🏅 成就（{got}）",
        "",
        md_table(["", "成就", "条件", "奖励"], rows, ["center", "left", "left", "right"]),
        "",
        hr(),
        "> 达成时自动发奖，卡上会立刻提示，不用手动领。",
        f"> 成就一共 {len(ACHIEVEMENTS)} 条，全部靠正常玩就能拿满。",
    ])
    return panel(content, [
        [btn("抛一竿", "抛竿"), btn("看图鉴", "图鉴")],
        [btn("回首页", "首页")],
    ])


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

    rows: List[Row] = []
    total_value = 0

    def _value_key(item: Tuple[str, int]) -> int:
        # 鱼种下线后旧库存还在：查不到图鉴信息的排最后，别让整页 KeyError
        fish = FISH_BY_ID.get(item[0])
        return -SELL_PRICE.get(fish.rarity, 1) if fish is not None else 0

    for fish_id, count in sorted(stock.items(), key=_value_key):
        fish = FISH_BY_ID.get(fish_id)
        if fish is None:
            continue
        unit = SELL_PRICE.get(fish.rarity, 1)
        subtotal = unit * count
        total_value += subtotal
        rows.append((
            fish.id,
            [
                fish.name,
                rarity_of(fish.rarity).label,
                f"×{count}",
                num(unit),
                num(subtotal),
            ],
        ))

    image = await list_card(
        "我的仓库",
        f"可出售总价值 {num(total_value)} 积分",
        ["物品", "稀有", "数量", "单价", "小计"],
        [300, 90, 90, 110, 130],
        ["left", "right", "right", "right", "right"],
        rows,
    )

    caption = "\n".join([
        f"> 可出售总价值 **{num(total_value)}** 积分",
        "",
        "`#出售 <名字> [数量]` 卖指定物品；`#出售 全部` 一键清仓。",
        "> 图鉴收集记录不会因为出售而消失。",
    ])
    buttons = [
        [btn("抛竿", "抛竿"), btn("图鉴", "图鉴"), btn("鱼竿", "鱼竿")],
        [btn("全部出售", "出售 全部"), btn("回首页", "首页")],
    ]
    if image is None:
        return panel(caption, buttons)
    return with_image(image, panel(caption, buttons))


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
    if not keyword:
        # 空关键字不等于全卖：误发 `#出售` 不该一键清仓
        return tip(
            "要卖什么？`#出售 <名字> [数量]` 卖指定物品，`#出售 全部` 一键清仓。",
            [[btn("仓库", "仓库"), btn("全部出售", "出售 全部")], [btn("抛竿", "抛竿")]],
        )
    targets: List[str] = []
    if keyword in ("全部", "all"):
        targets = list(stock)
        amount = 10**9
    else:
        # 精确等于鱼名 / 鱼 id 优先，其次才按子串模糊匹配
        exact = [
            fish_id
            for fish_id in stock
            if (fish := FISH_BY_ID.get(fish_id)) is not None
            and keyword in (fish.name, fish.id)
        ]
        if exact:
            targets = exact
        else:
            fuzzy = [
                fish_id
                for fish_id in stock
                if (fish := FISH_BY_ID.get(fish_id)) is not None
                and keyword in fish.name
            ]
            if not fuzzy:
                return tip(
                    f"仓库里没有「{keyword}」。发 `#仓库` 看看有什么。",
                    [[btn("仓库", "仓库"), btn("抛竿", "抛竿")]],
                )
            if len(fuzzy) > 1:
                names = "、".join(FISH_BY_ID[fid].name for fid in fuzzy)
                return tip(
                    f"「{keyword}」对应不止一种鱼：**{names}**。把名字写全再卖，免得卖错。",
                    [[btn("仓库", "仓库")]],
                )
            targets = fuzzy

    total_gain = 0
    total_sold = 0
    for fish_id in targets:
        fish = FISH_BY_ID.get(fish_id)
        if fish is None:  # 已下线的鱼种：旧库存不参与出售
            continue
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
            "> 卖价按稀有度：普通 10 / 稀有 30 / 史诗 90 / 传说 300 / 珍品 800 积分。",
            f"> 一竿期望约 15~18 积分，买饵（{_bait_price()}/个）大致回本，不是印钞机。",
        ]),
        [[btn("仓库", "仓库"), btn("抛竿", "抛竿")], [btn("回首页", "首页")]],
    )


async def water_list(user_id: str, bot_id: str, group_id: str) -> List[Message]:
    """钓点列表。"""
    if not cfg_bool("fish_enable"):
        return tip("钓鱼功能未开启。", [[btn("娱乐菜单", "娱乐菜单"), btn("回首页", "首页")]])
    merit_row = await FunMerit.get_merit(user_id, bot_id, group_id)
    unlocked = await unlocked_waters(user_id, bot_id, group_id)
    dex = await FunFishRecord.get_dex(user_id, bot_id, group_id)
    owned_map: Dict[str, int] = {row.fish_id: row.count for row in dex}

    rows: List[Sequence[str]] = []
    for key, water in WATERS.items():
        owned = sum(1 for fish in pool_of(key) if owned_map.get(fish.id, 0) > 0)
        if is_water_unlocked(key, unlocked):
            status = dex_summary(key, owned)
        else:
            status = f"🔒 {num(water.unlock_merit)}（功德或积分）"
        rows.append([water.name, status, water.desc])

    content = "\n".join([
        "## 🗺️ 选择钓点",
        "",
        md_table(["钓点", "进度", "说明"], rows, ["left", "center", "left"]),
        "",
        f"> 当前功德 **{num(_merit_of(merit_row))}**；解锁一次买断，功德积分同价。",
    ])

    water_buttons = []
    for key, water in WATERS.items():
        if key == "pond" or is_water_unlocked(key, unlocked):
            continue
        short = water.name.split(" ")[-1]
        water_buttons.append([btn(f"解锁{short} {water.unlock_merit}", f"解锁钓点 {short}")])

    return panel(content, [
        [btn("池塘", "切池塘"), btn("河湾", "切河湾"), btn("月牙湖", "切月牙湖")],
        [btn("外海", "切外海"), btn("温泉", "切温泉"), btn("雾泽", "切雾泽"), btn("深渊", "切深渊")],
        *water_buttons[:2],
        [btn("回首页", "首页")],
    ])


async def switch_water(user_id: str, bot_id: str, group_id: str, water_key: str) -> List[Message]:
    """切换钓点。"""
    if not cfg_bool("fish_enable"):
        return tip("钓鱼功能未开启。", [[btn("娱乐菜单", "娱乐菜单"), btn("回首页", "首页")]])
    if water_key not in WATERS:
        await FunFishStat.set_water(user_id, bot_id, group_id, "pond")
        return tip("已回到村口池塘。", [[btn("抛竿", "抛竿"), btn("钓点", "钓点")]])

    unlocked = await unlocked_waters(user_id, bot_id, group_id)
    if not is_water_unlocked(water_key, unlocked):
        short = WATERS[water_key].name.split(" ")[-1]
        return tip(
            f"{WATERS[water_key].name} 还没解锁：花 {WATERS[water_key].unlock_merit} "
            f"功德或积分买断。",
            [
                [btn(f"解锁{short}", f"解锁钓点 {short}"), btn("换钓点", "钓点")],
            ],
        )

    await FunFishStat.set_water(user_id, bot_id, group_id, water_key)
    return tip(f"已切换到 {WATERS[water_key].name}。", [[btn("抛竿", "抛竿"), btn("钓点", "钓点")]])


async def unlock_water(
    user_id: str,
    bot_id: str,
    group_id: str,
    water_key: str,
    currency: str = "merit",
) -> List[Message]:
    """花功德或积分买断一个钓点（一次付费，永久有效）。"""
    water = WATERS.get(water_key)
    if water is None:
        return tip("没有这个钓点。", [[btn("看钓点", "钓点"), btn("回首页", "首页")]])

    unlocked = await unlocked_waters(user_id, bot_id, group_id)
    if is_water_unlocked(water_key, unlocked):
        return tip(f"{water.name} 已经解锁了。", [[btn("切过去", f"切{water.key}"), btn("看钓点", "钓点")]])

    price = max(0, water.unlock_merit)
    if currency == "merit":
        # 原子扣款：余额不足一分不扣；实扣不足直接拒绝发货
        spent = await FunMerit.spend_merit(user_id, bot_id, group_id, price)
        if spent < price:
            row = await FunMerit.get_merit(user_id, bot_id, group_id)
            have = _merit_of(row)
            return tip(
                f"功德不够：{water.name} 要 {num(price)} 功德（你有 {num(have)}）。",
                [[btn("敲木鱼", "木鱼"), btn("换积分付", f"解锁钓点 {water.name.split(' ')[-1]} 积分")]],
            )
    else:
        point_row = await FunPoint.get_points(user_id, bot_id, group_id)
        have = point_row.score if point_row is not None else 0
        if have < price:
            return tip(
                f"积分不够：{water.name} 要 {num(price)} 积分（你有 {num(have)}）。",
                [[btn("我的积分", "我的积分"), btn("换功德付", f"解锁钓点 {water.name.split(' ')[-1]}")]],
            )
        spent = await FunPoint.spend_points(user_id, bot_id, group_id, price)
        if spent < price:  # 并发兜底（退款不算进账）
            await FunPoint.refund_points(user_id, bot_id, group_id, spent)
            return tip(f"积分不够：{water.name} 要 {num(price)} 积分。", [[btn("我的积分", "我的积分")]])

    await FunItem.add(user_id, bot_id, group_id, water_item(water_key), 1)
    # 文案说"已经切到"，就要真的切过去
    await FunFishStat.set_water(user_id, bot_id, group_id, water_key)
    unit = "功德" if currency == "merit" else "积分"
    logger.info(f"[FunUID] {user_id} 解锁钓点 {water.name}（{price} {unit}）")
    return panel(
        "\n".join(
            [
                f"## 🗺️ 解锁了 {water.name}",
                "",
                f"> {water.desc}",
                "",
                f"花费：**{num(price)}** {unit}（一次买断，永久有效）",
                "",
                f"> 已经切到 {water.name}，直接 `#抛竿` 就行。",
            ]
        ),
        [
            [btn("抛竿", "抛竿"), btn("图鉴", f"图鉴 {water.name.split(' ')[-1]}")],
            [btn("钓点", "钓点"), btn("回首页", "首页")],
        ],
    )


async def dex_overview(user_id: str, bot_id: str, group_id: str) -> List[Message]:
    """图鉴总览（**出图**）：按水域 + 按稀有度两张小表，不再堆一张长表格。"""
    if not cfg_bool("fish_enable"):
        return tip("钓鱼功能未开启。", [[btn("娱乐菜单", "娱乐菜单"), btn("回首页", "首页")]])
    dex = await FunFishRecord.get_dex(user_id, bot_id, group_id)
    owned_ids = {row.fish_id for row in dex if row.count > 0}
    unlocked = await unlocked_waters(user_id, bot_id, group_id)

    water_rows: List[Row] = []
    for key, water in WATERS.items():
        pool = pool_of(key)
        owned = sum(1 for fish in pool if fish.id in owned_ids)
        status = "已解锁" if is_water_unlocked(key, unlocked) else f"🔒 {num(water.unlock_merit)}"
        water_rows.append((None, [water.name, f"{owned} / {len(pool)}", status]))

    rarity_rows: List[Row] = []
    for rarity_key in RARITY_ORDER:
        rarity = rarity_of(rarity_key)
        pool = [fish for fish in FISH if fish.rarity == rarity_key]
        if not pool:
            continue
        owned = sum(1 for fish in pool if fish.id in owned_ids)
        sample = next((fish for fish in pool if fish.id in owned_ids), pool[0])
        rarity_rows.append((sample.id, [f"{rarity.stars} {rarity.label}", f"{owned} / {len(pool)}", ""]))

    image = await section_card(
        "钓鱼图鉴",
        f"总收集 {len(owned_ids)} / {TOTAL_FISH}",
        [
            (
                "按水域",
                ["钓点", "收集", "解锁"],
                [420, 160, 160],
                ["left", "right", "right"],
                water_rows,
            ),
            (
                "按稀有度",
                ["档位", "收集", ""],
                [420, 160, 160],
                ["left", "right", "right"],
                rarity_rows,
            ),
        ],
    )
    caption = f"> 总收集 **{len(owned_ids)} / {TOTAL_FISH}**　点水域名看分段图鉴"
    buttons = [
        [btn("池塘", "图鉴 池塘"), btn("河湾", "图鉴 河湾"), btn("月牙湖", "图鉴 月牙湖")],
        [btn("外海", "图鉴 外海"), btn("温泉", "图鉴 温泉"), btn("雾泽", "图鉴 雾泽"), btn("深渊", "图鉴 深渊")],
        [btn("抛竿", "抛竿"), btn("回首页", "首页")],
    ]
    if image is None:
        return panel(caption, buttons)
    return with_image(image, panel(caption, buttons))


async def dex_of_water(
    user_id: str, bot_id: str, group_id: str, water_key: str, rarity_key: str = "all"
) -> List[Message]:
    """单个水域的图鉴（**出图**）：按稀有度分段，未解锁只有黑色轮廓。

    ``rarity_key`` 不是 ``all`` 时只出那一档（图短很多，适合手机上翻）。
    """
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

    if rarity_key in RARITY_ORDER:
        picked = [entry for entry in entries if entry[0].rarity == rarity_key]
        groups = group_by_rarity(picked)
        suffix = rarity_of(rarity_key).label
        title = f"{WATERS[water_key].name} · {suffix}"
    else:
        picked = entries
        groups = group_by_rarity(entries)
        title = WATERS[water_key].name

    shown_owned = sum(1 for _fish, unlocked, _count in picked if unlocked)
    image = await dex_card(title, f"收集 {shown_owned} / {len(picked)}　按稀有度分段", groups)
    encoded = base64.b64encode(image).decode()
    caption = f"> 收集 **{shown_owned} / {len(picked)}**　黑色轮廓是还没钓到的"

    short = WATERS[water_key].name.split(" ")[-1]
    rarity_buttons = [
        [btn(label, f"图鉴 {short} {word}") for label, word in (
            ("普通", "普通"), ("稀有", "稀有"), ("史诗", "史诗"),
        )],
        [btn(label, f"图鉴 {short} {word}") for label, word in (
            ("传说", "传说"), ("珍品", "珍品"), ("全部", "全部"),
        )],
    ]
    return [
        Message(type="image", data=f"base64://{encoded}"),
        *panel(caption, [
            *rarity_buttons,
            [btn("总览", "图鉴"), btn("抛竿", "抛竿"), btn("回首页", "首页")],
        ]),
    ]


async def fish_panel(user_id: str, bot_id: str, group_id: str) -> List[Message]:
    """钓鱼主面板。"""
    if not cfg_bool("fish_enable"):
        return tip("钓鱼功能未开启。", [[btn("娱乐菜单", "娱乐菜单"), btn("回首页", "首页")]])

    stat = await FunFishStat.ensure_daily_bait(
        user_id, bot_id, group_id, today_key(), _daily_bait()
    )
    merit_row = await FunMerit.get_merit(user_id, bot_id, group_id)
    dex = await FunFishRecord.get_dex(user_id, bot_id, group_id)
    inventory = await _inventory(user_id, bot_id, group_id)
    water = stat.water if stat.water in WATERS else "pond"
    owned = sum(1 for row in dex if row.count > 0)
    rare_now = multiplier_of("rare")
    gain_now = merit_multiplier()
    if rare_now > 1:
        advice = "抛竿——稀有率正被放大"
    elif gain_now > 1:
        advice = "抛竿/敲木鱼——功德加成生效"
    else:
        advice = "加成很平，正好清清鱼饵"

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
                ["抛竿券", _ticket_summary(inventory)],
                [
                    "渔汛符",
                    f"**{inventory.get('charm_rare', 0)}** 张（`#用符` 用）"
                    if inventory.get("charm_rare")
                    else "无",
                ],
            ],
            ["left", "right"],
        ),
        "",
        f"> 世界事件：稀有率 ×{rare_now:g}　功德 ×{gain_now:g}",
        f"> 现在最划算：{advice}",
        hr(),
        f"> {event_line()}",
    ])

    return panel(content, [
        [btn("抛竿", "抛竿"), btn("图鉴", "图鉴"), btn("换钓点", "钓点")],
        [btn("鱼竿", "鱼竿"), btn("用券", "用券"), btn("用符", "用符")],
        [btn("买鱼饵", "买鱼饵"), btn("仓库", "仓库"), btn("商店", "商店")],
        [btn("钥匙", "钥匙"), btn("成就", "成就"), btn("回首页", "首页")],
    ])


async def keybox_panel(user_id: str, bot_id: str, group_id: str) -> List[Message]:
    """钥匙与碎片面板：按等级列出钥匙、抛竿券，并给出合成/购买入口。"""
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
                [f"{tier.name}抛竿券", f"**{count}** 张（×{tier.ticket_boost:g}）"]
            )

    lines = [
        "## 🗝️ 钥匙与宝箱",
        "",
        f"碎片　**{bar}**　{pieces} / {need}（{need} 片 = 1 把普通钥匙）",
        "",
        md_table(["钥匙", "数量"], key_rows, ["left", "right"]),
        "",
    ]

    if ticket_rows:
        lines.extend([md_table(["抛竿券", "数量"], ticket_rows, ["left", "right"]), ""])

    if box.last_drop != today:
        lines.append("> 今天还有一片碎片没领 —— 去抛一竿，或者敲几下木鱼。")
    lines.append(f"> 累计开箱 **{num(box.opens)}** 次")

    lines.extend(
        [
            "",
            "**合成**：3 把低档钥匙 = 1 把上一档（`#合成钥匙 普通`）",
            "**购买**：`#买钥匙 传说 2` 用积分，`#买钥匙 传说 2 功德` 用功德",
        ]
    )

    rows = [
        [btn("开宝箱", "开宝箱"), btn("合成钥匙", "合成钥匙")],
        [btn("买钥匙", "买钥匙"), btn("抛一竿", "抛竿")],
        [btn("回首页", "首页")],
    ]
    return panel("\n".join(lines), rows)
