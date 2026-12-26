from typing import Dict, List, Tuple

from gsuid_core.logger import logger
from gsuid_core.models import Message

from .msg import btn, panel
from .logic import md_table
from .database.models import FunPlayStat

FEATURES: Tuple[Tuple[str, str], ...] = (('钓鱼', '🎣 钓鱼'), ('钥匙宝箱', '🎁 钥匙宝箱'), ('商店', '🛒 商店'),
    ('电子木鱼', '🪷 电子木鱼'), ('今日超能力', '❓ 今日超能力'), ('谐音梗猜谜', '🎯 谐音梗猜谜'), ('今日小猪',
    '🐷 今日小猪'), ('舒尔特方格', '🧩 舒尔特方格'), ('找守岸人', '🔍 找守岸人'), ('今天吃什么', '🍽️ 今天吃什么'),
    ('每日密码', '🔐 每日密码'), ('每日签到', '📅 每日签到'), ('手性碳', '🧪 手性碳'), ('每日一题', '📝 每日一题'),
    ('每日一题公式', '📐 每日一题公式'), ('井字棋', '⭕ 井字棋'), ('五子棋', '⚫ 五子棋'), ('猜拳', '✌️ 猜拳'),
    ('2048', '🔢 2048'), ('扫雷', '💣 扫雷'), ('24点', '🧮 24点'), ('成语接龙', '🔗 成语接龙'),
    ('趣味测试', '🧭 趣味测试'), ('Doro结局', '🐣 Doro结局'), ('猜鸣潮', '🌊 猜鸣潮'), ('猜原神', '🍪 猜原神'))
async def track(feature: str, bot_id: str, amount: int=1) -> None:
    try:
        await FunPlayStat.bump(bot_id, feature, amount)
    except Exception as exc:
        logger.debug(f'[FunUID] 游玩统计写入失败 {feature}: {exc}')
async def play_stat_panel(bot_id: str) -> List[Message]:
    try:
        counts: Dict[str, int] = await FunPlayStat.all_of(bot_id)
    except Exception as exc:
        logger.debug(f'[FunUID] 游玩统计读取失败: {exc}')
        counts = {}
    rows = sorted(((label, int(counts.get(key, 0)), order) for order, (key, label) in enumerate(FEATURES)),
        key=lambda item: (-item[1], item[2]))
    table = [[label, f'**{count}**' if count else '0'] for label, count, _order in rows]
    head = f'> 更新后累计 **{sum(n for _, n, _ in rows)}** 次（棋牌按完整对局计）'
    content = '\n'.join(['## 📊 功能游玩次数', '', head, '', md_table(['功能', '次数'], table, ['left', 'right'])])
    return panel(content, [[btn('娱乐菜单', '娱乐菜单'), btn('回首页', '首页')]])
