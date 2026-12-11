"""FunUID 找守岸人命令（按参考截图做的反应力小游戏）。

| 命令 | 行为 |
| --- | --- |
| `#找守岸人` / `#找守岸人` | 开局：先报本轮要求，0～7 秒后 9 个角色才出现 |
| `#守岸人战绩` | 积分 / 成功 / 失败 / 最快 |
| `#守岸人排行` | 排行榜：按成功次数排序 |
| `sk|sid|角色名` | 点角色的内部回调（按钮 data 变成消息后进正则） |
"""

from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event

from ..utils.msg import btn as btn, panel as panel, with_image
from ..utils.shore import click, start, stats, rank_view
from ..utils.adapter import is_rich, button_only_tip
from ..utils.botfilter import FunSV
from ..utils.rank_card import send_rank
from ..utils.event_fields import gid, is_private, sender_name

sv_shore: SV = FunSV("FunUID 找守岸人", pm=6, priority=5)


@sv_shore.on_fullmatch(("找守岸人", "#找守岸人", "守岸人"), block=True)
async def shore_start(bot: Bot, ev: Event) -> None:
    """开局：先回一条「本轮要求」，角色由后台任务延迟发出。

    公告由 ``start()`` 自己发送（要拿消息 id 以便结算后撤回），
    所以这里不再 ``bot.send`` 它的返回值。
    """
    # 纯按钮玩法：OneBot 等没有键盘的适配器直接不给玩
    if not is_rich(str(ev.bot_id)):
        await bot.send(button_only_tip())
        return

    messages = await start(
        bot,
        str(ev.user_id),
        sender_name(ev),
        str(ev.bot_id),
        gid(ev),
        group_chat=not is_private(ev),
    )
    # 冷却中 / 未开启这类提示由 start() 返回，必须发出去，不能静默
    if messages:
        await bot.send(messages)


@sv_shore.on_regex(r"^#?sk\|([0-9a-f]+)\|([0-9a-f]+)\|(.+)$", block=True)
async def shore_click(bot: Bot, ev: Event) -> None:
    """点角色：正则分组取 sid 与角色名。"""
    if len(ev.regex_group) < 3:
        return

    sid = ev.regex_group[0]
    nonce = ev.regex_group[1]
    name = ev.regex_group[2].strip()
    image, messages = await click(
        sid,
        nonce,
        name,
        str(ev.user_id),
        str(ev.bot_id),
        enforce_owner=not is_private(ev),
    )
    if image is not None or messages:
        await bot.send(with_image(image, messages or []))


@sv_shore.on_fullmatch(("守岸人战绩", "找守岸人战绩"), block=True)
async def shore_stats(bot: Bot, ev: Event) -> None:
    """积分与战绩。"""
    await bot.send(
        await stats(str(ev.user_id), str(ev.bot_id), sender_name(ev))
    )


@sv_shore.on_fullmatch(("守岸人排行", "守岸人排行榜", "守岸人榜", "找守岸人排行"), block=True)
async def shore_rank(bot: Bot, ev: Event) -> None:
    """排行榜：按成功次数排序。"""
    await send_rank(
        bot, await rank_view(str(ev.bot_id), str(ev.user_id), sender_name(ev))
    )
