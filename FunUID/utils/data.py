from typing import Dict, List, Tuple, Optional
from dataclasses import field, dataclass, replace

from .fish_catalog import ROWS as CATALOG_ROWS


@dataclass(frozen=True)
class Rarity:
    key: str
    label: str
    weight: int
    stars: str
RARITY: Dict[str, Rarity] = {
    'common': Rarity('common', '常见', 1200, '⭐'),
    'uncommon': Rarity('uncommon', '少见', 520, '⭐⭐'),
    'rare': Rarity('rare', '稀有', 210, '⭐⭐⭐'),
    'epic': Rarity('epic', '珍稀', 80, '⭐⭐⭐⭐'),
    'legend': Rarity('legend', '传说', 24, '⭐⭐⭐⭐⭐'),
    'treasure': Rarity('treasure', '珍品', 10, '⭐⭐⭐⭐⭐⭐'),
    'mythic': Rarity('mythic', '神话', 3, '🌟🌟🌟🌟🌟🌟🌟'),
    'relic': Rarity('relic', '遗珍', 1, '💎💎💎💎💎💎💎💎'),
}
RARITY_LADDER: Tuple[str, ...] = ('common', 'uncommon', 'rare', 'epic', 'legend', 'treasure', 'mythic', 'relic')
RARITY_VALUE: Dict[str, int] = {'common': 10, 'uncommon': 22, 'rare': 50, 'epic': 120, 'legend': 340,
    'treasure': 950, 'mythic': 2600, 'relic': 7200}
# 每个水域 48 种鱼的目标稀有度配比。浅水只产低阶，越深高阶占比越高。
WATER_RARITY_PLAN: Dict[str, Dict[str, int]] = {
    'pond': {'common': 24, 'uncommon': 15, 'rare': 6, 'epic': 2, 'legend': 1, 'treasure': 0, 'mythic': 0, 'relic': 0},
    'river': {'common': 20, 'uncommon': 14, 'rare': 8, 'epic': 4, 'legend': 1, 'treasure': 1, 'mythic': 0, 'relic': 0},
    'lake': {'common': 16, 'uncommon': 12, 'rare': 10, 'epic': 6, 'legend': 3, 'treasure': 1, 'mythic': 0, 'relic': 0},
    'sea': {'common': 12, 'uncommon': 11, 'rare': 11, 'epic': 7, 'legend': 4, 'treasure': 2, 'mythic': 1, 'relic': 0},
    'spring': {'common': 10, 'uncommon': 12, 'rare': 10, 'epic': 8, 'legend': 4, 'treasure': 2, 'mythic': 1, 'relic': 1},
    'mist': {'common': 8, 'uncommon': 10, 'rare': 11, 'epic': 9, 'legend': 5, 'treasure': 2, 'mythic': 1, 'relic': 2},
    'abyss': {'common': 4, 'uncommon': 6, 'rare': 8, 'epic': 10, 'legend': 8, 'treasure': 4, 'mythic': 4, 'relic': 4},
}

@dataclass(frozen=True)
class Water:
    key: str
    name: str
    desc: str
    unlock_merit: int = 0
WATERS: Dict[str, Water] = {
    'pond': Water('pond', '🏞️ 村口鱼塘', '淡水养殖塘，鲫、鲤、草、鲢最熟悉', 0),
    'river': Water('river', '🌊 下游河湾', '江流与河口交汇，急流鱼和洄游鱼都经过', 200),
    'lake': Water('lake', '❄️ 高原冰湖', '冷水、高溶氧，鲑鳟与高原特有鱼类栖息', 700),
    'sea': Water('sea', '🌅 断崖外海', '礁区与外海暖流相接，鱼群随季节洄游', 1600),
    'spring': Water('spring', '♨️ 硫磺温泉', '地热暖水汇入溪流，热带鱼与耐热鱼种混居', 3000),
    'mist': Water('mist', '🌫️ 雾隐沼泽', '浅水、泥滩和水草交错，湿地水产丰富', 5000),
    'abyss': Water('abyss', '🌑 无光深渊', '阳光到不了的深海，发光生物与活化石栖息', 8000),
}

@dataclass(frozen=True)
class Fish:
    id: str
    name: str
    emoji: str
    water: str
    rarity: str
    desc: str
    alias: str = ''
    scientific: str = ''
    fact: str = ''
    weight_g: float = 0.0
    length_cm: float = 0.0
    maturity_months: int = 0
    base_price: int = 0
BASE_FISH: List[Fish] = []

_WATER_BY_PREFIX = {'p': 'pond', 'r': 'river', 'l': 'lake', 's': 'sea', 'h': 'spring', 'm': 'mist', 'a': 'abyss'}


def _catalog_emoji(name: str) -> str:
    if any(word in name for word in ('鲨', '鲸鲨', '睡鲨', '尖吻鲛')):
        return '🦈'
    if any(word in name for word in ('鳗', '鳝', '盲鳗')):
        return '🐍'
    if any(word in name for word in ('虾', '磷虾', '具足虫')):
        return '🦐'
    if any(word in name for word in ('蟹', '螯虾')):
        return '🦀'
    if '龟' in name:
        return '🐢'
    if '蛙' in name:
        return '🐸'
    if '鲵' in name:
        return '🦎'
    if name in ('暹罗鳄', '尼罗鳄'):
        return '🐊'
    if '章鱼' in name or '乌贼' in name or '乌鱿' in name:
        return '🐙'
    if '鱿' in name or '柔鱼' in name:
        return '🦑'
    if any(word in name for word in ('螺', '蚌')):
        return '🐚'
    if any(word in name for word in ('金鱼', '神仙鱼', '地图鱼', '鳉', '斗鱼')):
        return '🐠'
    if any(word in name for word in ('锦鲤', '龙鱼')):
        return '🎏'
    return '🐟'


for _row in CATALOG_ROWS:
    BASE_FISH.append(Fish(
        id=_row[0], name=_row[1], emoji=_catalog_emoji(_row[1]), water=_WATER_BY_PREFIX[_row[0][0]],
        rarity=_row[2], desc=_row[3], alias=_row[4], scientific=_row[5], fact=_row[6],
        weight_g=_row[7], length_cm=_row[8], maturity_months=_row[9], base_price=_row[10],
    ))

for _water, _plan in WATER_RARITY_PLAN.items():
    _indices = [index for index, fish in enumerate(BASE_FISH) if fish.water == _water]
    if sum(_plan.values()) != len(_indices):
        raise RuntimeError(f'{_water} 稀有度配比与鱼种数量不一致')
    _ordered = sorted(_indices, key=lambda index: (RARITY_LADDER.index(BASE_FISH[index].rarity),
        BASE_FISH[index].base_price, BASE_FISH[index].id))
    _cursor = 0
    for _rarity, _count in _plan.items():
        for _index in _ordered[_cursor:_cursor + _count]:
            _fish = BASE_FISH[_index]
            _size = max(0.55, min(3.5, (_fish.length_cm / 30) ** 0.5))
            BASE_FISH[_index] = replace(_fish, rarity=_rarity, base_price=max(1, round(RARITY_VALUE[_rarity] * _size)))
        _cursor += _count
FISH: List[Fish] = list(BASE_FISH)
FISH_BY_ID: Dict[str, Fish] = {fish.id: fish for fish in FISH}
TOTAL_FISH: int = len(FISH)
# 旧绘图工具仍引用该名称；运行时鱼类目录已不再追加通用杂物。
ITEMS: List[Tuple[str, str, str, str]] = []


def pool_of(water: str) -> List[Fish]:
    return [fish for fish in FISH if fish.water == water]


def rarity_of(key: str) -> Rarity:
    return RARITY[key] if key in RARITY else RARITY['common']


@dataclass(frozen=True)
class ChestTier:
    key: str
    name: str
    emoji: str
    level: int
    ticket_boost: float
    price: int
CHEST_TIERS: List[ChestTier] = [ChestTier('wood', '普通', '🪵', 1, 2.0, 200), ChestTier('iron', '稀有', '⛓️', 2,
    3.0, 600), ChestTier('silver', '史诗', '🥈', 3, 5.0, 1800), ChestTier('gold', '传说', '🥇', 4, 8.0,
    5400), ChestTier('mythic', '珍品', '💠', 5, 12.0, 16000)]
SELL_PRICE: Dict[str, int] = RARITY_VALUE
CHEST_BY_KEY: Dict[str, ChestTier] = {tier.key: tier for tier in CHEST_TIERS}
RARITY_ALIAS: Dict[str, str] = {'普通': 'common', '常见': 'common', 'common': 'common', '少见': 'uncommon',
    'uncommon': 'uncommon', '稀有': 'rare', 'rare': 'rare', '史诗': 'epic', '珍稀': 'epic', 'epic': 'epic',
    '传说': 'legend', 'legend': 'legend', '珍品': 'treasure', 'treasure': 'treasure', '神话': 'mythic',
    'mythic': 'mythic', '遗珍': 'relic', 'relic': 'relic', '全部': 'all', 'all': 'all'}
def water_item(key: str) -> str:
    return f'water_{key}'

@dataclass(frozen=True)
class RodTier:
    key: str
    name: str
    emoji: str
    item: str
    boost: float
    durability: int
    price: int
    desc: str
ROD_TIERS: List[RodTier] = [RodTier('common', '普通', '🎣', 'rod_common', 1.0, 60, 150,
    '一根结实的竹竿，钓什么都行，也钓不到什么。'), RodTier('rare', '稀有', '🎣', 'rod_rare', 1.15, 120, 400,
    '碳素竿，轻，抛得远，稀有鱼更容易咬。'), RodTier('epic', '史诗', '🎣', 'rod_epic', 1.3, 200, 1000,
    '高碳竿，竿梢一顿就知道水下是什么。'), RodTier('legend', '传说', '🎣', 'rod_legend', 1.5, 300, 2500,
    '骨制握把，据说是用某种大鱼做的。'), RodTier('mythic', '珍品', '🎣', 'rod_mythic', 1.8, 480, 6000,
    '竿身泛着暗光，拿在手里水自己会让路。')]
ROD_BY_KEY: Dict[str, RodTier] = {tier.key: tier for tier in ROD_TIERS}
ROD_BY_ITEM: Dict[str, RodTier] = {tier.item: tier for tier in ROD_TIERS}

@dataclass(frozen=True)
class BaitTier:
    key: str
    name: str
    emoji: str
    item: str
    boost: float
    price: int
    desc: str
BAIT_TIERS: List[BaitTier] = [BaitTier('plain', '普通', '🪱', 'bait', 1.0, 15, '每天免费送，钓什么都靠它。'), BaitTier(
    'plus', '高级', '🦐', 'bait_plus', 1.3, 60, '鲜虾做的，腥味重；稀有以上的鱼更买账。')]
BAIT_BY_ITEM: Dict[str, BaitTier] = {tier.item: tier for tier in BAIT_TIERS}

@dataclass(frozen=True)
class IncenseTier:
    key: str
    name: str
    emoji: str
    item: str
    price: int
    value: int
    desc: str
INCENSE_TIERS: List[IncenseTier] = [IncenseTier('line', '线香', '🕯️', 'incense_line', 60, 1,
    '最普通的一炷，细得像根线，烧完也就一会儿。'), IncenseTier('aloe', '沉香', '🪵', 'incense_aloe', 280, 4,
    '烟细而直，烧得很慢，香灰不散。'), IncenseTier('dragon', '龙涎香', '🐉', 'incense_dragon', 1200, 15,
    '一小块就能烧很久，本来不该出现在这种地方。')]
INCENSE_BY_KEY: Dict[str, IncenseTier] = {tier.key: tier for tier in INCENSE_TIERS}
INCENSE_ALIAS: Dict[str, str] = {'线香': 'line', '普通香': 'line', '香': 'line', 'line': 'line', '沉香': 'aloe',
    'aloe': 'aloe', '龙涎': 'dragon', '龙涎香': 'dragon', 'dragon': 'dragon'}
INCENSE_MILESTONES: List[Tuple[int, str, int]] = [(30, 'ticket_wood', 1), (150, 'point', 300), (500, 'key_silver', 1), (
    1200, 'ticket_gold', 1)]
def incense_of(text: str) -> Optional[IncenseTier]:
    key = INCENSE_ALIAS.get(text.strip(), text.strip())
    return INCENSE_BY_KEY.get(key)
TIER_ALIAS: Dict[str, str] = {'普通': 'wood', '木头': 'wood', '木': 'wood', 'wood': 'wood', '稀有': 'iron',
    '铁': 'iron', 'iron': 'iron', '史诗': 'silver', '银': 'silver', 'silver': 'silver', '传说': 'gold', '金': 'gold',
    '黄金': 'gold', 'gold': 'gold', '珍品': 'mythic', '秘银': 'mythic', '神话': 'mythic', 'mythic': 'mythic'}
TIER_WORDS: Tuple[str, ...] = tuple(sorted(TIER_ALIAS, key=len, reverse=True))
def tier_from_text(text: str) -> ChestTier:
    raw = str(text or '').strip()
    for word in TIER_WORDS:
        if word in raw:
            return tier_of(word)
    return CHEST_TIERS[0]
def tier_of(key: str) -> ChestTier:
    return CHEST_BY_KEY.get(TIER_ALIAS.get(key.strip(), key), CHEST_TIERS[0])
def next_tier(tier: ChestTier) -> Optional[ChestTier]:
    index = CHEST_TIERS.index(tier)
    return CHEST_TIERS[index + 1] if index + 1 < len(CHEST_TIERS) else None
def key_item(tier: ChestTier) -> str:
    return f'key_{tier.key}'
def ticket_item(tier: ChestTier) -> str:
    return f'ticket_{tier.key}'

@dataclass(frozen=True)
class WorldEvent:
    id: str
    name: str
    effect: str
    multiplier: Dict[str, float] = field(default_factory=dict)
WORLD_EVENTS: List[WorldEvent] = [WorldEvent('fishrun', '🐟 渔汛', '钓鱼稀有率 ×2', {'rare': 2.0}), WorldEvent('moon',
    '🌙 月圆', '夜间（20:00–03:00）积分结算 +50%', {'night': 1.5}), WorldEvent('craze', '🔥 热潮', '积分结算 ×1.5',
    {'point': 1.5}), WorldEvent('cold', '❄️ 寒潮', '寒冷让鱼口变差（稀有率 ×0.7）', {'rare': 0.7}), WorldEvent('calm',
    '🌤️ 风平浪静', '无事发生，安心钓鱼', {})]
QUIET_EVENT = WorldEvent('quiet', '☁️ 平静', '无事发生', {})

@dataclass(frozen=True)
class SuperpowerStats:
    will: str
    but: str
SUPERPOWER_SEED: List[Tuple[str, str]] = [('你可以随时随地把你想象中的任何东西带入现实世界',
    '你孤身一人，力量在房间外无效，且不能离开它'), ('你能读懂任何人的心思', '你只能听到消极的那些'), (
    '你可以传送到地球任何地方', '地点随机，且只有在打喷嚏时才会发生'), ('你想多有钱就有多有钱',
    '你有 10% 的概率当场死亡'), ('你能看穿物体和墙壁', '你失去了一只眼睛'), ('你永远不会觉得热、生病或死亡',
    '你总是感到刺骨的寒冷，虽然不会伤到你'), ('你发现了一种治愈癌症的方法', '你自己也得了癌症，且不能用它治自己'), (
    '你的余生都轻松无压力', '你得在一天内度过一生所有的压力与艰辛'), ('你能变成任何你想要的动物',
    '你再也变不回来，也无法回到原来的家庭'), ('你可以飞', '你没有手'), ('你每次睡觉都能在梦里穿越时间',
    '如果你改变了太多过去，就会永远困在那里'), ('你能复活任何一位音乐人为期 5 年', '你的寿命缩短 10 年'), (
    '你和最亲密的人能永远在一起', '其他所有家人都会早逝'), ('你可以和死人说话', '他们纠缠着你，别人看不见'), (
    '你的收入翻倍', '你要多交 50% 的税')]
