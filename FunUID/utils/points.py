"""积分系统（与功德独立）。

**两套货币**

- 功德 ``FunMerit``：木鱼 / 钓鱼 / 开箱产出，解锁钓点、买香、上香、买钥匙
- 积分 ``FunPoint``：签到 / 谐音梗 / 舒尔特 / 找守岸人 / 今日小猪 / 卖鱼产出，
  用于商店、积分榜

两者**互不兑换、互不加成**：功德吃世界事件倍率，积分不吃；积分只由玩法本身产出。
唯一的交叉是商店里的「聚德铃」（明码积分→功德）与「积分买钥匙开箱」的返利，
两者都刻意做成不划算（见 ECOSYSTEM.md）。

**积分只有数值，没有称号档位**：想表达进度就看 `积分榜` 与 `我的积分` 的累计值，
不再有「萌新/大师」这类头衔 —— 头衔会让人以为「到头了」，而积分本来就是个长跑。

对外只有这些入口：

.. code-block:: python

    await award_points(...)   # 发积分，返回 (获得量, 当前总量)
    await deduct_points(...)  # 扣积分，返回实扣量
    rank_msgs(...)            # 积分榜
"""

from typing import List, Tuple

from gsuid_core.models import Message

from ..utils.msg import btn, nav, panel
from ..utils.logic import num, medal, md_table
from ..utils.rank_card import (
    RANK_LIMIT,
    RankRow,
    RankDelivery,
    rank_card,
    my_rank_line,
)
from ..utils.event_fields import short_uid
from ..utils.database.models import FunPoint


async def award_points(
    user_id: str,
    bot_id: str,
    group_id: str,
    base: int,
    nickname: str = "",
) -> Tuple[int, int]:
    """发积分，返回 ``(本次获得, 当前总量)``。``base <= 0`` 不记账但仍报真实余额。"""
    if base <= 0:
        row = await FunPoint.get_points(user_id, bot_id, group_id)
        return 0, row.score if row is not None else 0
    row = await FunPoint.add_points(user_id, bot_id, group_id, base, nickname)
    return base, row.score


async def deduct_points(
    user_id: str, bot_id: str, group_id: str, amount: int
) -> int:
    """扣积分（扣到 0 为止），返回实际扣掉的数量。"""
    if amount <= 0:
        return 0
    return await FunPoint.spend_points(user_id, bot_id, group_id, amount)


def point_line(gain: int, total: int) -> str:
    """结算卡上那行积分明细（纯数值，不带称号）。"""
    return f"积分 **+{gain}**　当前 **{total}**"


async def rank_view(
    bot_id: str, user_id: str = "", group_id: str = "", nickname: str = ""
) -> RankDelivery:
    """积分榜（图）：前 50 位，图下带「你的排名」。

    ``group_id`` 为空 = 全服（跨群按人汇总），否则本群。
    """
    if group_id:
        rows_db = await FunPoint.top_group(bot_id, group_id, RANK_LIMIT)
        if not rows_db:
            # 本群还没人拿过积分：用全服榜兜底，别给空图
            global_raw = await FunPoint.top(bot_id, RANK_LIMIT)
            if global_raw:
                rows = [
                    RankRow(uid, name or short_uid(uid, "玩家"), score)
                    for uid, name, score in global_raw
                ]
                image = await rank_card(
                    "⭐ 积分榜（全服）",
                    f"本群暂无积分记录，先看全服 Top {len(rows)}",
                    rows,
                    bot_id,
                    "分",
                )
                my_rank = (
                    await FunPoint.rank_global_of(user_id, bot_id) if user_id else 0
                )
                my_value = await FunPoint.total_of(user_id, bot_id) if user_id else 0
                return RankDelivery(
                    image,
                    panel(
                        my_rank_line(my_rank, my_value),
                        nav(
                            [
                                [btn("我的积分", "我的积分"), btn("全服积分榜", "积分榜")],
                                [btn("回首页", "首页")],
                            ]
                        ),
                    ),
                )
        rows = [
            RankRow(row.user_id, row.nickname or short_uid(row.user_id, "玩家"), row.score)
            for row in rows_db
        ]
        title = "⭐ 本群积分榜"
        subtitle = f"本群 Top {len(rows)}"
    else:
        rows_raw = await FunPoint.top(bot_id, RANK_LIMIT)
        rows = [
            RankRow(uid, name or short_uid(uid, "玩家"), score) for uid, name, score in rows_raw
        ]
        title = "⭐ 积分榜"
        subtitle = f"全服 Top {len(rows)}（跨群汇总）"

    if not rows:
        return RankDelivery(
            None,
            panel(
                "## ⭐ 积分榜\n\n还没有人拿过积分，发 `#谐音梗挑战` 或 `#找守岸人` 试试。",
                [[btn("谐音梗", "谐音梗挑战"), btn("找守岸人", "找守岸人")]],
            ),
        )

    image = await rank_card(title, subtitle, rows, bot_id)

    if not user_id:
        return RankDelivery(image, [])

    if group_id:
        my_rank = await FunPoint.rank_of(user_id, bot_id, group_id)
        # 数值统一用全局余额
        my_value = await FunPoint.total_of(user_id, bot_id)
    else:
        my_rank = await FunPoint.rank_global_of(user_id, bot_id)
        my_value = await FunPoint.total_of(user_id, bot_id)

    return RankDelivery(
        image,
        panel(
            my_rank_line(my_rank, my_value),
            nav(
                [
                    [btn("我的积分", "我的积分"), btn("全服积分榜", "积分榜")],
                    [btn("本群积分榜", "本群积分榜"), btn("回首页", "首页")],
                ]
            ),
        ),
    )


async def rank_msgs(
    bot_id: str, limit: int = 10, group_id: str = ""
) -> List[Message]:
    """积分榜：``group_id`` 为空 = 全服（跨群按人汇总），否则本群。"""
    limit = max(3, min(20, limit))
    if group_id:
        rows = await FunPoint.top_group(bot_id, group_id, limit)
        table = [
            [medal(i), r.nickname or short_uid(r.user_id, "玩家"), f"**{num(r.score)}**"]
            for i, r in enumerate(rows)
        ]
        title = f"本群积分榜（Top {len(table)}）"
    else:
        rows = await FunPoint.top(bot_id, limit)
        table = [
            [medal(i), name or short_uid(uid, "玩家"), f"**{num(score)}**"]
            for i, (uid, name, score) in enumerate(rows)
        ]
        title = f"积分榜（全服 Top {len(table)}）"

    if not table:
        return panel(
            "## ⭐ 积分榜\n\n还没有人拿过积分，发 `#谐音梗挑战` 或 `#找守岸人` 试试。",
            [[btn("谐音梗", "谐音梗挑战"), btn("找守岸人", "找守岸人")]],
        )

    return panel(
        "\n".join(
            [
                f"## ⭐ {title}",
                "",
                md_table(["名次", "玩家", "积分"], table, ["left", "left", "right"]),
                "",
                "> 积分来自签到 / 谐音梗 / 舒尔特 / 找守岸人 / 今日小猪 / 卖鱼，与功德互不影响。",
            ]
        ),
        [[btn("我的积分", "我的积分"), btn("本群积分榜", "本群积分榜")]],
    )


async def my_points(user_id: str, bot_id: str, group_id: str, nickname: str = "") -> List[Message]:
    """我的积分卡：当前值 + 累计流水（纯数值，没有称号档位）。"""
    row = await FunPoint.get_points(user_id, bot_id, group_id)
    name = nickname or (row.nickname if row is not None and row.nickname else "") or short_uid(user_id, "玩家")
    if row is None:
        return panel(
            f"## ⭐ {name} 的积分\n\n还没有积分。\n\n"
            "发 `#签到` / `#谐音梗挑战` / `#开始训练` / `#找守岸人` / `#今日小猪` 都能拿。",
            [[btn("签到", "签到"), btn("谐音梗", "谐音梗挑战"), btn("商店", "商店")]],
        )

    return panel(
        "\n".join(
            [
                f"## ⭐ {name} 的积分",
                "",
                md_table(
                    ["项目", "数值"],
                    [
                        ["当前积分", f"**{num(row.score)}**"],
                        ["累计获得", num(row.earned)],
                        ["累计消耗", num(row.spent)],
                    ],
                    ["left", "right"],
                ),
                "",
                "> 积分与功德是两套独立账本；积分能买商店里的材料、钥匙、稀有券和香。",
            ]
        ),
        [
            [btn("积分榜", "积分榜"), btn("商店", "商店")],
            [btn("回首页", "首页")],
        ],
    )
