import asyncio
import secrets
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from gsuid_core.bot import Bot
from gsuid_core.logger import logger
from gsuid_core.models import Message

from ..funuid_config import cfg_bool, cfg_int
from ..utils.achievements import Achievement, check_achievements
from ..utils.adapter import can_buttons, is_rich
from ..utils.cooldown import master_exempt
from ..utils.data import (BAIT_TIERS, CHEST_TIERS, FISH, FISH_BY_ID, ROD_TIERS, TOTAL_FISH, WATERS, RodTier,
    key_item, pool_of, rarity_of, ticket_item, water_item)
from ..utils.database.models import (FunFishCatch, FunFishProfile, FunFishRecord, FunFishStat, FunItem, FunKeybox,
    FunPoint)
from ..utils.dex_card import RARITY_ORDER, dex_card, group_by_rarity
from ..utils.fish_card import fish_share_image
from ..utils.fish_meta import (dex_number, format_caught_at, format_length, format_quality, format_weight,
    daily_order, rarity_badge, roll_catch_details, species_profile, water_title)
from ..utils.lifecycle import TaskGroup
from ..utils.list_card import Row, section_card
from ..utils.logic import (dex_summary, event_line, is_water_unlocked, md_table, multiplier_of, num, roll_fish,
    today_key)
from ..utils.msg import btn, cmd_text, hr, inline_md, panel, text_msg, tip, with_image
from ..utils.playstat import track
from ..utils.points import award_points
from ..utils.recall import MsgId, drop_round, recall_round
from ..utils.sprites import strip as sprite_strip
from ..utils.water import unlocked_waters

BITE_MIN_SECONDS = 5
BITE_MAX_SECONDS = 30
CHARM_RARE_BOOST = 3.0
RARE_BOOST_CAP = 80.0
SLOTS = 6
HOOK = '🎣'
SPLASH = '💦'
TITLES = {'钓鱼新手': 'title_angler_newbie'}
ACTIVE_TITLE = 'active_title_angler_newbie'
WATER_SWITCH = {'pond': '切池塘', 'river': '切河湾', 'lake': '切月牙湖', 'sea': '切外海', 'spring': '切温泉',
    'mist': '切雾泽', 'abyss': '切深渊'}
_CAST_LAST: Dict[str, float] = {}
CAST_FLAVOR: Dict[str, Tuple[str, ...]] = {
    'common': ('浮漂抖了两下就沉了，没什么悬念。', '拉力很轻，你甚至能单手收线。', '提上来的时候它还在甩尾巴，很有精神。'),
    'rare': ('线一下子绷紧，你差点把手里的杯子掉了。', '它先往深处钻，再猛地横切，绕了两圈才服气。', '水花炸开的一瞬间，隔壁钓位的人抬起头看你。'),
    'epic': ('水下像有东西在拽着你走，你被迫往前挪了两步。', '竿身弯成一张弓，你听见线在耳边唱歌。', '它浮上来时，水面像被人从底下顶开了一瞬。'),
    'legend': ('水面先是一点涟漪，接着是一整圈往外推的浪。', '竿子几乎要脱手，你换了个姿势才稳住。', '它出现时，周围的鱼都不动了。'),
    'treasure': ('钩子像是勾住了某段不属于这条河的历史。', '水面泛起一层不寻常的微光，很快又暗下去。', '你把它捧在手里，忽然觉得有点凉。'),
}
MISS_LINES = ['浮漂动了一下，又不动了。', '收线的时候轻得像没挂东西——确实没有。', '水面很平静，鱼从钩边溜走了。', '这一竿只钓上来一点水。']
_MISS_REASON = {'wrong': '点到了 💦，只有 🎣 才是收竿回调。', 'timeout': '没来得及点中 🎣，鱼跑了。', 'nobite': '', 'empty': '这个钓点没有鱼，换个钓点看看。'}
_ANNOUNCE_MARK = '🎣 抛竿～ 钓点是「'


def _cast_flavor(rarity: str) -> str:
    return secrets.choice(CAST_FLAVOR.get(rarity, CAST_FLAVOR['common']))


def _daily_bait() -> int:
    return max(0, cfg_int('fish_bait_daily'))


def _bait_price() -> int:
    return max(1, cfg_int('fish_bait_price'))


async def _points_balance(user_id: str, bot_id: str, group_id: str) -> int:
    row = await FunPoint.get_points(user_id, bot_id, group_id)
    return row.score if row is not None else 0


def _stamina_cap() -> int:
    return max(1, cfg_int('fish_stamina_cap'))


def _stamina_regen() -> int:
    return max(1, cfg_int('fish_stamina_regen'))


def _daily_free() -> int:
    return max(0, cfg_int('fish_daily_free'))


def _paid_cast_cost() -> int:
    return max(0, cfg_int('fish_paid_cast_cost'))


def _order_bonus() -> int:
    return max(0, cfg_int('fish_order_bonus'))


async def _profile(user_id: str, bot_id: str, group_id: str) -> FunFishProfile:
    return await FunFishProfile.get_profile(user_id, bot_id, group_id, int(time.time()), _stamina_cap(),
        _stamina_regen(), today_key())


async def buy_bait(user_id: str, bot_id: str, group_id: str, count: int = 1, currency: str = 'point') -> List[Message]:
    """鱼饵只用积分购买；保留 currency 参数兼容旧调用。"""
    if not cfg_bool('fish_enable'):
        return tip('钓鱼功能未开启。', [[btn('娱乐菜单', '娱乐菜单'), btn('回首页', '首页')]])
    count = max(1, min(50, count))
    price = _bait_price() * count
    have = await _points_balance(user_id, bot_id, group_id)
    if have < price:
        return tip(f'积分不够：买 {count} 个鱼饵要 {price} 积分（你有 {have}，还差 {price - have}）。', [[btn('签到', '签到'), btn('我的积分', '我的积分')]])
    spent = await FunPoint.spend_points(user_id, bot_id, group_id, price)
    if spent < price:
        if spent > 0:
            await FunPoint.refund_points(user_id, bot_id, group_id, spent)
        current = await _points_balance(user_id, bot_id, group_id)
        return tip(f'积分不够：买 {count} 个鱼饵要 {price} 积分（你有 {current}）。', [[btn('签到', '签到'), btn('我的积分', '我的积分')]])
    stat = await FunFishStat.add_bait(user_id, bot_id, group_id, count, today_key(), _daily_bait())
    current = await _points_balance(user_id, bot_id, group_id)
    content = '\n'.join(['## 🪱 买了鱼饵', '', f'> 数量：**+{count}**　现有 **{stat.bait}** 个', f'> 花费：**{price} 积分**　余额 **{num(current)}**'])
    return panel(content, [[btn('抛竿', '抛竿'), btn('背包', '背包')], [btn('回首页', '首页')]])


async def _consume_best_ticket(user_id: str, bot_id: str, group_id: str):
    for tier in reversed(CHEST_TIERS):
        _left, ok = await FunItem.spend(user_id, bot_id, group_id, ticket_item(tier), 1)
        if ok:
            return tier
    return None


def _ticket_summary(inventory: Dict[str, int]) -> str:
    parts = [f'{tier.name}×{inventory[ticket_item(tier)]}' for tier in CHEST_TIERS if inventory.get(ticket_item(tier))]
    return '、'.join(parts) if parts else '无'


async def _inventory(user_id: str, bot_id: str, group_id: str) -> Dict[str, int]:
    return await FunItem.list_of(user_id, bot_id, group_id)


async def _take_rod(user_id: str, bot_id: str, group_id: str) -> tuple[Optional[RodTier], int]:
    for rod in reversed(ROD_TIERS):
        if await FunItem.get_count(user_id, bot_id, group_id, rod.item) <= 0:
            continue
        left, ok = await FunItem.spend(user_id, bot_id, group_id, rod.item, 1)
        if ok:
            return (rod, left)
    return (None, 0)


def _bait_label(used_plus: bool) -> str:
    return f'**高级饵**（×{BAIT_TIERS[1].boost:g}）' if used_plus else '普通饵'


def _rod_label(rod: Optional[RodTier], left: int, broken: bool) -> str:
    if rod is None:
        return f"徒手（无加成，`{cmd_text('商店 鱼竿')}` 有卖）"
    if broken:
        return f"**{rod.name}鱼竿断了**（耐久耗尽，`{cmd_text('商店 鱼竿')}` 换一根）"
    return f'{rod.name}鱼竿（×{rod.boost:g}，剩 **{left}** 竿）'


@dataclass
class Round:
    sid: str
    user_id: str
    nickname: str
    bot_id: str
    group_id: str
    group_chat: bool
    water: str
    nonce: str
    delay: float
    target: int = 0
    bite: bool = True
    used_plus_bait: bool = False
    rod: Optional[RodTier] = None
    rod_left: int = 0
    rod_broken: bool = False
    force_ticket: bool = False
    force_charm: bool = False
    window: int = 30
    rich: bool = True
    recallable: bool = True
    sending: bool = False
    revealed: bool = False
    done: bool = False
    appear_at: float = 0.0
    created: float = field(default_factory=time.monotonic)
    bot: Optional[Bot] = None
    message_ids: List[MsgId] = field(default_factory=list)
    sent_wall: float = 0.0
    tasks: List[asyncio.Task] = field(default_factory=list)
    reveal_event: asyncio.Event = field(default_factory=asyncio.Event)


ROUNDS: Dict[str, Round] = {}
USER_INDEX: Dict[str, str] = {}
TASKS = TaskGroup('钓鱼')
_RECALL_DELAY = 1.0
DONE_SIDS: Dict[str, float] = {}
_DONE_TTL = 60.0
_DONE_MAX = 64


def _remember_done(sid: str) -> None:
    now = time.monotonic()
    DONE_SIDS[sid] = now
    if len(DONE_SIDS) > _DONE_MAX:
        for old_sid, stamp in list(DONE_SIDS.items()):
            if now - stamp > _DONE_TTL:
                DONE_SIDS.pop(old_sid, None)
        while len(DONE_SIDS) > _DONE_MAX:
            DONE_SIDS.pop(next(iter(DONE_SIDS)), None)


def _recently_done(sid: str) -> bool:
    stamp = DONE_SIDS.get(sid)
    return stamp is not None and time.monotonic() - stamp <= _DONE_TTL


def _user_key(bot_id: str, group_id: str, user_id: str) -> str:
    return f'{bot_id}:{group_id}:{user_id}'


def _round_of(user_id: str, bot_id: str, group_id: str = '') -> Optional[Round]:
    sid = USER_INDEX.get(_user_key(bot_id, group_id, user_id))
    round_ = ROUNDS.get(sid) if sid else None
    if round_ is None:
        return None
    if time.monotonic() - round_.created > round_.delay + round_.window + 60:
        _drop(round_)
        return None
    return round_


def _drop(round_: Round) -> None:
    drop_round(round_, ROUNDS, USER_INDEX, _user_key)
    _remember_done(round_.sid)


def _finish(round_: Round) -> None:
    _drop(round_)
    if round_.recallable:
        TASKS.schedule(_recall_later(round_))


def _window() -> int:
    return max(5, cfg_int('fish_bite_window'))


def _delay() -> float:
    low = max(BITE_MIN_SECONDS, min(BITE_MAX_SECONDS, cfg_int('fish_bite_delay_min')))
    high = max(BITE_MIN_SECONDS, min(BITE_MAX_SECONDS, cfg_int('fish_bite_delay_max')))
    if high < low:
        low, high = high, low
    return secrets.SystemRandom().uniform(float(low), float(high))


def _bite_rows(round_: Round) -> List[List]:
    owner = round_.user_id if round_.group_chat else ''
    rows: List[List] = []
    for row_index in range(2):
        row = []
        for col in range(3):
            index = row_index * 3 + col
            label = HOOK if index == round_.target else SPLASH
            row.append(btn(label, f'fk|{round_.sid}|{round_.nonce}|{index}', action=1, owner=owner))
        rows.append(row)
    return rows


def _recall_match(round_: Round, row) -> bool:
    if round_.sid in (row.segments or ''):
        return True
    content = row.content or ''
    if _ANNOUNCE_MARK not in content:
        return False
    names = (WATERS[round_.water].name, water_title(round_.water))
    if not any(name in content for name in names):
        return False
    return (not round_.group_chat) or (str(round_.user_id) in content)


async def _recall(round_: Round) -> None:
    await recall_round(round_, '钓鱼', lambda row: _recall_match(round_, row))


async def _recall_later(round_: Round) -> None:
    await asyncio.sleep(_RECALL_DELAY)
    await _recall(round_)


async def _fragment_tip(round_: Round) -> str:
    from .hub import maybe_drop_fragment
    return await maybe_drop_fragment(round_.user_id, round_.bot_id, round_.group_id)


async def _settle_miss(round_: Round, reason: str) -> Tuple[Optional[bytes], List[Message]]:
    user_id, bot_id, group_id = (round_.user_id, round_.bot_id, round_.group_id)
    await track('钓鱼', bot_id)
    stat = await FunFishStat.get_or_create(user_id, bot_id, group_id)
    dex_owned = len(await FunFishRecord.get_dex(user_id, bot_id, group_id))
    points = await _points_balance(user_id, bot_id, group_id)
    lines = ['## 🎣 空军', '', f'> {secrets.choice(MISS_LINES)}']
    reason_line = _MISS_REASON.get(reason, '')
    if reason_line:
        lines.append(f'> {reason_line}')
    lines.extend(['', hr(), f'今日第 **{stat.today_casts}** 竿　图鉴 **{dex_owned} / {TOTAL_FISH}**',
        f'鱼饵 {_bait_label(round_.used_plus_bait)}　鱼竿 {_rod_label(round_.rod, round_.rod_left, round_.rod_broken)}',
        f'⭐ 当前积分 **{num(points)}**'])
    if round_.rod_broken and round_.rod is not None:
        lines.extend(['', f"💔 **{round_.rod.name}鱼竿耐久耗尽，断了。** 去 `{cmd_text('商店 鱼竿')}` 换一根。"])
    fragment = await _fragment_tip(round_)
    if fragment:
        lines.append(fragment)
    messages = panel('\n'.join(lines), [[btn('再钓一次', '钓鱼'), btn('钓点', '钓点'), btn('图鉴', '图鉴')]])
    return (None, messages)


async def _claim_starter(user_id: str, bot_id: str, group_id: str, nickname: str) -> List[str]:
    lines: List[str] = []
    got_title = await FunItem.claim_once(user_id, bot_id, group_id, 'title_angler_newbie')
    if got_title:
        lines.append(f'🎖️ 解锁称号「钓鱼新手」　{inline_md("佩戴", "佩戴 钓鱼新手")}')
    got_task = await FunItem.claim_once(user_id, bot_id, group_id, 'task_first_catch')
    if got_task:
        _gain, _total = await award_points(user_id, bot_id, group_id, 60, nickname)
        lines.append('📜 新手任务「初见鱼获」完成，获得60积分。')
    return lines


def _short_water(water: str) -> str:
    return WATERS[water].name.split(' ')[-1]


def _lock_label(catch: FunFishCatch) -> str:
    return '🔒已上锁' if catch.locked else '🔓未上锁'


def _catch_heading(catch: FunFishCatch, fish) -> List[str]:
    return [
        inline_md(fish.name, f'查看鱼 {catch.token}') + ' | ' + inline_md('分享', f'分享鱼 {catch.token}'),
        f'{rarity_badge(fish.rarity)}　品质{format_quality(catch.quality)}',
        f'⚖️ {format_weight(catch.weight_g)} · {format_length(catch.length_cm)}',
        f'💰 价值：{catch.value} ' + (inline_md('出售', f'出售 {catch.token}') if not catch.sold else '已出售'),
    ]


def _catch_detail_content(catch: FunFishCatch, fish) -> str:
    sell = inline_md('出售', f'出售 {catch.token}') if not catch.sold else '已出售'
    lines = [
        f'**{fish.name}**',
        f'编号 {dex_number(fish.id)}　{inline_md("分享", f"分享鱼 {catch.token}")} | {inline_md(_lock_label(catch), f"锁鱼 {catch.token}")}',
        f'{rarity_badge(fish.rarity)}　品质{format_quality(catch.quality)}',
        f'⚖️ {format_weight(catch.weight_g)} · {format_length(catch.length_cm)}',
        f'🐟 {catch.stage}({catch.age_months}月)',
        f'🧬 {catch.sex}',
        f'💰 价值：{catch.value} {sell}',
        f'📍 {inline_md(water_title(catch.water), f"钓点 {_short_water(catch.water)}")}　{format_caught_at(catch.caught_at)}',
        '',
        f'> {fish.desc}',
        '',
        f'📖 {inline_md("查看图鉴", f"图鉴 {_short_water(catch.water)}")}　编号 **{dex_number(fish.id)}**',
    ]
    if catch.locked:
        lines.append('> 🔒 已上锁，出售前需要先解锁。')
    return '\n'.join(lines)


async def _settle_catch(round_: Round) -> Tuple[Optional[bytes], List[Message]]:
    user_id, bot_id, group_id = (round_.user_id, round_.bot_id, round_.group_id)
    boost = multiplier_of('rare')
    if round_.used_plus_bait:
        boost *= BAIT_TIERS[1].boost
    if round_.rod is not None:
        boost *= round_.rod.boost
    used_ticket = None
    if round_.force_ticket or cfg_bool('fish_ticket_auto'):
        used_ticket = await _consume_best_ticket(user_id, bot_id, group_id)
        if used_ticket is not None:
            boost *= used_ticket.ticket_boost
    used_charm = False
    if round_.force_charm or cfg_bool('fish_charm_auto'):
        _charm_left, used_charm = await FunItem.spend(user_id, bot_id, group_id, 'charm_rare', 1)
        if used_charm:
            boost *= CHARM_RARE_BOOST
    boost = min(boost, RARE_BOOST_CAP)
    today = today_key()
    order_water, target_a, target_b = daily_order(user_id, bot_id, today)
    profile = await _profile(user_id, bot_id, group_id)
    favor_new = profile.order_date == today and profile.order_flags == 7 and profile.order_rewarded
    dex_before = await FunFishRecord.get_dex(user_id, bot_id, group_id)
    owned_before = {row.fish_id for row in dex_before if row.count > 0}
    fish = roll_fish(round_.water, boost, favor_new=favor_new, owned_ids=owned_before)
    if fish is None:
        return await _settle_miss(round_, 'empty')
    detail = roll_catch_details(fish)
    now = int(time.time())
    token = secrets.token_hex(4)
    catch, record = await FunFishCatch.record_catch(user_id, bot_id, group_id, round_.nickname, fish.id, round_.water,
        token, detail.quality, detail.weight_g, detail.length_cm, detail.age_months, detail.stage, detail.sex,
        detail.value, now)
    profile, order_done, best_scores = await FunFishProfile.record_daily(user_id, bot_id, group_id, today, order_water,
        target_a.id, target_b.id, fish.id, detail.value)
    order_gain = 0
    if order_done:
        order_gain = _order_bonus()
        if order_gain > 0:
            _bonus_gain, _bonus_total = await award_points(user_id, bot_id, group_id, order_gain, round_.nickname)
    await track('钓鱼', bot_id)
    is_new = record.count == 1
    unlocked: List[Achievement] = await check_achievements(user_id, bot_id, group_id)
    starter = await _claim_starter(user_id, bot_id, group_id, round_.nickname) if is_new else []
    owned = len(await FunFishRecord.get_dex(user_id, bot_id, group_id))
    stat = await FunFishStat.get_or_create(user_id, bot_id, group_id)
    best_total = sum(best_scores)
    lines = ['🎉 钓到了！', *_catch_heading(catch, fish),
        f'🏆 渔获分 +{catch.value}　今日最佳 {best_total}（{" + ".join(str(value) for value in best_scores)}）']
    if order_done:
        lines.append(f'📋 今日渔单三项目标全部完成，获得 **{order_gain} 积分**；未收集鱼种抽中权重提升至 ×2。')
    elif favor_new:
        lines.append('📋 今日渔单加成生效中：未收集鱼种抽中权重 ×2。')
    for achv in unlocked:
        lines.append(f'🏅 达成成就「{achv.name}」')
    lines.extend(starter)
    lines.extend(['', f'> {_cast_flavor(fish.rarity)}', ''])
    if used_ticket is not None:
        lines.append(f'🎫 用掉一张 **{used_ticket.name}抛竿券**（稀有率 ×{used_ticket.ticket_boost:g}）')
    if used_charm:
        lines.append(f'🎏 **渔汛符**生效：这竿稀有率再 ×{CHARM_RARE_BOOST:g}')
    if boost > 1:
        lines.append(f'🎯 这一竿稀有率合计 **×{boost:g}**')
    if round_.rod_broken and round_.rod is not None:
        lines.append(f"💔 **{round_.rod.name}鱼竿耐久耗尽，断了。** 去 `{cmd_text('商店 鱼竿')}` 换一根。")
    lines.extend([
        f"📖 {inline_md('图鉴', f'图鉴 {_short_water(round_.water)}')} **{owned} / {TOTAL_FISH}**　今日第 **{stat.today_casts}** 竿",
        f"📍 {inline_md(water_title(round_.water), f'钓点 {_short_water(round_.water)}')}　{format_caught_at(now)}",
        '📖 **第一次钓到，已记入图鉴**' if is_new else f'这条你已经钓过 **{record.count}** 次了',
    ])
    fragment = await _fragment_tip(round_)
    if fragment:
        lines.append(fragment)
    points = await _points_balance(user_id, bot_id, group_id)
    lines.append(f'⭐ 当前积分 **{num(points)}**')
    logger.info(f'[FunUID] {user_id} 在 {round_.water} 钓到 {fish.name}({fish.rarity})，{catch.token}')
    messages = panel('\n'.join(lines), [[btn('再钓一次', '钓鱼'), btn('背包', '背包'), btn('图鉴', '图鉴')]])
    picture_data = await asyncio.to_thread(_strip_png, fish.id)
    return (picture_data, messages)


async def start(bot: Optional[Bot], user_id: str, nickname: str, bot_id: str, group_id: str, group_chat: bool = True,
    force_ticket: bool = False, force_charm: bool = False) -> List[Message]:
    if not cfg_bool('fish_enable'):
        return tip('钓鱼功能未开启。', [[btn('娱乐菜单', '娱乐菜单'), btn('回首页', '首页')]])
    if force_charm and await FunItem.get_count(user_id, bot_id, group_id, 'charm_rare') <= 0:
        return tip('🎏 你手上没有渔汛符，用不了这一竿。', [[btn('商店 道具', '商店 道具'), btn('钓鱼', '钓鱼')]])
    if _round_of(user_id, bot_id, group_id) is not None:
        return tip('你这一竿还在水里，等它结束再抛。', [[btn('看钓点', '钓点'), btn('背包', '背包')]])
    cooldown_key = _user_key(bot_id, group_id, user_id)
    now = time.monotonic()
    cooldown = 0 if master_exempt() else max(0, cfg_int('fish_cooldown'))
    last_cast = _CAST_LAST.get(cooldown_key)
    left = cooldown - (now - last_cast) if last_cast is not None else 0
    if left > 0:
        return tip(f'⏳ 抛竿冷却中，还要等 {int(left) + 1} 秒。', [[btn('看钓点', '钓点'), btn('背包', '背包')], [btn('回首页', '首页')]])
    stat = await FunFishStat.get_or_create(user_id, bot_id, group_id)
    today = today_key()
    cap = cfg_int('fish_daily_cap')
    daily_bait = _daily_bait()
    if cap > 0 and stat.today_date == today and stat.today_casts >= cap:
        return tip(f'今天已经钓了 {cap} 竿，鱼也要休息。', [[btn('看图鉴', '图鉴'), btn('回首页', '首页')]])
    water = stat.water if stat.water in WATERS else 'pond'
    unlocked = await unlocked_waters(user_id, bot_id, group_id)
    if not is_water_unlocked(water, unlocked):
        short = _short_water(water)
        return tip(f'{WATERS[water].name} 还没解锁：发 `{cmd_text(f"解锁钓点 {short}")}` 用 {WATERS[water].unlock_merit} 积分解锁。',
            [[btn('换钓点', '钓点'), btn('去赚积分', '签到')]])
    profile = await _profile(user_id, bot_id, group_id)
    if profile.stamina <= 0:
        wait = _stamina_regen() - ((int(time.time()) - profile.stamina_at) % _stamina_regen())
        return tip(f'😮‍💨 体力不足，{wait} 秒后恢复 1 点。也可以先去背包卖鱼或完成今日渔单。', [[btn('钓鱼主页', '钓鱼主页'), btn('背包', '背包')]])
    free_left = max(0, _daily_free() - profile.casts_today)
    paid_cost = 0 if free_left > 0 else _paid_cast_cost()
    if paid_cost > 0 and await _points_balance(user_id, bot_id, group_id) < paid_cost:
        return tip(f'今天的 {_daily_free()} 次免费抛竿已用完，本次需要 **{paid_cost} 积分**。', [[btn('签到', '签到'), btn('我的积分', '我的积分')]])
    if _round_of(user_id, bot_id, group_id) is not None:
        return tip('你这一竿还在水里，等它结束再抛。', [[btn('看钓点', '钓点'), btn('背包', '背包')]])
    _CAST_LAST[cooldown_key] = time.monotonic()
    if len(_CAST_LAST) > 3000:
        for stale_key, stamp in list(_CAST_LAST.items()):
            if now - stamp > 120:
                _CAST_LAST.pop(stale_key, None)
    if paid_cost > 0:
        spent = await FunPoint.spend_points(user_id, bot_id, group_id, paid_cost)
        if spent < paid_cost:
            if spent > 0:
                await FunPoint.refund_points(user_id, bot_id, group_id, spent)
            _CAST_LAST.pop(cooldown_key, None)
            return tip(f'积分不足：本次抛竿需要 {paid_cost} 积分。', [[btn('签到', '签到'), btn('我的积分', '我的积分')]])
    used_plus_bait = False
    if cfg_bool('fish_plus_bait_auto'):
        _left_plus, used_plus_bait = await FunItem.spend(user_id, bot_id, group_id, 'bait_plus', 1)
    if used_plus_bait:
        stat = await FunFishStat.ensure_daily_bait(user_id, bot_id, group_id, today, daily_bait)
    else:
        stat, has_bait = await FunFishStat.consume_bait(user_id, bot_id, group_id, today, daily_bait)
        if not has_bait:
            _CAST_LAST.pop(cooldown_key, None)
            if paid_cost > 0:
                await FunPoint.refund_points(user_id, bot_id, group_id, paid_cost)
            return tip(f'🎣 鱼饵用完了（每天送 {daily_bait} 个）。发 `{cmd_text("买鱼饵")}` 用积分买。', [[btn('买鱼饵', '买鱼饵'), btn('签到', '签到')]])
    rod, rod_left = await _take_rod(user_id, bot_id, group_id)
    rod_broken = rod is not None and rod_left <= 0
    profile, stamina_ok = await FunFishProfile.consume_cast(user_id, bot_id, group_id, int(time.time()), _stamina_cap(),
        _stamina_regen(), today)
    if not stamina_ok:
        _CAST_LAST.pop(cooldown_key, None)
        if paid_cost > 0:
            await FunPoint.refund_points(user_id, bot_id, group_id, paid_cost)
        return tip('😮‍💨 体力不足，稍等片刻再抛竿。', [[btn('钓鱼主页', '钓鱼主页'), btn('背包', '背包')]])
    await FunFishStat.consume_cast(user_id, bot_id, group_id, today)
    round_ = Round(sid=secrets.token_hex(4), user_id=user_id, nickname=nickname, bot_id=bot_id, group_id=group_id,
        group_chat=group_chat, water=water, nonce=secrets.token_hex(4), delay=_delay(), target=secrets.SystemRandom()
        .randrange(SLOTS),
        used_plus_bait=used_plus_bait, rod=rod, rod_left=rod_left, rod_broken=rod_broken, force_ticket=force_ticket,
        force_charm=force_charm, window=_window(), rich=can_buttons(bot_id), recallable=is_rich(bot_id), bot=bot)
    spot = inline_md(water_title(water), f'钓点 {_short_water(water)}')
    announcement = [text_msg(f'🎣 抛竿～ 钓点是「{spot}」，鱼会在 **5～30 秒**内随机咬钩，留意六格回调！')]
    if bot is None:
        return announcement
    ROUNDS[round_.sid] = round_
    USER_INDEX[_user_key(bot_id, group_id, user_id)] = round_.sid
    round_.sent_wall = time.time()
    try:
        if round_.rich:
            ids = await bot.send(announcement, at_sender=group_chat, wait_recall=True)
            if ids:
                round_.message_ids.extend(ids)
        else:
            await bot.send(announcement, at_sender=group_chat)
    except Exception as exc:
        logger.warning(f'[FunUID] 钓鱼公告发送失败: {exc}')
        _drop(round_)
        return tip('抛竿失败：消息没发出去，鱼饵已经用掉了。', [[btn('再钓一次', '钓鱼')]])
    round_.tasks.append(TASKS.schedule(_reveal(bot, round_.sid)))
    round_.tasks.append(TASKS.schedule(_timeout(bot, round_.sid)))
    return []


async def _reveal(bot: Bot, sid: str) -> None:
    round_ = ROUNDS.get(sid)
    if round_ is None:
        return
    await asyncio.sleep(round_.delay)
    round_ = ROUNDS.get(sid)
    if round_ is None or round_.done:
        return
    target = round_
    if not target.bite:
        target.reveal_event.set()
        _finish(target)
        _image, messages = await _settle_miss(target, 'nobite')
        await bot.send(messages, at_sender=target.group_chat)
        return
    target.sending = True
    target.appear_at = time.monotonic()
    try:
        if target.rich:
            ids = await bot.send(panel(f'🐟 鱼咬钩了！{target.window} 秒内点中 🎣 回调！', _bite_rows(target)),
                at_sender=target.group_chat, wait_recall=True)
        else:
            ids = await bot.send([text_msg(f'🐟 鱼咬钩了！{target.window} 秒内再发一次 `{cmd_text("钓鱼")}` 收竿！')],
                at_sender=target.group_chat)
    except Exception as exc:
        logger.warning(f'[FunUID] 钓鱼咬钩提示发送失败: {exc}')
        target.sending = False
        target.reveal_event.set()
        _finish(target)
        return
    target.sending = False
    if ids:
        target.message_ids.extend(ids)
    round_ = ROUNDS.get(sid)
    if round_ is None or round_.done:
        if target.recallable:
            TASKS.schedule(_recall_later(target))
        return
    round_.revealed = True
    round_.reveal_event.set()


async def _timeout(bot: Bot, sid: str) -> None:
    round_ = ROUNDS.get(sid)
    if round_ is None:
        return
    if not round_.revealed:
        try:
            await asyncio.wait_for(round_.reveal_event.wait(), timeout=round_.delay + 15.0)
        except asyncio.TimeoutError:
            return
    round_ = ROUNDS.get(sid)
    if round_ is None or round_.done or (not round_.revealed):
        return
    remaining = round_.appear_at + round_.window - time.monotonic()
    if remaining > 0:
        await asyncio.sleep(remaining)
    round_ = ROUNDS.get(sid)
    if round_ is None or round_.done:
        return
    _finish(round_)
    _image, messages = await _settle_miss(round_, 'timeout')
    await bot.send(messages, at_sender=round_.group_chat)


async def click(sid: str, nonce: str, index: int, user_id: str, bot_id: str, group_chat: bool = True, group_id: str = ''
    ) -> Tuple[Optional[bytes], List[Message]]:
    round_ = ROUNDS.get(sid)
    if round_ is not None and group_chat and group_id and round_.group_id != group_id:
        return (None, [])
    if round_ is None or round_.done:
        if _recently_done(sid):
            return (None, [])
        return (None, panel(f"这竿已经结束了，发 `{cmd_text('钓鱼')}` 再来一竿。", [[btn('再钓一次', '钓鱼'), btn('背包', '背包')]]))
    if not secrets.compare_digest(round_.nonce, nonce):
        return (None, [])
    if group_chat and round_.user_id != user_id:
        return (None, panel('⚠️ 这不是你的鱼竿，轮不到你替他收竿。', [[btn('再钓一次', '钓鱼')]]))
    if not round_.revealed:
        if round_.sending:
            try:
                await asyncio.wait_for(round_.reveal_event.wait(), timeout=11.0)
            except asyncio.TimeoutError:
                pass
            round_ = ROUNDS.get(sid)
            if round_ is None or round_.done:
                return (None, [])
        if not round_.revealed:
            return (None, [])
    if time.monotonic() - round_.appear_at > round_.window:
        _finish(round_)
        return await _settle_miss(round_, 'timeout')
    _finish(round_)
    if index != round_.target:
        return await _settle_miss(round_, 'wrong')
    return await _settle_catch(round_)


async def hook_text(user_id: str, bot_id: str, group_id: str = '') -> Optional[Tuple[Optional[bytes], List[Message]]]:
    round_ = _round_of(user_id, bot_id, group_id)
    if round_ is None or round_.done:
        return None
    if not round_.revealed:
        if not round_.sending:
            return None
        try:
            await asyncio.wait_for(round_.reveal_event.wait(), timeout=11.0)
        except asyncio.TimeoutError:
            pass
        round_ = ROUNDS.get(round_.sid)
        if round_ is None or round_.done or (not round_.revealed):
            return None
    if time.monotonic() - round_.appear_at > round_.window:
        _finish(round_)
        return await _settle_miss(round_, 'timeout')
    _finish(round_)
    return await _settle_catch(round_)


def _strip_png(fish_id: str) -> Optional[bytes]:
    import io
    picture = sprite_strip(fish_id, max_width=240)
    if picture is None:
        return None
    buffer = io.BytesIO()
    picture.save(buffer, format='PNG')
    return buffer.getvalue()


async def _owned_catch(user_id: str, bot_id: str, token: str):
    return await FunFishCatch.get_owned(user_id, bot_id, token.strip().lower())


def _unknown_catch() -> List[Message]:
    return tip(f'没有找到这条渔获，编号可能写错了。发 `{cmd_text("背包")}` 看看自己的鱼。', [[btn('打开背包', '背包'), btn('再钓一次', '钓鱼')]])


async def fish_detail_panel(user_id: str, bot_id: str, group_id: str, token: str) -> List[Message]:
    if not cfg_bool('fish_enable'):
        return tip('钓鱼功能未开启。', [[btn('娱乐菜单', '娱乐菜单'), btn('回首页', '首页')]])
    catch = await _owned_catch(user_id, bot_id, token)
    fish = FISH_BY_ID.get(catch.fish_id) if catch is not None else None
    if catch is None or fish is None:
        return _unknown_catch()
    return panel(_catch_detail_content(catch, fish), [[btn('分享', f'分享鱼 {catch.token}'), btn('背包', '背包')],
        [btn('再钓一次', '钓鱼'), btn('回首页', '首页')]])


async def species_panel(user_id: str, bot_id: str, group_id: str, key: str) -> List[Message]:
    if not cfg_bool('fish_enable'):
        return tip('钓鱼功能未开启。', [[btn('娱乐菜单', '娱乐菜单'), btn('回首页', '首页')]])
    raw = key.strip()
    fish = FISH_BY_ID.get(raw)
    if fish is None:
        fish = next((item for item in FISH if item.name == raw), None)
    if fish is None:
        return tip('没有找到这个鱼种。', [[btn('图鉴', '图鉴'), btn('钓鱼主页', '钓鱼主页')]])
    profile = species_profile(fish.id)
    dex = await FunFishRecord.get_dex(user_id, bot_id, group_id)
    record = next((row for row in dex if row.fish_id == fish.id), None)
    count = record.count if record is not None else 0
    rows = [
        ['图鉴编号', str(dex_number(fish.id))],
        ['稀有度', rarity_badge(fish.rarity)],
        ['学名', f'*{fish.scientific}*' if fish.scientific else '—'],
        ['别名', fish.alias or '—'],
        ['钓点', water_title(fish.water)],
        ['标准体重', format_weight(profile.weight_g)],
        ['标准体长', format_length(profile.length_cm)],
        ['成熟月龄', f'{profile.maturity_months} 月'],
        ['参考售价', f'{profile.base_price} 积分（随品质浮动）'],
        ['我的记录', f'累计钓到 {count} 次'],
    ]
    content = '\n'.join([f'## {fish.emoji} {fish.name}', '', f'> {fish.desc}', '', f'💡 {fish.fact}', '',
        md_table(['项目', '资料'], rows, ['left', 'right']), '', '> 每一条渔获的重量、体长、品质、月龄和性别独立生成。'])
    return panel(content, [[btn('看该钓点图鉴', f'图鉴 {_short_water(fish.water)}'), btn('抛竿', '抛竿')], [btn('钓鱼主页', '钓鱼主页'), btn('回首页', '首页')]])


async def share_fish(user_id: str, bot_id: str, group_id: str, token: str) -> List[Message]:
    if not cfg_bool('fish_enable'):
        return tip('钓鱼功能未开启。', [[btn('娱乐菜单', '娱乐菜单'), btn('回首页', '首页')]])
    catch = await _owned_catch(user_id, bot_id, token)
    fish = FISH_BY_ID.get(catch.fish_id) if catch is not None else None
    if catch is None or fish is None:
        return _unknown_catch()
    image = await fish_share_image(catch)
    author = catch.nickname or '一位钓手'
    caption = f'> {author} 分享了「{fish.name}」'
    return with_image(image, panel(caption, [[btn('查看详情', f'查看鱼 {catch.token}'), btn('再钓一次', '钓鱼')]]))


async def toggle_catch_lock(user_id: str, bot_id: str, group_id: str, token: str) -> List[Message]:
    if not cfg_bool('fish_enable'):
        return tip('钓鱼功能未开启。', [[btn('娱乐菜单', '娱乐菜单'), btn('回首页', '首页')]])
    catch = await FunFishCatch.toggle_lock(user_id, bot_id, token.strip().lower())
    fish = FISH_BY_ID.get(catch.fish_id) if catch is not None else None
    if catch is None or fish is None:
        return _unknown_catch()
    prefix = '🔒 已上锁，出售前先解锁。' if catch.locked else '🔓 已解锁，可以出售或继续收藏。'
    return panel(prefix + '\n\n' + _catch_detail_content(catch, fish), [[btn('分享', f'分享鱼 {catch.token}'), btn('背包', '背包')], [btn('再钓一次', '钓鱼')]])


async def equip_title(user_id: str, bot_id: str, group_id: str, name: str) -> List[Message]:
    key = TITLES.get(name.strip())
    if key is None:
        return tip('没有这个称号。', [[btn('钓鱼主页', '钓鱼主页')]])
    if await FunItem.get_count(user_id, bot_id, group_id, key) <= 0:
        return tip(f'你还没有解锁称号「{name}」。', [[btn('抛竿', '抛竿'), btn('图鉴', '图鉴')]])
    if await FunItem.get_count(user_id, bot_id, group_id, ACTIVE_TITLE) <= 0:
        await FunItem.add(user_id, bot_id, group_id, ACTIVE_TITLE, 1)
    return tip(f'🎖️ 已佩戴称号「{name}」。', [[btn('钓鱼主页', '钓鱼主页'), btn('回首页', '首页')]])


async def rod_panel(user_id: str, bot_id: str, group_id: str) -> List[Message]:
    inventory = await FunItem.list_of(user_id, bot_id, group_id)
    rows: List[Sequence[str]] = []
    current = ''
    for rod in reversed(ROD_TIERS):
        have = inventory.get(rod.item, 0)
        if have > 0 and (not current):
            current = f'{rod.emoji} {rod.name}鱼竿（剩 **{have}** / {rod.durability} 竿，×{rod.boost:g}）'
        rows.append([f'{rod.emoji} {rod.name}鱼竿', f'×{rod.boost:g}', f'{rod.durability} 竿', f'**{have}**' if have
            else '—', f'{rod.price}'])
    if not current:
        current = f"徒手（没有加成，`{cmd_text('商店 鱼竿')}` 买一根）"
    content = '\n'.join(['## 🎣 我的鱼竿', '', f'> 当前：{current}', '', md_table(['鱼竿', '稀有率', '耐久', '剩余',
        '价格'], rows, ['left', 'right', 'right', 'right', 'right'])])
    return panel(content, [[btn('商店 鱼竿', '商店 鱼竿'), btn('抛一竿', '抛竿')], [btn('回首页', '首页')]])


async def achievement_panel(user_id: str, bot_id: str, group_id: str) -> List[Message]:
    from ..utils.achievements import achievement_panel as build
    got, rows = await build(user_id, bot_id, group_id)
    content = '\n'.join([f'## 🏅 成就（{got}）', '', md_table(['', '成就', '条件', '奖励'], rows, ['center', 'left',
        'left', 'right'])])
    return panel(content, [[btn('抛一竿', '抛竿'), btn('看图鉴', '图鉴')], [btn('回首页', '首页')]])


async def warehouse_panel(user_id: str, bot_id: str, group_id: str) -> List[Message]:
    if not cfg_bool('fish_enable'):
        return tip('钓鱼功能未开启。', [[btn('娱乐菜单', '娱乐菜单'), btn('回首页', '首页')]])
    await FunFishCatch.materialize_legacy(user_id, bot_id)
    stock = [row for row in await FunFishCatch.list_of(user_id, bot_id) if not row.sold and row.fish_id in FISH_BY_ID]
    if not stock:
        return panel("## 🎒 背包\n\n> 背包是空的，先去钓几竿。\n\n> 每条鱼都能单独查看、分享、上锁和出售。", [[btn('钓鱼', '钓鱼'), btn('图鉴', '图鉴')]])
    available = sum(row.value for row in stock if not row.locked)
    locked = sum(1 for row in stock if row.locked)
    stock.sort(key=lambda row: (-row.value, -row.caught_at))
    limit = max(1, cfg_int('fish_bag_lines'))
    shown = stock[:limit]
    lines = ['## 🎒 我的渔获', '', f'> 待售 **{len(stock)}** 条　可出售价值 **{num(available)} 积分**　上锁 **{locked}** 条', '']
    for row in shown:
        fish = FISH_BY_ID[row.fish_id]
        lines.extend([
            f"{inline_md(fish.name, f'查看鱼 {row.token}')}　{rarity_badge(fish.rarity)} 品质{format_quality(row.quality)}　"
            f'{format_weight(row.weight_g)} · {format_length(row.length_cm)}',
            f"　{inline_md('分享', f'分享鱼 {row.token}')} | {inline_md(_lock_label(row), f'锁鱼 {row.token}')} | "
            f"{inline_md(f'出售 +{row.value}', f'出售 {row.token}')}",
        ])
    if len(stock) > len(shown):
        lines.extend(['', f'> 还有 **{len(stock) - len(shown)}** 条没列出来，按价值优先展示。'])
    lines.extend(['', f"点上锁切换状态；上锁的鱼不会被单卖或 `{cmd_text('出售 全部')}` 卖掉。", "> 编号随渔获详情与分享命令一起使用。"])
    return panel('\n'.join(lines), [[btn('全部出售', '出售 全部'), btn('钓鱼', '钓鱼')], [btn('图鉴', '图鉴'), btn('回首页', '首页')]])


def parse_sell(raw: str) -> Tuple[str, int]:
    tokens = str(raw or '').split()
    amount = 1
    if len(tokens) > 1 and tokens[-1].isascii() and tokens[-1].isdigit() and len(tokens[-1]) <= 18:
        amount = int(tokens[-1])
        tokens = tokens[:-1]
    elif len(tokens) > 1 and tokens[0].isascii() and tokens[0].isdigit() and len(tokens[0]) <= 18:
        amount = int(tokens[0])
        tokens = tokens[1:]
    keyword = ' '.join(tokens).strip()
    if keyword.isascii() and keyword.isdigit():
        keyword = ''
    return (keyword, max(1, amount))


def _sell_success_message(sold: List[FunFishCatch], total_gain: int, points: int, skipped_locked: int = 0) -> List[Message]:
    names: Dict[str, int] = {}
    for row in sold:
        fish = FISH_BY_ID.get(row.fish_id)
        if fish is not None:
            names[fish.name] = names.get(fish.name, 0) + 1
    summary = '、'.join(f'{name}×{count}' for name, count in names.items()) or '渔获'
    lines = ['## 💰 出售完成', '', f'> 卖出 **{len(sold)}** 条：{summary}', f'> 获得 **+{num(total_gain)} 积分**', f'> 当前积分 **{num(points)}**']
    if skipped_locked:
        lines.append(f'> 🔒 另有 **{skipped_locked}** 条已上锁，未出售。')
    return panel('\n'.join(lines), [[btn('背包', '背包'), btn('再钓一次', '钓鱼')], [btn('回首页', '首页')]])


async def _sell_by_token(user_id: str, bot_id: str, group_id: str, token: str) -> Optional[List[Message]]:
    catch = await _owned_catch(user_id, bot_id, token)
    if catch is None:
        return None
    fish = FISH_BY_ID.get(catch.fish_id)
    if fish is None:
        return tip('这条历史渔获不在新的水产图鉴中，无法结算。', [[btn('背包', '背包')]])
    if catch.sold:
        return tip(f"这条「{fish.name}」已经出售过了。{inline_md('查看渔获', f'查看鱼 {catch.token}')}", [[btn('背包', '背包')]])
    if catch.locked:
        return tip(f'🔒 这条「{fish.name}」已上锁，先 {inline_md("解锁这条鱼", f"锁鱼 {catch.token}")} 再出售。', [[btn('背包', '背包')]])
    sold_row, ok = await FunFishCatch.sell_one(user_id, bot_id, catch.token)
    if not ok or sold_row is None:
        return tip('出售失败：这条鱼的状态刚刚变了，请重新打开背包。', [[btn('背包', '背包')]])
    _gain, points = await award_points(user_id, bot_id, group_id, sold_row.value, sold_row.nickname)
    return _sell_success_message([sold_row], sold_row.value, points)


async def sell_items(user_id: str, bot_id: str, group_id: str, keyword: str, amount: int = 1) -> List[Message]:
    if not cfg_bool('fish_enable'):
        return tip('钓鱼功能未开启。', [[btn('娱乐菜单', '娱乐菜单'), btn('回首页', '首页')]])
    await FunFishCatch.materialize_legacy(user_id, bot_id)
    keyword = keyword.strip()
    if not keyword:
        return tip(f"要卖哪条？`{cmd_text('出售 <名字> [数量]')}` 卖指定鱼，`{cmd_text('出售 全部')}` 出售所有未上锁的鱼。", [[btn('背包', '背包'), btn('全部出售', '出售 全部')], [btn('钓鱼', '钓鱼')]])
    direct = await _sell_by_token(user_id, bot_id, group_id, keyword)
    if direct is not None:
        return direct
    stock = [row for row in await FunFishCatch.list_of(user_id, bot_id) if not row.sold and row.fish_id in FISH_BY_ID]
    if not stock:
        return tip('背包里没有待售的渔获，先去钓几竿。', [[btn('钓鱼', '钓鱼')]])
    if keyword in ('全部', 'all'):
        targets = stock
        amount = 10 ** 9
    else:
        exact = [row for row in stock if (fish := FISH_BY_ID.get(row.fish_id)) is not None and keyword in (fish.name, fish.id)]
        if exact:
            targets = exact
        else:
            fuzzy = [row for row in stock if (fish := FISH_BY_ID.get(row.fish_id)) is not None and keyword in fish.name]
            if not fuzzy:
                return tip(f"背包里没有「{keyword}」。发 `{cmd_text('背包')}` 看看有什么。", [[btn('背包', '背包'), btn('钓鱼', '钓鱼')]])
            names = '、'.join((FISH_BY_ID[row.fish_id].name for row in fuzzy))
            if len({row.fish_id for row in fuzzy}) > 1:
                return tip(f'「{keyword}」对应不止一种鱼：**{names}**。把名字写全再卖，免得卖错。', [[btn('背包', '背包')]])
            targets = fuzzy
    targets.sort(key=lambda row: row.caught_at)
    locked = sum(1 for row in targets if row.locked)
    sold: List[FunFishCatch] = []
    skipped_locked = 0
    for row in targets:
        if len(sold) >= amount:
            break
        if row.locked:
            skipped_locked += 1
            continue
        sold_row, ok = await FunFishCatch.sell_one(user_id, bot_id, row.token)
        if ok and sold_row is not None:
            sold.append(sold_row)
    if not sold:
        if locked:
            return tip(f'🔒 选中的 **{locked}** 条鱼都已上锁。先打开背包，点「未上锁」切换到解锁状态再出售。', [[btn('背包', '背包')]])
        return tip('没卖出去，背包里没有可卖的存量。', [[btn('背包', '背包')]])
    total_gain = sum(row.value for row in sold)
    _gain, points = await award_points(user_id, bot_id, group_id, total_gain, sold[0].nickname)
    return _sell_success_message(sold, total_gain, points, skipped_locked)


async def water_list(user_id: str, bot_id: str, group_id: str) -> List[Message]:
    if not cfg_bool('fish_enable'):
        return tip('钓鱼功能未开启。', [[btn('娱乐菜单', '娱乐菜单'), btn('回首页', '首页')]])
    points = await _points_balance(user_id, bot_id, group_id)
    unlocked = await unlocked_waters(user_id, bot_id, group_id)
    dex = await FunFishRecord.get_dex(user_id, bot_id, group_id)
    owned_map: Dict[str, int] = {row.fish_id: row.count for row in dex}
    rows: List[Sequence[str]] = []
    for key, water in WATERS.items():
        owned = sum((1 for fish in pool_of(key) if owned_map.get(fish.id, 0) > 0))
        if is_water_unlocked(key, unlocked):
            status = dex_summary(key, owned)
        else:
            status = f'🔒 {num(water.unlock_merit)} 积分'
        rows.append([inline_md(water_title(key), f'钓点 {_short_water(key)}'), status, water.desc])
    content = '\n'.join(['## 🗺️ 选择钓点', '', md_table(['钓点', '进度', '说明'], rows, ['left', 'center', 'left']), '',
        f'> 当前积分 **{num(points)}**　解锁钓点只使用积分'])
    water_buttons = []
    for key, water in WATERS.items():
        if key == 'pond' or is_water_unlocked(key, unlocked):
            continue
        short = _short_water(key)
        water_buttons.append([btn(f'解锁{short} {water.unlock_merit}', f'解锁钓点 {short}')])
    return panel(content, [[btn('池塘', '切池塘'), btn('河湾', '切河湾'), btn('月牙湖', '切月牙湖')], [btn('外海',
        '切外海'), btn('温泉', '切温泉'), btn('雾泽', '切雾泽'), btn('深渊', '切深渊')], *water_buttons[:2], [btn('回首页', '首页')]])


async def switch_water(user_id: str, bot_id: str, group_id: str, water_key: str) -> List[Message]:
    if not cfg_bool('fish_enable'):
        return tip('钓鱼功能未开启。', [[btn('娱乐菜单', '娱乐菜单'), btn('回首页', '首页')]])
    if water_key not in WATERS:
        await FunFishStat.set_water(user_id, bot_id, group_id, 'pond')
        return tip('已回到村口鱼塘。', [[btn('抛竿', '抛竿'), btn('钓点', '钓点')]])
    unlocked = await unlocked_waters(user_id, bot_id, group_id)
    if not is_water_unlocked(water_key, unlocked):
        short = _short_water(water_key)
        return tip(f'{WATERS[water_key].name} 还没解锁：花 {WATERS[water_key].unlock_merit} 积分买断。', [[btn(f'解锁{short}', f'解锁钓点 {short}'), btn('换钓点', '钓点')]])
    await FunFishStat.set_water(user_id, bot_id, group_id, water_key)
    return tip(f'已切换到 {WATERS[water_key].name}。', [[btn('抛竿', '抛竿'), btn('钓点', '钓点')]])


async def unlock_water(user_id: str, bot_id: str, group_id: str, water_key: str, currency: str = 'point') -> List[Message]:
    water = WATERS.get(water_key)
    if water is None:
        return tip('没有这个钓点。', [[btn('看钓点', '钓点'), btn('回首页', '首页')]])
    unlocked = await unlocked_waters(user_id, bot_id, group_id)
    if is_water_unlocked(water_key, unlocked):
        switch_cmds = {'pond': '切池塘', 'river': '切河湾', 'lake': '切月牙湖', 'sea': '切外海', 'spring': '切温泉',
            'mist': '切雾泽', 'abyss': '切深渊'}
        return tip(f'{water.name} 已经解锁了。', [[btn('切过去', switch_cmds.get(water.key, '切池塘')), btn('看钓点', '钓点')]])
    price = max(0, water.unlock_merit)
    have = await _points_balance(user_id, bot_id, group_id)
    if have < price:
        return tip(f'积分不够：{water.name} 要 {num(price)} 积分（你有 {num(have)}）。', [[btn('签到', '签到'), btn('去赚积分', '签到')]])
    if price > 0:
        spent = await FunPoint.spend_points(user_id, bot_id, group_id, price)
        if spent < price:
            if spent > 0:
                await FunPoint.refund_points(user_id, bot_id, group_id, spent)
            return tip(f'积分不够：{water.name} 要 {num(price)} 积分。', [[btn('我的积分', '我的积分')]])
    await FunItem.add(user_id, bot_id, group_id, water_item(water_key), 1)
    await FunFishStat.set_water(user_id, bot_id, group_id, water_key)
    logger.info(f'[FunUID] {user_id} 解锁钓点 {water.name}（{price} 积分）')
    return panel('\n'.join([f'## 🗺️ 解锁了 {water.name}', '', f'> {water.desc}', '', f'花费：**{num(price)} 积分**（一次买断，永久有效）',
        '', f"> 已经切到 {water.name}，直接 `{cmd_text('抛竿')}` 就行。"]), [[btn('抛竿', '抛竿'), btn('图鉴',
        f"图鉴 {water.name.split(' ')[-1]}")], [btn('钓点', '钓点'), btn('回首页', '首页')]])


async def dex_overview(user_id: str, bot_id: str, group_id: str) -> List[Message]:
    if not cfg_bool('fish_enable'):
        return tip('钓鱼功能未开启。', [[btn('娱乐菜单', '娱乐菜单'), btn('回首页', '首页')]])
    dex = await FunFishRecord.get_dex(user_id, bot_id, group_id)
    owned_ids = {row.fish_id for row in dex if row.count > 0 and row.fish_id in FISH_BY_ID}
    unlocked = await unlocked_waters(user_id, bot_id, group_id)
    water_rows: List[Row] = []
    for key, water in WATERS.items():
        pool = pool_of(key)
        owned = sum((1 for fish in pool if fish.id in owned_ids))
        status = '已解锁' if is_water_unlocked(key, unlocked) else f'🔒 {num(water.unlock_merit)}'
        water_rows.append((None, [water_title(key), f'{owned} / {len(pool)}', status]))
    rarity_rows: List[Row] = []
    for rarity_key in RARITY_ORDER:
        rarity = rarity_of(rarity_key)
        pool = [fish for fish in FISH if fish.rarity == rarity_key]
        if not pool:
            continue
        owned = sum((1 for fish in pool if fish.id in owned_ids))
        sample = next((fish for fish in pool if fish.id in owned_ids), pool[0])
        rarity_rows.append((sample.id, [f'{rarity.stars} {rarity.label}', f'{owned} / {len(pool)}', '']))
    image = await section_card('钓鱼图鉴', f'总收集 {len(owned_ids)} / {TOTAL_FISH}', [('按水域', ['钓点', '收集',
        '解锁'], [420, 160, 160], ['left', 'right', 'right'], water_rows), ('按稀有度', ['档位', '收集', ''], [420, 160,
        160], ['left', 'right', 'right'], rarity_rows)])
    caption = f'> 总收集 **{len(owned_ids)} / {TOTAL_FISH}**　点水域名看分段图鉴'
    buttons = [[btn('池塘', '图鉴 池塘'), btn('河湾', '图鉴 河湾'), btn('月牙湖', '图鉴 月牙湖')], [btn('外海',
        '图鉴 外海'), btn('温泉', '图鉴 温泉'), btn('雾泽', '图鉴 雾泽'), btn('深渊', '图鉴 深渊')], [btn('抛竿', '抛竿'
        ), btn('回首页', '首页')]]
    if image is None:
        return panel(caption, buttons)
    return with_image(image, panel(caption, buttons))


async def dex_of_water(user_id: str, bot_id: str, group_id: str, water_key: str, rarity_key: str = 'all') -> List[Message]:
    if not cfg_bool('fish_enable'):
        return tip('钓鱼功能未开启。', [[btn('娱乐菜单', '娱乐菜单'), btn('回首页', '首页')]])
    if water_key not in WATERS:
        return await dex_overview(user_id, bot_id, group_id)
    dex = await FunFishRecord.get_dex(user_id, bot_id, group_id)
    owned_map = {row.fish_id: row.count for row in dex}
    pool = pool_of(water_key)
    entries = [(fish, owned_map.get(fish.id, 0) > 0, owned_map.get(fish.id, 0)) for fish in pool]
    if rarity_key in RARITY_ORDER:
        picked = [entry for entry in entries if entry[0].rarity == rarity_key]
        groups = group_by_rarity(picked)
        suffix = rarity_of(rarity_key).label
        title = f'{water_title(water_key)} · {suffix}'
    else:
        picked = entries
        groups = group_by_rarity(entries)
        title = water_title(water_key)
    shown_owned = sum((1 for _fish, unlocked, _count in picked if unlocked))
    image = await dex_card(title, f'收集 {shown_owned} / {len(picked)}　按稀有度分段', groups)
    caption = f'> 收集 **{shown_owned} / {len(picked)}**　黑色轮廓是还没钓到的　只收录鱼与水产'
    short = WATERS[water_key].name.split(' ')[-1]
    rarity_buttons = [
        [btn(label, f'图鉴 {short} {label}') for label in ('常见', '少见', '稀有', '珍稀')],
        [btn(label, f'图鉴 {short} {label}') for label in ('传说', '珍品', '神话', '遗珍')],
        [btn('全部', f'图鉴 {short} 全部')],
    ]
    return with_image(image, panel(caption, [*rarity_buttons, [btn('总览', '图鉴'), btn('抛竿', '抛竿'),
        btn('回首页', '首页')]]))


async def fish_panel(user_id: str, bot_id: str, group_id: str) -> List[Message]:
    if not cfg_bool('fish_enable'):
        return tip('钓鱼功能未开启。', [[btn('娱乐菜单', '娱乐菜单'), btn('回首页', '首页')]])
    stat = await FunFishStat.ensure_daily_bait(user_id, bot_id, group_id, today_key(), _daily_bait())
    today = today_key()
    profile = await _profile(user_id, bot_id, group_id)
    order_water, target_a, target_b = daily_order(user_id, bot_id, today)
    flags = profile.order_flags if profile.order_date == today else 0
    seen = {item for item in profile.seen_ids.split(',') if item} if profile.seen_date == today else set()
    scores = [int(part) for part in profile.best_scores.split(',') if part.isdigit()] if profile.best_date == today else []
    points = await _points_balance(user_id, bot_id, group_id)
    dex = await FunFishRecord.get_dex(user_id, bot_id, group_id)
    inventory = await _inventory(user_id, bot_id, group_id)
    water = stat.water if stat.water in WATERS else 'pond'
    owned = sum((1 for row in dex if row.count > 0 and row.fish_id in FISH_BY_ID))
    rare_now = multiplier_of('rare')
    title = '钓鱼新手' if await FunItem.get_count(user_id, bot_id, group_id, ACTIVE_TITLE) > 0 else '未佩戴'
    free_left = max(0, _daily_free() - profile.casts_today)
    free_line = f'**{free_left}/{_daily_free()}** 次　之后每竿 {_paid_cast_cost()} 积分'
    regen_minutes = max(1, _stamina_regen() // 60)
    order_line = (f"📋 今日渔单：{inline_md(target_a.name, f'鱼种资料 {target_a.id}')} {'✅' if flags & 1 else '⬜'}　"
        f"{inline_md(target_b.name, f'鱼种资料 {target_b.id}')} {'✅' if flags & 2 else '⬜'}　"
        f"收集3种 {'✅' if flags & 4 else '⬜'}（{min(3, len(seen))}/3）　推荐 {water_title(order_water)}")
    best_line = f'🏆 今日最佳：**{sum(scores)} 渔获分**' + (f'（{" + ".join(str(v) for v in scores)}）' if scores else '　还没有渔获')
    advice = '渔汛正盛，赶紧抛一竿' if rare_now > 1 else '每次咬钩时刻都在 5～30 秒内随机，盯紧六格里的 🎣'
    content = '\n'.join(['## 🎣 钓鱼', '', md_table(['项目', '数值'], [['积分', f'**{num(points)}**'], [
        '体力', f'**{profile.stamina}/{_stamina_cap()}**（每 {regen_minutes} 分钟回 1）'], ['今日免费', free_line], [
        '称号', f'**{title}**'], ['图鉴', f'**{owned} / {TOTAL_FISH}**'], ['累计抛竿', f'{num(stat.total_casts)} 竿'], ['当前钓点', water_title(water)], ['鱼饵', f'**{stat.bait}** 个（每天送 {_daily_bait()} 个）'], ['抛竿券', _ticket_summary(inventory)], [
        '渔汛符', f"**{inventory.get('charm_rare', 0)}** 张（`{cmd_text('用符')}` 用）" if inventory.get('charm_rare')
        else '无']], ['left', 'right']), '', order_line, best_line, f'> 世界事件：稀有率 ×{rare_now:g}', f'> {advice}', hr(), f'> {event_line()}'])
    return panel(content, [[btn('抛竿', '抛竿'), btn('今日渔单', '今日渔单'), btn('图鉴', '图鉴')], [btn('换钓点', '钓点'), btn('背包', '背包'), btn(
        '鱼竿', '鱼竿')], [btn('成就', '成就'), btn('买鱼饵', '买鱼饵'), btn('商店', '商店')], [btn('回首页', '首页')]])


async def daily_order_panel(user_id: str, bot_id: str, group_id: str) -> List[Message]:
    if not cfg_bool('fish_enable'):
        return tip('钓鱼功能未开启。', [[btn('娱乐菜单', '娱乐菜单'), btn('回首页', '首页')]])
    today = today_key()
    profile = await _profile(user_id, bot_id, group_id)
    order_water, target_a, target_b = daily_order(user_id, bot_id, today)
    flags = profile.order_flags if profile.order_date == today else 0
    seen = {item for item in profile.seen_ids.split(',') if item} if profile.seen_date == today else set()
    scores = [int(part) for part in profile.best_scores.split(',') if part.isdigit()] if profile.best_date == today else []
    rows = [
        ['追钓普通目标', target_a.name, '✅ 已完成' if flags & 1 else '⬜ 待完成'],
        ['追钓稀有目标', target_b.name, '✅ 已完成' if flags & 2 else '⬜ 待完成'],
        ['当日收集', f'{min(3, len(seen))}/3 种', '✅ 已完成' if flags & 4 else '⬜ 待完成'],
    ]
    lines = ['## 📋 今日渔单', '', f"> 推荐钓点：{inline_md(water_title(order_water), WATER_SWITCH[order_water])}　任何钓点钓到目标都计数", '',
        md_table(['目标', '内容', '进度'], rows, ['left', 'left', 'right']), '',
        f"🏆 今日最佳：**{sum(scores)} 渔获分**" + (f"（{' + '.join(str(v) for v in scores)}）" if scores else '　还没有渔获'),
        f'🎁 三项目标全部完成后：奖励 **{_order_bonus()} 积分**，当天未收集鱼种的抽中权重提升至 **×2**。']
    if flags == 7:
        lines.append('✨ 今日加成已生效：去没收集过的鱼种里碰碰运气。')
    else:
        lines.append('> 渔获分等于出售后可得的积分；出售不会扣掉今日最佳，图鉴与最高品质收藏都会保留。')
    return panel('\n'.join(lines), [[btn('去推荐钓点', WATER_SWITCH[order_water]), btn('抛竿', '抛竿')], [btn('钓鱼主页', '钓鱼主页'), btn('背包', '背包'), btn('回首页', '首页')]])


async def keybox_panel(user_id: str, bot_id: str, group_id: str) -> List[Message]:
    need = max(1, cfg_int('keybox_fragments'))
    box = await FunKeybox.get_or_create(user_id, bot_id, group_id)
    inventory = await _inventory(user_id, bot_id, group_id)
    today = today_key()
    pieces = box.pieces
    bar = '🔑' * min(pieces, need) + '🔒' * max(0, need - pieces)
    key_rows = []
    for tier in CHEST_TIERS:
        count = inventory.get(key_item(tier), 0)
        key_rows.append([f'{tier.emoji} {tier.name}钥匙', f'**{num(count)}** 把'])
    ticket_rows = []
    for tier in CHEST_TIERS:
        count = inventory.get(ticket_item(tier), 0)
        if count:
            ticket_rows.append([f'{tier.name}抛竿券', f'**{count}** 张（×{tier.ticket_boost:g}）'])
    lines = ['## 🗝️ 钥匙与宝箱', '', f'碎片　**{bar}**　{pieces} / {need}（{need} 片 = 1 把普通钥匙）', '',
        md_table(['钥匙', '数量'], key_rows, ['left', 'right']), '']
    if ticket_rows:
        lines.extend([md_table(['抛竿券', '数量'], ticket_rows, ['left', 'right']), ''])
    if box.last_drop != today:
        lines.append('> 今天还有一片碎片没领——去抛一竿，或者敲几下木鱼。')
    lines.append(f'> 累计开箱 **{num(box.opens)}** 次')
    lines.extend(['', f"**合成**：`{cmd_text('合成钥匙 普通')}`", f"**购买**：`{cmd_text('买钥匙 传说 2')}`（积分）"])
    rows = [[btn('开宝箱', '开宝箱'), btn('合成钥匙', '合成钥匙')], [btn('买钥匙', '买钥匙'), btn('抛一竿', '抛竿')], [
        btn('回首页', '首页')]]
    return panel('\n'.join(lines), rows)
