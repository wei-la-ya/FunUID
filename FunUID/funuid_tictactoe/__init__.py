"""FunUID 井字棋：系统先手 ⚫、玩家后手 ⚪，每人一局。

| 命令 | 行为 |
| --- | --- |
| `#井字棋` | 开局（系统先落第一子）；进行中再发就是重开一盘 |
| `#井字棋1` ~ `#井字棋9` | 落子（1 = 左上，9 = 右下），系统随后应一手并重发棋盘 |

一分钟没落子自动取消这一局。
"""

from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event

from ..utils.botfilter import FunSV
from ..utils.tictactoe import play
from ..utils.event_fields import is_private

sv_tictactoe: SV = FunSV("FunUID 井字棋", pm=6, priority=5)


@sv_tictactoe.on_command("井字棋", block=True)
async def tictactoe(bot: Bot, ev: Event) -> None:
    """开局 / 落子：参数为空开局，1~9 落子。"""
    await bot.send(
        await play(
            bot, str(ev.bot_id), str(ev.user_id), str(ev.text or ""),
            group_chat=not is_private(ev),
        )
    )
