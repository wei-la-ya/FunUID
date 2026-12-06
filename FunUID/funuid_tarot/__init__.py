"""FunUID 塔罗牌（牌库与牌阵移植自 TianjiQbot，MIT）。

| 命令 | 行为 |
| --- | --- |
| `#塔罗牌` / `#塔罗牌 3` | 三牌阵：过去 · 现在 · 未来 |
| `#塔罗牌 单` / `#塔罗牌 1` | 单张日运 |
| `#塔罗牌 5` | 五牌阵：过去 · 现在 · 障碍 · 建议 · 结果 |

命令后面可以直接跟问题：`#塔罗牌 5 这份工作要不要接`。回复末尾单独一行引用标注「仅供娱乐」。
"""

from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event

from ..utils.msg import btn, panel
from ..utils.tarot import cast_tarot, format_tarot
from ..utils.botfilter import FunSV

sv_tarot: SV = FunSV("FunUID 塔罗牌", pm=6, priority=5)


@sv_tarot.on_command("塔罗牌", block=True)
async def tarot_cast(bot: Bot, ev: Event) -> None:
    """抽塔罗牌：牌数（单/1/3/5）+ 可选问题。"""
    cast = cast_tarot(str(ev.text or ""))
    await bot.send(
        panel(
            format_tarot(cast),
            [
                [btn("单张", "塔罗牌 单"), btn("三牌", "塔罗牌 3"), btn("五牌", "塔罗牌 5")],
                [btn("娱乐菜单", "娱乐菜单")],
            ],
        )
    )
