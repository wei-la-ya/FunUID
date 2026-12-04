"""FunUID 电子木鱼命令。"""

import asyncio

from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event, Message as Message

from ..utils.hub import maybe_drop_fragment
from ..utils.msg import btn, tip, append_text
from ..funuid_config import cfg_int, cfg_bool
from ..utils.cooldown import master_exempt
from ..utils.woodfish import (
    knock,
    incense,
    rank_view,
    woodfish_panel,
    rank_global_view,
)
from ..utils.botfilter import FunSV
from ..utils.rank_card import send_rank
from ..utils.event_fields import gid, group_name, sender_name

sv_woodfish: SV = FunSV("FunUID 木鱼", pm=6, priority=5)
sv_woodfish_rank: SV = FunSV("FunUID 功德榜", pm=6, priority=5)

# 最后一次敲击时间（按 用户+动作 分开计时，避免互相封杀）
_LAST: dict[str, float] = {}

# 上香 per-user 锁：冷却在烧完之后才 mark，并发两炷香会同时绕过冷却检查。
# 锁内走「查冷却 → 烧香 → mark」完整流程；用完不清理，但要有界。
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
    """还剩多少秒冷却（0 表示可以敲）；主人无冷却。"""
    import time

    if master_exempt():
        return 0.0

    now = time.monotonic()
    last = _LAST.get(user_key, 0.0)
    return max(0.0, seconds - (now - last))


def _mark(user_key: str) -> None:
    """记录一次动作时间，并顺手清理过期条目。"""
    import time

    now = time.monotonic()
    _LAST[user_key] = now
    if len(_LAST) > 3000:
        for key, value in list(_LAST.items()):
            if now - value > 120:
                del _LAST[key]


def _cooled(user_key: str, seconds: float) -> bool:
    """返回 True 表示还在冷却中；主人无冷却。"""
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


@sv_woodfish.on_fullmatch(("木鱼", "电子木鱼", "功德"))
async def woodfish_main(bot: Bot, ev: Event) -> None:
    """木鱼主面板。

    必须 on_fullmatch：``#功德`` 若用 on_command，会吃掉 ``#功德榜``。
    """
    await bot.send(await woodfish_panel(str(ev.user_id), str(ev.bot_id), gid(ev)))


@sv_woodfish.on_fullmatch(("敲", "敲一下"))
async def woodfish_knock(bot: Bot, ev: Event) -> None:
    """敲一下 +1，并顺带判一次钥匙碎片。"""
    user_id = str(ev.user_id)
    bot_id = str(ev.bot_id)
    group_id = gid(ev)

    if not cfg_bool("woodfish_enable"):
        await bot.send(
            tip(
                "木鱼功能未开启。",
                [[btn("娱乐菜单", "娱乐菜单"), btn("回首页", "首页")]],
            )
        )
        return

    combo_left = _left_seconds(
        f"{user_id}:woodfish_combo", cfg_int("woodfish_combo_cooldown")
    )
    if combo_left > 0:
        await bot.send(
            tip(f"⏳ 刚连敲过，木鱼要歇 {int(combo_left) + 1} 秒。", [[btn("功德榜", "功德榜"), btn("去钓鱼", "抛竿")]])
        )
        return

    cooldown = cfg_int("woodfish_cooldown")
    left = _left_seconds(f"{user_id}:woodfish", cooldown)
    if left > 0:
        await bot.send(
            tip(f"⏳ 木鱼冷却中，还要等 {int(left) + 1} 秒。", [[btn("功德榜", "功德榜"), btn("回首页", "首页")]])
        )
        return
    _mark(f"{user_id}:woodfish")

    # sender_name 可能返回空串（私聊 / 适配器没给昵称），属正常情况
    result = await knock(user_id, bot_id, group_id, 1, sender_name(ev))
    frag_tip = await maybe_drop_fragment(user_id, bot_id, group_id) if result.succeeded else ""
    await bot.send(append_text(result.messages, frag_tip))


@sv_woodfish.on_fullmatch(("连敲十下", "连敲"))
async def woodfish_combo(bot: Bot, ev: Event) -> None:
    """一次加 combo 次。"""
    user_id = str(ev.user_id)
    if not cfg_bool("woodfish_enable"):
        await bot.send(
            tip(
                "木鱼功能未开启。",
                [[btn("娱乐菜单", "娱乐菜单"), btn("回首页", "首页")]],
            )
        )
        return

    # 连敲自己也要吃长冷却，否则「连敲十下」可以无限刷
    combo_left = _left_seconds(
        f"{user_id}:woodfish_combo", cfg_int("woodfish_combo_cooldown")
    )
    if combo_left > 0:
        await bot.send(
            tip(
                f"⏳ 刚连敲过，木鱼要歇 {int(combo_left) + 1} 秒。",
                [[btn("功德榜", "功德榜"), btn("去钓鱼", "抛竿")]],
            )
        )
        return

    cooldown = cfg_int("woodfish_cooldown")
    left = _left_seconds(f"{user_id}:woodfish", cooldown)
    if left > 0:
        await bot.send(
            tip(f"⏳ 木鱼冷却中，还要等 {int(left) + 1} 秒。", [[btn("功德榜", "功德榜"), btn("回首页", "首页")]])
        )
        return
    _mark(f"{user_id}:woodfish")
    # 连敲完直接进入长冷却：100 秒内不能再敲、也不能再连敲
    _mark(f"{user_id}:woodfish_combo")
    result = await knock(
        user_id,
        str(ev.bot_id),
        gid(ev),
        cfg_int("woodfish_combo"),
        sender_name(ev),
    )
    frag_tip = await maybe_drop_fragment(
        user_id, str(ev.bot_id), gid(ev)
    ) if result.succeeded else ""
    await bot.send(append_text(result.messages, frag_tip))


@sv_woodfish.on_command(("上香", "烧香"))
async def woodfish_incense(bot: Bot, ev: Event) -> None:
    """上香：消耗一支香（商店买的）换祝福。

    ``#上香`` 自动用最便宜的一支，``#上香 沉香`` 指定档位。
    只有**真的烧掉一支**才进冷却：没香/没指定档的提示不该占 30 秒。
    """
    if not cfg_bool("woodfish_enable"):
        await bot.send(
            tip(
                "木鱼功能未开启。",
                [[btn("娱乐菜单", "娱乐菜单"), btn("回首页", "首页")]],
            )
        )
        return

    user_id = str(ev.user_id)
    bot_id = str(ev.bot_id)
    cooldown = cfg_int("woodfish_incense_cooldown")
    # 锁内走完整流程：查冷却和烧香之间不能被另一炷香插进来
    async with _incense_lock(user_id, bot_id):
        left = _left_seconds(f"{user_id}:incense", cooldown)
        if left > 0:
            messages = tip(
                f"⏳ 香炉还热着，{int(left) + 1} 秒后再上一炷。",
                [[btn("敲一下", "敲"), btn("商店", "商店"), btn("回首页", "首页")]],
            )
        else:
            messages, burned = await incense(
                user_id,
                bot_id,
                gid(ev),
                sender_name(ev),
                str(ev.text or "").strip(),
            )
            if burned:
                _mark(f"{user_id}:incense")
    await bot.send(messages)


@sv_woodfish_rank.on_fullmatch("功德榜")
async def woodfish_rank(bot: Bot, ev: Event) -> None:
    """本群功德榜（出图 + 图下「你的排名」）。"""
    # 私聊没有群维度，直接给全服总榜
    if not gid(ev):
        await send_rank(
            bot, await rank_global_view(str(ev.bot_id), str(ev.user_id))
        )
        return

    delivery = await rank_view(
        str(ev.user_id),
        str(ev.bot_id),
        gid(ev),
        group_label=group_name(ev),
    )
    await send_rank(bot, delivery)


@sv_woodfish_rank.on_fullmatch(("功德全服榜", "功德总榜", "全服功德榜"), block=True)
async def woodfish_rank_global(bot: Bot, ev: Event) -> None:
    """全服功德榜（跨群按人汇总，出图）。"""
    await send_rank(
        bot, await rank_global_view(str(ev.bot_id), str(ev.user_id))
    )
