"""FunUID 今日小猪（移植自 Felis2026/nonebot-plugin-rollpig-plus 的核心玩法）。

**移植了什么**

- 每天抽一只固定小猪（同一天重复查看不会改结果、不会重复加进度）
- 猪圈图鉴 + 收藏率 + 本命猪（按真实抽取次数排）+ 立绘拼图
- EX Lv. 成长：``copies - 1 + 加餐``，上限 5（与原版 ``expert_level_from_copies`` 一致）
- **EX 差分**：达到等级时换立绘、换文案（数据来自官方 ``pig_ex_variants.json``）
- 连续重复提权：连着抽到已有的猪，新猪权重逐次 +0.5，最高 +4.0
- 烤猪（自己的今日小猪做成料理，每天一次加餐成长）
- 烤群友：成功 60% / 逃脱 30% / 反噬 10%，默认 2 次配额、每 8 小时恢复 1 次
- 加急生火：每人每天 1 次，必中
- 昨日小猪：昨天没抽会免费补签
- 本群被烤榜

**没移植**（原版依赖 Cloud / AI / 定时任务，硬抄进来只会变成半成品）

- 预约烤猪 / 聚众烤猪 / 烤箱续火 / 强行点火
- 猪圈日报卡与定时推送、昨日回顾长图
- PigHub 找猪、Cloud 多实例状态同步

资源（图鉴 231 只 + 立绘 + EX 差分）由 ``utils/pig_resource.py`` 从官方清单同步。
"""

import time
import random
from typing import Dict, List, Tuple, Optional
from pathlib import Path
from dataclasses import dataclass

from gsuid_core.models import Message

from ..utils.msg import btn, tip, panel, cmd_text
from ..utils.card import (
    SheetEntry,
    read_image,
    roast_card,
    catalog_card,
    yesterday_card,
    random_pig_card,
)
from ..utils.logic import today_key
from ..utils.points import award_points
from ..funuid_config import cfg_int, cfg_bool
from ..utils.rank_card import RANK_LIMIT, RankRow, rank_card, my_rank_line
from ..utils.event_fields import short_uid
from ..utils.pig_resource import Pig, pig_of, catalog, appearance, image_path
from ..utils.database.models import (
    FunPigDaily,
    FunPigRoast,
    FunPigCharge,
    FunPigCollection,
)

# 与原版 store/models.py 对齐
MAX_EX = 5
DUPLICATE_STEP = 0.5
DUPLICATE_CAP = 4.0
ROAST_SUCCESS = 0.60
ROAST_ESCAPE = 0.30

NEW_PIG_TEXTS = [
    "🎉 新猪入圈！【{pig}】成为你猪圈里的第 {count} 只猪。",
    "📦 图鉴 +1！【{pig}】已收藏，EX Lv.{level}。",
    "✨ 第一次抽到【{pig}】，它看起来对你很满意。",
]

SAME_LEVEL_TEXTS = [
    "又是【{pig}】。它说：你怎么又是我。",
    "【{pig}】重复出现，EX Lv.{level} 原地踏步。",
    "熟悉的脸：【{pig}】，今天没升级，但熟了一点。",
]

LEVEL_UP_TEXTS = [
    "🔥【{pig}】EX Lv.{old} → **{new}**，越来越熟了。",
    "📈 重复抽到【{pig}】，EX Lv.{old} → **{new}**。",
]

ROAST_SELF_TEXTS = [
    "🍳 你把自己的今日小猪【{pig}】做成了一份料理，闻起来很香。",
    "🔥【{pig}】下锅了，滋滋作响。你决定不去想它刚才还活着。",
    "🥘【{pig}】变成了今日份加餐，EX Lv. 蹭到 **{level}**。",
]

ROAST_OK_TEXTS = [
    "🔥 火力够猛，【{target}】被烤得外焦里嫩，群里飘着香味。",
    "🍖【{target}】没跑掉，成功上桌。",
    "😋【{target}】被烤成了今日限定，围观群众鼓掌。",
]

ROAST_ESCAPE_TEXTS = [
    "💨【{target}】一个滑铲躲开了，炉子空烧一场。",
    "🏃【{target}】跑得比你快，只留下一串脚印。",
]

ROAST_BACKFIRE_TEXTS = [
    "💥 反噬！【{target}】反手把炉子掀了，你被熏了一脸灰。",
    "🌪️ 翻车了：【{target}】没事，你糊了。",
]

URGENT_TEXTS = [
    "🚀 加急生火！【{target}】连反应的时间都没有。",
    "🧨 一把猛火下去，【{target}】直接熟透。",
]


@dataclass
class PigDelivery:
    """一条小猪消息：可选卡片图（字节）+ 文字面板（承载按钮）。"""

    image: Optional[bytes]
    messages: List[Message]


@dataclass
class TodayResult:
    """今日小猪的解析结果，命令层据此拼卡片。"""

    pig: Pig
    copies: int
    ex_level: int
    created: bool
    growth_text: str
    description: str
    analysis: str
    image: Optional[Path]
    point_text: str = ""


# ---------------- 基础 ----------------


def _percent(owned: int, total: int) -> int:
    """收集百分比；图鉴为空时返回 0，避免除零。"""
    if total <= 0:
        return 0
    return min(100, int(owned / total * 100))


def ex_level(copies: int, growth_bonus: int = 0) -> int:
    """EX Lv.：``copies - 1 + 加餐``，钳制到 0～5（原版公式）。"""
    return min(max(int(copies) - 1 + int(growth_bonus), 0), MAX_EX)


def _level_up_text(pig_name: str, old: int, new: int) -> str:
    if old == new:
        return random.choice(SAME_LEVEL_TEXTS).format(pig=pig_name, level=new)
    return random.choice(LEVEL_UP_TEXTS).format(pig=pig_name, old=old, new=new)


# ---------------- 抽取 ----------------


async def _duplicate_streak(user_id: str, bot_id: str) -> int:
    """连续「抽到已有猪」的天数：从最近一条往前数，遇到新猪就停。"""
    recent = await FunPigDaily.list_recent(user_id, bot_id, 14)
    streak = 0
    for row in recent:
        if row.is_new:
            break
        streak += 1
    return streak


async def _pick_pig(user_id: str, bot_id: str) -> Optional[Pig]:
    """按图鉴状态抽一只；连续重复越多，新猪权重越高（原版保底）。"""
    pool = catalog()
    if not pool:
        return None

    owned = {row.pig_id for row in await FunPigCollection.list_all(user_id, bot_id)}
    streak = await _duplicate_streak(user_id, bot_id)
    bonus = min(streak * DUPLICATE_STEP, DUPLICATE_CAP)
    weights = [1.0 + bonus if pig["id"] not in owned else 1.0 for pig in pool]
    return random.choices(pool, weights=weights, k=1)[0]


async def _shown_result(
    user_id: str, bot_id: str, row: FunPigDaily
) -> Optional[TodayResult]:
    """按已有当日记录拼「今天已抽过」的展示（不发任何奖励）。"""
    pig = pig_of(row.pig_id)
    if pig is None:
        return None
    collection = await FunPigCollection.get_one(user_id, bot_id, row.pig_id)
    copies = collection.copies if collection else row.copies_after
    bonus = collection.growth_bonus if collection else 0
    level = ex_level(copies, bonus)
    look = appearance(pig, level)
    return TodayResult(
        pig=pig,
        copies=copies,
        ex_level=level,
        created=False,
        growth_text="",
        description=look.description,
        analysis=look.analysis,
        image=look.image,
    )


async def today_pig(user_id: str, bot_id: str, group_id: str) -> Optional[TodayResult]:
    """取得今日小猪；没有记录就抽一只并更新图鉴。

    顺序必须是「原子占位 → 加收藏/发积分 → 回填」：先发奖励再去重的话，
    并发两条「今日小猪」会双发收藏与积分。
    """
    if not cfg_bool("pig_enable"):
        return None

    date = today_key()
    row = await FunPigDaily.get_daily(user_id, bot_id, date)
    if row is not None:
        return await _shown_result(user_id, bot_id, row)

    pig = await _pick_pig(user_id, bot_id)
    if pig is None:
        return None

    row, created = await FunPigDaily.create_daily(
        user_id, bot_id, date, pig["id"], group_id=group_id
    )
    if not created:
        # 并发下另一路已经占住今天：直接展示它的结果，不再发奖励
        return await _shown_result(user_id, bot_id, row)

    old_col = await FunPigCollection.get_one(user_id, bot_id, pig["id"])
    old_level = ex_level(old_col.copies, old_col.growth_bonus) if old_col else 0
    collection = await FunPigCollection.add_copy(user_id, bot_id, pig["id"], date)
    level = ex_level(collection.copies, collection.growth_bonus)
    is_new = collection.copies <= 1
    await FunPigDaily.update_daily(
        user_id,
        bot_id,
        date,
        is_new=is_new,
        copies_after=collection.copies,
        growth=level,
    )

    # 抽猪给积分（新猪多、重复少）；积分与功德是两套账
    point_base = cfg_int("point_pig_new") if is_new else cfg_int("point_pig_dup")
    point_gain, point_total = await award_points(
        user_id, bot_id, group_id, point_base
    )

    owned = len(await FunPigCollection.list_all(user_id, bot_id))
    if is_new:
        growth_text = random.choice(NEW_PIG_TEXTS).format(pig=pig["name"], count=owned, level=level)
    else:
        growth_text = _level_up_text(pig["name"], old_level, level)
    # 这里刻意叫「经验值」而不是「积分」：积分是带排行榜的那套账，
    # 小猪卡片上写同一个词会让人以为是同一个数。
    point_text = f"✨ 经验值 +{point_gain}，当前 {point_total}" if point_gain > 0 else ""

    look = appearance(pig, level)
    return TodayResult(
        pig=pig,
        copies=collection.copies,
        ex_level=level,
        created=True,
        growth_text=growth_text,
        description=look.description,
        analysis=look.analysis,
        image=look.image,
        point_text=point_text,
    )


_KEYCAP = {
    "0": "0️⃣",
    "1": "1️⃣",
    "2": "2️⃣",
    "3": "3️⃣",
    "4": "4️⃣",
    "5": "5️⃣",
    "6": "6️⃣",
    "7": "7️⃣",
    "8": "8️⃣",
    "9": "9️⃣",
}


def _keycap(value: str) -> str:
    """把编号里的数字换成 emoji 数字（``14`` → ``1️⃣4️⃣``），非数字原样返回。"""
    text = str(value)
    if not text or not text.isdigit():
        return text
    return "".join(_KEYCAP.get(ch, ch) for ch in text)


def _pig_number(pig_id: str) -> str:
    """图鉴编号：优先用图鉴里的序号（``1️⃣4️⃣``），拿不到就退回 id 本身。"""
    for index, pig in enumerate(catalog(), start=1):
        if pig["id"] == pig_id:
            return _keycap(str(index))
    return _keycap(pig_id)


def _display_uid(user_id: str) -> str:
    """头部展示用的用户标识。

    QQ 官方机器人给的 ``user_id`` 是 openid（形如 ``DE29C258625F...``），
    又长又没意义，直接印在卡片上很丑；只有短数字 QQ 号才值得展示。
    """
    text = str(user_id or "").strip()
    if not text:
        return ""
    if text.isdigit() and len(text) <= 12:
        return text
    return ""


async def today_panel(
    result: TodayResult, user_id: str = "", group_name: str = ""
) -> PigDelivery:
    """今日小猪：立绘图 + 参考截图那种四行文案。

    ::

        ❄ [46035] | 🌾谷圈
        🐷【烤猪】| 生活终于对我下手了
        1️⃣4️⃣ 总共拥有: 1只 | 首次抽到!

        > 💬 你正处于猪生的"烧烤模式"，……

        > ✨ 经验值 +4，当前 4

    文案与经验值各自独立成引用块（中间留空行，否则 QQ 会把两段 `>` 并成一块）。
    """
    lines: List[str] = []

    head = f"❄ | 🌾{group_name}" if group_name else "❄"
    lines.append(head)

    lines.append(f"🐷【{result.pig['name']}】| {result.description}")

    owned_text = "首次抽到!" if result.copies <= 1 else f"第 {result.copies} 只"
    lines.append(
        f"{_pig_number(result.pig['id'])} 总共拥有: {result.copies}只 | {owned_text}"
    )

    if result.analysis:
        lines.append(f"> 💬 {result.analysis}")

    if result.growth_text:
        lines.append(result.growth_text)

    if result.point_text:
        lines.append(f"> {result.point_text}")

    image = await read_image(result.image) if result.image is not None else None

    return PigDelivery(
        image=image,
        messages=panel(
            "\n\n".join(lines),
            [
                [btn("烤猪", "烤猪"), btn("猪圈", "猪圈")],
                [btn("昨日小猪", "昨日小猪"), btn("本群小猪排行", "小猪排行")],
            ],
        ),
    )


async def random_panel() -> Optional[PigDelivery]:
    """随机看一只猪：不写图鉴，也不影响今日结果。"""
    if not cfg_bool("pig_enable"):
        return None

    pool = catalog()
    if not pool:
        return None

    pig = random.choice(pool)
    look = appearance(pig, 0)
    image = await random_pig_card(
        pig_name=pig["name"],
        description=look.description,
        analysis=look.analysis,
        image_path=look.image,
        total=len(pool),
    )
    return PigDelivery(
        image=image,
        messages=panel("> 随机小猪", [[btn("今日小猪", "今日小猪"), btn("猪圈", "猪圈")]]),
    )


async def lookup_panel(keyword: str) -> PigDelivery:
    """按名字或 ID 查一只猪。"""
    if not cfg_bool("pig_enable"):
        return PigDelivery(None, tip("小猪功能未开启。", [[btn("娱乐菜单", "娱乐菜单"), btn("回首页", "首页")]]))

    for pig in catalog():
        if keyword and (keyword in pig["name"] or keyword == pig["id"]):
            look = appearance(pig, 0)
            image = await random_pig_card(
                pig_name=pig["name"],
                description=look.description,
                analysis=look.analysis,
                image_path=look.image,
                total=len(catalog()),
            )
            return PigDelivery(
                image=image,
                messages=panel(
                    f"> 小猪档案：**{pig['name']}**",
                    [[btn("今日小猪", "今日小猪"), btn("猪圈", "猪圈")]],
                ),
            )

    return PigDelivery(
        image=None,
        messages=tip(
            f"图鉴里没有叫「{keyword}」的猪。",
            [[btn("今日小猪", "今日小猪"), btn("本群小猪排行", "小猪排行")]],
        ),
    )


# ---------------- 烤群友配额 ----------------


def _max_charges() -> int:
    return max(1, cfg_int("pig_roast_charges"))


def _recover_seconds() -> int:
    return max(1, cfg_int("pig_roast_recover_hours")) * 3600


async def charges_left(user_id: str, bot_id: str) -> Tuple[int, int]:
    """返回 ``(剩余次数, 距离下次恢复的秒数)``，**纯展示、不写库**。

    读取时按经过时间补算，不需要定时任务：重启、跨天都不会丢进度。
    真正的恢复落库与扣减由 ``FunPigCharge.consume_charge`` 在同一写事务完成，
    这里再写绝对值会把并发扣减覆盖回去。
    """
    now = int(time.time())
    row = await FunPigCharge.get_charge(user_id, bot_id)
    cap = _max_charges()
    recover = _recover_seconds()

    if row is None:
        return cap, 0

    charges = row.charges
    updated = row.updated_at
    gained = max(0, (now - updated) // recover)

    if gained > 0:
        charges = min(cap, charges + int(gained))
        updated = now if charges >= cap else updated + int(gained) * recover

    wait = 0 if charges >= cap else max(0, recover - (now - updated))
    return charges, wait


# ---------------- 烤 ----------------


def _roll_outcome() -> str:
    """成功 60% / 逃脱 30% / 反噬 10%（原版概率）。"""
    roll = random.random()
    if roll < ROAST_SUCCESS:
        return "success"
    if roll < ROAST_SUCCESS + ROAST_ESCAPE:
        return "escape"
    return "backfire"


async def roast_self(user_id: str, bot_id: str, group_id: str) -> PigDelivery:
    """烤自己的今日小猪：每天一次，加餐成长 +1。"""
    if not cfg_bool("pig_enable"):
        return PigDelivery(None, tip("小猪功能未开启。", [[btn("娱乐菜单", "娱乐菜单"), btn("回首页", "首页")]]))

    date = today_key()
    row = await FunPigDaily.get_daily(user_id, bot_id, date)
    if row is None:
        return PigDelivery(
            None,
            panel(f"你还没抽今日小猪，先发 `{cmd_text('今日小猪')}` 再开火。", [[btn("今日小猪", "今日小猪")]]),
        )

    pig = pig_of(row.pig_id)
    if pig is None:
        return PigDelivery(
            None,
            tip(
                "这只猪暂时不在图鉴里，换一只再来。",
                [[btn("今日小猪", "今日小猪"), btn("本群小猪排行", "小猪排行")], [btn("回首页", "首页")]],
            ),
        )

    # 原子占住「今天烤自己一次」：成功时同事务记流水 + 收藏成长 +1，
    # 避免「查历史 → 加成长 → 记流水」三步之间被并发重复加餐
    ok, collection = await FunPigRoast.claim_self_roast(
        user_id,
        bot_id,
        group_id,
        row.pig_id,
        pig["name"],
        date,
        int(time.time()),
    )
    if not ok:
        return PigDelivery(
            None,
            panel(
                f"【{pig['name']}】今天已经被烤过一次了，明天再来。",
                [[btn("今日小猪", "今日小猪"), btn("猪圈", "猪圈")]],
            ),
        )

    level = ex_level(collection.copies, collection.growth_bonus) if collection else 0

    look = appearance(pig, level)
    headline = random.choice(ROAST_SELF_TEXTS).format(pig=pig["name"], level=level)
    lines = [
        f"EX Lv.{level}（累计抽到 {collection.copies if collection else 0} 次）",
        look.description,
    ]
    image = await roast_card(
        headline=headline,
        lines=[line for line in lines if line],
        image_path=look.image,
        title="🍳 今日烤猪",
    )
    return PigDelivery(image, panel("> 今日烤猪已出锅", [[btn("今日小猪", "今日小猪"), btn("猪圈", "猪圈")]]))


async def roast_other(
    user_id: str,
    bot_id: str,
    group_id: str,
    target_id: str,
    target_name: str,
    urgent: bool = False,
) -> PigDelivery:
    """烤群友：普通有概率翻车，加急必中且每天一次。"""
    if not cfg_bool("pig_enable"):
        return PigDelivery(None, tip("小猪功能未开启。", [[btn("娱乐菜单", "娱乐菜单"), btn("回首页", "首页")]]))

    if not target_id:
        return PigDelivery(
            None,
            tip("要烤谁？@ 一下目标，例如：烤群友 @某人", [[btn("烤群友", "烤群友 "), btn("今日小猪", "今日小猪")]]),
        )

    if target_id == user_id:
        return PigDelivery(None, panel(f"想烤自己？发 `{cmd_text('烤猪')}` 就行。", [[btn("烤猪", "烤猪")]]))

    date = today_key()
    own = await FunPigDaily.get_daily(user_id, bot_id, date)
    if own is None:
        return PigDelivery(
            None,
            panel("得先抽自己的今日小猪，才有柴火去烤别人。", [[btn("今日小猪", "今日小猪")]]),
        )

    name = target_name or short_uid(target_id, "群友")

    if urgent:
        # 原子占位：查历史与写流水同一事务，连点/并发只有一路拿到加急
        claimed = await FunPigRoast.claim_urgent_roast(
            user_id, bot_id, group_id, target_id, name, date, int(time.time())
        )
        if not claimed:
            return PigDelivery(
                None,
                tip("今天的加急生火已经用掉了，明天再来。", [[btn("今日小猪", "今日小猪"), btn("回首页", "首页")]]),
            )
        outcome = "success"
        feed_collection = None
    else:
        # 原子「补算恢复 + 扣一次配额」：读→算→写绝对值的两步做法并发会互相覆盖
        now = int(time.time())
        charge_row, ok = await FunPigCharge.consume_charge(
            user_id, bot_id, now, _max_charges(), _recover_seconds()
        )
        if not ok:
            wait = max(0, _recover_seconds() - (now - charge_row.updated_at))
            hours = max(1, wait // 3600)
            return PigDelivery(
                None,
                tip(
                    f"烤群友次数用完了，约 {hours} 小时后恢复 1 次。",
                    [[btn("今日小猪", "今日小猪"), btn("回首页", "首页")]],
                ),
            )
        outcome = _roll_outcome()
        _roast_row, feed_collection = await FunPigRoast.add_roast_feed(
            user_id,
            bot_id,
            group_id,
            target_id,
            name,
            date,
            outcome,
            int(time.time()),
            own.pig_id,
        )

    feed_line = ""
    if feed_collection is not None:
        own_pig = pig_of(own.pig_id)
        if own_pig is not None:
            level = ex_level(feed_collection.copies, feed_collection.growth_bonus)
            feed_line = f"\n> 你的【{own_pig['name']}】蹭到一顿加餐，EX Lv. **{level}**。"

    if outcome == "success":
        head = random.choice(URGENT_TEXTS if urgent else ROAST_OK_TEXTS).format(target=name)
    elif outcome == "escape":
        head = random.choice(ROAST_ESCAPE_TEXTS).format(target=name)
    else:
        head = random.choice(ROAST_BACKFIRE_TEXTS).format(target=name)

    left, wait = await charges_left(user_id, bot_id)
    quota_line = f"剩余烤群友次数：{left}" if not urgent else "加急生火：今日已用完"
    wait_line = f"距离下次恢复：{max(1, wait // 60)} 分钟" if left < _max_charges() else ""

    lines = [line for line in (feed_line.strip(), quota_line, wait_line) if line]
    image = await roast_card(
        headline=head,
        lines=lines,
        image_path=None,
        title="🚀 加急生火" if urgent else "🔥 烤群友",
    )

    return PigDelivery(
        image,
        panel(
            f"> {head}",
            [
                [btn("今日小猪", "今日小猪"), btn("本群小猪排行", "小猪排行")],
                [btn("加急生火", "加急生火"), btn("猪圈", "猪圈")],
            ],
        ),
    )


# ---------------- 回顾 / 图鉴 / 排行 ----------------


async def yesterday_pig(user_id: str, bot_id: str, group_id: str) -> PigDelivery:
    """昨日回顾：昨天忘了抽就免费补签一次。"""
    if not cfg_bool("pig_enable"):
        return PigDelivery(None, tip("小猪功能未开启。", [[btn("娱乐菜单", "娱乐菜单"), btn("回首页", "首页")]]))

    date = today_key(-1)
    row = await FunPigDaily.get_daily(user_id, bot_id, date)
    makeup = False

    if row is None:
        pig = await _pick_pig(user_id, bot_id)
        if pig is None:
            return PigDelivery(
                None, tip("图鉴为空，补签不了。", [[btn("娱乐菜单", "娱乐菜单"), btn("回首页", "首页")]])
            )
        # 先原子占位再发收藏：并发补签只有一路拿到 created=True
        row, created = await FunPigDaily.create_daily(
            user_id,
            bot_id,
            date,
            pig["id"],
            group_id=group_id,
            makeup=True,
        )
        if created:
            collection = await FunPigCollection.add_copy(
                user_id, bot_id, row.pig_id, date
            )
            await FunPigDaily.update_daily(
                user_id,
                bot_id,
                date,
                is_new=collection.copies <= 1,
                copies_after=collection.copies,
                growth=ex_level(collection.copies, collection.growth_bonus),
            )
            makeup = True
        # created=False：并发补签已占位，只回顾、不重复发收藏

    pig = pig_of(row.pig_id)
    if pig is None:
        return PigDelivery(
            None,
            tip(
                "昨天那只猪暂时不在图鉴里。",
                [[btn("今日小猪", "今日小猪"), btn("本群小猪排行", "小猪排行")], [btn("回首页", "首页")]],
            ),
        )

    roasts = await FunPigRoast.list_user_date(user_id, bot_id, date)
    fired = sum(1 for item in roasts if item.kind != "self")
    look = appearance(pig, row.growth)

    stats = [
        f"抽到次数：{row.copies_after}",
        f"当日 EX Lv.：{row.growth}",
        f"当日出手烤人：{fired} 次",
    ]
    image = await yesterday_card(
        pig_name=pig["name"],
        description=look.description,
        stats=stats,
        image_path=look.image,
        makeup=makeup,
    )
    caption = f"> 昨日回顾：**{pig['name']}**" + ("（已补签）" if makeup else "")
    return PigDelivery(
        image,
        panel(caption, [[btn("今日小猪", "今日小猪"), btn("猪圈", "猪圈")]]),
    )


async def pigsty(user_id: str, bot_id: str) -> PigDelivery:
    """我的猪圈：图鉴长图（进度条 + 立绘网格）+ 摘要。"""
    if not cfg_bool("pig_enable"):
        return PigDelivery(None, tip("小猪功能未开启。", [[btn("娱乐菜单", "娱乐菜单"), btn("回首页", "首页")]]))

    rows = await FunPigCollection.list_all(user_id, bot_id)
    total = len(catalog())
    if not rows or total <= 0:
        return PigDelivery(
            None,
            panel(f"猪圈还是空的，发 `{cmd_text('今日小猪')}` 抽第一只吧。", [[btn("今日小猪", "今日小猪")]]),
        )

    owned = len(rows)
    favorite = rows[0]
    favorite_pig = pig_of(favorite.pig_id)
    favorite_name = favorite_pig["name"] if favorite_pig else favorite.pig_id

    entries: List[SheetEntry] = []
    for row in rows[:30]:
        pig = pig_of(row.pig_id)
        name = pig["name"] if pig else row.pig_id
        level = ex_level(row.copies, row.growth_bonus)
        entries.append(SheetEntry(name=name, level=level, path=image_path(row.pig_id, level)))

    content = "\n".join(
        [
            f"> 已收集 **{owned} / {total}**（{_percent(owned, total)}%）",
            f"> 本命猪：【{favorite_name}】累计 {favorite.copies} 次",
        ]
    )
    image = await catalog_card(entries, owned, total)
    return PigDelivery(
        image,
        panel(content, [
            [btn("今日小猪", "今日小猪"), btn("烤猪", "烤猪")],
            [btn("图鉴详情", "小猪图鉴详情 ", enter=False), btn("本群小猪排行", "小猪排行")],
        ]),
    )


async def group_rank(
    bot_id: str, group_id: str, group_label: str = "", user_id: str = ""
) -> PigDelivery:
    """本群今日：抽猪人数 + 被烤榜（出图，与其它排行同一套）。私聊没有群维度。"""
    if not cfg_bool("pig_enable"):
        return PigDelivery(None, tip("小猪功能未开启。", [[btn("娱乐菜单", "娱乐菜单"), btn("回首页", "首页")]]))
    if not group_id:
        return PigDelivery(
            None,
            tip(
                f"私聊没有本群小猪排行，回群里发 `{cmd_text('小猪排行')}` 看今日被烤榜。",
                [[btn("今日小猪", "今日小猪"), btn("娱乐菜单", "娱乐菜单")]],
            ),
        )

    date = today_key()
    daily_rows = await FunPigDaily.list_group_date(bot_id, group_id, date)
    roasts = await FunPigRoast.list_by_date(bot_id, group_id, date)
    fired = [item for item in roasts if item.kind != "self"]

    counts: Dict[str, int] = {}
    names: Dict[str, str] = {}
    for item in fired:
        counts[item.target_id] = counts.get(item.target_id, 0) + 1
        names[item.target_id] = item.target_name or short_uid(item.target_id, "群友")

    title = f"🏆 {group_label}小猪排行" if group_label else "🏆 本群小猪排行"
    stats = [
        f"> 本群今日已抽猪：**{len(daily_rows)}** 人",
        f"> 本群今日开火：**{len(fired)}** 次",
    ]
    buttons = [[btn("今日小猪", "今日小猪"), btn("烤群友", "烤群友")]]

    if not counts:
        return PigDelivery(
            None,
            panel(
                "\n".join([f"## {title}", "", *stats, "", "今天还没人开火，炉子冷着。"]),
                buttons,
            ),
        )

    ranked = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    rows = [
        RankRow(target_id, names.get(target_id, target_id), count)
        for target_id, count in ranked[:RANK_LIMIT]
    ]
    image = await rank_card(
        title,
        f"本群今日被烤 Top {len(rows)}（按被烤次数）",
        rows,
        bot_id,
        "次",
    )

    my_rank, my_value = 0, 0
    if user_id and user_id in counts:
        my_value = counts[user_id]
        my_rank = next(
            index + 1
            for index, (target_id, _) in enumerate(ranked)
            if target_id == user_id
        )

    return PigDelivery(
        image,
        panel("\n".join([*stats, my_rank_line(my_rank, my_value, "次")]), buttons),
    )
