"""FunUID 娱乐菜单：一屏按钮，点一下直接开玩。

设计取舍：

- **只给按钮，不给可点击文本**：同一份菜单里两套交互会让人不知道点哪，
  按钮已经能覆盖全部入口，文本里就不再重复列 mqqapi 内联命令。
- **一个玩法一个按钮**，不铺子命令——钓鱼、小猪、舒尔特这类接连触发的玩法，
  在它们自己的回复里给下一步按钮。
- 正文只留一句用法，菜单本身不写功能说明，避免刷屏。
"""

from typing import List, Sequence, Tuple

from gsuid_core.models import Message

from ..utils.msg import btn, panel, with_feedback

# (按钮文案, 点击后发送的命令)
Feature = Tuple[str, str]

ECONOMY: Sequence[Feature] = (
    ("🎣 钓鱼", "抛竿"),
    ("🎒 仓库", "仓库"),
    ("🪷 木鱼", "木鱼"),
    ("📅 签到", "签到"),
)

SKILL: Sequence[Feature] = (
    ("🎯 谐音梗", "谐音梗挑战"),
    ("🧩 舒尔特", "开始训练"),
    ("🔍 找守岸人", "找守岸人"),
    ("🎏 鱼竿", "鱼竿"),
    ("🏅 成就", "成就"),
    ("🏪 商店", "商店"),
)

DAILY: Sequence[Feature] = (
    ("🐷 今日小猪", "今日小猪"),
    ("🔮 今日超能力", "今日超能力"),
    ("🍽️ 吃什么", "吃什么"),
    ("🔐 每日密码", "每日密码"),
    ("🌍 世界事件", "世界事件"),
)

ACCOUNT: Sequence[Feature] = (
    ("⭐ 我的积分", "我的积分"),
    ("🏠 我的进度", "首页"),
)

ALL_FEATURES: Sequence[Feature] = (*ECONOMY, *DAILY, *SKILL, *ACCOUNT)


def _rows(features: Sequence[Feature], per_row: int = 4) -> List[List]:
    """每行 4 个，最多 5 行（QQ 键盘上限），17 个入口正好 5 行。"""
    rows: List[List] = []
    for index in range(0, len(features), per_row):
        chunk = features[index : index + per_row]
        rows.append([btn(label, command) for label, command in chunk])
    return rows[:5]


def menu_messages() -> List[Message]:
    """娱乐菜单：一句用法 + 全部入口按钮。"""
    content = "## 🎏 娱乐菜单"
    return panel(with_feedback(content), _rows(ALL_FEATURES))
