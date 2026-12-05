"""FunUID 手性碳猜谜命令（玩法移植自 koishi-plugin-chiral-carbon-verifier，MIT）。

| 命令 | 行为 |
| --- | --- |
| `#手性碳` | 出一题：分子结构图 + 找含手性碳的网格区域 |
| `#手性碳答 <代号>` | 作答（如 `#手性碳答 B3,D3`）；简单模式答对任一即过 |

只抄答题玩法，不做入群验证 / 踢人 / 绕过等验证侧功能。
"""

from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event

from ..utils.msg import btn, tip, panel
from ..utils.chiral import start, answer, bank_size, sync_bank
from ..utils.botfilter import FunSV
from ..utils.event_fields import gid

sv_chiral: SV = FunSV("FunUID 手性碳", pm=6, priority=5)
sv_chiral_admin: SV = FunSV("FunUID 手性碳管理", pm=0, priority=5)


@sv_chiral.on_fullmatch(("手性碳", "手性碳挑战", "手性碳出题"), block=True)
async def chiral_start(bot: Bot, ev: Event) -> None:
    """出一题手性碳（覆盖旧局）。"""
    await bot.send(await start(bot, str(ev.bot_id), gid(ev), str(ev.user_id)))


@sv_chiral.on_command(("手性碳答", "手性碳回答"), block=True)
async def chiral_answer(bot: Bot, ev: Event) -> None:
    """作答：区域代号，逗号/空白分隔。"""
    await bot.send(await answer(bot, str(ev.bot_id), gid(ev), str(ev.user_id), ev.text))


@sv_chiral_admin.on_command(("同步手性碳题",), block=True)
async def chiral_sync(bot: Bot, ev: Event) -> None:
    """主人同步：直连 API 拉题去重入本地库（默认 100，可跟数量）。"""
    if ev.user_pm != 0:
        await bot.send(tip("只有主人可以同步手性碳题库。", [[btn("娱乐菜单", "娱乐菜单")]]))
        return
    raw = ev.text.strip()
    count = int(raw) if raw.isdigit() else 100
    count = max(1, min(2000, count))
    await bot.send(tip(f"开始同步手性碳题库（{count} 题）……", [[btn("手性碳", "手性碳")]]))
    new, dup, fail = await sync_bank(count)
    await bot.send(
        panel(
            "\n".join(
                [
                    "## 🧪 手性碳题库同步",
                    "",
                    f"> 新增 **{new}**　重复 **{dup}**　失败 **{fail}**",
                    f"> 本地库现有 **{bank_size()}** 题（离线可玩）",
                ]
            ),
            [[btn("手性碳", "手性碳"), btn("娱乐菜单", "娱乐菜单")]],
        )
    )
