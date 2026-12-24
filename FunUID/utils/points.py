from typing import List, Tuple

from gsuid_core.models import Message

from ..utils.msg import btn, nav, panel, cmd_text
from ..utils.logic import num, medal, md_table
from ..utils.rank_card import RANK_LIMIT, RankRow, RankDelivery, rank_card, my_rank_line
from ..utils.event_fields import short_uid
from ..utils.database.models import FunPoint


async def award_points(user_id: str, bot_id: str, group_id: str, base: int, nickname: str='') -> Tuple[int, int]:
    if base <= 0:
        row = await FunPoint.get_points(user_id, bot_id, group_id)
        return (0, row.score if row is not None else 0)
    row = await FunPoint.add_points(user_id, bot_id, group_id, base, nickname)
    return (base, row.score)
async def deduct_points(user_id: str, bot_id: str, group_id: str, amount: int) -> int:
    if amount <= 0:
        return 0
    return await FunPoint.spend_points(user_id, bot_id, group_id, amount)
def point_line(gain: int, total: int) -> str:
    return f'积分 **+{gain}**\u3000当前 **{total}**'
async def pay_points(user_id: str, bot_id: str, group_id: str, price: int, what: str) -> Tuple[bool, int, str]:
    have = await FunPoint.total_of(user_id, bot_id)
    if have < price:
        return (False, have, f'积分不足：{what}要 {price} 积分（你有 {have}）。')
    spent = await deduct_points(user_id, bot_id, group_id, price)
    if spent < price:
        if spent > 0:
            await FunPoint.refund_points(user_id, bot_id, group_id, spent)
        left = await FunPoint.total_of(user_id, bot_id)
        return (False, left, f'积分不足：{what}要 {price} 积分（你有 {left}）。')
    left = await FunPoint.total_of(user_id, bot_id)
    return (True, left, '')
async def rank_view(bot_id: str, user_id: str='', group_id: str='', nickname: str='') -> RankDelivery:
    if group_id:
        rows_db = await FunPoint.top_group(bot_id, group_id, RANK_LIMIT)
        if not rows_db:
            global_raw = await FunPoint.top(bot_id, RANK_LIMIT)
            if global_raw:
                rows = [RankRow(uid, name or short_uid(uid, '玩家'), score) for uid, name, score in global_raw]
                image = await rank_card('⭐ 积分榜（全服）', f'本群暂无积分记录，先看全服 Top {len(rows)}', rows,
                    bot_id, '分')
                my_rank = await FunPoint.rank_global_of(user_id, bot_id) if user_id else 0
                my_value = await FunPoint.total_of(user_id, bot_id) if user_id else 0
                return RankDelivery(image, panel(my_rank_line(my_rank, my_value), nav([[btn('我的积分', '我的积分'),
                    btn('全服积分榜', '积分榜')], [btn('回首页', '首页')]])))
        rows = [RankRow(row.user_id, row.nickname or short_uid(row.user_id, '玩家'), row.score) for row in rows_db]
        title = '⭐ 本群积分榜'
        subtitle = f'本群 Top {len(rows)}'
    else:
        rows_raw = await FunPoint.top(bot_id, RANK_LIMIT)
        rows = [RankRow(uid, name or short_uid(uid, '玩家'), score) for uid, name, score in rows_raw]
        title = '⭐ 积分榜'
        subtitle = f'全服 Top {len(rows)}（跨群汇总）'
    if not rows:
        return RankDelivery(None, panel(
            f"## ⭐ 积分榜\n\n还没有人拿过积分，发 `{cmd_text('谐音梗挑战')}` 或 `{cmd_text('找守岸人')}" f"` 试试。", [
            [btn('谐音梗', '谐音梗挑战'), btn('找守岸人', '找守岸人')]]))
    image = await rank_card(title, subtitle, rows, bot_id)
    if not user_id:
        return RankDelivery(image, [])
    if group_id:
        my_rank = await FunPoint.rank_of(user_id, bot_id, group_id)
        my_value = await FunPoint.total_of(user_id, bot_id)
    else:
        my_rank = await FunPoint.rank_global_of(user_id, bot_id)
        my_value = await FunPoint.total_of(user_id, bot_id)
    return RankDelivery(image, panel(my_rank_line(my_rank, my_value), nav([[btn('我的积分', '我的积分'), btn(
        '全服积分榜', '积分榜')], [btn('本群积分榜', '本群积分榜'), btn('回首页', '首页')]])))
async def rank_msgs(bot_id: str, limit: int=10, group_id: str='') -> List[Message]:
    limit = max(3, min(20, limit))
    if group_id:
        rows = await FunPoint.top_group(bot_id, group_id, limit)
        table = [[medal(i), r.nickname or short_uid(r.user_id, '玩家'), f'**{num(r.score)}**'] for i, r in enumerate(
            rows)]
        title = f'本群积分榜（Top {len(table)}）'
    else:
        rows = await FunPoint.top(bot_id, limit)
        table = [[medal(i), name or short_uid(uid, '玩家'), f'**{num(score)}**'] for i, (uid, name, score) in enumerate(
            rows)]
        title = f'积分榜（全服 Top {len(table)}）'
    if not table:
        return panel(f"## ⭐ 积分榜\n\n还没有人拿过积分，发 `{cmd_text('谐音梗挑战')}` 或 `{cmd_text('找守岸人')}"
            f"` 试试。", [[btn('谐音梗', '谐音梗挑战'), btn('找守岸人', '找守岸人')]])
    return panel('\n'.join([f'## ⭐ {title}', '', md_table(['名次', '玩家', '积分'], table, ['left', 'left', 'right'])]
        ), [[btn('我的积分', '我的积分'), btn('本群积分榜', '本群积分榜')]])
async def my_points(user_id: str, bot_id: str, group_id: str, nickname: str='') -> List[Message]:
    row = await FunPoint.get_points(user_id, bot_id, group_id)
    name = nickname or (row.nickname if row is not None and row.nickname else '') or short_uid(user_id, '玩家')
    if row is None:
        return panel('\n'.join([f'## ⭐ {name} 的积分', '', '> 还没有积分。',
            '> 签到、答题、小猪、24点、成语接龙都能赚。']), [[btn('签到', '签到'), btn('娱乐菜单', '娱乐菜单'), btn(
            '回首页', '首页')]])
    lines = [f'## ⭐ {name} 的积分', '', f'> 当前积分：**{num(row.score)}**',
        f'> 累计获得 **{num(row.earned)}**\u3000累计消耗 **{num(row.spent)}**',
        '> 商店能买香 / 鱼饵 / 钥匙，也能买棋类提示和 2048 撤销。']
    return panel('\n'.join(lines), [[btn('积分榜', '积分榜'), btn('商店', '商店'), btn('回首页', '首页')]])
