"""FunUID 24点命令（群聊限时抢答）。

| 命令 | 行为 |
| --- | --- |
| `#24点` / `#24点出题` | 出 4 个可解的数；本群已有题就直接换一题 |
| `#24点答 算式` | 抢答：答对结算本题，答错不结束（如 `#24点答 (1+2+3)*4`） |
| `#24点排行` | 全服榜（按答对题数，出图） |
| `#本群24点排行` | 本群榜（私聊没有群维度，提示去看全服榜） |

算式只走 ``utils/point24.judge`` 的 ast 白名单校验，**不 eval**；
非富适配器（OneBot 等）由 ``utils/msg`` 自动降级成纯文本 + 命令提示，照样能玩。
"""

from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event

from ..utils.msg import btn, panel, cmd_text
from ..utils.point24 import answer, new_round, rank_view
from ..utils.botfilter import FunSV
from ..utils.rank_card import send_rank
from ..utils.event_fields import gid, is_private, sender_name

sv_point24: SV = FunSV("FunUID 24点", pm=6, priority=5)


@sv_point24.on_fullmatch(("24点", "24点出题"), block=True)
async def point24_new(bot: Bot, ev: Event) -> None:
    """出一题：四个数 + 玩法说明 + 限时（纯文本面板，不出图）。"""
    await bot.send(
        await new_round(
            bot,
            str(ev.bot_id),
            gid(ev),
            user_id=str(ev.user_id),
            group_chat=not is_private(ev),
        )
    )


@sv_point24.on_command("24点答", block=True)
async def point24_answer(bot: Bot, ev: Event) -> None:
    """抢答：``ev.text`` 就是算式（框架已把命令词与前缀切掉）。"""
    messages = await answer(
        bot,
        str(ev.user_id),
        sender_name(ev),
        str(ev.bot_id),
        gid(ev),
        ev.text,
        group_chat=not is_private(ev),
    )
    # 答错结算期间本题被别人抢答/超时作废时返回空列表：不发空消息
    if messages:
        await bot.send(messages)


@sv_point24.on_fullmatch(("24点排行", "24点排行榜"), block=True)
async def point24_rank(bot: Bot, ev: Event) -> None:
    """全服排行（出图，跨群按人汇总答对题数）。"""
    await send_rank(bot, await rank_view(str(ev.bot_id), str(ev.user_id)))


@sv_point24.on_fullmatch(("本群24点排行",), block=True)
async def point24_rank_group(bot: Bot, ev: Event) -> None:
    """本群排行：私聊没有群维度，只提示去看全服榜。"""
    if is_private(ev):
        await bot.send(
            panel(
                f"私聊没有本群排行，发 `{cmd_text('24点排行')}` 看全服榜。",
                [[btn("全服排行", "24点排行"), btn("24点", "24点")]],
            )
        )
        return
    await send_rank(
        bot, await rank_view(str(ev.bot_id), str(ev.user_id), gid(ev))
    )
