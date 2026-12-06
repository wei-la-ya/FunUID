"""FunUID 猜拳：用户先点按钮出手，系统后手出一个能赢他的。

- 文案照参考图：你出 / 我出 / 结果 + 获得积分；
- 按作者口径**系统必赢**（它看得到你出的是什么），所以每局都是「你输了」；
- 输了也给积分（参与分），并且**每局有冷却**，防止连点刷分；
- 纯娱乐向，不扣积分。
"""

import time
from typing import Dict, List, Tuple

from gsuid_core.models import Message

from .msg import btn, tip, panel, feedback_line
from .points import award_points
from ..funuid_config import cfg_int

HANDS = ("剪刀", "石头", "布")
EMOJI = {"剪刀": "✌️", "石头": "✊", "布": "✋"}
# 系统该出哪只手才能赢用户：石头赢剪刀、布赢石头、剪刀赢布
COUNTER = {"剪刀": "石头", "石头": "布", "布": "剪刀"}

# 输一局给的积分（参考图口径：输了也有参与分）
_REWARD = 2

_LAST: Dict[Tuple[str, str], float] = {}
_LAST_MAX = 5000


def cooldown_left(bot_id: str, user_id: str) -> float:
    """距下一次能出拳还剩几秒（0 表示现在就能出）。每局冷却秒数走配置 ``rps_cooldown``。"""
    last = _LAST.get((bot_id, user_id))
    if last is None:
        return 0.0
    left = max(0, cfg_int("rps_cooldown")) - (time.monotonic() - last)
    return left if left > 0 else 0.0


def _buttons() -> List[List]:
    """出手面板的三个按钮，点了等于发 ``#猜拳 剪刀`` 这种命令。"""
    return [[btn(f"{EMOJI[hand]} {hand}", f"猜拳 {hand}") for hand in HANDS]]


async def play(bot_id: str, user_id: str, group_id: str, text: str) -> List[Message]:
    """无参数 → 出手面板；给出剪刀/石头/布 → 结算并发积分。"""
    left = cooldown_left(bot_id, user_id)
    if left > 0:
        return tip(
            f"⏳ 猜拳冷却中，还要等 {int(left) + 1} 秒。",
            [[btn("娱乐菜单", "娱乐菜单")]],
        )

    arg = str(text or "").strip()
    if not arg:
        return panel("先出一手", _buttons())
    if arg not in COUNTER:
        return panel("只有 剪刀 / 石头 / 布", _buttons())

    mine = COUNTER[arg]
    _LAST[(bot_id, user_id)] = time.monotonic()
    if len(_LAST) > _LAST_MAX:
        _LAST.clear()
    gain, _total = await award_points(user_id, bot_id, group_id, _REWARD)
    # 结算不再摆三个出拳按钮（冷却期内点了也出不了）：给「再来一局」+ 其他玩法 + 娱乐菜单，
    # 末尾按其他面板的写法补一行引用语法的使用反馈
    content = (
        f"你出：{arg}\n我出：{mine}\n你输了！ 获得{gain}积分。\n\n"
        f"> {feedback_line()}"
    )
    rows = [
        [btn("再来一局", "猜拳"), btn("井字棋", "井字棋"), btn("五子棋", "五子棋")],
        [btn("娱乐菜单", "娱乐菜单")],
    ]
    return panel(content, rows)
