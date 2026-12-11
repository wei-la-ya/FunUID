"""FunUID 扫雷：N×N 棋盘，首翻安全，坐标翻开 / 标旗，每人一局。

| 命令 | 行为 |
| --- | --- |
| `#扫雷` | 开局（全未翻，先不布雷）；进行中再发就是重开一盘 |
| `#扫雷 E5` | 翻开坐标格（列 A–… / 行 1–N），首翻安全并触发泛洪 |
| `#标旗 E5` | 标旗 / 取消标旗 |
| `#扫雷排行` | 全服排行（按最快用时） |
| `#本群扫雷排行` | 本群排行（私聊提示看全服） |

``mine_timeout`` 秒没操作自动取消这一局。非富适配器（OneBot 等）保留棋盘图，
正文降级成 `#扫雷 E5` 坐标命令提示，照样能玩。
"""

from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event

from ..utils.msg import btn, panel, cmd_text
from ..utils.mine import flag, play, rank_view
from ..utils.botfilter import FunSV
from ..utils.rank_card import send_rank
from ..utils.event_fields import gid, is_private, sender_name

sv_mine: SV = FunSV("FunUID 扫雷", pm=6, priority=5)


@sv_mine.on_command("扫雷", block=True)
async def mine(bot: Bot, ev: Event) -> None:
    """开局 / 翻开：参数为空开局，给坐标就翻开。"""
    await play(
        bot,
        str(ev.bot_id),
        str(ev.user_id),
        str(ev.text or ""),
        group_chat=not is_private(ev),
        nickname=sender_name(ev),
        group_id=gid(ev),
    )


@sv_mine.on_command("标旗", block=True)
async def mine_flag(bot: Bot, ev: Event) -> None:
    """标旗 / 取消标旗：给坐标。"""
    await flag(
        bot,
        str(ev.bot_id),
        str(ev.user_id),
        str(ev.text or ""),
        group_chat=not is_private(ev),
    )


@sv_mine.on_fullmatch(("扫雷排行", "扫雷排行榜"), block=True)
async def mine_rank(bot: Bot, ev: Event) -> None:
    """全服排行：每人跨群最快一次。"""
    await send_rank(bot, await rank_view(str(ev.bot_id), str(ev.user_id)))


@sv_mine.on_fullmatch(("本群扫雷排行",), block=True)
async def mine_rank_group(bot: Bot, ev: Event) -> None:
    """本群排行：私聊没有群维度，只提示去看全服榜。"""
    if is_private(ev):
        await bot.send(
            panel(
                f"私聊没有本群排行，发 `{cmd_text('扫雷排行')}` 看全服榜。",
                [[btn("全服排行", "扫雷排行"), btn("扫雷开局", "扫雷")]],
            )
        )
        return
    await send_rank(bot, await rank_view(str(ev.bot_id), str(ev.user_id), gid(ev)))
