"""FunUID 2048：4×4 出图棋盘，每人一局，上下左右按钮滑动合并。

| 命令 | 行为 |
| --- | --- |
| `#2048` | 开局（空盘随机 2 块）；进行中再发就是重开一盘 |
| `#2048 上/下/左/右` | 移动（也接受 wasd），每手重发棋盘并撤回上一张 |
| `#2048排行` | 全服排行（每人最高分） |
| `#本群2048排行` | 本群排行（私聊提示去看全服） |

达成 2048 或无路可走即结算（写成绩 + 发积分）；闲置超时自动取消。
"""

from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event

from ..utils.msg import btn, tip, panel, cmd_text
from ..utils.g2048 import play, rank_view
from ..utils.adapter import is_rich, button_only_tip
from ..utils.botfilter import FunSV
from ..utils.rank_card import send_rank
from ..utils.event_fields import gid, is_private, sender_name

sv_g2048: SV = FunSV("FunUID 2048", pm=6, priority=5)


@sv_g2048.on_command("2048", block=True)
async def g2048(bot: Bot, ev: Event) -> None:
    """开局 / 移动：参数为空开局，给方向就移动。仅私聊（群聊每手发图太刷屏）。"""
    if not is_private(ev):
        await bot.send(
            tip("2048 群聊使用过于刷屏，请私聊使用。", [[btn("回首页", "首页")]])
        )
        return
    # 纯按钮玩法：OneBot 等没有键盘的适配器直接不给玩
    if not is_rich(str(ev.bot_id)):
        await bot.send(button_only_tip())
        return
    await play(
        bot,
        str(ev.bot_id),
        str(ev.user_id),
        str(ev.text or ""),
        group_chat=not is_private(ev),
        group_id=gid(ev),
        nickname=sender_name(ev),
    )


@sv_g2048.on_fullmatch(("2048排行", "2048排行榜"), block=True)
async def g2048_rank(bot: Bot, ev: Event) -> None:
    """全服排行：每人跨群最高分。"""
    await send_rank(bot, await rank_view(str(ev.bot_id), str(ev.user_id)))


@sv_g2048.on_fullmatch(("本群2048排行",), block=True)
async def g2048_rank_group(bot: Bot, ev: Event) -> None:
    """本群排行：私聊没有群维度，只提示去看全服榜。"""
    if is_private(ev):
        await bot.send(
            panel(
                f"私聊没有本群排行，发 `{cmd_text('2048排行')}` 看全服榜。",
                [[btn("全服排行", "2048排行"), btn("开始游戏", "2048")]],
            )
        )
        return
    await send_rank(bot, await rank_view(str(ev.bot_id), str(ev.user_id), gid(ev)))
