"""FunUID 娱乐菜单：一屏按钮，点一下直接开玩。

设计取舍：

- **常用入口给按钮，新玩法给一行可交互文本**：按钮只放常点的入口（QQ 键盘上限 5 行），
  按钮上方一行 mqqapi 超链接补齐其余玩法，功能之间用 " | " 分隔。
- **一个玩法一个按钮**，不铺子命令——钓鱼、小猪、舒尔特这类接连触发的玩法，
  在它们自己的回复里给下一步按钮。
- 正文只留一句用法，菜单本身不写功能说明，避免刷屏。
"""

from typing import List, Tuple, Sequence

from gsuid_core.models import Message

from ..utils.msg import btn, panel, inline_md, with_feedback

# (按钮文案, 点击后发送的命令)
Feature = Tuple[str, str]

ECONOMY: Sequence[Feature] = (
    ("🎣 钓鱼", "抛竿"),
    ("🪷 木鱼", "木鱼"),
    ("📅 签到", "签到"),
)

SKILL: Sequence[Feature] = (
    ("🎯 谐音梗", "谐音梗挑战"),
    ("🧩 舒尔特", "开始训练"),
    ("🔍 找守岸人", "找守岸人"),
)

DAILY: Sequence[Feature] = (
    ("🐷 今日小猪", "今日小猪"),
    ("🔮 超能力", "今日超能力"),
    ("🍽️ 吃什么", "吃什么"),
    ("🔐 每日密码", "每日密码"),
    ("🌍 世界事件", "世界事件"),
)

ACCOUNT: Sequence[Feature] = (
    ("⭐ 我的积分", "我的积分"),
    ("🏠 我的进度", "首页"),
)

ALL_FEATURES: Sequence[Feature] = (*ECONOMY, *DAILY, *SKILL, *ACCOUNT)

# 新玩法不进按钮：按钮上方一行可交互文本，功能之间用 " | " 分隔
EXTRA_LINKS: Sequence[Feature] = (
    ("手性碳", "#手性碳"),
    ("每日一题", "#每日一题"),
    ("井字棋", "#井字棋"),
    ("五子棋", "#五子棋"),
    ("猜拳", "#猜拳"),
    ("2048", "#2048"),
    ("扫雷", "#扫雷"),
    ("24点", "#24点"),
    ("成语接龙", "#成语接龙"),
)


def _rows(features: Sequence[Feature], per_row: int = 3) -> List[List]:
    """每行 3 个；分组各自成行，不跨组拼行。"""
    rows: List[List] = []
    for index in range(0, len(features), per_row):
        chunk = features[index : index + per_row]
        rows.append([btn(label, command) for label, command in chunk])
    return rows


def menu_messages() -> List[Message]:
    """娱乐菜单：一句用法 + 交互文本行 + 全部入口按钮（13 入口 = 5 行，QQ 键盘上限）。"""
    links = " | ".join(inline_md(label, cmd) for label, cmd in EXTRA_LINKS)
    content = f"## 🎏 娱乐菜单\n{links}"
    rows = (
        _rows(ECONOMY) + _rows(DAILY) + _rows(SKILL) + _rows(ACCOUNT)
    )
    return panel(with_feedback(content), rows[:5])
