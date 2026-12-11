"""每日签到：一天一次，给积分；连签 10 / 20 / 30 天有额外奖励。

规则（全部可配）：

- 每次签到 **+5 积分**（``point_sign``）
- 连签第 **10** 天额外 **+10**、第 **20** 天额外 **+30**、第 **30** 天额外 **+50**
  （``sign_bonus_10`` / ``sign_bonus_20`` / ``sign_bonus_30``）
- 断签从 1 重新计；连签超过 30 天按 30/20/10 的倍数循环判档（见 ``bonus_of``）
- 签到记录跨群共用：一个人一天只能签一次
"""

from typing import List, Tuple

from gsuid_core.models import Message

from ..utils.msg import btn, nav, panel, at_tag, inline, cmd_text
from ..utils.logic import today_key
from ..utils.points import award_points
from ..funuid_config import cfg_int
from ..utils.adapter import is_rich, is_private_context
from ..utils.profiles import profile_map
from ..utils.rank_card import (
    RANK_LIMIT,
    RankRow,
    RankDelivery,
    rank_card,
    my_rank_line,
)
from ..utils.event_fields import short_uid
from ..utils.database.models import FunPoint, FunSignIn

# 里程碑：(天数, 额外积分)
MILESTONES: Tuple[int, ...] = (10, 20, 30)


def _base_points() -> int:
    return max(0, cfg_int("point_sign"))


def bonus_of(streak: int) -> int:
    """连签到第 N 天时的额外积分。"""
    if streak <= 0:
        return 0
    if streak % 30 == 0:
        return max(0, cfg_int("sign_bonus_30"))
    if streak % 20 == 0:
        return max(0, cfg_int("sign_bonus_20"))
    if streak % 10 == 0:
        return max(0, cfg_int("sign_bonus_10"))
    return 0


def next_milestone(streak: int) -> int:
    """距离下一个**实际有奖**的连签里程碑还差几天。

    bonus_of 按 30/20/10 的优先级判档（60 天一循环），不能简单按 30 取余：
    连签 35 天时下一个有奖日是第 40 天（20 的倍数），不是第 60 天。
    管理员把某档配成 0 时该档不算有奖，直接跳过。
    """
    start = max(0, streak)
    for step in range(1, 61):
        if bonus_of(start + step) > 0:
            return step
    return 30  # 所有档位都配成 0 时的兜底文案


async def sign_in(user_id: str, bot_id: str, group_id: str, nickname: str = "") -> List[Message]:
    """签到一次；同一天重复签到只提示、不重复发积分。"""
    today = today_key()
    yesterday = today_key(-1)

    row, fresh, streak = await FunSignIn.check_in(user_id, bot_id, today, yesterday)

    rich = is_rich(bot_id)
    # 私聊不艾特：官方群聊艾特标签在单聊发不出去；有艾特就不再重复昵称
    at = at_tag(user_id) + "\n" if rich and not is_private_context() else ""
    if not fresh:
        content = "\n".join(
            [
                f"{at}## 📅 今天已经签过了",
                "",
                f"> 最长连续：**{row.best_streak}** 天",
                f"> {inline('累计', '签到排行')}：{row.total_days}天 | {inline('连续', '连续签到排行')}：{streak}天",
                "",
                f"> 距下一个连签奖励还差 **{next_milestone(streak)}** 天。",
            ]
        )
        msgs = panel(
            content,
            [
                [btn("我的积分", "我的积分"), btn("娱乐菜单", "娱乐菜单")],
            ],
        )
        return msgs if rich or is_private_context() else [Message(type="at", data=user_id)] + msgs

    base = _base_points()
    bonus = bonus_of(streak)
    total_gain = base + bonus

    gain, total = await award_points(user_id, bot_id, group_id, total_gain, nickname)
    point_row = await FunPoint.get_points(user_id, bot_id, group_id)
    current = point_row.score if point_row is not None else total
    seq = await FunSignIn.count_today(bot_id, today)

    # 开头单独一行 at 用户（私聊不 at），下一行「成功签到！」（签到是可交互文本）；
    # 下面整块是一个引用消息（连续 > 行，中间不空行），不带昵称/群名行。
    lines = [
        f"{at}成功{inline('签到', '签到')}！",
        "",
        f"> 获得{gain}积分 目前{current}分",
        f"> 今日第 {seq} 个签到",
        f"> {inline('累计', '签到排行')}：{row.total_days}天 | {inline('连续', '连续签到排行')}：{streak}天",
    ]
    if bonus:
        lines.append(f"> 🎁 连签 **{streak}** 天奖励：额外 **+{bonus}** 积分")

    messages = panel(
        "\n".join(lines),
        [
            [btn("我的积分", "我的积分"), btn("积分榜", "积分榜")],
            [btn("敲木鱼", "木鱼"), btn("娱乐菜单", "娱乐菜单")],
        ],
    )
    return messages if rich or is_private_context() else [Message(type="at", data=user_id)] + messages


async def rank_total_view(bot_id: str, user_id: str = "") -> RankDelivery:
    """签到排行（图）：累计天数全服 Top 50，风格同其它榜。"""
    rows_db = await FunSignIn.top_total(bot_id, RANK_LIMIT)
    if not rows_db:
        return RankDelivery(
            None,
            panel(
                f"## 📅 签到排行\n\n空空如也。\n\n发 `{cmd_text('签到')}` 成为第一位。",
                [[btn("签到", "签到")]],
            ),
        )
    names = await profile_map(bot_id, [r.user_id for r in rows_db])
    rows = [
        RankRow(r.user_id, names.get(r.user_id, ("", ""))[1] or short_uid(r.user_id, "施主"), r.total_days)
        for r in rows_db
    ]
    image = await rank_card(
        "📅 签到排行", f"全服 Top {len(rows)}（按累计天数）", rows, bot_id, "天"
    )
    my_rank = await FunSignIn.rank_total_of(user_id, bot_id) if user_id else 0
    my_row = await FunSignIn.get_row(user_id, bot_id) if user_id else None
    my_value = my_row.total_days if my_row is not None else 0
    return RankDelivery(
        image,
        panel(
            my_rank_line(my_rank, my_value, "天"),
            nav(
                [
                    [btn("连续签到排行", "连续签到排行"), btn("签到", "签到")],
                    [btn("回首页", "首页")],
                ]
            ),
        ),
    )


async def rank_streak_view(bot_id: str, user_id: str = "") -> RankDelivery:
    """连续签到排行（图）：当前连续天数全服 Top 50。"""
    rows_db = await FunSignIn.top_streak(bot_id, RANK_LIMIT)
    if not rows_db:
        return RankDelivery(
            None,
            panel(
                f"## 🔥 连续签到排行\n\n空空如也。\n\n发 `{cmd_text('签到')}` 开始你的连续。",
                [[btn("签到", "签到")]],
            ),
        )
    names = await profile_map(bot_id, [r.user_id for r in rows_db])
    rows = [
        RankRow(r.user_id, names.get(r.user_id, ("", ""))[1] or short_uid(r.user_id, "施主"), r.streak) for r in rows_db
    ]
    image = await rank_card(
        "🔥 连续签到排行", f"全服 Top {len(rows)}（按当前连续）", rows, bot_id, "天"
    )
    my_rank = await FunSignIn.rank_streak_of(user_id, bot_id) if user_id else 0
    my_row = await FunSignIn.get_row(user_id, bot_id) if user_id else None
    my_value = my_row.streak if my_row is not None else 0
    return RankDelivery(
        image,
        panel(
            my_rank_line(my_rank, my_value, "天"),
            nav(
                [
                    [btn("签到排行", "签到排行"), btn("签到", "签到")],
                    [btn("回首页", "首页")],
                ]
            ),
        ),
    )
