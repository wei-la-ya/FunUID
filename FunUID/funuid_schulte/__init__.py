from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event

from ..utils.msg import btn, panel, cmd_text, with_image
from ..utils.adapter import can_buttons, button_only_tip
from ..utils.schulte import stop, click, start, rank_view
from ..utils.botfilter import FunSV
from ..utils.rank_card import send_rank
from ..utils.event_fields import gid, is_private, sender_name

sv_schulte: SV = FunSV('FunUID 舒尔特', pm=6, priority=5)
CLICK_PATTERN = '^#?st\\|([0-9a-f]+)\\|([0-9a-f]+)\\|(\\d+)$'
@sv_schulte.on_fullmatch(('开始训练', '舒尔特训练', '舒尔特方格'), block=True)
async def schulte_start(bot: Bot, ev: Event) -> None:
    if not can_buttons(str(ev.bot_id)):
        await bot.send(button_only_tip())
        return
    messages = await start(str(ev.user_id), sender_name(ev), str(ev.bot_id), gid(ev), group_chat=not is_private(ev),
        bot=bot)
    if messages:
        await bot.send(messages)
@sv_schulte.on_regex('^#?st\\|([0-9a-f]+)\\|([0-9a-f]+)\\|(\\d+)$', block=True)
async def schulte_click(bot: Bot, ev: Event) -> None:
    if len(ev.regex_group) < 3:
        return
    sid = str(ev.regex_group[0] or '')
    nonce = str(ev.regex_group[1] or '')
    raw_num = str(ev.regex_group[2] or '')
    if not sid or not nonce or not raw_num.isdigit() or len(raw_num) > 10:
        return
    image, messages = await click(sid, nonce, int(raw_num), str(ev.user_id), str(ev.bot_id), enforce_owner=not
        is_private(ev), group_id=gid(ev))
    if image is not None or messages:
        await bot.send(with_image(image, messages or []), at_sender=not is_private(ev))
@sv_schulte.on_fullmatch(('结束训练', '放弃训练'), block=True)
async def schulte_stop(bot: Bot, ev: Event) -> None:
    await bot.send(await stop(str(ev.user_id), str(ev.bot_id), group_id=gid(ev)), at_sender=not is_private(ev))
@sv_schulte.on_fullmatch(('舒尔特排行', '舒尔特排行榜'), block=True)
async def schulte_rank(bot: Bot, ev: Event) -> None:
    await send_rank(bot, await rank_view(str(ev.bot_id), str(ev.user_id)))
@sv_schulte.on_fullmatch(('本群舒尔特排行', '本群舒尔特排行榜'), block=True)
async def schulte_rank_group(bot: Bot, ev: Event) -> None:
    if is_private(ev):
        await bot.send(panel(f"私聊没有本群排行，发 `{cmd_text('舒尔特排行')}` 看全服榜。", [[btn('全服排行',
            '舒尔特排行'), btn('开始训练', '开始训练')]]))
        return
    await send_rank(bot, await rank_view(str(ev.bot_id), str(ev.user_id), gid(ev)))
