"""FunUID 五子棋：15×15 标准盘，用户执黑先手、系统执白后手，每人一局。

| 命令 | 行为 |
| --- | --- |
| `#五子棋` | 开局（空盘，你执黑先手）；进行中再发就是重开一盘 |
| `#五子棋 H8` | 落子（A–O / 1–15），系统随后应一手并重发棋盘（撤回上一张） |

三分钟没落子自动取消这一局。
"""

from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event

from ..utils.gomoku import play
from ..utils.botfilter import FunSV
from ..utils.event_fields import is_private

sv_gomoku: SV = FunSV("FunUID 五子棋", pm=6, priority=5)


@sv_gomoku.on_command("五子棋", block=True)
async def gomoku(bot: Bot, ev: Event) -> None:
    """开局 / 落子：参数为空开局，给坐标就落子。"""
    await play(
        bot, str(ev.bot_id), str(ev.user_id), str(ev.text or ""),
        group_chat=not is_private(ev),
    )
