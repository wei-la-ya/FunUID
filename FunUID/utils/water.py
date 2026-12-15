from typing import Set

from ..utils.data import WATERS, water_item
from ..utils.database.models import FunItem


async def unlocked_waters(user_id: str, bot_id: str, group_id: str) -> Set[str]:
    inventory = await FunItem.list_of(user_id, bot_id, group_id)
    unlocked = {'pond'}
    for key in WATERS:
        if key == 'pond':
            continue
        if inventory.get(water_item(key), 0) > 0:
            unlocked.add(key)
    return unlocked

def unlock_price(water_key: str) -> int:
    water = WATERS.get(water_key)
    return max(0, water.unlock_merit) if water else 0
