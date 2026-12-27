from typing import List, Tuple, Sequence

from gsuid_core.models import Message

from ..utils.msg import btn, panel, inline_md, with_feedback

Feature = Tuple[str, str]
ECONOMY: Sequence[Feature] = (('🎣 钓鱼', '抛竿'), ('🪷 木鱼', '木鱼'), ('📅 签到', '签到'))
SKILL: Sequence[Feature] = (('🎯 谐音梗', '谐音梗挑战'),)
DAILY: Sequence[Feature] = (('🐷 今日小猪', '今日小猪'), ('🔮 超能力', '今日超能力'), ('🍽️ 吃什么', '吃什么'), (
    '🔐 每日密码', '每日密码'), ('🌍 世界事件', '世界事件'))
ACCOUNT: Sequence[Feature] = (('⭐ 我的积分', '我的积分'), ('🏠 我的进度', '首页'))
ALL_FEATURES: Sequence[Feature] = (*ECONOMY, *DAILY, *SKILL, *ACCOUNT)
MINIGAME_GROUPS: Sequence[Tuple[str, Sequence[Feature]]] = (
    ('♟️ 棋类对战', (('井字棋', '井字棋'), ('五子棋', '五子棋'), ('猜拳', '猜拳'))),
    ('🧩 闯关练习', (('2048', '2048'), ('扫雷', '扫雷'), ('舒尔特', '开始训练'))),
    ('⚡ 反应抢答', (('找守岸人', '找守岸人'), ('24点', '24点'), ('成语接龙', '成语接龙'))),
    ('❓ 知识问答', (('每日一题', '每日一题'), ('公式题', '每日一题公式'), ('手性碳', '手性碳'))),
    ('🧭 趣味测试', (('趣味测试', '趣味测试'),)),
)
_MENU_SHORTCUTS: Sequence[Tuple[str, str]] = (
    ('小游戏', '小游戏菜单'),
    ('猜角色菜单', '猜角色菜单'),
    ('趣味测试', '趣味测试'),
    ('手性碳', '手性碳'),
    ('每日一题', '每日一题'),
    ('签到', '签到'),
    ('商店', '商店'),
    ('我的积分', '我的积分'),
    ('我的进度', '首页'),
)
_MENU_GRID_COLS = 3
def _rows(features: Sequence[Feature], per_row: int=3) -> List[List]:
    rows: List[List] = []
    for index in range(0, len(features), per_row):
        chunk = features[index:index + per_row]
        rows.append([btn(label, command) for label, command in chunk])
    return rows
def _shortcut_grid() -> str:
    items = list(_MENU_SHORTCUTS)
    rows: List[List[Tuple[str, str]]] = [
        items[i:i + _MENU_GRID_COLS] for i in range(0, len(items), _MENU_GRID_COLS)
    ]
    widths: List[int] = []
    for col in range(_MENU_GRID_COLS):
        col_labels = [row[col][0] for row in rows if col < len(row)]
        widths.append(max((len(label) for label in col_labels), default=0))
    lines: List[str] = []
    for row in rows:
        cells: List[str] = []
        for col, (label, command) in enumerate(row):
            pad = '　' * max(0, widths[col] - len(label))
            cells.append(f'{inline_md(label, command)}{pad}')
        lines.append(' | '.join(cells))
    return '\n\n'.join(lines)
def menu_messages() -> List[Message]:
    content = f'## 🎏 娱乐菜单\n\n{_shortcut_grid()}'
    rows = [
        [btn('🎣 钓鱼', '抛竿'), btn('🪷 电子木鱼', '木鱼'), btn('📅 每日签到', '签到')],
        [btn('🐷 今日小猪', '今日小猪'), btn('🔮 今日超能力', '今日超能力')],
        [btn('🍽️ 今天吃什么', '吃什么'), btn('🔐 每日密码', '每日密码'), btn('🌍 世界事件', '世界事件')],
        [btn('🎯 谐音梗挑战', '谐音梗挑战'), btn('🐣 今日Doro结局', '今日Doro结局')],
        [btn('⭐ 我的积分', '我的积分'), btn('🙏 功德榜', '功德榜'), btn('🏠 我的进度', '首页')],
    ]
    return panel(with_feedback(content), rows)
def minigame_menu_messages() -> List[Message]:
    descriptions = '\n'.join((f'> {name}' for name, _features in MINIGAME_GROUPS))
    rows: List[List] = []
    for _name, features in MINIGAME_GROUPS:
        rows.extend(_rows(features))
    rows[-1].append(btn('娱乐菜单', '娱乐菜单'))
    content = '\n'.join(['## 🎮 小游戏菜单', '', descriptions, '', '点按钮直接开局。'])
    return panel(with_feedback(content), rows)
def guess_menu_messages() -> List[Message]:
    rows = [
        [btn('🌊 猜鸣潮', '猜鸣潮'), btn('🍪 猜原神', '猜原神')],
        [btn('🎮 小游戏菜单', '小游戏菜单'), btn('🏠 娱乐菜单', '娱乐菜单')],
    ]
    return panel(with_feedback('## 🎏 猜角色菜单'), rows)
