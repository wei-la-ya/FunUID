"""FunUID 钓鱼命令：抛竿 / 钓点 / 图鉴 / 钥匙 / 开箱。"""

from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event

from ..utils.hub import buy_key, open_box, craft_key, maybe_drop_fragment
from ..utils.msg import btn, tip, cmd_text, append_text
from ..utils.data import RARITY_ALIAS, tier_from_text
from ..utils.fish import (
    do_cast,
    buy_bait,
    rod_panel,
    fish_panel,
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
from ..utils.botfilter import FunSV
from ..utils.event_fields import gid, sender_name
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


@sv_fish.on_fullmatch(("钓鱼", "钓鱼主页"), block=True)
async def fish_home(bot: Bot, ev: Event) -> None:
    """钓鱼主面板。

    用 on_fullmatch 而非 on_command：on_command 是 ``msg.startswith(head)``，
    ``#钓鱼`` 会把 ``钓鱼首页``（串联主页）也吃掉。
    """
    await bot.send(await fish_panel(str(ev.user_id), str(ev.bot_id), gid(ev)))


@sv_fish.on_command(("抛竿", "钓一竿", "再抛一竿"))
async def fish_cast(bot: Bot, ev: Event) -> None:
    """抛一竿，并顺带判一次钥匙碎片。"""
    user_id = str(ev.user_id)
    bot_id = str(ev.bot_id)
    group_id = gid(ev)

    # sender_name 可能返回空串（私聊 / 适配器没给昵称），属正常情况
    result = await do_cast(user_id, bot_id, group_id, sender_name(ev))
    frag_tip = await maybe_drop_fragment(user_id, bot_id, group_id) if result.succeeded else ""
    await bot.send(append_text(result.messages, frag_tip))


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
    """我的仓库：钓到的东西都能卖。"""
    await bot.send(
        await warehouse_panel(str(ev.user_id), str(ev.bot_id), gid(ev))
    )


@sv_fish.on_command(("出售", "卖出"))
async def fish_sell(bot: Bot, ev: Event) -> None:
    """``#出售 鲫鱼 2`` / ``#出售 全部``。"""
    raw = str(ev.text or "").strip()
    digits = "".join(ch for ch in raw if ch.isdigit())
    amount = int(digits) if digits else 1
    keyword = "".join(ch for ch in raw if not ch.isdigit()).strip()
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
    result = await do_cast(user_id, bot_id, group_id, sender_name(ev), force_ticket=True)
    frag_tip = await maybe_drop_fragment(user_id, bot_id, group_id) if result.succeeded else ""
    await bot.send(append_text(result.messages, frag_tip))


@sv_fish.on_fullmatch(("用符", "用渔汛符"))
async def fish_use_charm(bot: Bot, ev: Event) -> None:
    """手动用一张渔汛符抛一竿：这一竿稀有率再 ×3（与券/世界事件乘算）。"""
    user_id = str(ev.user_id)
    bot_id = str(ev.bot_id)
    group_id = gid(ev)
    if await FunItem.get_count(user_id, bot_id, group_id, "charm_rare") <= 0:
        await bot.send(
            tip(
                f"🎏 你还没有渔汛符。`{cmd_text('商店 道具')}` 里 250 积分一张。",
                [[btn("商店 道具", "商店 道具"), btn("抛竿", "抛竿")]],
            )
        )
        return
    result = await do_cast(
        user_id, bot_id, group_id, sender_name(ev), force_charm=True
    )
    frag_tip = await maybe_drop_fragment(user_id, bot_id, group_id) if result.succeeded else ""
    await bot.send(append_text(result.messages, frag_tip))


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
