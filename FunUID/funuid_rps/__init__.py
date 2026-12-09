"""FunUID 猜拳：用户先点按钮出手，系统后手出一个能赢他的。

| 命令 | 行为 |
| --- | --- |
| `#猜拳` | 出手面板：剪刀 / 石头 / 布 三个按钮 |
| `#猜拳 剪刀` | 直接出手（按钮点了就是发这条），系统出一个能赢你的 |

输了也给积分，每局有冷却。

**别去掉 block、也别改 priority**：谐音梗有 ``on_command("猜")``（前缀匹配），
``#猜拳`` 也会命中它；框架同优先级按命令字从长到短派发，本条先跑并 block 掉它。
"""

from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event

from ..utils.rps import play
from ..utils.botfilter import FunSV
from ..utils.event_fields import gid, is_private

sv_rps: SV = FunSV("FunUID 猜拳", pm=6, priority=5)


@sv_rps.on_command(("猜拳", "石头剪刀布"), block=True)
async def rps(bot: Bot, ev: Event) -> None:
    """出手面板 / 结算。"""
    await bot.send(
        await play(
            str(ev.bot_id), str(ev.user_id), gid(ev), str(ev.text or ""),
            group_chat=not is_private(ev),
        )
    )
