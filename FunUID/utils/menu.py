from typing import List, Tuple, Sequence

from gsuid_core.models import Message

from ..utils.msg import btn, panel, inline_md, with_feedback

Feature = Tuple[str, str]
ECONOMY: Sequence[Feature] = (('🎣 钓鱼', '抛竿'), ('🪷 木鱼', '木鱼'), ('📅 签到', '签到'))
SKILL: Sequence[Feature] = (('🎯 谐音梗', '谐音梗挑战'), ('🧩 舒尔特', '开始训练'), ('🔍 找守岸人', '找守岸人'))
DAILY: Sequence[Feature] = (('🐷 今日小猪', '今日小猪'), ('🔮 超能力', '今日超能力'), ('🍽️ 吃什么', '吃什么'), (
    '🔐 每日密码', '每日密码'), ('🌍 世界事件', '世界事件'))
ACCOUNT: Sequence[Feature] = (('⭐ 我的积分', '我的积分'), ('🏠 我的进度', '首页'))
ALL_FEATURES: Sequence[Feature] = (*ECONOMY, *DAILY, *SKILL, *ACCOUNT)
EXTRA_LINKS: Sequence[Feature] = (('手性碳', '手性碳'), ('每日一题', '每日一题'), ('每日一题公式', '每日一题公式'),
    ('井字棋', '井字棋'), ('五子棋', '五子棋'), ('猜拳', '猜拳'), ('2048', '2048'), ('扫雷', '扫雷'), ('24点', '24点'),
    ('成语接龙', '成语接龙'))
def _rows(features: Sequence[Feature], per_row: int=3) -> List[List]:
    rows: List[List] = []
    for index in range(0, len(features), per_row):
        chunk = features[index:index + per_row]
        rows.append([btn(label, command) for label, command in chunk])
    return rows
def menu_messages() -> List[Message]:
    links = ' | '.join((inline_md(label, cmd) for label, cmd in EXTRA_LINKS))
    content = f'## 🎏 娱乐菜单\n{links}'
    rows = _rows(ECONOMY) + _rows(DAILY) + _rows(SKILL) + _rows(ACCOUNT)
    return panel(with_feedback(content), rows[:5])
