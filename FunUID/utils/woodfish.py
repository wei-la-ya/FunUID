"""FunUID 电子木鱼。

功德是木鱼经济共用货币：木鱼、钓鱼、开箱、签到都往 ``FunMerit`` 这本账里写。
"""

import random
from typing import List, Sequence

from gsuid_core.models import Message

from ..utils.msg import nav, ActionResult, hr, btn, panel, text_msg, tip
from ..utils.logic import num, medal, md_table, today_key, event_line, merit_multiplier
from ..funuid_config import cfg_int, cfg_bool
from ..utils.event_fields import short_uid
from ..utils.rank_card import (
    RANK_LIMIT,
    RankDelivery,
    RankRow,
    my_rank_line,
    rank_card,
)
from ..utils.database.models import FunMerit, FunKeybox

KNOCK_TEXTS = ["咚——", "梆——", "功德 +1", "施主心诚", "（木鱼裂了）", "咚。咚。咚。", "这声儿真闷"]
BLESSINGS = [
    "今日诸事顺遂，连甲方都讲人话",
    "愿你抽卡必出货，保底之前就出",
    "风调雨顺，楼下的猫都让你摸",
    "WiFi 永不掉线，电量永远 100%",
    "代码一次跑通，无需再改",
]


def _random_text(pool: Sequence[str]) -> str:
    return pool[random.randrange(len(pool))]


async def knock(user_id: str, bot_id: str, group_id: str, times: int, nickname: str = "") -> ActionResult:
    """敲木鱼。``nickname`` 允许为空串（私聊 / 适配器没给昵称）。"""
    if not cfg_bool("woodfish_enable"):
        return ActionResult(tip("木鱼功能未开启。", [[btn("娱乐菜单", "娱乐菜单"), btn("回首页", "首页")]]))

    today = today_key()
    # 世界事件 + 夜间（月圆）加成
    want = max(1, int(round(times * merit_multiplier())))
    cap = cfg_int("woodfish_daily_cap")
    row, gain = await FunMerit.add_knock_merit(
        user_id, bot_id, group_id, want, today, cap, nickname=nickname
    )
    sound = _random_text(KNOCK_TEXTS)

    if gain <= 0:
        return ActionResult(
            panel(
                "\n".join(
                    [
                        "## 🪷 电子木鱼",
                        "",
                        f"> {sound}",
                        "",
                        f"今天敲木鱼已经拿满 **{num(cap)}** 功德了，明天再来吧。",
                        "",
                        "> 钓鱼、开箱的功德不受这个上限影响。",
                    ]
                ),
                [[btn("去钓鱼", "抛竿"), btn("功德榜", "功德榜"), btn("回首页", "首页")]],
            ),
            succeeded=False,
        )

    lines = [
        "## 🪷 电子木鱼",
        "",
        f"> {sound}",
        "",
        f"功德 **+{gain}**" + (f"（{times} 次 × 倍率）" if gain != times else ""),
        "",
        md_table(
            ["项目", "数值"],
            [
                ["你的功德", f"**{num(row.merit)}**"],
                ["今日", f"+{num(row.today_merit)}"],
                ["今日敲击所得", f"{num(row.knock_today)} / {num(cap) if cap > 0 else '不限'}"],
                ["敲击", f"{num(row.knocks)} 次"],
            ],
            ["left", "right"],
        ),
        "",
        hr(),
        f"> {event_line()}",
    ]

    return ActionResult(
        panel("\n".join(lines), [
            [btn("再敲一下", "敲"), btn("连敲十下", "连敲十下"), btn("上香", "上香")],
            [btn("功德榜", "功德榜"), btn("回首页", "首页")],
        ]),
        succeeded=True,
    )


async def incense(user_id: str, bot_id: str, group_id: str, nickname: str = "") -> List[Message]:
    """上香：消耗功德换祝福。"""
    cost = max(1, cfg_int("woodfish_incense"))
    row = await FunMerit.get_merit(user_id, bot_id, group_id)
    current = row.merit if row is not None else 0

    if current < cost:
        lines = [
            "## 🕯️ 上香",
            "",
            "> 香烛：施主，功德不够啊。",
            "",
            f"上香需要 **{num(cost)}** 功德，你现在只有 **{num(current)}**。",
            "",
            f"还差 **{num(cost - current)}**，去敲几下吧。",
        ]
        return panel("\n".join(lines), [
            [btn("敲一下", "敲"), btn("连敲十下", "连敲十下")],
        ])

    today = today_key()
    row = await FunMerit.add_merit(
        user_id, bot_id, group_id, -cost, today, incense_delta=1, nickname=nickname
    )
    blessing = _random_text(BLESSINGS)

    lines = [
        "## 🕯️ 上香",
        "",
        f"> {blessing}",
        "",
        f"消耗功德 **{num(cost)}**，剩余 **{num(row.merit)}**",
        "",
        hr(),
        "香火一缕，心意到了就行。",
    ]
    return panel("\n".join(lines), [
        [btn("再敲一下", "敲"), btn("再上一炷", "上香"), btn("功德榜", "功德榜")],
    ])


async def rank_global(bot_id: str, limit: int = 10) -> List[Message]:
    """全服功德榜：跨群按人汇总。"""
    rows = await FunMerit.top_global(bot_id, max(3, min(20, limit)))
    if not rows:
        return panel(
            "## 🏆 全服功德榜\n\n空空如也。\n\n第一位敲响木鱼的人，功德无量。",
            [[btn("敲一下", "敲")]],
        )

    table = [
        [medal(index), name or short_uid(user_id, "施主"), f"**{num(total)}**"]
        for index, (user_id, name, total) in enumerate(rows)
    ]
    return panel(
        "\n".join(
            [
                f"## 🏆 全服功德榜（Top {len(table)}）",
                "",
                md_table(["名次", "施主", "功德"], table, ["left", "left", "right"]),
                "",
                "> 跨群汇总，只统计功德 > 0 的人。",
            ]
        ),
        [[btn("本群功德榜", "功德榜"), btn("敲一下", "敲")]],
    )


async def rank_view(
    user_id: str, bot_id: str, group_id: str, group_label: str = ""
) -> RankDelivery:
    """本群功德榜（图）：前 50 位，图下带「你的排名」。"""
    rows_db = await FunMerit.top_members(bot_id, group_id, RANK_LIMIT)

    fallback_note = ""
    if not rows_db:
        # 本群还没人攒过功德（老数据当年记在私聊里，已经并进钱包）：
        # 直接用全服榜兜底，别给一张空图。
        global_rows = await FunMerit.top_global(bot_id, RANK_LIMIT)
        if global_rows:
            rows = [
                RankRow(uid, name or short_uid(uid, "施主"), total)
                for uid, name, total in global_rows
            ]
            image = await rank_card(
                "🏆 功德榜（全服）",
                f"本群暂无功德记录，先看全服 Top {len(rows)}",
                rows,
                bot_id,
                "功德",
            )
            my_rank = await FunMerit.rank_global_of(user_id, bot_id) if user_id else 0
            my_value = await FunMerit.total_of(user_id, bot_id) if user_id else 0
            return RankDelivery(
                image,
                panel(
                    my_rank_line(
                        my_rank, my_value, "功德", with_di=False, comma=False
                    ),
                    nav(
                        [
                            [btn("敲一下", "敲"), btn("全服功德榜", "功德全服榜")],
                            [btn("回首页", "首页")],
                        ]
                    ),
                ),
            )

        return RankDelivery(
            None,
            panel(
                "## 🏆 功德榜\n\n空空如也。\n\n第一位敲响木鱼的人，功德无量。",
                [[btn("敲一下", "敲")]],
            ),
        )

    rows = [
        RankRow(item.user_id, item.nickname or short_uid(item.user_id, "施主"), item.merit)
        for item in rows_db
    ]
    title = f"🏆 {group_label}功德榜" if group_label else "🏆 功德榜"
    image = await rank_card(title, f"本群 Top {len(rows)}", rows, bot_id)

    my_rank = await FunMerit.rank_of(user_id, bot_id, group_id)
    # 数值统一用全局余额：同一个人的功德在哪看都一样
    my_value = await FunMerit.total_of(user_id, bot_id)
    return RankDelivery(
        image,
        panel(
            my_rank_line(my_rank, my_value, "功德", with_di=False, comma=False),
            nav(
                [
                    [btn("敲一下", "敲"), btn("全服功德榜", "功德全服榜")],
                    [btn("回首页", "首页")],
                ]
            ),
        ),
    )


async def rank_global_view(bot_id: str, user_id: str = "") -> RankDelivery:
    """全服功德榜（图）：跨群汇总，前 50 位。"""
    rows_raw = await FunMerit.top_global(bot_id, RANK_LIMIT)
    if not rows_raw:
        return RankDelivery(
            None,
            panel(
                "## 🏆 全服功德榜\n\n空空如也。\n\n第一位敲响木鱼的人，功德无量。",
                [[btn("敲一下", "敲")]],
            ),
        )

    rows = [
        RankRow(uid, name or short_uid(uid, "施主"), total) for uid, name, total in rows_raw
    ]
    image = await rank_card("🏆 全服功德榜", f"跨群汇总 Top {len(rows)}", rows, bot_id)

    my_rank = await FunMerit.rank_global_of(user_id, bot_id) if user_id else 0
    my_value = await FunMerit.total_of(user_id, bot_id) if user_id else 0
    return RankDelivery(
        image,
        panel(
            my_rank_line(my_rank, my_value, "功德", with_di=False, comma=False),
            nav(
                [
                    [btn("本群功德榜", "功德榜"), btn("敲一下", "敲")],
                    [btn("回首页", "首页")],
                ]
            ),
        ),
    )


async def rank(
    user_id: str, bot_id: str, group_id: str, group_label: str = ""
) -> List[Message]:
    """功德榜：本群 Top 10。

    昵称来自 ``FunMerit.nickname`` 快照（每次加功德时刷新）。
    快照为空时回落成「施主 + ID 尾号」—— 私聊或适配器没给昵称都可能为空，
    这是正常情况，不是错误。
    """
    rows_db = await FunMerit.top_members(bot_id, group_id, 10)
    if not rows_db:
        lines = [
            f"## 🏆 {group_label}功德榜" if group_label else "## 🏆 功德榜",
            "",
            "空空如也。",
            "",
            "第一位敲响木鱼的人，功德无量。",
        ]
        return panel("\n".join(lines), [[btn("敲一下", "敲")]])

    group_rows = await FunMerit.get_group_rows(bot_id, group_id)
    total = sum(item.merit for item in group_rows)

    table_rows: List[Sequence[str]] = []
    for index, item in enumerate(rows_db):
        name = item.nickname or short_uid(item.user_id, "施主")
        table_rows.append([medal(index), name, f"**{num(item.merit)}**"])

    my_rank = next(
        (index + 1 for index, item in enumerate(rows_db) if item.user_id == user_id),
        0,
    )
    my_line = f"你排第 **{my_rank}** 名。" if my_rank else "你还没上榜，现在敲还来得及。"

    lines = [
        "## 🏆 功德榜",
        "",
        md_table(["名次", "施主", "功德"], table_rows, ["center", "left", "right"]),
        "",
        hr(),
        f"本群累计功德 **{num(total)}**",
        my_line,
    ]
    return panel("\n".join(lines), [
        [btn("敲一下", "敲"), btn("连敲十下", "连敲十下")],
    ])


async def woodfish_panel(user_id: str, bot_id: str, group_id: str) -> List[Message]:
    """木鱼面板。"""
    row = await FunMerit.get_merit(user_id, bot_id, group_id)
    merit = row.merit if row is not None else 0
    today_merit = row.today_merit if row is not None and row.today_date == today_key() else 0
    knocks = row.knocks if row is not None else 0
    incense_count = row.incense if row is not None else 0

    box = await FunKeybox.get_or_create(user_id, bot_id, group_id)
    today = today_key()
    pieces = box.pieces

    lines = [
        "## 🪷 电子木鱼",
        "",
        f"> {_random_text(KNOCK_TEXTS)}",
        "",
        md_table(
            ["项目", "数值"],
            [
                ["你的功德", f"**{num(merit)}**"],
                ["今日功德", f"+{num(today_merit)}"],
                ["敲击 / 上香", f"{num(knocks)} / {num(incense_count)}"],
                ["钥匙碎片", f"{pieces} 片"],
            ],
            ["left", "right"],
        ),
        "",
        hr(),
        f"> {event_line()}",
    ]

    return panel("\n".join(lines), [
        [btn("敲一下", "敲"), btn("连敲十下", "连敲十下"), btn("上香", "上香")],
        [btn("功德榜", "功德榜"), btn("回首页", "首页")],
    ])
