"""FunUID 电子木鱼。

功德是木鱼经济共用货币：木鱼、钓鱼、开箱都往 ``FunMerit`` 这本账里写。

**上香要买香**：香不是功德直接换的，得先去商店买（``utils/shop.py``），
上香时消耗 1 支。每天免费补 1 支线香，保证谁都烧得起第一炷。
香档越高香火值越高，香火值到里程碑会给奖励（见 ``data.INCENSE_MILESTONES``）。
"""

import time
import random
from typing import Dict, List, Tuple, Optional, Sequence

from gsuid_core.models import Message

from ..utils.msg import ActionResult, hr, btn, nav, tip, panel
from ..utils.data import (
    INCENSE_TIERS,
    INCENSE_MILESTONES,
    tier_of,
    incense_of,
)
from ..utils.logic import num, medal, md_table, today_key, event_line, merit_multiplier
from ..funuid_config import cfg_int, cfg_bool
from ..utils.rank_card import (
    RANK_LIMIT,
    RankRow,
    RankDelivery,
    rank_card,
    my_rank_line,
)
from ..utils.achievements import achievement_lines, check_achievements
from ..utils.event_fields import short_uid
from ..utils.database.models import FunItem, FunMerit, FunKeybox

KNOCK_TEXTS = [
    "咚——",
    "梆——",
    "咚。咚。咚。",
    "这声儿真闷",
    "（木鱼裂了）",
    "施主心诚",
    "功德 +1",
    "回音在屋里绕了一圈",
    "咚的一声，隔壁咳嗽了一下",
    "木头还带着一点余温",
    "你敲得很匀，像在打拍子",
    "这一下敲在点上",
    "手指有点麻",
    "咚——（很轻，但你自己听见了）",
    "木鱼今天状态不错",
    "敲完，屋里更安静了",
]

# 连敲十下专用：一长串，别跟单敲混着用
COMBO_TEXTS = [
    "十下连敲，一气呵成。",
    "节奏越来越稳，像在给这一天收尾。",
    "咚、咚、咚……你数到十才停手。",
    "手比脑子快，十下已经下去了。",
    "敲到第七下，你忘了自己在数。",
    "十下敲完，肩膀松了一点。",
    "木鱼表示：够了，够了。",
    "这一串敲得很值。",
    "连敲十下，屋里像下了一场小雨。",
    "每一下都落在同一个点上。",
]

# 单敲的短祝愿：一句话，不抢戏
KNOCK_BLESSINGS = [
    "咚一声，心里踏实一点。",
    "愿你今天不用解释自己。",
    "这一下，替你把烦的那件事敲散。",
    "敲给晚上还要改稿的自己。",
    "愿你的努力，有人看见。",
    "这一下，送给还没吃饭的人。",
    "咚——坏运气到此为止。",
    "愿你今晚的梦里没有工作。",
    "这一下，替你按掉一个待办。",
    "愿你被喜欢，而且不必证明。",
    "敲一下，事情没那么糟。",
    "愿你想见的人，今天也说想你。",
    "这一下，替你压住火气。",
    "愿你的伞，总在下雨前带上。",
    "咚。世界安静了半秒。",
    "这一下，什么都不求。",
]

# 上香的祝福按主题分池：点一炷香抽一个主题，再抽一句
BLESSING_THEMES: Dict[str, Tuple[str, ...]] = {
    "生活": (
        "今天出门刚好赶上电梯，一次都没等。",
        "外卖比预计早到十分钟，还是热的。",
        "衣服洗完，第二天就是大晴天。",
        "地铁刚好剩一整排空座。",
        "快递一次全到，没有一个要下楼搬。",
        "理发师今天心情不错，只剪短了一点点。",
        "楼下便利店的关东煮，最后一串被你买到了。",
        "手机电量刚好撑到回家。",
        "钥匙一次就插进去了。",
        "想不起来要买什么，走到货架前就想起来了。",
        "热水器今天没跟你作对。",
        "一路绿灯，走到底都没停。",
        "床单刚换，猫没有来踩。",
        "群里问的问题，正好有人会。",
    ),
    "游戏": (
        "今天第一发十连，直接见彩。",
        "保底之前出货，抽卡之神今天站你这边。",
        "队友都是正常人，而且都听指挥。",
        "排位连赢，唯一那把输的还是队友掉线。",
        "落地就捡到枪，还是你惯用的那支。",
        "副本一把过，没人点错机制。",
        "打第一刀就暴击，怪没反应过来。",
        "装备耐久撑到了最后一下。",
        "抽卡不出货也没关系——你已经在攒下一轮了。",
        "存档点就在门口，死了也不心疼。",
        "开箱开出金色的，概率写着 0.3%。",
        "队友说「跟我」，然后就赢了。",
        "挂机回来，任务已经自己打完了。",
        "今天的榜一，ID 是你的。",
    ),
    "工作与学习": (
        "今天的需求，甲方一次就过。",
        "代码一次跑通，没有一行红字。",
        "会议提前结束，而且跟你无关。",
        "PPT 打开就是最新的那一版。",
        "论文查重率低到导师沉默。",
        "复习到的正好是考的那道。",
        "同事今天心情好，愿意帮你顶一下。",
        "报销一次通过，没人再问发票。",
        "早八的课，点名之前你刚好坐下。",
        "电脑今天不蓝屏。",
        "群里没人 @ 你。",
        "下班前最后一个问题，你自己就会。",
    ),
    "吃喝与钱": (
        "这顿饭加了个蛋，没加钱。",
        "奶茶第二杯半价，刚好有人一起。",
        "工资到账，比预想多了几十块。",
        "买单时发现店家抹了零。",
        "冰箱里还有一瓶冰的。",
        "菜市场的老板今天多塞了一把葱。",
        "外卖红包今天特别大。",
        "想吃的店，今天没排队。",
        "这个月的账单，比上个月少了一点。",
        "优惠券今天到期，今天正好用上。",
        "锅没糊，饭没夹生。",
        "今天不用你洗碗。",
    ),
    "心情与运气": (
        "今天没有人对你大声说话。",
        "烦心事晚一点再来。",
        "想说的话，刚好有人愿意听。",
        "今天的坏运气，提前在梦里用完了。",
        "照镜子的时候，觉得自己还行。",
        "天色刚好，风也不大。",
        "你担心的事，八成都不会发生。",
        "今天什么都不做，也不会有人怪你。",
        "哭一场也行，反正没人看见。",
        "你比自己以为的更撑得住。",
        "愿你今晚睡得着，而且睡得够。",
        "今天的你，值得被夸一句。",
    ),
    "群里那点事": (
        "今天群里没人发长语音。",
        "没人 @ 全体成员。",
        "抢红包终于不是最后一个。",
        "有人接了你的话，而且接得挺好。",
        "你发的图，有人默默存了。",
        "群里今天没人吵架。",
        "你想说的那句话，有人先说了。",
        "有人给你点了赞，虽然一句话都没说。",
        "潜水的人今天冒了个泡，还是对着你。",
        "今天的群聊，笑点特别密。",
    ),
}

# 香火过程描写：点香那一下
INCENSE_LIGHT = [
    "香头亮了一下，然后慢慢稳住。",
    "青烟往上走，绕过灯罩。",
    "你把它插进香炉，灰先落了一点。",
    "火苗舔了一下香脚，才勉强立住。",
    "香灰没掉，看来今天不算太潮。",
    "三支香并排烧着，你数了一遍没数错。",
    "烟往西边飘，你觉得是个好兆头。",
    "香炉里还留着上一次的余灰。",
]

# 上香收尾：一句话把仪式收住
INCENSE_TAILS = [
    "香火一缕，心意到了就行。",
    "烟直直上去，什么也没说。",
    "香烧到一半，你自己先松了口气。",
    "该说的说了，剩下的交给它。",
    "炉子还热着，不急着走。",
    "愿这一炷香，替你说出那句没说出口的。",
]


# 沉香 / 龙涎香的专属祝福池：价格越贵，话越"稳"、越像许愿
ALOE_BLESSINGS = [
    "愿你手上这件事，能顺到收尾。",
    "家宅平安，屋里的人都好好的。",
    "愿你不必再用熬夜换进度。",
    "今年该结的账，都能结清。",
    "愿你走得慢一点，也不会被落下。",
    "愿你身边的人，都愿意跟你把话说完。",
    "该来的都来，不该来的都绕开。",
    "愿你有余钱，也有余力。",
    "愿你心里那点不甘，慢慢变成底气。",
    "愿你知道自己在忙什么，也知道为什么。",
    "愿你的付出被记账，不被当成理所当然。",
    "愿坏事到你这儿为止，别往下传。",
]

DRAGON_BLESSINGS = [
    "这一炷烧完，你求的那件事会有一个答案。",
    "愿你此后每一次回头，都觉得今天点得对。",
    "有些门关上了不是坏事，愿你自己走过去。",
    "愿你在最难的那天，刚好还剩下一点力气。",
    "愿你想见的人，会在一个不奇怪的日子里出现。",
    "愿有人记得你做过的事，并且说出口。",
    "愿你的名字，被念起时是好的意思。",
    "愿那条一直没走通的路，忽然通了。",
    "愿你不必赢，也能被接住。",
    "愿你终于能原谅那个当时的自己。",
    "愿这一次，轮到好运来找你。",
    "愿烟散之后，你心里踏实了——不管结果如何。",
]


def _random_text(pool: Sequence[str]) -> str:
    return pool[random.randrange(len(pool))]


# 木鱼音效包（商店纪念品）解锁的另一套拟声词：只换文案，不换数值
EXTRA_KNOCK_TEXTS = [
    "咚——（低音，像敲在整块木头上）",
    "咚、咚（这一对很有节奏）",
    "声音比平时圆一点",
    "这木头今天像是醒着的",
    "一记闷响，回音干净",
    "咚——像有人在很远的地方应了一声",
    "指尖震了一下，很舒服",
    "这声儿贵，你听得出区别",
    "敲下去的时候，木头回了一点力",
    "咚——然后是很长的安静",
]


# 音效包持有情况的短 TTL 缓存：纯文案差异，不值得每敲一下查一次 SQL。
# 刚买音效包最多 60 秒后才换拟声词，可接受。
_SKIN_CACHE: Dict[Tuple[str, str], Tuple[bool, float]] = {}
_SKIN_TTL = 60.0


async def _sound_pools(
    user_id: str, bot_id: str, group_id: str
) -> Tuple[Sequence[str], Sequence[str]]:
    """(单敲池, 连敲池)；买了音效包就多一套。"""
    key = (user_id, bot_id)
    now = time.monotonic()
    cached = _SKIN_CACHE.get(key)
    if cached is not None and now - cached[1] < _SKIN_TTL:
        owns_skin = cached[0]
    else:
        owns_skin = (
            await FunItem.get_count(user_id, bot_id, group_id, "skin_knock") > 0
        )
        _SKIN_CACHE[key] = (owns_skin, now)
        if len(_SKIN_CACHE) > 1000:
            for stale_key, (_owns, stamp) in list(_SKIN_CACHE.items()):
                if now - stamp >= _SKIN_TTL:
                    _SKIN_CACHE.pop(stale_key, None)
    if owns_skin:
        return [*KNOCK_TEXTS, *EXTRA_KNOCK_TEXTS], COMBO_TEXTS
    return KNOCK_TEXTS, COMBO_TEXTS


def _blessing() -> Tuple[str, str]:
    """随机挑一个主题，再从主题里挑一句祝福，返回 ``(主题, 文案)``。"""
    theme = random.choice(list(BLESSING_THEMES))
    return theme, _random_text(BLESSING_THEMES[theme])


def _blessing_of(tier) -> Tuple[str, str]:
    """按香档挑祝福：线香=主题池，沉香/龙涎香=专属池。"""
    if tier.key == "aloe":
        return "沉香", _random_text(ALOE_BLESSINGS)
    if tier.key == "dragon":
        return "龙涎", _random_text(DRAGON_BLESSINGS)
    return _blessing()


def next_incense_milestone(value: int) -> Optional[Tuple[int, str, int]]:
    """下一个香火里程碑（没有就 None）。"""
    for step in INCENSE_MILESTONES:
        if value < step[0]:
            return step
    return None


def _milestone_text(step: Tuple[int, str, int]) -> str:
    """里程碑奖励的一句话。"""
    value, item_id, count = step
    if item_id == "merit":
        return f"香火值 {value} → 功德 **+{num(count)}**"
    if item_id.startswith("key_"):
        return f"香火值 {value} → {tier_of(item_id[4:]).name}钥匙 **×{count}**"
    return f"香火值 {value} → {tier_of(item_id[7:]).name}抛竿券 **×{count}**"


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
    single_pool, combo_pool = await _sound_pools(user_id, bot_id, group_id)
    sound = _random_text(combo_pool if times > 1 else single_pool)
    wish = _random_text(KNOCK_BLESSINGS)

    if gain <= 0:
        return ActionResult(
            panel(
                "\n".join(
                    [
                        "## 🪷 电子木鱼",
                        "",
                        f"> {sound}",
                        f"> {wish}",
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
        f"> {wish}",
        "",
        f"功德 **+{gain}**" + (f"（{times} 次 × 倍率）" if gain != times else ""),
        "",
        md_table(
            ["项目", "数值"],
            [
                ["你的功德", f"**{num(row.merit)}**"],
                ["今日获得", f"+{num(row.today_merit)}"],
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


async def _incense_stock(user_id: str, bot_id: str, group_id: str) -> Dict[str, int]:
    """背包里各档香的数量：``{档位 key: 数量}``。"""
    inventory = await FunItem.list_of(user_id, bot_id, group_id)
    return {tier.key: inventory.get(tier.item, 0) for tier in INCENSE_TIERS}


def _incense_price_line() -> str:
    """价目一行（没香时给玩家指路）。"""
    return "　".join(f"{t.emoji}{t.name} **{t.price}**" for t in INCENSE_TIERS)


async def incense(
    user_id: str,
    bot_id: str,
    group_id: str,
    nickname: str = "",
    tier_key: str = "",
) -> Tuple[List[Message], bool]:
    """上香：消耗 **1 支香**换祝福（香在商店买）。

    ``tier_key`` 为空时自动挑背包里最便宜的一款；指定了就烧指定档。
    每天第一次上香会先补 1 支免费线香（``incense_free_daily``）。

    返回 ``(消息, 是否真的烧掉了一支)``：没烧成就不该吃冷却。
    """
    today = today_key()

    # 1) 每天的免费香烛（同一事务进背包，不再单独 FunItem.add）
    free = max(0, cfg_int("incense_free_daily"))
    granted = await FunMerit.claim_free_incense(
        user_id, bot_id, group_id, today, free, item=INCENSE_TIERS[0].item
    )

    stock = await _incense_stock(user_id, bot_id, group_id)
    total = sum(stock.values())

    # 2) 选香：指定 > 背包里最便宜的
    tier = None
    if tier_key:
        tier = incense_of(tier_key)
        if tier is None:
            return tip(
                f"没有「{tier_key}」这种香。发 `#上香` 用默认，或 `#上香 沉香`。",
                [[btn("商店", "商店"), btn("上香", "上香")]],
            ), False
        if stock.get(tier.key, 0) <= 0:
            return panel(
                "\n".join(
                    [
                        "## 🕯️ 上香",
                        "",
                        f"> 你手上没有{tier.name}了。",
                        "",
                        "现有："
                        + (
                            "、".join(f"{t.emoji}{t.name}×{stock[t.key]}" for t in INCENSE_TIERS if stock[t.key])
                            or "一支都没有"
                        ),
                        "",
                        f"商店价：{_incense_price_line()}（积分/功德同价）",
                    ]
                ),
                [[btn("商店", "商店"), btn("上香", "上香"), btn("回首页", "首页")]],
            ), False
    else:
        for candidate in INCENSE_TIERS:  # 从便宜到贵，先烧便宜的
            if stock.get(candidate.key, 0) > 0:
                tier = candidate
                break

    if tier is None or total <= 0:
        lines = [
            "## 🕯️ 上香",
            "",
            "> 香炉是空的，灰都凉了。",
            "",
            "上香要**先买香**：拿到香之后，烧一炷就算一次。",
            f"每天免费送 **{free}** 支线香" + ("（今天已领）" if granted else "（今天还没领，发一次上香就补给你）"),
            "",
            f"商店价：{_incense_price_line()}（积分/功德同价）",
        ]
        return panel("\n".join(lines), [
            [btn("去商店", "商店"), btn("敲一下", "敲"), btn("回首页", "首页")],
        ]), False

    # 3) 烧掉一支
    _left, ok = await FunItem.spend(user_id, bot_id, group_id, tier.item, 1)
    if not ok:  # 并发兜底
        return tip(
            f"手慢了，{tier.name}已经没了。",
            [[btn("商店", "商店"), btn("上香", "上香")]],
        ), False

    # 4) 记账：上香次数 +1、香火值 +value；before 值在同一写事务内取得，
    # 并发两炷香不会读到同一个 before 把里程碑奖励发两次
    row, before_value = await FunMerit.burn_incense(
        user_id, bot_id, group_id, tier.value, nickname
    )

    # 5) 香火里程碑（一次可能跨多档）
    milestone_lines: List[str] = []
    for step in INCENSE_MILESTONES:
        value, item_id, count = step
        if not (before_value < value <= row.incense_value):
            continue
        if item_id == "merit":
            await FunMerit.add_merit(user_id, bot_id, group_id, count, today)
        else:
            await FunItem.add(user_id, bot_id, group_id, item_id, count)
        milestone_lines.append(f"🎉 {_milestone_text(step)}")

    theme, blessing = _blessing_of(tier)
    left_same = stock.get(tier.key, 0) - 1
    nxt = next_incense_milestone(row.incense_value)
    merit_row = await FunMerit.get_merit(user_id, bot_id, group_id)

    lines = [
        "## 🕯️ 上香",
        "",
        f"> {tier.desc}",
        f"> {_random_text(INCENSE_LIGHT)}",
        "",
        f"**【{theme}愿】** {blessing}",
        "",
        f"消耗 {tier.emoji}**{tier.name} ×1**（背包还剩 **{left_same}** 支）",
        f"香火值 **{num(row.incense_value)}**"
        + (
            f"，距下一个里程碑还差 **{num(nxt[0] - row.incense_value)}**"
            if nxt
            else "，所有里程碑都点过了"
        ),
        f"> 累计上香 **{num(row.incense)}** 次　当前功德 **{num(merit_row.merit if merit_row else 0)}**",
    ]
    if granted:
        lines.insert(3, f"> 今日香烛已备好：免费线香 +{granted}。")
    if milestone_lines:
        lines.extend(["", hr(), *milestone_lines])
    lines.extend(
        achievement_lines(
            await check_achievements(user_id, bot_id, group_id)
        )
    )
    lines.extend(["", hr(), _random_text(INCENSE_TAILS)])

    return panel("\n".join(lines), [
        [btn("再上一炷", "上香"), btn("换个香", "上香 沉香"), btn("商店", "商店")],
        [btn("敲一下", "敲"), btn("回首页", "首页")],
    ]), True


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
    image = await rank_card(title, f"本群 Top {len(rows)}", rows, bot_id, unit="功德")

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

    total = await FunMerit.group_total_of(bot_id, group_id)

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
    incense_value = row.incense_value if row is not None else 0
    knock_today = (
        row.knock_today
        if row is not None and row.knock_date == today_key()
        else 0
    )

    box = await FunKeybox.get_or_create(user_id, bot_id, group_id)
    today_key()
    pieces = box.pieces

    stock = await _incense_stock(user_id, bot_id, group_id)
    incense_now = "、".join(
        f"{t.emoji}×{stock[t.key]}" for t in INCENSE_TIERS if stock.get(t.key)
    ) or "无"
    cap = cfg_int("woodfish_daily_cap")
    nxt = next_incense_milestone(incense_value)
    single_pool, _combo_pool = await _sound_pools(user_id, bot_id, group_id)

    lines = [
        "## 🪷 电子木鱼",
        "",
        f"> {_random_text(single_pool)}",
        f"> {_random_text(KNOCK_BLESSINGS)}",
        "",
        md_table(
            ["项目", "数值"],
            [
                ["你的功德", f"**{num(merit)}**"],
                ["今日获得", f"+{num(today_merit)}"],
                ["今日敲击所得", f"{num(knock_today)} / {num(cap) if cap > 0 else '不限'}（只限敲木鱼）"],
                ["敲击 / 上香", f"{num(knocks)} / {num(incense_count)}"],
                ["香", incense_now],
                ["香火值", f"{num(incense_value)}" + (f"（下一档 {num(nxt[0])}）" if nxt else "（已满）")],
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
        [btn("商店", "商店"), btn("功德榜", "功德榜"), btn("回首页", "首页")],
    ])
