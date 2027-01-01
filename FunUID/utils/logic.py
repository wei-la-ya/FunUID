import time
import random
import hashlib
from typing import AbstractSet, Dict, Optional, Sequence
from datetime import datetime, timezone, timedelta

from ..utils.data import (
    FISH,
    RARITY,
    WATERS,
    FISH_BY_ID,
    TOTAL_FISH,
    QUIET_EVENT,
    WORLD_EVENTS,
    Fish,
    WorldEvent,
    pool_of,
    rarity_of,
)

TZ = timezone(timedelta(hours=8))
def today_key(offset_days: int=0) -> str:
    return (datetime.now(TZ) + timedelta(days=offset_days)).strftime('%Y-%m-%d')
def now_hour() -> int:
    return datetime.now(TZ).hour
def _slot_seconds() -> int:
    return 90 * 60
def _slot_of(ts: float) -> int:
    return int(ts // _slot_seconds())
def _hash_slot(slot: int, salt: int=0) -> int:
    raw = f'{slot}:{salt}'.encode()
    return int.from_bytes(hashlib.sha256(raw).digest()[:8], 'big')
def _is_quiet_slot(slot: int) -> bool:
    return _hash_slot(slot, 7) % 3 == 0
def current_event(ts: Optional[float]=None) -> WorldEvent:
    now = time.time() if ts is None else ts
    slot = _slot_of(now)
    if _is_quiet_slot(slot):
        return QUIET_EVENT
    return WORLD_EVENTS[_hash_slot(slot) % len(WORLD_EVENTS)]
def next_event(ts: Optional[float]=None) -> WorldEvent:
    now = time.time() if ts is None else ts
    slot = _slot_of(now) + 1
    if _is_quiet_slot(slot):
        return QUIET_EVENT
    return WORLD_EVENTS[_hash_slot(slot) % len(WORLD_EVENTS)]
def event_left_seconds(ts: Optional[float]=None) -> int:
    now = time.time() if ts is None else ts
    slot = _slot_of(now)
    return int((slot + 1) * _slot_seconds() - now)
def format_left(seconds: int) -> str:
    minutes = max(0, seconds) // 60
    if minutes <= 0:
        return '即将结束'
    if minutes < 60:
        return f'剩 {minutes} 分钟'
    hours, rest = divmod(minutes, 60)
    return f'剩 {hours} 小时 {rest} 分' if rest else f'剩 {hours} 小时'
def event_line(ts: Optional[float]=None) -> str:
    event = current_event(ts)
    if event.id == QUIET_EVENT.id:
        return f'当前：{event.name}'
    return f'当前：{event.name}（{format_left(event_left_seconds(ts))}）'
def multiplier_of(key: str, ts: Optional[float]=None) -> float:
    event = current_event(ts)
    value = event.multiplier[key] if key in event.multiplier else 1.0
    return value if value > 0 else 1.0
NIGHT_HOURS = (20, 21, 22, 23, 0, 1, 2)
def is_night(ts: Optional[float]=None) -> bool:
    if ts is None:
        return now_hour() in NIGHT_HOURS
    return datetime.fromtimestamp(ts, TZ).hour in NIGHT_HOURS
def night_multiplier(ts: Optional[float]=None) -> float:
    return multiplier_of('night', ts) if is_night(ts) else 1.0
def point_multiplier(ts: Optional[float]=None) -> float:
    """积分结算倍率：世界事件 × 夜间加成。"""
    return multiplier_of('point', ts) * night_multiplier(ts)
def merit_multiplier(ts: Optional[float]=None) -> float:
    """功德仅供摆设展示，只保留夜间氛围倍率。"""
    return night_multiplier(ts)
RARITY_BOOST_POWER = {'common': 0.0, 'uncommon': 0.4, 'rare': 0.7, 'epic': 0.9, 'legend': 1.0, 'treasure': 1.1,
    'mythic': 1.15, 'relic': 1.2}
LEGEND_PITY_CAP = 0.03
def _tier_weights(pool: Sequence, boost: float) -> Dict[str, float]:
    totals: Dict[str, float] = {}
    for fish in pool:
        base = float(rarity_of(fish.rarity).weight)
        power = RARITY_BOOST_POWER.get(fish.rarity, 1.0)
        weight = base if power <= 0 else base * boost ** power
        totals[fish.rarity] = totals.get(fish.rarity, 0.0) + weight
    return totals
def roll_fish(water: str, rare_boost: float=1.0, favor_new: bool=False, owned_ids: AbstractSet[str]=frozenset()
    ) -> Optional[Fish]:
    pool = pool_of(water)
    if not pool or rare_boost <= 0:
        return None
    totals = _tier_weights(pool, rare_boost)
    grand = sum(totals.values())
    if grand <= 0:
        return None
    high = sum(totals.get(key, 0.0) for key in ('legend', 'treasure', 'mythic', 'relic'))
    if high / grand > LEGEND_PITY_CAP:
        rest = grand - high
        if rest <= 0:
            pass
        else:
            scale = LEGEND_PITY_CAP * rest / ((1 - LEGEND_PITY_CAP) * high)
            for key in ('legend', 'treasure', 'mythic', 'relic'):
                if key in totals:
                    totals[key] *= scale
            grand = sum(totals.values())
    tiers = list(totals)
    picked = random.choices(tiers, weights=[totals[t] for t in tiers], k=1)[0]
    tier_pool = [fish for fish in pool if fish.rarity == picked]
    if not tier_pool:
        return roll_fish(water, rare_boost)
    weights = [float(rarity_of(fish.rarity).weight) * (2.0 if favor_new and fish.id not in owned_ids else 1.0)
        for fish in tier_pool]
    return random.choices(tier_pool, weights=weights, k=1)[0]
def cast_merit(rarity: str, merit_multiplier: float=1.0, base: int=2) -> int:
    bonus = {'common': 1, 'rare': 3, 'epic': 8, 'legend': 25, 'treasure': 60}
    raw = base * bonus.get(rarity, 1) * merit_multiplier
    return max(1, int(round(raw)))
def is_water_unlocked(water: str, unlocked: set) -> bool:
    if water not in WATERS:
        return False
    return water == 'pond' or water in unlocked
def fish_label(fish_id: str) -> str:
    fish = FISH_BY_ID.get(fish_id)
    return f'{fish.emoji} {fish.name}' if fish else fish_id
def md_table(headers: Sequence[str], rows: Sequence[Sequence[str]], align: Sequence[str]=()) -> str:
    def cell(text: str) -> str:
        return str(text).replace('\n', ' ').replace('|', '｜').strip()
    def sep(index: int) -> str:
        mode = align[index] if index < len(align) else ''
        if mode == 'center':
            return ':---:'
        if mode == 'right':
            return '---:'
        if mode == 'left':
            return ':---'
        return '---'
    head = '| ' + ' | '.join((cell(h) for h in headers)) + ' |'
    line = '| ' + ' | '.join((sep(i) for i in range(len(headers)))) + ' |'
    body = ['| ' + ' | '.join((cell(c) for c in row)) + ' |' for row in rows]
    return '\n'.join([head, line, *body])
def esc(text: str) -> str:
    table = {'*': '＊', '_': '＿', '~': '～', '`': '＇', '[': '［', ']': '］', '<': '＜', '>': '＞', '|': '｜'}
    out = str(text).replace('\n', ' ')
    for raw, safe in table.items():
        out = out.replace(raw, safe)
    return out.strip()
def num(value: int) -> str:
    return f'{int(value):,}'
def medal(index: int) -> str:
    medals = ['🥇', '🥈', '🥉']
    return medals[index] if index < len(medals) else f'{index + 1}.'
def progress_bar(press: int, not_press: int, width: int=12) -> str:
    total = press + not_press
    if total <= 0:
        return '░' * width
    filled = int(round(press / total * width))
    return '█' * filled + '░' * (width - filled)
def dex_summary(water: str, owned: int) -> str:
    total = len(pool_of(water))
    if total <= 0:
        return '0/0'
    filled = int(round(owned / total * 8))
    return '▰' * filled + '▱' * (8 - filled) + f' {owned}/{total}'
STAT_LABELS: Dict[str, str] = {key: value.label for key, value in RARITY.items()}
def fish_meta(fish_id: str) -> Dict[str, str]:
    fish = FISH_BY_ID[fish_id]
    return {'name': f'{fish.emoji} {fish.name}', 'rarity': rarity_of(fish.rarity).label, 'stars': rarity_of(fish.rarity)
        .stars, 'desc': fish.desc}
ALL_FISH = FISH
TOTAL = TOTAL_FISH
