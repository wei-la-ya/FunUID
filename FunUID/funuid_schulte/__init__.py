"""FunUID 舒尔特方格命令（移植自 elaina-plugins-schulte）。

| 命令 | 行为 |
| --- | --- |
| `#开始训练` | 生成 5×5 方格（25 个数字按钮） |
| `#结束训练` | 放弃当前局 |
| `#舒尔特排行` | 全服 TOP10 + 你的最佳 |
| `st|sid|num` | 点格子的内部回调（按钮 data 变成消息后进正则） |
"""

from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event

from ..utils.msg import btn, panel, cmd_text, with_image
from ..utils.adapter import is_rich, button_only_tip
from ..utils.schulte import stop, click, start, rank_view
from ..utils.botfilter import FunSV
from ..utils.rank_card import send_rank
from ..utils.event_fields import gid, is_private, sender_name

sv_schulte: SV = FunSV("FunUID 舒尔特", pm=6, priority=5)

# 按钮 data 形如 st|a1b2c3d4|7
CLICK_PATTERN = r"^#?st\|([0-9a-f]+)\|([0-9a-f]+)\|(\d+)$"


@sv_schulte.on_fullmatch(("开始训练", "舒尔特训练", "舒尔特方格"), block=True)
async def schulte_start(bot: Bot, ev: Event) -> None:
    """开始一局：25 个数字按钮正好占满 5 行。"""
    # 纯按钮玩法：OneBot 等没有键盘的适配器直接不给玩
    if not is_rich(str(ev.bot_id)):
        await bot.send(button_only_tip())
        return

    # start() 传入 bot 时会自己发送方格（计时从发送完成后开始），返回空列表；
    # 只有冷却 / 未开启等提示才走这里的发送。
    messages = await start(
        str(ev.user_id),
        sender_name(ev),
        str(ev.bot_id),
        gid(ev),
        group_chat=not is_private(ev),
        bot=bot,
    )
    if messages:
        await bot.send(messages)


@sv_schulte.on_regex(r"^#?st\|([0-9a-f]+)\|([0-9a-f]+)\|(\d+)$", block=True)
async def schulte_click(bot: Bot, ev: Event) -> None:
    """点格子：正则分组取 sid 与数字。

    点对了中间不回复（否则 25 次点击会刷屏），只在出错 / 完成时说话。
    """
    if len(ev.regex_group) < 3:
        return

    sid = ev.regex_group[0]
    nonce = ev.regex_group[1]
    raw_num = ev.regex_group[2]
    if not raw_num.isdigit():
        return

    image, messages = await click(
        sid,
        nonce,
        int(raw_num),
        str(ev.user_id),
        str(ev.bot_id),
        enforce_owner=not is_private(ev),
    )
    if image is not None or messages:
        await bot.send(with_image(image, messages or []))


@sv_schulte.on_fullmatch(("结束训练", "放弃训练"), block=True)
async def schulte_stop(bot: Bot, ev: Event) -> None:
    """放弃当前局。"""
    await bot.send(await stop(str(ev.user_id), str(ev.bot_id)))


@sv_schulte.on_fullmatch(("舒尔特排行", "舒尔特排行榜"), block=True)
async def schulte_rank(bot: Bot, ev: Event) -> None:
    """全服排行：每人跨群最快一次。"""
    await send_rank(bot, await rank_view(str(ev.bot_id), str(ev.user_id)))


@sv_schulte.on_fullmatch(("本群舒尔特排行", "本群舒尔特排行榜"), block=True)
async def schulte_rank_group(bot: Bot, ev: Event) -> None:
    """本群排行：私聊没有群维度，只提示去看全服榜。"""
    if is_private(ev):
        await bot.send(
            panel(
                f"私聊没有本群排行，发 `{cmd_text('舒尔特排行')}` 看全服榜。",
                [[btn("全服排行", "舒尔特排行"), btn("开始训练", "开始训练")]],
            )
        )
        return
    await send_rank(
        bot, await rank_view(str(ev.bot_id), str(ev.user_id), gid(ev))
    )
