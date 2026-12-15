import io
import time
import base64
import random
import asyncio
import secrets
from typing import Dict, List, Tuple, Optional, Sequence
from dataclasses import field, dataclass

from gsuid_core.bot import Bot
from gsuid_core.logger import logger
from gsuid_core.models import Message

from ..utils.msg import hr, btn, tip, panel, at_head, cmd_text, text_msg, inline_md, with_image, at_panel_head
from ..utils.data import (
    FISH,
    WATERS,
    ROD_TIERS,
    BAIT_TIERS,
    FISH_BY_ID,
    SELL_PRICE,
    TOTAL_FISH,
    CHEST_TIERS,
    RodTier,
    ChestTier,
    pool_of,
    key_item,
    rarity_of,
    water_item,
    ticket_item,
)
from ..utils.logic import (
    num,
    md_table,
    roll_fish,
    today_key,
    cast_merit,
    event_line,
    dex_summary,
    multiplier_of,
    merit_multiplier,
    is_water_unlocked,
)
from ..utils.water import unlocked_waters
from ..utils.points import award_points
from ..utils.recall import MsgId, recall
from ..funuid_config import cfg_int, cfg_bool, cfg_float
from ..utils.adapter import is_rich
from ..utils.sprites import strip as sprite_strip
from ..utils.cooldown import master_exempt
from ..utils.dex_card import RARITY_ORDER, dex_card, group_by_rarity
from ..utils.lifecycle import TaskGroup
from ..utils.list_card import Row, section_card
from ..utils.achievements import achievement_lines, check_achievements
from ..utils.database.models import FunItem, FunMerit, FunPoint, FunKeybox, FunFishStat, FunFishRecord, FunMeritWallet

RARE_TICKET_BOOST = 5.0
CHARM_RARE_BOOST = 3.0
RARE_BOOST_CAP = 80.0
SLOTS = 6
HOOK = '🎣'
SPLASH = '💦'
_CAST_LAST: Dict[str, float] = {}
_FISH_MERIT_TODAY: Dict[Tuple[str, str, str], int] = {}
RARITY_MERIT = {'common': 1, 'rare': 3, 'epic': 8, 'legend': 25, 'treasure': 60}
CAST_FLAVOR: Dict[str, Tuple[str, ...]] = {'common': ('浮漂抖了两下就沉了，没什么悬念。',
    '拉力很轻，你甚至能单手收线。', '提上来的时候它还在甩尾巴，很有精神。', '水面连圈都没起几个，就这么上来了。',
    '手感像挂了一袋湿毛巾。', '你叹了口气：又是它。'), 'rare': ('线一下子绷紧，你差点把手里的杯子掉了。',
    '它先往深处钻，再猛地横切，绕了两圈才服气。', '水花炸开的一瞬间，隔壁钓位的人抬起头看你。',
    '你收线收了半分钟，胳膊开始有点酸。', '它出水的样子比你想的好看很多。', '竿尖几乎是折着的，好在没断。'), 'epic': (
    '水下像有东西在拽着你走，你被迫往前挪了两步。', '竿身弯成一张弓，你听见线在耳边唱歌。',
    '它浮上来时，水面像被人从底下顶开了一瞬。', '整片水域静了一下，然后才开始翻腾。',
    '你下意识压低了重心，像在跟它摔跤。', '拉锯了两分钟，最后是它先放弃。'), 'legend': (
    '水面先是一点涟漪，接着是一整圈往外推的浪。', '有那么三秒，你怀疑自己钓到了水底本身。',
    '竿子几乎要脱手，你换了个姿势才稳住。', '它出现时，周围的鱼都不动了。', '你听见自己的心跳，比收线声还响。',
    '这一竿，回去能讲一整年。'), 'treasure': ('钩子像是勾住了某段不属于这条河的历史。',
    '出水时它在光里反了一下，你没看清是什么。', '沉甸甸的，不像活物，但你也不敢松手。',
    '水面泛起一层不正常的微光，很快又暗下去。', '你把它捧在手里，忽然觉得有点凉。', '这玩意儿……应该不是第一次被人钓到。'
    )}
MISS_LINES = ['浮漂动了一下，又不动了。你等了很久，什么都没发生。', '收线的时候轻得像没挂东西——确实没有。',
    '钩子回来的时候，饵没了，鱼也没了。', '水面很平静，平静得像在嘲笑你。', '你换了个姿势，又等了十分钟。还是空的。',
    '旁边的人钓上来第三条了，你还在第一竿。', '这一竿只钓上来一点水。', '线松了。你叹了口气，重新挂饵。']

def _cast_flavor(rarity: str) -> str:
    pool = CAST_FLAVOR.get(rarity) or CAST_FLAVOR['common']
    return random.choice(pool)

def _merit_of(row: FunMeritWallet | None) -> int:
    return row.merit if row is not None else 0

def _daily_bait() -> int:
    return max(0, cfg_int('fish_bait_daily'))

def _bait_price(currency: str='point') -> int:
    return max(1, cfg_int('fish_bait_price'))

async def buy_bait(user_id: str, bot_id: str, group_id: str, count: int=1, currency: str='point') -> List[Message]:
    if not cfg_bool('fish_enable'):
        return tip('钓鱼功能未开启。', [[btn('娱乐菜单', '娱乐菜单'), btn('回首页', '首页')]])
    count = max(1, min(50, count))
    price = _bait_price(currency) * count
    today = today_key()
    daily_bait = _daily_bait()
    if currency == 'merit':
        spent = await FunMerit.spend_merit(user_id, bot_id, group_id, price)
        if spent < price:
            row = await FunMerit.get_merit(user_id, bot_id, group_id)
            return tip(f'功德不够：买 {count} 个鱼饵要 {price} 功德（你有 {_merit_of(row)}）。', [[btn('敲木鱼', '木鱼'
                ), btn('签到', '签到')]])
    else:
        have = await FunPoint.total_of(user_id, bot_id)
        if have < price:
            return tip(f'积分不够：买 {count} 个鱼饵要 {price} 积分（你有 {have}，还差 {price - have}）。', [[btn(
                '签到', '签到'), btn('我的积分', '我的积分')]])
        spent = await FunPoint.spend_points(user_id, bot_id, group_id, price)
        if spent < price:
            await FunPoint.refund_points(user_id, bot_id, group_id, spent)
            return tip(f'积分不够：买 {count} 个鱼饵要 {price} 积分。', [[btn('签到', '签到'), btn('我的积分',
                '我的积分')]])
    stat = await FunFishStat.add_bait(user_id, bot_id, group_id, count, today, daily_bait)
    return panel('\n'.join(['## 🪱 买了鱼饵', '', f'> 数量：**+{count}**\u3000现有 **{stat.bait}** 个',
        f"> 花费：**{price}** {('功德' if currency == 'merit' else '积分')}"]), [[btn('抛竿', '抛竿'), btn('仓库',
        '仓库')], [btn('回首页', '首页')]])

async def _consume_best_ticket(user_id: str, bot_id: str, group_id: str) -> Optional[ChestTier]:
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
    if used_plus:
        return f'**高级饵**（×{BAIT_TIERS[1].boost:g}）'
    return '普通饵'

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
    target: int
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

def _user_key(bot_id: str, user_id: str) -> str:
    return f'{bot_id}:{user_id}'

def _round_of(user_id: str, bot_id: str) -> Optional[Round]:
    sid = USER_INDEX.get(_user_key(bot_id, user_id))
    round_ = ROUNDS.get(sid) if sid else None
    if round_ is None:
        return None
    if time.monotonic() - round_.created > round_.delay + round_.window + 60:
        _drop(round_)
        return None
    return round_

def _drop(round_: Round) -> None:
    round_.done = True
    ROUNDS.pop(round_.sid, None)
    key = _user_key(round_.bot_id, round_.user_id)
    if USER_INDEX.get(key) == round_.sid:
        USER_INDEX.pop(key, None)
    current = asyncio.current_task()
    for task in round_.tasks:
        if task is not current and (not task.done()):
            task.cancel()
    _remember_done(round_.sid)

def _finish(round_: Round) -> None:
    _drop(round_)
    if round_.recallable:
        TASKS.schedule(_recall_later(round_))

def _window() -> int:
    return max(5, cfg_int('fish_bite_window'))

def _delay() -> float:
    low = max(0, cfg_int('fish_bite_delay_min'))
    high = max(low, cfg_int('fish_bite_delay_max'))
    return random.uniform(low, high)

def _grid_rows(round_: Round) -> List[List]:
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

def _at_head_msgs(user_id: str, group_chat: bool) -> List[Message]:
    if not group_chat or not user_id:
        return []
    return at_head(user_id, is_rich())

async def _recall(round_: Round) -> None:
    bot = round_.bot
    if bot is None:
        return
    ids: List[MsgId] = list(round_.message_ids)
    if not ids and round_.sent_wall > 0:
        try:
            from gsuid_core.message_history.cache import CoreMessageCache
            rows = await CoreMessageCache.select_recent(bot.session_id, 12)
            ids = [row.msg_id for row in rows if row.role != 'user' and row.msg_id and (row.timestamp >= round_
                .sent_wall - 0.5) and (round_.sid in (row.segments or ''))]
        except Exception as exc:
            logger.debug(f'[FunUID] 钓鱼撤回兜底查询失败: {exc}')
    if not ids:
        logger.warning('[FunUID] 钓鱼结算撤回跳过：适配器未返回消息 id 且出站历史无记录')
        return
    round_.message_ids.clear()
    await recall(bot, ids, '钓鱼')

async def _recall_later(round_: Round) -> None:
    await asyncio.sleep(_RECALL_DELAY)
    await _recall(round_)

async def _fragment_tip(round_: Round) -> str:
    from .hub import maybe_drop_fragment
    return await maybe_drop_fragment(round_.user_id, round_.bot_id, round_.group_id)
_MISS_REASON: Dict[str, str] = {'wrong': f'点错了：{SPLASH} 是水花，{HOOK} 才是鱼竿。',
    'timeout': '没来得及点，鱼跑了。', 'nobite': '', 'empty': '这个钓点好像没有鱼……换个钓点看看。'}

async def _settle_miss(round_: Round, reason: str) -> Tuple[Optional[bytes], List[Message]]:
    user_id, bot_id, group_id = (round_.user_id, round_.bot_id, round_.group_id)
    stat = await FunFishStat.get_or_create(user_id, bot_id, group_id)
    merit_row = await FunMerit.get_merit(user_id, bot_id, group_id)
    dex_owned = len(await FunFishRecord.get_dex(user_id, bot_id, group_id))
    lines = ['## 🎣 空军', '', f'> {random.choice(MISS_LINES)}']
    if reason == 'timeout' and (not round_.rich):
        reason_line = '没来得及收竿，鱼跑了。'
    else:
        reason_line = _MISS_REASON.get(reason, '')
    if reason_line:
        lines.append(f'> {reason_line}')
    lines.extend(['', hr(), f'今日第 **{stat.today_casts}** 竿\u3000图鉴 **{dex_owned} / {TOTAL_FISH}**',
        f'鱼饵 {_bait_label(round_.used_plus_bait)}\u3000鱼竿 '
        f'{_rod_label(round_.rod, round_.rod_left, round_.rod_broken)}', f'功德 **{num(_merit_of(merit_row))}**'])
    if round_.rod_broken and round_.rod is not None:
        lines.extend(['', f"💔 **{round_.rod.name}鱼竿耐久耗尽，断了。** 去 `{cmd_text('商店 鱼竿')}` 换一根。"])
    lines.extend(achievement_lines(await check_achievements(user_id, bot_id, group_id)))
    fragment = await _fragment_tip(round_)
    if fragment:
        lines.append(fragment)
    at, at_msgs = at_panel_head(user_id, round_.group_chat)
    messages = at_msgs + panel(f'{at}' + '\n'.join(lines), [[btn('再钓一次', '钓鱼'), btn('钓点', '钓点'), btn('图鉴',
        '图鉴')]])
    return (None, messages)

async def _settle_catch(round_: Round) -> Tuple[Optional[bytes], List[Message]]:
    user_id, bot_id, group_id = (round_.user_id, round_.bot_id, round_.group_id)
    today = today_key()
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
    fish = roll_fish(round_.water, boost)
    if fish is None:
        return await _settle_miss(round_, 'empty')
    record = await FunFishRecord.add_catch(user_id, bot_id, group_id, fish.id)
    is_new = record.count == 1
    gain = cast_merit(fish.rarity, merit_multiplier(), cfg_int('fish_merit'))
    merit_cap = cfg_int('fish_merit_daily_cap')
    capped = False
    if merit_cap > 0:
        cap_key = (user_id, bot_id, today)
        got = _FISH_MERIT_TODAY.get(cap_key, 0)
        if got + gain > merit_cap:
            gain = max(0, merit_cap - got)
            capped = True
        _FISH_MERIT_TODAY[cap_key] = got + gain
        if len(_FISH_MERIT_TODAY) > 5000:
            for stale_key in [k for k in _FISH_MERIT_TODAY if k[2] != today]:
                _FISH_MERIT_TODAY.pop(stale_key, None)
    merit_row = await FunMerit.add_merit(user_id, bot_id, group_id, gain, today, nickname=round_.nickname)
    owned = len(await FunFishRecord.get_dex(user_id, bot_id, group_id))
    stat = await FunFishStat.get_or_create(user_id, bot_id, group_id)
    rarity = rarity_of(fish.rarity)
    unit = SELL_PRICE.get(fish.rarity, 1)
    lines = [f'在「{WATERS[round_.water].name}」钓到了一条 **{fish.emoji} {fish.name}**！',
        f'品质 {rarity.label} {rarity.stars} · 价值 {num(unit)}', fish.desc, f"已收进{inline_md('背包', '背包')}。", '',
        f'> {_cast_flavor(fish.rarity)}', '', f'今日第 **{stat.today_casts}** 竿\u3000图鉴 **{owned} / {TOTAL_FISH}**',
        f'功德 **+{gain}**\u3000当前 **{num(merit_row.merit)}**']
    if capped:
        lines.append(f'🪷 今日钓鱼功德已到上限 **{merit_cap}**。')
    if used_ticket is not None:
        lines.append(f'🎫 用掉一张 **{used_ticket.name}抛竿券**（稀有率 ×{used_ticket.ticket_boost:g}）')
    if used_charm:
        lines.append(f'🎏 **渔汛符**生效：这竿稀有率再 ×{CHARM_RARE_BOOST:g}')
    if boost > 1:
        lines.append(f'🎯 这一竿稀有率合计 **×{boost:g}**')
    if round_.rod_broken and round_.rod is not None:
        lines.append(f"💔 **{round_.rod.name}鱼竿耐久耗尽，断了。** 去 `{cmd_text('商店 鱼竿')}` 换一根。")
    lines.append('📖 **第一次钓到，已记入图鉴**' if is_new else f'这条你已经钓过 **{record.count}** 次了')
    lines.extend(achievement_lines(await check_achievements(user_id, bot_id, group_id)))
    fragment = await _fragment_tip(round_)
    if fragment:
        lines.append(fragment)
    logger.info(f'[FunUID] {user_id} 在 {round_.water} 钓到 {fish.name}({fish.rarity})')
    messages = _at_head_msgs(user_id, round_.group_chat) + panel('\n'.join(lines), [[btn('再钓一次', '钓鱼'), btn(
        '钓点', '钓点'), btn('图鉴', '图鉴')]])
    picture_data = await asyncio.to_thread(_strip_png, fish.id)
    return (picture_data, messages)

async def start(bot: Optional[Bot], user_id: str, nickname: str, bot_id: str, group_id: str, group_chat: bool=True,
    force_ticket: bool=False, force_charm: bool=False) -> List[Message]:
    if not cfg_bool('fish_enable'):
        return tip('钓鱼功能未开启。', [[btn('娱乐菜单', '娱乐菜单'), btn('回首页', '首页')]])
    if force_charm and await FunItem.get_count(user_id, bot_id, group_id, 'charm_rare') <= 0:
        return tip(f"🎏 你手上没有渔汛符，用不了这一竿。`{cmd_text('商店 道具')}` 里 250 积分一张。", [[btn('商店 道具',
            '商店 道具'), btn('钓鱼', '钓鱼')]])
    if _round_of(user_id, bot_id) is not None:
        return tip('你这一竿还在水里，等它结束再抛。', [[btn('看钓点', '钓点'), btn('背包', '背包')]])
    cooldown_key = f'{bot_id}:{user_id}'
    now = time.monotonic()
    cooldown = 0 if master_exempt() else max(0, cfg_int('fish_cooldown'))
    last_cast = _CAST_LAST.get(cooldown_key)
    left = cooldown - (now - last_cast) if last_cast is not None else 0
    if left > 0:
        return tip(f'⏳ 抛竿冷却中，还要等 {int(left) + 1} 秒。', [[btn('看钓点', '钓点'), btn('背包', '背包')], [btn(
            '回首页', '首页')]])
    stat = await FunFishStat.get_or_create(user_id, bot_id, group_id)
    today = today_key()
    cap = cfg_int('fish_daily_cap')
    daily_bait = _daily_bait()
    if cap > 0 and stat.today_date == today and (stat.today_casts >= cap):
        return tip(f'今天已经钓了 {cap} 竿，鱼也要休息。', [[btn('看图鉴', '图鉴'), btn('回首页', '首页')]])
    water = stat.water if stat.water in WATERS else 'pond'
    unlocked = await unlocked_waters(user_id, bot_id, group_id)
    if not is_water_unlocked(water, unlocked):
        return tip(f"{WATERS[water].name} 还没解锁：`{cmd_text('解锁钓点')} {WATERS[water].name.split(' ')[-1]}"
            f"` 花 {WATERS[water].unlock_merit} 功德或积分买断。", [[btn('换钓点', '钓点'), btn('敲木鱼攒功德', '木鱼')]
            ])
    last_cast = _CAST_LAST.get(cooldown_key)
    left = cooldown - (time.monotonic() - last_cast) if last_cast is not None else 0
    if left > 0:
        return tip(f'⏳ 抛竿冷却中，还要等 {int(left) + 1} 秒。', [[btn('看钓点', '钓点'), btn('背包', '背包')]])
    if _round_of(user_id, bot_id) is not None:
        return tip('你这一竿还在水里，等它结束再抛。', [[btn('看钓点', '钓点'), btn('背包', '背包')]])
    _CAST_LAST[cooldown_key] = time.monotonic()
    if len(_CAST_LAST) > 3000:
        for stale_key, stamp in list(_CAST_LAST.items()):
            if now - stamp > 120:
                _CAST_LAST.pop(stale_key, None)
    used_plus_bait = False
    if cfg_bool('fish_plus_bait_auto'):
        _left_plus, used_plus_bait = await FunItem.spend(user_id, bot_id, group_id, 'bait_plus', 1)
    if used_plus_bait:
        stat = await FunFishStat.ensure_daily_bait(user_id, bot_id, group_id, today, daily_bait)
    else:
        stat, has_bait = await FunFishStat.consume_bait(user_id, bot_id, group_id, today, daily_bait)
        if not has_bait:
            _CAST_LAST.pop(cooldown_key, None)
            return tip(f"🎣 鱼饵用完了（每天送 {daily_bait} 个）。\n发 `{cmd_text('买鱼饵')}` 用积分买，高级饵在 `"
                f"{cmd_text('商店 材料')}`。", [[btn('买鱼饵', '买鱼饵'), btn('商店 材料', '商店 材料')]])
    rod, rod_left = await _take_rod(user_id, bot_id, group_id)
    rod_broken = rod is not None and rod_left <= 0
    await FunFishStat.consume_cast(user_id, bot_id, group_id, today)
    miss_chance = max(0.0, min(0.9, cfg_float('fish_miss_chance')))
    bite = not (miss_chance > 0 and random.random() < miss_chance)
    round_ = Round(sid=secrets.token_hex(4), user_id=user_id, nickname=nickname, bot_id=bot_id, group_id=group_id,
        group_chat=group_chat, water=water, nonce=secrets.token_hex(4), delay=_delay(), target=secrets.SystemRandom()
        .randrange(SLOTS), bite=bite, used_plus_bait=used_plus_bait, rod=rod, rod_left=rod_left, rod_broken=rod_broken,
        force_ticket=force_ticket, force_charm=force_charm, window=_window(), rich=is_rich(bot_id), bot=bot)
    at, at_msgs = at_panel_head(user_id, group_chat)
    announcement = at_msgs + [text_msg(f'{at}🎣 抛竿～ 钓点是「{WATERS[water].name}」，等鱼上钩吧！')]
    if bot is None:
        return announcement
    ROUNDS[round_.sid] = round_
    USER_INDEX[_user_key(bot_id, user_id)] = round_.sid
    round_.sent_wall = time.time()
    try:
        await bot.send(announcement)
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
        _drop(target)
        image, messages = await _settle_miss(target, 'nobite')
        await bot.send(with_image(image, messages))
        return
    target.sending = True
    at, at_msgs = at_panel_head(target.user_id, target.group_chat)
    target.appear_at = time.monotonic()
    try:
        if target.rich:
            ids = await bot.send(at_msgs + panel(f'{at}🐟 上钩了！{target.window} 秒内点 {HOOK}！', _grid_rows(target)),
                wait_recall=True)
        else:
            target.recallable = False
            ids = await bot.send(at_msgs + [text_msg(
                f"{at}🐟 上钩了！{target.window} 秒内再发一次 `{cmd_text('钓鱼')}` 收竿！")])
    except Exception as exc:
        logger.warning(f'[FunUID] 钓鱼咬钩提示发送失败: {exc}')
        target.sending = False
        target.reveal_event.set()
        _drop(target)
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
    image, messages = await _settle_miss(round_, 'timeout')
    await bot.send(with_image(image, messages))

async def click(sid: str, nonce: str, index: int, user_id: str, bot_id: str, group_chat: bool=True) -> Tuple[Optional[
    bytes], List[Message]]:
    round_ = ROUNDS.get(sid)
    if round_ is None or round_.done:
        if _recently_done(sid):
            return (None, [])
        at, at_msgs = at_panel_head(user_id, group_chat)
        return (None, at_msgs + panel(f"{at}这竿已经结束了，发 `{cmd_text('钓鱼')}` 再来一竿。", [[btn('再钓一次',
            '钓鱼'), btn('背包', '背包')]]))
    if not secrets.compare_digest(round_.nonce, nonce):
        return (None, [])
    at, at_msgs = at_panel_head(user_id, group_chat)
    if group_chat and round_.user_id != user_id:
        return (None, at_msgs + panel(f'{at}⚠️ 这不是你的鱼竿，你不能替他点。', [[btn('再钓一次', '钓鱼')]]))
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

async def hook_text(user_id: str, bot_id: str) -> Optional[Tuple[Optional[bytes], List[Message]]]:
    round_ = _round_of(user_id, bot_id)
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
    picture = sprite_strip(fish_id, max_width=240)
    if picture is None:
        return None
    buffer = io.BytesIO()
    picture.save(buffer, format='PNG')
    return buffer.getvalue()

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
    stock = await FunFishRecord.warehouse(user_id, bot_id, group_id)
    if not stock:
        return panel(f"## 🎒 背包\n\n> 背包是空的，先去钓几竿。\n\n> 钓到的东西都先进背包，`{cmd_text('出售 <名字>')}"
            f"` 能换积分。", [[btn('钓鱼', '钓鱼'), btn('图鉴', '图鉴')]])
    entries = []
    total_value = 0
    for fish_id, count in stock.items():
        fish = FISH_BY_ID.get(fish_id)
        if fish is None:
            continue
        unit = SELL_PRICE.get(fish.rarity, 1)
        total_value += unit * count
        entries.append((fish, count, unit))
    entries.sort(key=lambda item: (-item[2], item[0].name))
    limit = max(1, cfg_int('fish_bag_lines'))
    shown = entries[:limit]
    lines = ['## 🎒 背包', '', f'> 可出售总价值 **{num(total_value)}** 积分', '']
    current = ''
    for fish, count, unit in shown:
        if fish.rarity != current:
            current = fish.rarity
            rarity = rarity_of(current)
            lines.append(f'**{rarity.label} {rarity.stars}**')
        lines.append(f"{inline_md(fish.name, f'出售 {fish.name}')}\u3000×{count}\u3000单价 {num(unit)}")
    if len(entries) > len(shown):
        lines.extend(['',
            f"> 还有 **{len(entries) - len(shown)}** 种没列出来（先列值钱的），发 `{cmd_text('出售 <名字>')}"
            f"` 卖指定的。"])
    lines.extend(['', f"点名字卖一条；`{cmd_text('出售 <名字> [数量]')}` 卖指定数量；`{cmd_text('出售 全部')}"
        f"` 一键清仓。"])
    return panel('\n'.join(lines), [[btn('全部出售', '出售 全部'), btn('钓鱼', '钓鱼'), btn('图鉴', '图鉴')], [btn(
        '鱼竿', '鱼竿'), btn('回首页', '首页')]])

def parse_sell(raw: str) -> Tuple[str, int]:
    tokens = str(raw or '').split()
    amount = 1
    if len(tokens) > 1 and tokens[-1].isdigit():
        amount = int(tokens[-1])
        tokens = tokens[:-1]
    elif len(tokens) > 1 and tokens[0].isdigit():
        amount = int(tokens[0])
        tokens = tokens[1:]
    keyword = ' '.join(tokens).strip()
    if keyword.isdigit():
        keyword = ''
    return (keyword, max(1, amount))

async def sell_items(user_id: str, bot_id: str, group_id: str, keyword: str, amount: int=1) -> List[Message]:
    if not cfg_bool('fish_enable'):
        return tip('钓鱼功能未开启。', [[btn('娱乐菜单', '娱乐菜单'), btn('回首页', '首页')]])
    stock = await FunFishRecord.warehouse(user_id, bot_id, group_id)
    if not stock:
        return tip('背包是空的，先去钓几竿。', [[btn('钓鱼', '钓鱼')]])
    keyword = keyword.strip()
    if not keyword:
        return tip(f"要卖什么？`{cmd_text('出售 <名字> [数量]')}` 卖指定物品，`{cmd_text('出售 全部')}` 一键清仓。", [[
            btn('背包', '背包'), btn('全部出售', '出售 全部')], [btn('钓鱼', '钓鱼')]])
    targets: List[str] = []
    if keyword in ('全部', 'all'):
        targets = list(stock)
        amount = 10 ** 9
    else:
        exact = [fish_id for fish_id in stock if (fish := FISH_BY_ID.get(fish_id)) is not None and keyword in (fish
            .name, fish.id)]
        if exact:
            targets = exact
        else:
            fuzzy = [fish_id for fish_id in stock if (fish := FISH_BY_ID.get(fish_id)) is not None and keyword in fish
                .name]
            if not fuzzy:
                return tip(f"背包里没有「{keyword}」。发 `{cmd_text('背包')}` 看看有什么。", [[btn('背包', '背包'), btn(
                    '钓鱼', '钓鱼')]])
            if len(fuzzy) > 1:
                names = '、'.join((FISH_BY_ID[fid].name for fid in fuzzy))
                return tip(f'「{keyword}」对应不止一种鱼：**{names}**。把名字写全再卖，免得卖错。', [[btn('背包', '背包'
                    )]])
            targets = fuzzy
    total_gain = 0
    total_sold = 0
    for fish_id in targets:
        fish = FISH_BY_ID.get(fish_id)
        if fish is None:
            continue
        sold, ok = await FunFishRecord.sell(user_id, bot_id, group_id, fish_id, amount)
        if not ok:
            continue
        total_sold += sold
        total_gain += SELL_PRICE.get(fish.rarity, 1) * sold
    if total_sold == 0:
        return tip('没卖出去，背包里没有可卖的存量。', [[btn('背包', '背包')]])
    _gain, total_points = await award_points(user_id, bot_id, group_id, total_gain)
    return panel('\n'.join(['## 💰 出售完成', '', f'> 卖出 **{total_sold}** 件，获得 **+{total_gain}** 积分',
        f'> 当前积分 **{num(total_points)}**']), [[btn('背包', '背包'), btn('钓鱼', '钓鱼')], [btn('回首页', '首页')]])

async def water_list(user_id: str, bot_id: str, group_id: str) -> List[Message]:
    if not cfg_bool('fish_enable'):
        return tip('钓鱼功能未开启。', [[btn('娱乐菜单', '娱乐菜单'), btn('回首页', '首页')]])
    merit_row = await FunMerit.get_merit(user_id, bot_id, group_id)
    unlocked = await unlocked_waters(user_id, bot_id, group_id)
    dex = await FunFishRecord.get_dex(user_id, bot_id, group_id)
    owned_map: Dict[str, int] = {row.fish_id: row.count for row in dex}
    rows: List[Sequence[str]] = []
    for key, water in WATERS.items():
        owned = sum((1 for fish in pool_of(key) if owned_map.get(fish.id, 0) > 0))
        if is_water_unlocked(key, unlocked):
            status = dex_summary(key, owned)
        else:
            status = f'🔒 {num(water.unlock_merit)}（功德或积分）'
        rows.append([water.name, status, water.desc])
    content = '\n'.join(['## 🗺️ 选择钓点', '', md_table(['钓点', '进度', '说明'], rows, ['left', 'center', 'left']), '',
        f'> 当前功德 **{num(_merit_of(merit_row))}**'])
    water_buttons = []
    for key, water in WATERS.items():
        if key == 'pond' or is_water_unlocked(key, unlocked):
            continue
        short = water.name.split(' ')[-1]
        water_buttons.append([btn(f'解锁{short} {water.unlock_merit}', f'解锁钓点 {short}')])
    return panel(content, [[btn('池塘', '切池塘'), btn('河湾', '切河湾'), btn('月牙湖', '切月牙湖')], [btn('外海',
        '切外海'), btn('温泉', '切温泉'), btn('雾泽', '切雾泽'), btn('深渊', '切深渊')], *water_buttons[:2], [btn(
        '回首页', '首页')]])

async def switch_water(user_id: str, bot_id: str, group_id: str, water_key: str) -> List[Message]:
    if not cfg_bool('fish_enable'):
        return tip('钓鱼功能未开启。', [[btn('娱乐菜单', '娱乐菜单'), btn('回首页', '首页')]])
    if water_key not in WATERS:
        await FunFishStat.set_water(user_id, bot_id, group_id, 'pond')
        return tip('已回到村口池塘。', [[btn('抛竿', '抛竿'), btn('钓点', '钓点')]])
    unlocked = await unlocked_waters(user_id, bot_id, group_id)
    if not is_water_unlocked(water_key, unlocked):
        short = WATERS[water_key].name.split(' ')[-1]
        return tip(f'{WATERS[water_key].name} 还没解锁：花 {WATERS[water_key].unlock_merit} 功德或积分买断。', [[btn(
            f'解锁{short}', f'解锁钓点 {short}'), btn('换钓点', '钓点')]])
    await FunFishStat.set_water(user_id, bot_id, group_id, water_key)
    return tip(f'已切换到 {WATERS[water_key].name}。', [[btn('抛竿', '抛竿'), btn('钓点', '钓点')]])

async def unlock_water(user_id: str, bot_id: str, group_id: str, water_key: str, currency: str='merit') -> List[Message
    ]:
    water = WATERS.get(water_key)
    if water is None:
        return tip('没有这个钓点。', [[btn('看钓点', '钓点'), btn('回首页', '首页')]])
    unlocked = await unlocked_waters(user_id, bot_id, group_id)
    if is_water_unlocked(water_key, unlocked):
        return tip(f'{water.name} 已经解锁了。', [[btn('切过去', f'切{water.key}'), btn('看钓点', '钓点')]])
    price = max(0, water.unlock_merit)
    if currency == 'merit':
        spent = await FunMerit.spend_merit(user_id, bot_id, group_id, price)
        if spent < price:
            row = await FunMerit.get_merit(user_id, bot_id, group_id)
            have = _merit_of(row)
            return tip(f'功德不够：{water.name} 要 {num(price)} 功德（你有 {num(have)}）。', [[btn('敲木鱼', '木鱼'),
                btn('换积分付', f"解锁钓点 {water.name.split(' ')[-1]} 积分")]])
    else:
        point_row = await FunPoint.get_points(user_id, bot_id, group_id)
        have = point_row.score if point_row is not None else 0
        if have < price:
            return tip(f'积分不够：{water.name} 要 {num(price)} 积分（你有 {num(have)}）。', [[btn('我的积分',
                '我的积分'), btn('换功德付', f"解锁钓点 {water.name.split(' ')[-1]}")]])
        spent = await FunPoint.spend_points(user_id, bot_id, group_id, price)
        if spent < price:
            await FunPoint.refund_points(user_id, bot_id, group_id, spent)
            return tip(f'积分不够：{water.name} 要 {num(price)} 积分。', [[btn('我的积分', '我的积分')]])
    await FunItem.add(user_id, bot_id, group_id, water_item(water_key), 1)
    await FunFishStat.set_water(user_id, bot_id, group_id, water_key)
    unit = '功德' if currency == 'merit' else '积分'
    logger.info(f'[FunUID] {user_id} 解锁钓点 {water.name}（{price} {unit}）')
    return panel('\n'.join([f'## 🗺️ 解锁了 {water.name}', '', f'> {water.desc}', '',
        f'花费：**{num(price)}** {unit}（一次买断，永久有效）', '',
        f"> 已经切到 {water.name}，直接 `{cmd_text('抛竿')}` 就行。"]), [[btn('抛竿', '抛竿'), btn('图鉴',
        f"图鉴 {water.name.split(' ')[-1]}")], [btn('钓点', '钓点'), btn('回首页', '首页')]])

async def dex_overview(user_id: str, bot_id: str, group_id: str) -> List[Message]:
    if not cfg_bool('fish_enable'):
        return tip('钓鱼功能未开启。', [[btn('娱乐菜单', '娱乐菜单'), btn('回首页', '首页')]])
    dex = await FunFishRecord.get_dex(user_id, bot_id, group_id)
    owned_ids = {row.fish_id for row in dex if row.count > 0}
    unlocked = await unlocked_waters(user_id, bot_id, group_id)
    water_rows: List[Row] = []
    for key, water in WATERS.items():
        pool = pool_of(key)
        owned = sum((1 for fish in pool if fish.id in owned_ids))
        status = '已解锁' if is_water_unlocked(key, unlocked) else f'🔒 {num(water.unlock_merit)}'
        water_rows.append((None, [water.name, f'{owned} / {len(pool)}', status]))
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
    caption = f'> 总收集 **{len(owned_ids)} / {TOTAL_FISH}**\u3000点水域名看分段图鉴'
    buttons = [[btn('池塘', '图鉴 池塘'), btn('河湾', '图鉴 河湾'), btn('月牙湖', '图鉴 月牙湖')], [btn('外海',
        '图鉴 外海'), btn('温泉', '图鉴 温泉'), btn('雾泽', '图鉴 雾泽'), btn('深渊', '图鉴 深渊')], [btn('抛竿', '抛竿'
        ), btn('回首页', '首页')]]
    if image is None:
        return panel(caption, buttons)
    return with_image(image, panel(caption, buttons))

async def dex_of_water(user_id: str, bot_id: str, group_id: str, water_key: str, rarity_key: str='all') -> List[Message
    ]:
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
        title = f'{WATERS[water_key].name} · {suffix}'
    else:
        picked = entries
        groups = group_by_rarity(entries)
        title = WATERS[water_key].name
    shown_owned = sum((1 for _fish, unlocked, _count in picked if unlocked))
    image = await dex_card(title, f'收集 {shown_owned} / {len(picked)}\u3000按稀有度分段', groups)
    encoded = base64.b64encode(image).decode()
    caption = f'> 收集 **{shown_owned} / {len(picked)}**\u3000黑色轮廓是还没钓到的'
    short = WATERS[water_key].name.split(' ')[-1]
    rarity_buttons = [[btn(label, f'图鉴 {short} {word}') for label, word in (('普通', '普通'), ('稀有', '稀有'), (
        '史诗', '史诗'))], [btn(label, f'图鉴 {short} {word}') for label, word in (('传说', '传说'), ('珍品', '珍品'), (
        '全部', '全部'))]]
    return [Message(type='image', data=f'base64://{encoded}'), *panel(caption, [*rarity_buttons, [btn('总览', '图鉴'),
        btn('抛竿', '抛竿'), btn('回首页', '首页')]])]

async def fish_panel(user_id: str, bot_id: str, group_id: str) -> List[Message]:
    if not cfg_bool('fish_enable'):
        return tip('钓鱼功能未开启。', [[btn('娱乐菜单', '娱乐菜单'), btn('回首页', '首页')]])
    stat = await FunFishStat.ensure_daily_bait(user_id, bot_id, group_id, today_key(), _daily_bait())
    merit_row = await FunMerit.get_merit(user_id, bot_id, group_id)
    dex = await FunFishRecord.get_dex(user_id, bot_id, group_id)
    inventory = await _inventory(user_id, bot_id, group_id)
    water = stat.water if stat.water in WATERS else 'pond'
    owned = sum((1 for row in dex if row.count > 0))
    rare_now = multiplier_of('rare')
    gain_now = merit_multiplier()
    if rare_now > 1:
        advice = '抛竿——稀有率正被放大'
    elif gain_now > 1:
        advice = '抛竿/敲木鱼——功德加成生效'
    else:
        advice = '加成很平，正好清清鱼饵'
    content = '\n'.join(['## 🎣 钓鱼', '', md_table(['项目', '数值'], [['功德', f'**{num(_merit_of(merit_row))}**'], [
        '图鉴', f'**{owned} / {TOTAL_FISH}**'], ['累计抛竿', f'{num(stat.total_casts)} 竿'], ['当前钓点', WATERS[water]
        .name], ['鱼饵', f'**{stat.bait}** 个（每天送 {_daily_bait()} 个）'], ['抛竿券', _ticket_summary(inventory)], [
        '渔汛符', f"**{inventory.get('charm_rare', 0)}** 张（`{cmd_text('用符')}` 用）" if inventory.get('charm_rare')
        else '无']], ['left', 'right']), '', f'> 世界事件：稀有率 ×{rare_now:g}\u3000功德 ×{gain_now:g}',
        f'> 现在最划算：{advice}', hr(), f'> {event_line()}'])
    return panel(content, [[btn('抛竿', '抛竿'), btn('图鉴', '图鉴'), btn('换钓点', '钓点')], [btn('鱼竿', '鱼竿'), btn(
        '用券', '用券'), btn('用符', '用符')], [btn('买鱼饵', '买鱼饵'), btn('仓库', '仓库'), btn('商店', '商店')], [
        btn('钥匙', '钥匙'), btn('成就', '成就'), btn('回首页', '首页')]])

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
    lines = ['## 🗝️ 钥匙与宝箱', '', f'碎片\u3000**{bar}**\u3000{pieces} / {need}（{need} 片 = 1 把普通钥匙）', '',
        md_table(['钥匙', '数量'], key_rows, ['left', 'right']), '']
    if ticket_rows:
        lines.extend([md_table(['抛竿券', '数量'], ticket_rows, ['left', 'right']), ''])
    if box.last_drop != today:
        lines.append('> 今天还有一片碎片没领 —— 去抛一竿，或者敲几下木鱼。')
    lines.append(f'> 累计开箱 **{num(box.opens)}** 次')
    lines.extend(['', f"**合成**：`{cmd_text('合成钥匙 普通')}`",
        f"**购买**：`{cmd_text('买钥匙 传说 2')}`（积分）/ `{cmd_text('买钥匙 传说 2 功德')}`"])
    rows = [[btn('开宝箱', '开宝箱'), btn('合成钥匙', '合成钥匙')], [btn('买钥匙', '买钥匙'), btn('抛一竿', '抛竿')], [
        btn('回首页', '首页')]]
    return panel('\n'.join(lines), rows)
