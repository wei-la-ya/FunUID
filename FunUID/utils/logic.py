"""FunUID 纯逻辑：日期、世界事件、随机抽取、Markdown 渲染。

这一层**不碰数据库**，全是纯函数，方便单测。
数据库读写集中在 ``utils/database/models.py`` 的 model 方法里。
"""

import time
import random
import hashlib
from typing import Dict, List, Optional, Sequence
from datetime import datetime, timezone, timedelta

from ..utils.data import (
    FISH,
    RARITY,
    WATERS,
    FISH_BY_ID,
    TOTAL_FISH,
    QUIET_EVENT,
    WORLD_EVENTS,
    WorldEvent,
    pool_of,
    rarity_of,
)

# 统一用 +8，避免服务器时区影响"今天"的边界
TZ = timezone(timedelta(hours=8))


def today_key(offset_days: int = 0) -> str:
    """取日期字符串 YYYY-MM-DD（+8 时区）。"""
    return (datetime.now(TZ) + timedelta(days=offset_days)).strftime("%Y-%m-%d")


def now_hour() -> int:
    """当前小时（+8 时区）。"""
    return datetime.now(TZ).hour


# ---------------- 世界事件 ----------------


def _slot_seconds() -> int:
    """一个世界事件槽的长度（秒）。默认 90 分钟。"""
    return 90 * 60


def _slot_of(ts: float) -> int:
    return int(ts // _slot_seconds())


def _hash_slot(slot: int, salt: int = 0) -> int:
    """把槽号稳定打散成整数。用 sha256 保证跨进程一致。"""
    raw = f"{slot}:{salt}".encode()
    return int.from_bytes(hashlib.sha256(raw).digest()[:8], "big")


def _is_quiet_slot(slot: int) -> bool:
    """每 3 个槽放一个"无事件"，让加成有起伏。"""
    return _hash_slot(slot, 7) % 3 == 0


def current_event(ts: Optional[float] = None) -> WorldEvent:
    """当前生效的世界事件（全群、全机器人同步）。"""
    now = time.time() if ts is None else ts
    slot = _slot_of(now)
    if _is_quiet_slot(slot):
        return QUIET_EVENT
    return WORLD_EVENTS[_hash_slot(slot) % len(WORLD_EVENTS)]


def next_event(ts: Optional[float] = None) -> WorldEvent:
    """下一个世界事件（用于「世界事件」命令预告）。"""
    now = time.time() if ts is None else ts
    slot = _slot_of(now) + 1
    if _is_quiet_slot(slot):
        return QUIET_EVENT
    return WORLD_EVENTS[_hash_slot(slot) % len(WORLD_EVENTS)]


def event_left_seconds(ts: Optional[float] = None) -> int:
    """当前事件还剩多少秒。"""
    now = time.time() if ts is None else ts
    slot = _slot_of(now)
    return int((slot + 1) * _slot_seconds() - now)


def format_left(seconds: int) -> str:
    """剩余时间的口语化文案。"""
    minutes = max(0, seconds) // 60
    if minutes <= 0:
        return "即将结束"
    if minutes < 60:
        return f"剩 {minutes} 分钟"
    hours, rest = divmod(minutes, 60)
    return f"剩 {hours} 小时 {rest} 分" if rest else f"剩 {hours} 小时"


def event_line(ts: Optional[float] = None) -> str:
    """卡片上那一行「当前：🌙 月圆（剩 1 小时）」。"""
    event = current_event(ts)
    if event.id == QUIET_EVENT.id:
        return f"当前：{event.name}"
    return f"当前：{event.name}（{format_left(event_left_seconds(ts))}）"


def multiplier_of(key: str, ts: Optional[float] = None) -> float:
    """取某个收益乘数，没配就是 1.0。"""
    event = current_event(ts)
    value = event.multiplier[key] if key in event.multiplier else 1.0
    return value if value > 0 else 1.0


# 夜间时段：20:00 – 03:00（含两端）
NIGHT_HOURS = (20, 21, 22, 23, 0, 1, 2)


def is_night(ts: Optional[float] = None) -> bool:
    """当前是不是夜间时段（月圆事件只在夜间生效）。"""
    if ts is None:
        return now_hour() in NIGHT_HOURS
    return datetime.fromtimestamp(ts, TZ).hour in NIGHT_HOURS


def night_multiplier(ts: Optional[float] = None) -> float:
    """夜间加成：月圆事件给 ``night`` 倍率，白天恒为 1.0。"""
    return multiplier_of("night", ts) if is_night(ts) else 1.0


def merit_multiplier(ts: Optional[float] = None) -> float:
    """功德总倍率 = 世界事件 merit × 夜间加成。"""
    return multiplier_of("merit", ts) * night_multiplier(ts)


# ---------------- 钓鱼抽取 ----------------

# 稀有率加成按**档位**分配，再在档内抽具体鱼种。这样"传说率"完全可控，
# 不会被"某个档鱼条数多"带偏（早先用"每条鱼权重 × boost"，稀有档条数多就把
# 传说的相对占比挤没了 —— 加成越高传说反而越少，是个反直觉的坑）。
#
# 指数 >1 的档涨得比稀有档快，所以花钱买竿/券/符，越往上越有感。
RARITY_BOOST_POWER = {
    "common": 0.0,
    "rare": 0.9,
    "epic": 1.0,
    "legend": 1.15,
    "treasure": 1.15,
}

# 软上限：无论加成叠到多少，高档稀有度合计不超过这个概率，避免"人人传说"。
LEGEND_PITY_CAP = 0.03          # 传说 + 珍品合计上限 3%


def _tier_weights(pool: Sequence, boost: float) -> Dict[str, float]:
    """按档位累计权重（``rare_boost`` 只放大非普通档）。"""
    totals: Dict[str, float] = {}
    for fish in pool:
        base = float(rarity_of(fish.rarity).weight)
        power = RARITY_BOOST_POWER.get(fish.rarity, 1.0)
        weight = base if power <= 0 else base * (boost ** power)
        totals[fish.rarity] = totals.get(fish.rarity, 0.0) + weight
    return totals


def roll_fish(water: str, rare_boost: float = 1.0) -> Optional[object]:
    """抽一条鱼：先按档位概率选档，再在档内按原权重抽。

    加成只作用于档位概率（普通档 ×1），并且传说+珍品合计有 3% 的软上限，
    所以叠满 ×80 也不会变成"全是传说"。
    """
    pool = pool_of(water)
    if not pool or rare_boost <= 0:
        return None

    totals = _tier_weights(pool, rare_boost)
    grand = sum(totals.values())
    if grand <= 0:
        return None

    # 高档软上限：超了就按比例压回去，压出来的份额按其他档的权重分摊
    high = totals.get("legend", 0.0) + totals.get("treasure", 0.0)
    if high / grand > LEGEND_PITY_CAP:
        rest = grand - high
        if rest <= 0:  # 极端情况：池子里只有高档，直接不管上限
            pass
        else:
            scale = (LEGEND_PITY_CAP * rest) / ((1 - LEGEND_PITY_CAP) * high)
            for key in ("legend", "treasure"):
                if key in totals:
                    totals[key] *= scale
            grand = sum(totals.values())

    tiers = list(totals)
    picked = random.choices(tiers, weights=[totals[t] for t in tiers], k=1)[0]
    tier_pool = [fish for fish in pool if fish.rarity == picked]
    if not tier_pool:
        return roll_fish(water, rare_boost)
    weights = [float(rarity_of(fish.rarity).weight) for fish in tier_pool]
    return random.choices(tier_pool, weights=weights, k=1)[0]


def cast_merit(rarity: str, merit_multiplier: float = 1.0, base: int = 2) -> int:
    """钓到一条鱼给多少功德。"""
    bonus = {"common": 1, "rare": 3, "epic": 8, "legend": 25, "treasure": 60}
    raw = base * bonus.get(rarity, 1) * merit_multiplier
    return max(1, int(round(raw)))


def is_water_unlocked(water: str, progress: int) -> bool:
    """水域是否解锁：看**累计获得功德**（只增不减），不是当前余额。

    传进来的应该是 ``FunMerit.progress_of(...)``：上香、买鱼饵、买钥匙把余额花掉
    之后，已解锁的钓点不会突然上锁（DESIGN.md 7.2）。
    """
    if water not in WATERS:
        return False
    return progress >= WATERS[water].unlock_merit


def fish_label(fish_id: str) -> str:
    """``🐟 小鲫鱼`` 形式的名字。"""
    fish = FISH_BY_ID.get(fish_id)
    return f"{fish.emoji} {fish.name}" if fish else fish_id


# ---------------- Markdown 渲染 ----------------


def md_table(headers: Sequence[str], rows: Sequence[Sequence[str]], align: Sequence[str] = ()) -> str:
    """生成 GFM 管道表格。

    QQ 官方 Markdown 支持表格，但要求：
    - 表头行 + 分隔行缺一不可
    - 表格块前后各留一个空行（由调用方负责）
    - 单元格里的竖线要换成全角，否则会把列劈开
    """

    def cell(text: str) -> str:
        return str(text).replace("\n", " ").replace("|", "｜").strip()

    def sep(index: int) -> str:
        mode = align[index] if index < len(align) else ""
        if mode == "center":
            return ":---:"
        if mode == "right":
            return "---:"
        if mode == "left":
            return ":---"
        return "---"

    head = "| " + " | ".join(cell(h) for h in headers) + " |"
    line = "| " + " | ".join(sep(i) for i in range(len(headers))) + " |"
    body = ["| " + " | ".join(cell(c) for c in row) + " |" for row in rows]
    return "\n".join([head, line, *body])


def esc(text: str) -> str:
    """正文安全化：把会破坏 Markdown 结构的字符换全角。"""
    table = {
        "*": "＊",
        "_": "＿",
        "~": "～",
        "`": "＇",
        "[": "［",
        "]": "］",
        "<": "＜",
        ">": "＞",
        "|": "｜",
    }
    out = str(text).replace("\n", " ")
    for raw, safe in table.items():
        out = out.replace(raw, safe)
    return out.strip()


def num(value: int) -> str:
    """千分位。"""
    return f"{int(value):,}"


def medal(index: int) -> str:
    """前三名奖牌，其余给序号。"""
    medals = ["🥇", "🥈", "🥉"]
    return medals[index] if index < len(medals) else f"{index + 1}."


def progress_bar(press: int, not_press: int, width: int = 12) -> str:
    """超能力投票的方块进度条。"""
    total = press + not_press
    if total <= 0:
        return "░" * width
    filled = int(round(press / total * width))
    return "█" * filled + "░" * (width - filled)


def dex_summary(water: str, owned: int) -> str:
    """``▰▰▱▱▱▱▱▱ 3/12`` 形式的图鉴进度条。"""
    total = len(pool_of(water))
    if total <= 0:
        return "0/0"
    filled = int(round(owned / total * 8))
    return "▰" * filled + "▱" * (8 - filled) + f" {owned}/{total}"


STAT_LABELS: Dict[str, str] = {key: value.label for key, value in RARITY.items()}


def fish_meta(fish_id: str) -> Dict[str, str]:
    """图鉴侧栏用的元信息。"""
    fish = FISH_BY_ID[fish_id]
    return {
        "name": f"{fish.emoji} {fish.name}",
        "rarity": rarity_of(fish.rarity).label,
        "stars": rarity_of(fish.rarity).stars,
        "desc": fish.desc,
    }


ALL_FISH = FISH
TOTAL = TOTAL_FISH
