import random
import hashlib
from dataclasses import dataclass
from datetime import datetime
from typing import Dict

from .data import FISH_BY_ID, WATERS, Fish, SELL_PRICE, pool_of
from .logic import TZ

RARITY_BADGES: Dict[str, str] = {
    'common': '⚪ 常见',
    'uncommon': '🟢 少见',
    'rare': '🔵 稀有',
    'epic': '🟣 珍稀',
    'legend': '🟠 传说',
    'treasure': '🟡 珍品',
    'mythic': '🔴 神话',
    'relic': '💎 遗珍',
}
RARITY_COLORS: Dict[str, tuple[int, int, int]] = {
    'common': (92, 116, 134),
    'uncommon': (54, 152, 110),
    'rare': (43, 125, 198),
    'epic': (127, 78, 190),
    'legend': (218, 130, 35),
    'treasure': (206, 164, 47),
    'mythic': (198, 68, 74),
    'relic': (36, 170, 184),
}
WATER_TITLES: Dict[str, str] = {
    'pond': '江南水乡·村口鱼塘',
    'river': '长江流域·下游河湾',
    'lake': '青藏高原·高原冰湖',
    'sea': '东海之滨·断崖外海',
    'spring': '云贵热泉·硫磺温泉',
    'mist': '岭南湿地·雾隐沼泽',
    'abyss': '西太平洋·无光深渊',
}
DEX_NUMBERS: Dict[str, int] = {fish_id: index for index, fish_id in enumerate(FISH_BY_ID, start=1)}
SIZE_TIER_LABELS = ('微型', '小型', '中型', '大型', '巨型', '超巨型')
SIZE_TIER_SCALES = (0.44, 0.54, 0.66, 0.78, 0.88, 0.94)
SIZE_TIER_GUIDES = (
    'delicate and tiny, short and light-bodied',
    'small and slim, clearly smaller than an average edible fish',
    'medium-sized, normal table-fish proportions',
    'large and substantial, longer and heavier than medium fish',
    'giant, powerful and imposing but still compact inside one cell',
    'colossal long or massive body, the largest class, but never touching cell borders',
)


@dataclass(frozen=True)
class SpeciesProfile:
    weight_g: float
    length_cm: float
    maturity_months: int
    base_price: int


@dataclass(frozen=True)
class CatchDetails:
    quality: float
    weight_g: float
    length_cm: float
    age_months: int
    stage: str
    sex: str
    value: int


def base_fish_id(fish_id: str) -> str:
    marker = fish_id.find('v')
    if marker > 0 and fish_id[marker + 1:].isdigit():
        return fish_id[:marker]
    return fish_id


def _is_tiny(name: str) -> bool:
    return any(word in name for word in ('虾', '螺', '贝', '银鱼', '泥鳅', '鳑鲏', '白条', '小鱼干', '水母', '鲚'))


def _is_large(name: str) -> bool:
    return any(word in name for word in ('鲨', '鲟', '金枪', '旗鱼', '剑鱼', '章鱼', '巨口鱼', '鳐', '巨鲵', '河神之子',
        '池塘之主', '月牙湖主', '温泉之主', '归墟之鱼'))


def species_profile(fish_id: str) -> SpeciesProfile:
    fish = FISH_BY_ID.get(fish_id)
    if fish is None:
        return SpeciesProfile(350.0, 28.0, 12, 10)
    if fish.weight_g > 0 and fish.length_cm > 0:
        price = fish.base_price or SELL_PRICE.get(fish.rarity, 10)
        return SpeciesProfile(fish.weight_g, fish.length_cm, max(1, fish.maturity_months), price)
    base_id = base_fish_id(fish.id)
    if base_id == 'p02':
        return SpeciesProfile(6.5, 12.7, 6, 24)
    if '王' in fish.name and fish.id.endswith(tuple(f'v{index}' for index in range(1, 10))):
        return SpeciesProfile(900.0, 39.0, 18, SELL_PRICE.get(fish.rarity, 10))
    if _is_tiny(fish.name):
        weight, length, maturity = 28.0, 11.5, 7
        if any(word in fish.name for word in ('虾', '小龙虾')):
            weight, length = 42.0, 13.0
        if any(word in fish.name for word in ('螺', '贝', '河蚌', '田螺')):
            weight, length = 18.0, 4.8
        if '水母' in fish.name:
            weight, length = 85.0, 16.0
    elif _is_large(fish.name):
        weight, length, maturity = 4200.0, 82.0, 30
        if any(word in fish.name for word in ('鲨', '旗鱼', '剑鱼', '金枪')):
            weight, length = 6800.0, 128.0
    else:
        weight, length, maturity = 420.0, 29.0, 14
        if any(word in fish.name for word in ('鲫', '鲦', '鲚', '银飘鱼', '夜光鲱')):
            weight, length = 95.0, 17.0
    return SpeciesProfile(weight, length, maturity, SELL_PRICE.get(fish.rarity, 10))


def roll_catch_details(fish: Fish, rng: random.Random | None = None) -> CatchDetails:
    roller = rng or random.SystemRandom()
    profile = species_profile(fish.id)
    quality = round(roller.uniform(-30.0, 30.0), 1)
    scale = 1.0 + quality / 100.0
    weight = max(0.1, round(profile.weight_g * scale, 2))
    length = max(0.1, round(profile.length_cm * scale ** (1.0 / 3.0), 1))
    age = max(1, round(profile.maturity_months * roller.uniform(0.45, 1.8)))
    if age < max(1, round(profile.maturity_months * 0.45)):
        stage = '幼鱼'
    elif age < profile.maturity_months:
        stage = '亚成鱼'
    else:
        stage = '成鱼'
    sex = roller.choice(('♂雄', '♀雌'))
    value = max(1, round(profile.base_price * scale))
    return CatchDetails(quality, weight, length, age, stage, sex, value)


def rarity_badge(rarity: str) -> str:
    return RARITY_BADGES.get(rarity, RARITY_BADGES['common'])


def water_title(water: str) -> str:
    return WATER_TITLES.get(water, water)


def format_weight(weight_g: float) -> str:
    if weight_g >= 1000:
        return f'{weight_g / 1000:.2f}kg'
    if weight_g >= 10 or abs(weight_g - round(weight_g)) < 0.05:
        return f'{weight_g:.0f}g'
    return f'{weight_g:.1f}g'


def format_length(length_cm: float) -> str:
    return f'{length_cm:.1f}cm'


def format_quality(quality: float) -> str:
    return f'{quality:+.1f}%'


def format_caught_at(timestamp: int) -> str:
    return datetime.fromtimestamp(timestamp, TZ).strftime('%m-%d %H:%M')


def dex_number(fish_id: str) -> int:
    return DEX_NUMBERS.get(fish_id, 0)


def size_tier_index(fish: Fish) -> int:
    length_tier = 0 if fish.length_cm <= 8 else 1 if fish.length_cm <= 20 else 2 if fish.length_cm <= 45 else 3 if fish.length_cm <= 100 else 4 if fish.length_cm <= 250 else 5
    weight_tier = 0 if fish.weight_g <= 10 else 1 if fish.weight_g <= 100 else 2 if fish.weight_g <= 1000 else 3 if fish.weight_g <= 20000 else 4 if fish.weight_g <= 200000 else 5
    return max(length_tier, weight_tier)


def size_tier_label(fish: Fish) -> str:
    return SIZE_TIER_LABELS[size_tier_index(fish)]


def size_tier_pixels(fish: Fish) -> int:
    return round(64 * SIZE_TIER_SCALES[size_tier_index(fish)])


def daily_order(user_id: str, bot_id: str, today: str) -> tuple[str, Fish, Fish]:
    """按日期和用户稳定选取今日目标：一个推荐钓点、一条常见鱼、一条稀有鱼。"""
    digest = hashlib.sha256(f'{today}:{bot_id}:{user_id}'.encode()).digest()
    water_keys = list(WATERS)
    water = water_keys[digest[0] % len(water_keys)]
    pool = pool_of(water)
    commons = [fish for fish in pool if fish.rarity == 'common'] or pool
    rares = [fish for fish in pool if fish.rarity == 'rare'] or pool
    return (water, commons[digest[1] % len(commons)], rares[digest[2] % len(rares)])
