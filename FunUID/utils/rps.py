"""FunUID 猜拳：用户先点按钮出手，系统后手出一个能赢他的。

按作者口径：系统看得到用户出的是什么，所以**系统必赢**——纯娱乐，不产也不耗积分。
"""

from typing import List

from gsuid_core.models import Message

from .msg import btn, panel

HANDS = ("剪刀", "石头", "布")
EMOJI = {"剪刀": "✌️", "石头": "✊", "布": "✋"}
# 系统该出哪只手才能赢用户：石头赢剪刀、布赢石头、剪刀赢布
COUNTER = {"剪刀": "石头", "石头": "布", "布": "剪刀"}


def _buttons() -> List[List]:
    """三个出手按钮，点了等于发 ``#猜拳 剪刀`` 这种命令。"""
    return [[btn(f"{EMOJI[hand]} {hand}", f"猜拳 {hand}") for hand in HANDS]]


async def play(text: str) -> List[Message]:
    """无参数 → 出手面板；给出剪刀/石头/布 → 结算。"""
    arg = str(text or "").strip()
    if not arg:
        return panel("## 猜拳\n\n先出一手", _buttons())
    if arg not in COUNTER:
        return panel("## 猜拳\n\n只有 剪刀 / 石头 / 布", _buttons())

    mine = COUNTER[arg]
    content = f"## 猜拳\n\n你出 {EMOJI[arg]} {arg}，系统出 {EMOJI[mine]} {mine}\n\n系统赢"
    return panel(content, _buttons())
