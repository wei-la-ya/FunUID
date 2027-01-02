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
    daily_order_panel,
    equip_title,
    fish_detail_panel,
    share_fish,
    species_panel,
    toggle_catch_lock,
)
from ..utils.adapter import can_buttons
from ..utils.botfilter import FunSV
from ..utils.event_fields import gid, is_private, sender_name
from ..utils.database.models import FunItem, FunFishStat

sv_fish: SV = FunSV('FunUID 钓鱼', pm=6, priority=5)
sv_fish_water: SV = FunSV('FunUID 钓点', pm=6, priority=5)
sv_fish_dex: SV = FunSV('FunUID 图鉴', pm=6, priority=5)
sv_fish_key: SV = FunSV('FunUID 钥匙', pm=6, priority=5)
WATER_ALIAS = {'池塘': 'pond', '村口池塘': 'pond', 'pond': 'pond', '河湾': 'river', '下游河湾': 'river',
    'river': 'river', '月牙湖': 'lake', '湖': 'lake', 'lake': 'lake', '外海': 'sea', '海': 'sea', '断崖外海': 'sea',
    'sea': 'sea', '温泉': 'spring', '硫磺温泉': 'spring', 'spring': 'spring', '雾泽': 'mist', '沼泽': 'mist',
    '雾隐沼泽': 'mist', 'mist': 'mist', '深渊': 'abyss', '无光深渊': 'abyss', 'abyss': 'abyss'}
async def _cast(bot: Bot, ev: Event, force_ticket: bool=False, force_charm: bool=False) -> None:
    user_id = str(ev.user_id)
    bot_id = str(ev.bot_id)
    if not can_buttons(bot_id):
        hooked = await hook_text(user_id, bot_id, group_id=gid(ev))
        if hooked is not None:
            image, messages = hooked
            await bot.send(with_image(image, messages or []), at_sender=not is_private(ev))
            return
    messages = await start(bot, user_id, sender_name(ev), bot_id, gid(ev), group_chat=not is_private(ev), force_ticket=
        force_ticket, force_charm=force_charm)
    if messages:
        await bot.send(messages)
@sv_fish.on_fullmatch(('钓鱼', '抛竿', '钓一竿', '再抛一竿', '再钓一次'), block=True)
async def fish_start(bot: Bot, ev: Event) -> None:
    await _cast(bot, ev)
@sv_fish.on_regex('^#?fk\\|([0-9a-f]+)\\|([0-9a-f]+)\\|(\\d+)$', block=True)
async def fish_click(bot: Bot, ev: Event) -> None:
    if len(ev.regex_group) < 3:
        return
    sid = str(ev.regex_group[0] or '')
    nonce = str(ev.regex_group[1] or '')
    raw_index = str(ev.regex_group[2] or '')
    if not sid or not nonce or not raw_index.isdigit() or len(raw_index) > 10:
        return
    image, messages = await click(sid, nonce, int(raw_index), str(ev.user_id), str(ev.bot_id), group_chat=not
        is_private(ev), group_id=gid(ev))
    if image is not None or messages:
        await bot.send(with_image(image, messages or []), at_sender=not is_private(ev))
@sv_fish.on_fullmatch('钓鱼主页', block=True)
async def fish_home(bot: Bot, ev: Event) -> None:
    await bot.send(await fish_panel(str(ev.user_id), str(ev.bot_id), gid(ev)))
@sv_fish.on_fullmatch(('鱼竿', '我的鱼竿', '钓竿'), block=True)
async def fish_rod(bot: Bot, ev: Event) -> None:
    await bot.send(await rod_panel(str(ev.user_id), str(ev.bot_id), gid(ev)))
@sv_fish.on_command(('查看鱼', '鱼详情', '渔获详情'), block=True)
async def fish_detail(bot: Bot, ev: Event) -> None:
    token = str(ev.text or '').strip().split(' ')[0]
    await bot.send(await fish_detail_panel(str(ev.user_id), str(ev.bot_id), gid(ev), token))
@sv_fish.on_fullmatch(('今日渔单', '渔单'), block=True)
async def fish_daily_order(bot: Bot, ev: Event) -> None:
    await bot.send(await daily_order_panel(str(ev.user_id), str(ev.bot_id), gid(ev)))
@sv_fish.on_command(('鱼种资料', '鱼种详情'), block=True)
async def fish_species(bot: Bot, ev: Event) -> None:
    key = str(ev.text or '').strip().split(' ')[0]
    await bot.send(await species_panel(str(ev.user_id), str(ev.bot_id), gid(ev), key))
@sv_fish.on_command(('分享鱼', '分享渔获'), block=True)
async def fish_share(bot: Bot, ev: Event) -> None:
    token = str(ev.text or '').strip().split(' ')[0]
    await bot.send(await share_fish(str(ev.user_id), str(ev.bot_id), gid(ev), token))
@sv_fish.on_command('锁鱼', block=True)
async def fish_lock(bot: Bot, ev: Event) -> None:
    token = str(ev.text or '').strip().split(' ')[0]
    await bot.send(await toggle_catch_lock(str(ev.user_id), str(ev.bot_id), gid(ev), token))
@sv_fish.on_command('佩戴', block=True)
async def fish_equip_title(bot: Bot, ev: Event) -> None:
    await bot.send(await equip_title(str(ev.user_id), str(ev.bot_id), gid(ev), str(ev.text or '').strip()))
@sv_fish.on_fullmatch(('成就', '我的成就', '钓鱼成就'), block=True)
async def fish_achievement(bot: Bot, ev: Event) -> None:
    await bot.send(await achievement_panel(str(ev.user_id), str(ev.bot_id), gid(ev)))
@sv_fish_water.on_command(('钓点', '换钓点'))
async def fish_water(bot: Bot, ev: Event) -> None:
    arg = ev.text.strip()
    if not arg:
        await bot.send(await water_list(str(ev.user_id), str(ev.bot_id), gid(ev)))
        return
    water_key = WATER_ALIAS.get(arg, '')
    await bot.send(await switch_water(str(ev.user_id), str(ev.bot_id), gid(ev), water_key))
@sv_fish.on_command(('解锁钓点', '解锁水域'))
async def fish_unlock_water(bot: Bot, ev: Event) -> None:
    raw = str(ev.text or '').strip()
    if not raw:
        await bot.send(tip(f"解锁哪个钓点？发 `{cmd_text('钓点')}` 看价目，然后 `{cmd_text('解锁钓点 河湾')}`（只收积分）。",
            [[btn('看钓点', '钓点'), btn('回首页', '首页')]]))
        return
    raw = raw.replace('积分', '').replace('功德', '').strip()
    water_key = WATER_ALIAS.get(raw.replace('钓点', '').strip(), '')
    await bot.send(await unlock_water(str(ev.user_id), str(ev.bot_id), gid(ev), water_key))
@sv_fish_water.on_command('切换水域')
async def fish_switch(bot: Bot, ev: Event) -> None:
    name = str(ev.text or '').strip()
    if not name:
        await bot.send(await water_list(str(ev.user_id), str(ev.bot_id), gid(ev)))
        return
    water_key = WATER_ALIAS.get(name, '')
    if not water_key:
        await bot.send(tip(f"没有「{name}」这个水域。发 `{cmd_text('钓点')}` 查看可切换的钓点。",
            [[btn('看钓点', '钓点'), btn('回首页', '首页')]]))
        return
    await bot.send(await switch_water(str(ev.user_id), str(ev.bot_id), gid(ev), water_key))
@sv_fish_dex.on_command('图鉴')
async def fish_dex(bot: Bot, ev: Event) -> None:
    arg = ev.text.strip()
    if not arg:
        await bot.send(await dex_overview(str(ev.user_id), str(ev.bot_id), gid(ev)))
        return
    water_key, rarity_key = ('', 'all')
    for part in arg.split():
        if part in RARITY_ALIAS:
            rarity_key = RARITY_ALIAS[part]
        elif WATER_ALIAS.get(part):
            water_key = WATER_ALIAS[part]
    if not water_key:
        stat = await FunFishStat.get_or_create(str(ev.user_id), str(ev.bot_id), gid(ev))
        water_key = stat.water if stat.water in WATER_ALIAS.values() else 'pond'
    await bot.send(await dex_of_water(str(ev.user_id), str(ev.bot_id), gid(ev), water_key, rarity_key))
@sv_fish_key.on_command(('钥匙', '宝箱'))
async def fish_key(bot: Bot, ev: Event) -> None:
    await bot.send(await keybox_panel(str(ev.user_id), str(ev.bot_id), gid(ev)))
@sv_fish.on_fullmatch(('仓库', '我的仓库', '背包'), block=True)
async def fish_warehouse(bot: Bot, ev: Event) -> None:
    await bot.send(await warehouse_panel(str(ev.user_id), str(ev.bot_id), gid(ev)))
@sv_fish.on_command(('出售', '卖出'))
async def fish_sell(bot: Bot, ev: Event) -> None:
    keyword, amount = parse_sell(str(ev.text or ''))
    await bot.send(await sell_items(str(ev.user_id), str(ev.bot_id), gid(ev), keyword, amount))
@sv_fish.on_fullmatch(('用券', '用稀有券'))
async def fish_use_ticket(bot: Bot, ev: Event) -> None:
    user_id = str(ev.user_id)
    bot_id = str(ev.bot_id)
    group_id = gid(ev)
    inventory = await FunItem.list_of(user_id, bot_id, group_id)
    if not any((key.startswith('ticket_') for key in inventory)):
        await bot.send(tip('你还没有稀有抛竿券，开宝箱能拿到。', [[btn('看钥匙', '钥匙'), btn('回首页', '首页')]]))
        return
    await _cast(bot, ev, force_ticket=True)
@sv_fish.on_fullmatch(('用符', '用渔汛符'))
async def fish_use_charm(bot: Bot, ev: Event) -> None:
    await _cast(bot, ev, force_charm=True)
@sv_fish_key.on_command('开宝箱')
async def fish_open_box(bot: Bot, ev: Event) -> None:
    tier = tier_from_text(str(ev.text or '')).key
    await bot.send(await open_box(str(ev.user_id), str(ev.bot_id), gid(ev), sender_name(ev), tier))
@sv_fish_key.on_command('合成钥匙')
async def fish_craft_key(bot: Bot, ev: Event) -> None:
    raw = str(ev.text or '').strip()
    tier = tier_from_text(raw).key
    digits = ''.join((ch for ch in raw if ch.isascii() and ch.isdigit()))[:9]
    times = int(digits) if digits else 1
    await bot.send(await craft_key(str(ev.user_id), str(ev.bot_id), gid(ev), tier, times))
def _parse_purchase(ev: Event) -> tuple[int, str, str]:
    raw = str(ev.text or '').strip()
    digits = ''.join((ch for ch in raw if ch.isascii() and ch.isdigit()))[:9]
    count = int(digits) if digits else 1
    tier = tier_from_text(raw).key
    return (count, 'point', tier)
@sv_fish_key.on_command('买鱼饵')
async def fish_buy_bait(bot: Bot, ev: Event) -> None:
    count, currency, _tier = _parse_purchase(ev)
    await bot.send(await buy_bait(str(ev.user_id), str(ev.bot_id), gid(ev), count, currency))
@sv_fish_key.on_command('买钥匙')
async def fish_buy_key(bot: Bot, ev: Event) -> None:
    count, currency, tier = _parse_purchase(ev)
    await bot.send(await buy_key(str(ev.user_id), str(ev.bot_id), gid(ev), count, currency, tier))
