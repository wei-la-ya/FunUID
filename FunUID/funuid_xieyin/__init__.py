import re

from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event

from ..utils.msg import btn, tip, panel, cmd_text, text_msg as text_msg, with_image
from ..utils.xieyin import (
    Delivery,
    rank as rank,
    guess,
    reveal,
    my_stats,
    rank_view,
    has_running,
    new_question,
    end_challenge,
    ensure_assets,
)
from ..utils.botfilter import FunSV
from ..utils.rank_card import send_rank
from ..utils.event_fields import gid, is_private, sender_name

sv_xieyin: SV = FunSV('FunUID 谐音梗', pm=6, priority=5)
sv_xieyin_admin: SV = FunSV('FunUID 谐音梗管理', pm=0, priority=5)
ANSWER_PATTERN = '^抢答\\s+(.+)$'
GUESS_PATTERN = re.compile('^[#/]?猜\\s+(.+)$')

async def _send_all(bot: Bot, deliveries: list[Delivery]) -> None:
    for delivery in deliveries:
        await bot.send(with_image(delivery.image, delivery.messages))

@sv_xieyin.on_fullmatch(('谐音梗挑战', '谐音梗', '谐音梗出题'), block=True)
async def xieyin_new(bot: Bot, ev: Event) -> None:
    delivery = await new_question(bot, str(ev.bot_id), gid(ev), starter_id=str(ev.user_id))
    await bot.send(with_image(delivery.image, delivery.messages))

@sv_xieyin.on_regex(ANSWER_PATTERN, block=True)
async def xieyin_rob(bot: Bot, ev: Event) -> None:
    text = ev.regex_group[0] if ev.regex_group else ev.text
    await _send_all(bot, await guess(bot, str(ev.user_id), sender_name(ev), str(ev.bot_id), gid(ev), text))

@sv_xieyin.on_command('猜', block=True)
async def xieyin_guess(bot: Bot, ev: Event) -> None:
    match = GUESS_PATTERN.match(ev.raw_text.strip())
    if match is None:
        return
    if not has_running(str(ev.bot_id), gid(ev), str(ev.user_id)):
        return
    text = match.group(1).strip()
    if text.startswith('谐音梗'):
        text = text[len('谐音梗'):].strip()
    await _send_all(bot, await guess(bot, str(ev.user_id), sender_name(ev), str(ev.bot_id), gid(ev), text))

@sv_xieyin.on_fullmatch(('查看答案', '#查看答案', '谐音梗答案'), block=True)
async def xieyin_answer(bot: Bot, ev: Event) -> None:
    await _send_all(bot, await reveal(bot, str(ev.bot_id), gid(ev), user_id=str(ev.user_id), group_chat=not is_private(
        ev)))

@sv_xieyin.on_fullmatch(('谐音梗排行榜', '谐音梗排行', '谐音梗榜'), block=True)
async def xieyin_rank(bot: Bot, ev: Event) -> None:
    await send_rank(bot, await rank_view(str(ev.bot_id), str(ev.user_id), nickname=sender_name(ev)))

@sv_xieyin.on_fullmatch(('本群谐音梗排行', '本群谐音梗榜'), block=True)
async def xieyin_rank_group(bot: Bot, ev: Event) -> None:
    if is_private(ev):
        await bot.send(panel(f"私聊没有本群排行，发 `{cmd_text('谐音梗排行榜')}` 看全服榜。", [[btn('全服排行',
            '谐音梗排行榜'), btn('谐音梗挑战', '谐音梗挑战')]]))
        return
    await send_rank(bot, await rank_view(str(ev.bot_id), str(ev.user_id), gid(ev), sender_name(ev)))

@sv_xieyin.on_fullmatch(('我的战绩', '游玩次数', '谐音梗战绩'), block=True)
async def xieyin_stats(bot: Bot, ev: Event) -> None:
    await bot.send(await my_stats(str(ev.user_id), str(ev.bot_id), sender_name(ev)))

@sv_xieyin_admin.on_fullmatch(('同步谐音梗图', '同步谐音梗图片', '同步谐音梗资源'), block=True)
async def xieyin_sync_images(bot: Bot, ev: Event) -> None:
    if ev.user_pm != 0:
        await bot.send(tip('只有主人可以同步谐音梗资源。', [[btn('谐音梗挑战', '谐音梗挑战'), btn('谐音梗排行榜',
            '谐音梗排行榜')], [btn('回首页', '首页')]]))
        return
    await bot.send(tip('开始从外置资源库同步谐音梗题图与题库，请稍等……', [[btn('谐音梗挑战', '谐音梗挑战'), btn(
        '谐音梗排行榜', '谐音梗排行榜')], [btn('回首页', '首页')]]))
    changed, images, failed = await ensure_assets(force=True)
    await bot.send(panel('\n'.join(['## 🖼️ 谐音梗资源同步', '',
        f'> 本次更新 **{changed}** 次\u3000本地图片 **{images}** 张\u3000失败 **{failed}**', '',
        '> 题库与图片 URL 表一并刷新；之后再出题优先用本地图，不用每次联网。']), [[btn('谐音梗挑战', '谐音梗挑战'), btn(
        '回首页', '首页')]]))

@sv_xieyin.on_fullmatch(('结束挑战', '谐音梗结束'), block=True)
async def xieyin_end(bot: Bot, ev: Event) -> None:
    await bot.send(await end_challenge(str(ev.bot_id), gid(ev), str(ev.user_id), group_chat=not is_private(ev)))
