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

from ..utils.msg import btn, hr, panel
from ..utils.logic import today_key
from ..funuid_config import cfg_int
from ..utils.points import award_points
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


async def sign_in(
    user_id: str, bot_id: str, group_id: str, nickname: str = ""
) -> List[Message]:
    """签到一次；同一天重复签到只提示、不重复发积分。"""
    today = today_key()
    yesterday = today_key(-1)
    name = nickname or short_uid(user_id, "施主")

    row, fresh, streak = await FunSignIn.check_in(
        user_id, bot_id, today, yesterday
    )

    if not fresh:
        content = "\n".join(
            [
                f"## 📅 {name} 今天已经签过了",
                "",
                f"> 连续签到：**{streak}** 天",
                f"> 最长连续：**{row.best_streak}** 天　累计：**{row.total_days}** 天",
                "",
                f"> 距下一个连签奖励还差 **{next_milestone(streak)}** 天。",
            ]
        )
        return panel(content, [
            [btn("我的积分", "我的积分"), btn("娱乐菜单", "娱乐菜单")],
        ])

    base = _base_points()
    bonus = bonus_of(streak)
    total_gain = base + bonus

    gain, total = await award_points(
        user_id, bot_id, group_id, total_gain, nickname
    )
    point_row = await FunPoint.get_points(user_id, bot_id, group_id)
    current = point_row.score if point_row is not None else total

    lines = [
        f"## 📅 {name} 签到成功",
        "",
        f"> 连续签到：**{streak}** 天（最长 {row.best_streak} 天，累计 {row.total_days} 天）",
        f"> 本次获得：**+{gain}** 积分",
    ]
    if bonus:
        lines.append(f"> 🎁 连签 **{streak}** 天奖励：额外 **+{bonus}** 积分")
    lines.extend(
        [
            f"> 当前积分：**{current}**",
            "",
            hr(),
            f"> 距下一个连签奖励还差 **{next_milestone(streak)}** 天。",
        ]
    )

    return panel("\n".join(lines), [
        [btn("我的积分", "我的积分"), btn("积分榜", "积分榜")],
        [btn("敲木鱼", "木鱼"), btn("娱乐菜单", "娱乐菜单")],
    ])
