"""钓点解锁：池塘白送，其余用功德或积分**买断**。

之前是"累计功德到门槛就自动开"，问题是玩家攒到的功德一花掉就看着倒退（心理上），
也没法主动决定"先买河湾还是先买钥匙"。改成消耗制：

- 买断凭证是背包物品 ``water_<key>``（``FunItem``），一次付费永久有效
- 价格 = ``data.WATERS[key].unlock_merit``，**功德与积分同价**
- 池塘（``pond``）永远开着
"""

from typing import Set

from ..utils.data import WATERS, water_item
from ..utils.database.models import FunItem


async def unlocked_waters(user_id: str, bot_id: str, group_id: str) -> Set[str]:
    """这个玩家已经买断的钓点集合（池塘永远在里面）。"""
    inventory = await FunItem.list_of(user_id, bot_id, group_id)
    unlocked = {"pond"}
    for key in WATERS:
        if key == "pond":
            continue
        if inventory.get(water_item(key), 0) > 0:
            unlocked.add(key)
    return unlocked


def unlock_price(water_key: str) -> int:
    """解锁价（功德/积分同价）；未知水域返回 0。"""
    water = WATERS.get(water_key)
    return max(0, water.unlock_merit) if water else 0
