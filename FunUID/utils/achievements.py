from typing import List, Tuple
from dataclasses import dataclass

from gsuid_core.logger import logger

from ..utils.data import FISH, WATERS
from ..utils.logic import num, today_key, is_water_unlocked
from ..utils.water import unlocked_waters
from ..utils.database.models import FunItem, FunMerit, FunKeybox, FunFishStat, FunFishRecord

ACHV_PREFIX = 'achv_'

@dataclass(frozen=True)
class Achievement:
    key: str
    name: str
    desc: str
    reward_kind: str
    reward: int
ACHIEVEMENTS: List[Achievement] = [Achievement('first_fish', '开竿', '钓到第一条鱼', 'point', 20), Achievement('dex_30',
    '有点样子', '图鉴收集到 30%', 'point', 100), Achievement('dex_60', '半个渔夫', '图鉴收集到 60%', 'merit', 300),
    Achievement('dex_all', '图鉴完成者', '图鉴 100% 收齐', 'merit', 5000), Achievement('cast_100', '熟手',
    '累计抛竿 100 次', 'point', 80), Achievement('cast_1000', '老钓手', '累计抛竿 1000 次', 'merit', 500), Achievement(
    'legend_1', '传说在钩上', '钓到任意一条传说鱼', 'point', 150), Achievement('all_water', '走遍七水',
    '解锁全部 7 个钓点', 'merit', 800), Achievement('incense_100', '香火不断', '累计上香 100 次', 'point', 120),
    Achievement('keybox_50', '开箱狂', '累计开箱 50 次', 'point', 150), Achievement('merit_10000', '功德深厚',
    '累计获得功德 10000', 'point', 200)]

def _need(key: str) -> int:
    return {'dex_30': int(len(FISH) * 0.3), 'dex_60': int(len(FISH) * 0.6), 'dex_all': len(FISH)}.get(key, 0)

async def _snapshot(user_id: str, bot_id: str, group_id: str) -> dict:
    dex = await FunFishRecord.get_dex(user_id, bot_id, group_id)
    owned = sum((1 for row in dex if row.count > 0))
    legends = sum((1 for row in dex if row.count > 0 and row.fish_id in {fish.id for fish in FISH if fish
        .rarity == 'legend'}))
    stat = await FunFishStat.get_or_create(user_id, bot_id, group_id)
    unlocked_set = await unlocked_waters(user_id, bot_id, group_id)
    wallet = await FunMerit.get_merit(user_id, bot_id, group_id)
    box = await FunKeybox.get_or_create(user_id, bot_id, group_id)
    unlocked = sum((1 for key in WATERS if is_water_unlocked(key, unlocked_set)))
    return {'owned': owned, 'legends': legends, 'casts': stat.total_casts, 'incense': wallet.incense if wallet is not
        None else 0, 'earned': wallet.earned if wallet is not None else 0, 'opens': box.opens, 'unlocked': unlocked}

def _reached(achv: Achievement, snap: dict) -> bool:
    if achv.key == 'first_fish':
        return snap['owned'] >= 1
    if achv.key in ('dex_30', 'dex_60', 'dex_all'):
        return snap['owned'] >= _need(achv.key)
    if achv.key == 'cast_100':
        return snap['casts'] >= 100
    if achv.key == 'cast_1000':
        return snap['casts'] >= 1000
    if achv.key == 'legend_1':
        return snap['legends'] >= 1
    if achv.key == 'all_water':
        return snap['unlocked'] >= len(WATERS)
    if achv.key == 'incense_100':
        return snap['incense'] >= 100
    if achv.key == 'keybox_50':
        return snap['opens'] >= 50
    if achv.key == 'merit_10000':
        return snap['earned'] >= 10000
    return False

async def check_achievements(user_id: str, bot_id: str, group_id: str) -> List[Achievement]:
    from ..utils.points import award_points
    inventory = await FunItem.list_of(user_id, bot_id, group_id)
    pending = [achv for achv in ACHIEVEMENTS if inventory.get(f'{ACHV_PREFIX}{achv.key}', 0) <= 0]
    if not pending:
        return []
    snap = await _snapshot(user_id, bot_id, group_id)
    unlocked: List[Achievement] = []
    for achv in pending:
        if not _reached(achv, snap):
            continue
        if not await FunItem.claim_once(user_id, bot_id, group_id, f'{ACHV_PREFIX}{achv.key}'):
            continue
        if achv.reward_kind == 'merit':
            await FunMerit.add_merit(user_id, bot_id, group_id, achv.reward, today_key())
        else:
            await award_points(user_id, bot_id, group_id, achv.reward)
        unlocked.append(achv)
        logger.info(f'[FunUID] {user_id} 解锁成就 {achv.name}')
    return unlocked

def achievement_lines(unlocked: List[Achievement]) -> List[str]:
    if not unlocked:
        return []
    lines = ['', '🏅 **成就解锁**']
    for achv in unlocked:
        unit = '功德' if achv.reward_kind == 'merit' else '积分'
        lines.append(f'> {achv.name}：{achv.desc} → {unit} **+{num(achv.reward)}**')
    return lines

async def achievement_panel(user_id: str, bot_id: str, group_id: str) -> Tuple[str, List]:
    inventory = await FunItem.list_of(user_id, bot_id, group_id)
    got = [achv for achv in ACHIEVEMENTS if inventory.get(f'{ACHV_PREFIX}{achv.key}', 0) > 0]
    rows = []
    for achv in ACHIEVEMENTS:
        done = inventory.get(f'{ACHV_PREFIX}{achv.key}', 0) > 0
        unit = '功德' if achv.reward_kind == 'merit' else '积分'
        rows.append(['🏅' if done else '·', achv.name, achv.desc, f'+{num(achv.reward)} {unit}'])
    return (f'{len(got)} / {len(ACHIEVEMENTS)}', rows)
