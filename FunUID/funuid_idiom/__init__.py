"""FunUID 成语接龙命令：群聊多人一局制，内置近 5 万条词库，允许同音接。

| 命令 | 行为 |
| --- | --- |
| `#成语接龙` / `#开始接龙` | 开局（系统给一个有后继的起始成语） |
| `#接龙 成语` | 接一个成语（同字或同音） |
| `#接龙提示` | 给一个当前可接的成语示例 |
| `#结束接龙` / `#结束成语接龙` | 主动结束本轮并结算 |
| `#成语接龙排行` | 全服榜（按接龙成功数） |
| `#本群成语接龙排行` | 本群榜 |

**命令冲突处理（照 funuid_rps 的 block/priority 注释）**：``on_command("接龙")``
是 startswith 匹配，``#接龙提示`` 也会命中它。框架同优先级派发时 **fullmatch 先于
command**（``trigger.dispatch_sort_key`` 的类型 rank：fullmatch=0 < command=1），
所以把「接龙提示」「结束接龙」用 ``on_fullmatch`` 注册并 ``block=True``，
提示 handler 先跑并阻断「接龙」命令，``#接龙提示`` 不会被当成接龙成语「提示」。
"""

from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event

from ..utils.msg import btn, panel, cmd_text
from ..utils.idiom import end, hint, join, start, rank_view
from ..utils.botfilter import FunSV
from ..utils.rank_card import send_rank
from ..utils.event_fields import gid, is_private, sender_name

sv_idiom: SV = FunSV("FunUID 成语接龙", pm=6, priority=5)


@sv_idiom.on_fullmatch(("成语接龙", "开始接龙"), block=True)
async def idiom_start(bot: Bot, ev: Event) -> None:
    """开局：系统给一个有后继可接的起始成语。"""
    await bot.send(
        await start(
            bot,
            str(ev.bot_id),
            gid(ev),
            str(ev.user_id),
            sender_name(ev),
            group_chat=not is_private(ev),
        )
    )


@sv_idiom.on_command("接龙", block=True)
async def idiom_join(bot: Bot, ev: Event) -> None:
    """`#接龙 成语`：接一个成语（参数从 ev.text 取）。"""
    await bot.send(
        await join(
            str(ev.user_id),
            sender_name(ev),
            str(ev.bot_id),
            gid(ev),
            str(ev.text or ""),
            group_chat=not is_private(ev),
        )
    )


@sv_idiom.on_fullmatch(("接龙提示",), block=True)
async def idiom_hint(bot: Bot, ev: Event) -> None:
    """提示：fullmatch + block，先于「接龙」命令派发，不会被当成接龙成语。"""
    await bot.send(
        await hint(
            str(ev.bot_id),
            gid(ev),
            str(ev.user_id),
            group_chat=not is_private(ev),
        )
    )


@sv_idiom.on_fullmatch(("结束接龙", "结束成语接龙"), block=True)
async def idiom_end(bot: Bot, ev: Event) -> None:
    """主动结束本轮并结算。"""
    await bot.send(
        await end(
            str(ev.bot_id),
            gid(ev),
            str(ev.user_id),
            group_chat=not is_private(ev),
        )
    )


@sv_idiom.on_fullmatch(("成语接龙排行", "成语接龙排行榜"), block=True)
async def idiom_rank(bot: Bot, ev: Event) -> None:
    """全服排行（出图，按接龙成功数）。"""
    await send_rank(
        bot,
        await rank_view(str(ev.bot_id), str(ev.user_id), nickname=sender_name(ev)),
    )


@sv_idiom.on_fullmatch(("本群成语接龙排行", "本群成语接龙排行榜"), block=True)
async def idiom_rank_group(bot: Bot, ev: Event) -> None:
    """本群排行：私聊没有群维度，只提示去看全服榜。"""
    if is_private(ev):
        await bot.send(
            panel(
                f"私聊没有本群排行，发 `{cmd_text('成语接龙排行')}` 看全服榜。",
                [[btn("全服排行", "成语接龙排行"), btn("成语接龙", "成语接龙")]],
            )
        )
        return
    await send_rank(
        bot,
        await rank_view(str(ev.bot_id), str(ev.user_id), gid(ev), sender_name(ev)),
    )
