import asyncio

from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event, Message as Message

from ..utils.hub import maybe_drop_fragment
from ..utils.msg import btn, tip, append_text
from ..funuid_config import cfg_int, cfg_bool
from ..utils.cooldown import master_exempt
from ..utils.woodfish import knock, incense, rank_view, woodfish_panel, rank_global_view
from ..utils.botfilter import FunSV
from ..utils.rank_card import send_rank
from ..utils.event_fields import gid, group_name, sender_name

sv_woodfish: SV = FunSV('FunUID 木鱼', pm=6, priority=5)
sv_woodfish_rank: SV = FunSV('FunUID 功德榜', pm=6, priority=5)
_LAST: dict[str, float] = {}
_INCENSE_LOCKS: dict[tuple[str, str], asyncio.Lock] = {}
def _incense_lock(user_id: str, bot_id: str) -> asyncio.Lock:
    key = (user_id, bot_id)
    lock = _INCENSE_LOCKS.get(key)
    if lock is None:
        if len(_INCENSE_LOCKS) > 1000:
            for stale_key, stale_lock in list(_INCENSE_LOCKS.items()):
                if not stale_lock.locked():
                    _INCENSE_LOCKS.pop(stale_key, None)
        lock = _INCENSE_LOCKS[key] = asyncio.Lock()
    return lock
def _left_seconds(user_key: str, seconds: float) -> float:
    import time
    if master_exempt():
        return 0.0
    now = time.monotonic()
    last = _LAST.get(user_key, 0.0)
    return max(0.0, seconds - (now - last))
def _mark(user_key: str) -> None:
    import time
    now = time.monotonic()
    _LAST[user_key] = now
    if len(_LAST) > 3000:
        for key, value in list(_LAST.items()):
            if now - value > 120:
                del _LAST[key]
def _cooled(user_key: str, seconds: float) -> bool:
    import time
    if master_exempt():
        return False
    now = time.monotonic()
    last = _LAST.get(user_key, 0.0)
    if now - last < seconds:
        return True
    _LAST[user_key] = now
    if len(_LAST) > 3000:
        for key, value in list(_LAST.items()):
            if now - value > 120:
                del _LAST[key]
    return False
@sv_woodfish.on_fullmatch(('木鱼', '电子木鱼', '功德'))
async def woodfish_main(bot: Bot, ev: Event) -> None:
    await bot.send(await woodfish_panel(str(ev.user_id), str(ev.bot_id), gid(ev)))
@sv_woodfish.on_fullmatch(('敲', '敲一下'))
async def woodfish_knock(bot: Bot, ev: Event) -> None:
    user_id = str(ev.user_id)
    bot_id = str(ev.bot_id)
    group_id = gid(ev)
    if not cfg_bool('woodfish_enable'):
        await bot.send(tip('木鱼功能未开启。', [[btn('娱乐菜单', '娱乐菜单'), btn('回首页', '首页')]]))
        return
    combo_left = _left_seconds(f'{bot_id}:{user_id}:woodfish_combo', cfg_int('woodfish_combo_cooldown'))
    if combo_left > 0:
        await bot.send(tip(f'⏳ 刚连敲过，木鱼要歇 {int(combo_left) + 1} 秒。', [[btn('功德榜', '功德榜'), btn('去钓鱼',
            '抛竿')]]))
        return
    cooldown = cfg_int('woodfish_cooldown')
    left = _left_seconds(f'{bot_id}:{user_id}:woodfish', cooldown)
    if left > 0:
        await bot.send(tip(f'⏳ 木鱼冷却中，还要等 {int(left) + 1} 秒。', [[btn('功德榜', '功德榜'), btn('回首页',
            '首页')]]))
        return
    _mark(f'{bot_id}:{user_id}:woodfish')
    result = await knock(user_id, bot_id, group_id, 1, sender_name(ev))
    frag_tip = await maybe_drop_fragment(user_id, bot_id, group_id) if result.succeeded else ''
    await bot.send(append_text(result.messages, frag_tip))
@sv_woodfish.on_fullmatch(('连敲十下', '连敲'))
async def woodfish_combo(bot: Bot, ev: Event) -> None:
    user_id = str(ev.user_id)
    bot_id = str(ev.bot_id)
    if not cfg_bool('woodfish_enable'):
        await bot.send(tip('木鱼功能未开启。', [[btn('娱乐菜单', '娱乐菜单'), btn('回首页', '首页')]]))
        return
    combo_left = _left_seconds(f'{bot_id}:{user_id}:woodfish_combo', cfg_int('woodfish_combo_cooldown'))
    if combo_left > 0:
        await bot.send(tip(f'⏳ 刚连敲过，木鱼要歇 {int(combo_left) + 1} 秒。', [[btn('功德榜', '功德榜'), btn('去钓鱼',
            '抛竿')]]))
        return
    cooldown = cfg_int('woodfish_cooldown')
    left = _left_seconds(f'{bot_id}:{user_id}:woodfish', cooldown)
    if left > 0:
        await bot.send(tip(f'⏳ 木鱼冷却中，还要等 {int(left) + 1} 秒。', [[btn('功德榜', '功德榜'), btn('回首页',
            '首页')]]))
        return
    _mark(f'{bot_id}:{user_id}:woodfish')
    _mark(f'{bot_id}:{user_id}:woodfish_combo')
    result = await knock(user_id, bot_id, gid(ev), cfg_int('woodfish_combo'), sender_name(ev))
    frag_tip = await maybe_drop_fragment(user_id, bot_id, gid(ev)) if result.succeeded else ''
    await bot.send(append_text(result.messages, frag_tip))
@sv_woodfish.on_command(('上香', '烧香'))
async def woodfish_incense(bot: Bot, ev: Event) -> None:
    if not cfg_bool('woodfish_enable'):
        await bot.send(tip('木鱼功能未开启。', [[btn('娱乐菜单', '娱乐菜单'), btn('回首页', '首页')]]))
        return
    user_id = str(ev.user_id)
    bot_id = str(ev.bot_id)
    cooldown = cfg_int('woodfish_incense_cooldown')
    async with _incense_lock(user_id, bot_id):
        left = _left_seconds(f'{bot_id}:{user_id}:incense', cooldown)
        if left > 0:
            messages = tip(f'⏳ 香炉还热着，{int(left) + 1} 秒后再上一炷。', [[btn('敲一下', '敲'), btn('商店', '商店'),
                btn('回首页', '首页')]])
        else:
            messages, burned = await incense(user_id, bot_id, gid(ev), sender_name(ev), str(ev.text or '').strip())
            if burned:
                _mark(f'{bot_id}:{user_id}:incense')
    await bot.send(messages)
@sv_woodfish_rank.on_fullmatch('功德榜')
async def woodfish_rank(bot: Bot, ev: Event) -> None:
    if not gid(ev):
        await send_rank(bot, await rank_global_view(str(ev.bot_id), str(ev.user_id)))
        return
    delivery = await rank_view(str(ev.user_id), str(ev.bot_id), gid(ev), group_label=group_name(ev))
    await send_rank(bot, delivery)
@sv_woodfish_rank.on_fullmatch(('功德全服榜', '功德总榜', '全服功德榜'), block=True)
async def woodfish_rank_global(bot: Bot, ev: Event) -> None:
    await send_rank(bot, await rank_global_view(str(ev.bot_id), str(ev.user_id)))
