"""FunUID 钓鱼命令：抛竿（限时点 🎣）/ 钓点 / 图鉴 / 钥匙 / 开箱 / 背包。

| 命令 | 行为 |
| --- | --- |
| `#钓鱼` / `#抛竿` | 抛一竿：公告 → 3~5 秒后提示上钩 → 30 秒内点中 🎣 才算钓上来 |
| `#钓鱼主页` | 钓鱼主面板（功德 / 图鉴 / 鱼饵 / 券） |
| `#背包` / `#仓库` | 背包：可交互文本，点名字卖一条 |
| `fk|sid|nonce|下标` | 点六个按钮的内部回调（按钮 data 变成消息后进正则） |

没有键盘的适配器（OneBot 等）按钮没得点：咬钩提示会写成文字，
玩家在窗口内**再发一次 `#钓鱼`** 就是收竿，机制与窗口和有键盘时一样。
"""

from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event

from ..utils.hub import buy_key, open_box, craft_key
from ..utils.msg import btn, tip, cmd_text, with_image
from ..utils.data import RARITY_ALIAS, tier_from_text
from ..utils.fish import (
    click,
    start,
    buy_bait,
    hook_text,
    rod_panel,
    fish_panel,
    parse_sell,
    sell_items,
    water_list,
    dex_of_water,
    dex_overview,
    keybox_panel,
    switch_water,
    unlock_water,
    warehouse_panel,
    achievement_panel,
)
from ..utils.adapter import is_rich
from ..utils.botfilter import FunSV
from ..utils.event_fields import gid, is_private, sender_name
from ..utils.database.models import FunItem, FunFishStat

sv_fish: SV = FunSV("FunUID 钓鱼", pm=6, priority=5)
sv_fish_water: SV = FunSV("FunUID 钓点", pm=6, priority=5)
sv_fish_dex: SV = FunSV("FunUID 图鉴", pm=6, priority=5)
sv_fish_key: SV = FunSV("FunUID 钥匙", pm=6, priority=5)

# 中文水域名 -> key
WATER_ALIAS = {
    "池塘": "pond",
    "村口池塘": "pond",
    "pond": "pond",
    "河湾": "river",
    "下游河湾": "river",
    "river": "river",
    "月牙湖": "lake",
    "湖": "lake",
    "lake": "lake",
    "外海": "sea",
    "海": "sea",
    "断崖外海": "sea",
    "sea": "sea",
    "温泉": "spring",
    "硫磺温泉": "spring",
    "spring": "spring",
    "雾泽": "mist",
    "沼泽": "mist",
    "雾隐沼泽": "mist",
    "mist": "mist",
    "深渊": "abyss",
    "无光深渊": "abyss",
    "abyss": "abyss",
}


async def _cast(
    bot: Bot,
    ev: Event,
    force_ticket: bool = False,
    force_charm: bool = False,
) -> None:
    """抛一竿的公共出口。

    没有键盘的适配器（OneBot 等）按钮没得点：咬钩后**再发一次 `#钓鱼`** 就是收竿，
    所以先看本人有没有一竿正在咬钩窗口里，有就结算掉，没有才按抛竿处理。
    """
    user_id = str(ev.user_id)
    bot_id = str(ev.bot_id)

    if not is_rich(bot_id):
        hooked = await hook_text(user_id, bot_id)
        if hooked is not None:
            image, messages = hooked
            await bot.send(with_image(image, messages or []))
            return

    messages = await start(
        bot,
        user_id,
        sender_name(ev),
        bot_id,
        gid(ev),
        group_chat=not is_private(ev),
        force_ticket=force_ticket,
        force_charm=force_charm,
    )
    # 冷却中 / 未开启 / 没饵这类提示由 start() 返回，必须发出去；
    # 正常开局时公告已经由 start() 自己发了，这里是空列表
    if messages:
        await bot.send(messages)


@sv_fish.on_fullmatch(("钓鱼", "抛竿", "钓一竿", "再抛一竿", "再钓一次"), block=True)
async def fish_start(bot: Bot, ev: Event) -> None:
    """抛一竿：先发「抛竿～」公告，3~5 秒后提示上钩，30 秒内点中 🎣 才算钓上来。

    有键盘的适配器发六个按钮；没有键盘的发文字，玩家在窗口内再发一次 `#钓鱼` 收竿。

    用 on_fullmatch 而不是 on_command：``#钓鱼`` 不能再吃掉 ``钓鱼主页``。
    """
    await _cast(bot, ev)


@sv_fish.on_regex(r"^#?fk\|([0-9a-f]+)\|([0-9a-f]+)\|(\d+)$", block=True)
async def fish_click(bot: Bot, ev: Event) -> None:
    """点六个按钮里的一个：正则分组取 sid / nonce / 下标。

    群聊里只有抛竿本人点得动（按钮带「指定用户」权限 + 这里再校验一次）；
    私聊不校验。
    """
    if len(ev.regex_group) < 3:
        return

    sid = ev.regex_group[0]
    nonce = ev.regex_group[1]
    raw_index = ev.regex_group[2]
    if not raw_index.isdigit():
        return

    image, messages = await click(
        sid,
        nonce,
        int(raw_index),
        str(ev.user_id),
        str(ev.bot_id),
        group_chat=not is_private(ev),
    )
    if image is not None or messages:
        await bot.send(with_image(image, messages or []))


@sv_fish.on_fullmatch("钓鱼主页", block=True)
async def fish_home(bot: Bot, ev: Event) -> None:
    """钓鱼主面板。"""
    await bot.send(await fish_panel(str(ev.user_id), str(ev.bot_id), gid(ev)))


@sv_fish.on_fullmatch(("鱼竿", "我的鱼竿", "钓竿"), block=True)
async def fish_rod(bot: Bot, ev: Event) -> None:
    """鱼竿状态：在用哪根、各档耐久、价格。"""
    await bot.send(await rod_panel(str(ev.user_id), str(ev.bot_id), gid(ev)))


@sv_fish.on_fullmatch(("成就", "我的成就", "钓鱼成就"), block=True)
async def fish_achievement(bot: Bot, ev: Event) -> None:
    """成就清单：拿到几个、还差什么。"""
    await bot.send(await achievement_panel(str(ev.user_id), str(ev.bot_id), gid(ev)))


@sv_fish_water.on_command(("钓点", "换钓点"))
async def fish_water(bot: Bot, ev: Event) -> None:
    """不带参数看钓点列表，带参数直接切换。"""
    arg = ev.text.strip()
    if not arg:
        await bot.send(await water_list(str(ev.user_id), str(ev.bot_id), gid(ev)))
        return

    water_key = WATER_ALIAS.get(arg, "")
    await bot.send(await switch_water(str(ev.user_id), str(ev.bot_id), gid(ev), water_key))


@sv_fish.on_command(("解锁钓点", "解锁水域"))
async def fish_unlock_water(bot: Bot, ev: Event) -> None:
    """``#解锁钓点 河湾`` 用功德买断；``#解锁钓点 河湾 积分`` 用积分。"""
    raw = str(ev.text or "").strip()
    if not raw:
        await bot.send(
            tip(
                f"解锁哪个钓点？发 `{cmd_text('钓点')}` 看价目，然后 `{cmd_text('解锁钓点 河湾')}`"
                "（默认花功德，结尾加「积分」就用积分）。",
                [[btn("看钓点", "钓点"), btn("回首页", "首页")]],
            )
        )
        return

    currency = "merit"
    if "积分" in raw:
        currency = "point"
        raw = raw.replace("积分", "").strip()
    elif "功德" in raw:
        raw = raw.replace("功德", "").strip()

    water_key = WATER_ALIAS.get(raw.replace("钓点", "").strip(), "")
    await bot.send(
        await unlock_water(str(ev.user_id), str(ev.bot_id), gid(ev), water_key, currency)
    )


@sv_fish_water.on_command(("切池塘", "切河湾", "切月牙湖", "切外海", "切温泉", "切雾泽", "切深渊"))
async def fish_switch(bot: Bot, ev: Event) -> None:
    """按钮直达：切池塘 / 切河湾 / 切月牙湖 / 切外海 / 切温泉 / 切雾泽 / 切深渊。"""
    name = ev.command.replace("切", "")
    water_key = WATER_ALIAS.get(name, "pond")
    await bot.send(await switch_water(str(ev.user_id), str(ev.bot_id), gid(ev), water_key))


@sv_fish_dex.on_command("图鉴")
async def fish_dex(bot: Bot, ev: Event) -> None:
    """不带参数看总览；``#图鉴 池塘`` 看该水域分段图；``#图鉴 池塘 传说`` 只开一档。"""
    arg = ev.text.strip()
    if not arg:
        await bot.send(await dex_overview(str(ev.user_id), str(ev.bot_id), gid(ev)))
        return

    water_key, rarity_key = "", "all"
    for part in arg.split():
        if part in RARITY_ALIAS:
            rarity_key = RARITY_ALIAS[part]
        elif WATER_ALIAS.get(part):
            water_key = WATER_ALIAS[part]
    if not water_key:  # 只写了等级，比如 `#图鉴 传说`：按当前水域看那一档
        stat = await FunFishStat.get_or_create(str(ev.user_id), str(ev.bot_id), gid(ev))
        water_key = stat.water if stat.water in WATER_ALIAS.values() else "pond"

    await bot.send(
        await dex_of_water(
            str(ev.user_id), str(ev.bot_id), gid(ev), water_key, rarity_key
        )
    )


@sv_fish_key.on_command(("钥匙", "宝箱"))
async def fish_key(bot: Bot, ev: Event) -> None:
    """碎片与钥匙。"""
    await bot.send(await keybox_panel(str(ev.user_id), str(ev.bot_id), gid(ev)))


@sv_fish.on_fullmatch(("仓库", "我的仓库", "背包"), block=True)
async def fish_warehouse(bot: Bot, ev: Event) -> None:
    """背包：可交互文本，钓到的东西都能卖。"""
    await bot.send(
        await warehouse_panel(str(ev.user_id), str(ev.bot_id), gid(ev))
    )


@sv_fish.on_command(("出售", "卖出"))
async def fish_sell(bot: Bot, ev: Event) -> None:
    """``#出售 鲫鱼 2`` / ``#出售 全部``。"""
    keyword, amount = parse_sell(str(ev.text or ""))
    await bot.send(
        await sell_items(
            str(ev.user_id), str(ev.bot_id), gid(ev), keyword, amount
        )
    )


@sv_fish.on_fullmatch(("用券", "用稀有券"))
async def fish_use_ticket(bot: Bot, ev: Event) -> None:
    """手动用一张稀有抛竿券抛一竿（关掉自动用券时用）。"""
    user_id = str(ev.user_id)
    bot_id = str(ev.bot_id)
    group_id = gid(ev)
    inventory = await FunItem.list_of(user_id, bot_id, group_id)
    if not any(key.startswith("ticket_") for key in inventory):
        await bot.send(
            tip(
                "你还没有稀有抛竿券，开宝箱能拿到。",
                [[btn("看钥匙", "钥匙"), btn("回首页", "首页")]],
            )
        )
        return
    await _cast(bot, ev, force_ticket=True)


@sv_fish.on_fullmatch(("用符", "用渔汛符"))
async def fish_use_charm(bot: Bot, ev: Event) -> None:
    """手动用一张渔汛符抛一竿：这一竿稀有率再 ×3（与券/世界事件乘算）。"""
    await _cast(bot, ev, force_charm=True)


@sv_fish_key.on_command("开宝箱")
async def fish_open_box(bot: Bot, ev: Event) -> None:
    """开箱：``#开宝箱`` 默认普通箱，``#开宝箱 传说`` 开传说箱（旧名「金」也认）。"""
    tier = tier_from_text(str(ev.text or "")).key
    await bot.send(
        await open_box(
            str(ev.user_id), str(ev.bot_id), gid(ev), sender_name(ev), tier
        )
    )


@sv_fish_key.on_command("合成钥匙")
async def fish_craft_key(bot: Bot, ev: Event) -> None:
    """合成钥匙：3 把低级钥匙 → 1 把高一级钥匙。"""
    raw = str(ev.text or "").strip()
    tier = tier_from_text(raw).key
    digits = "".join(ch for ch in raw if ch.isdigit())
    times = int(digits) if digits else 1
    await bot.send(
        await craft_key(
            str(ev.user_id), str(ev.bot_id), gid(ev), tier, times
        )
    )


def _parse_purchase(ev: Event) -> tuple[int, str, str]:
    """``买钥匙 传说 2 功德`` → (数量, 货币, 等级 key)。"""
    raw = str(ev.text or "").strip()
    use_merit = "功德" in raw
    digits = "".join(ch for ch in raw if ch.isdigit())
    count = int(digits) if digits else 1
    tier = tier_from_text(raw).key
    return count, ("merit" if use_merit else "point"), tier


@sv_fish_key.on_command("买鱼饵")
async def fish_buy_bait(bot: Bot, ev: Event) -> None:
    """买鱼饵：默认用积分，带「功德」就用功德。

    不再保留 `购买鱼饵`：`#购买 …` 是商店的下单命令（``funuid_shop``），
    ``on_command`` 是前缀匹配，两条命令共用「购买」前缀会一次下单买两份。
    """
    count, currency, _tier = _parse_purchase(ev)
    await bot.send(
        await buy_bait(
            str(ev.user_id), str(ev.bot_id), gid(ev), count, currency
        )
    )


@sv_fish_key.on_command("买钥匙")
async def fish_buy_key(bot: Bot, ev: Event) -> None:
    """买钥匙：默认用积分，带「功德」就用功德。

    同 ``买鱼饵``：``购买钥匙`` 这个别名让给商店的 `#购买` 了。
    """
    count, currency, tier = _parse_purchase(ev)
    await bot.send(
        await buy_key(
            str(ev.user_id), str(ev.bot_id), gid(ev), count, currency, tier
        )
    )
