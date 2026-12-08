"""FunUID 今日小猪命令（移植自 nonebot-plugin-rollpig-plus 的核心玩法）。

命令词与原版一致：``#今日小猪`` / ``#随机小猪`` / ``#猪圈`` / ``#烤猪`` /
``烤群友 @某人`` / ``加急生火 @某人`` / ``#昨日小猪`` / ``#小猪排行``。

图片：资源齐了才发立绘（``utils/pig_resource.py`` 负责同步），
没资源时自动退化成纯文字，命令不会因为缺图失败。
"""

import base64

from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event, Message

from ..utils.msg import btn, tip, panel, text_msg
from ..utils.pig import (
    PigDelivery,
    pigsty,
    today_pig,
    group_rank,
    roast_self,
    roast_other,
    today_panel,
    lookup_panel,
    random_panel,
    yesterday_pig,
)
from ..funuid_config import cfg_bool
from ..utils.botfilter import FunSV
from ..utils.event_fields import gid, short_uid, group_name
from ..utils.pig_resource import sync, catalog, ensure_ready

sv_pig: SV = FunSV("FunUID 今日小猪", pm=6, priority=5)
# 资源同步是主人操作：独立 pm=0 SV（handler 内再留一道 user_pm 校验，
# 防止 WebConsole 把 SV 权限改宽后越权）
sv_pig_admin: SV = FunSV("FunUID 小猪管理", pm=0, priority=5)

SYNCING_HINT = "小猪资源首次同步中，稍等十几秒再发一次。"


async def _send(bot: Bot, delivery: PigDelivery) -> None:
    """图 + 文案 + 按钮合成**一条**消息发出。

    两个坑（都是被线上截图验证过的）：

    1. 正文段必须用 ``type="text"``。谐音梗那边一直正常，就是因为它的题面是
       ``text`` 段；``type="markdown"`` 和图片段混在一条消息里时，桥接端会把
       正文丢掉，群里只剩「图 + 按钮」。
    2. 立绘排第一位，正文跟在后面（参考截图就是图在上、字在下）。
    """
    messages: list[Message] = []
    for msg in delivery.messages:
        if msg.type == "markdown" and isinstance(msg.data, dict):
            messages.append(text_msg(str(msg.data.get("content", ""))))
        else:
            messages.append(msg)

    if delivery.image is not None:
        encoded = base64.b64encode(delivery.image).decode()
        # 立绘排第一位（和参考截图一致：图在上、字在下、按钮在最后）
        messages.insert(0, Message(type="image", data=f"base64://{encoded}"))

    if messages:
        await bot.send(messages)


async def _ready(bot: Bot) -> bool:
    """资源没齐时给一句提示并触发后台同步，避免命令静默失败。"""
    if not cfg_bool("pig_enable"):
        await bot.send(
            tip(
                "小猪功能未开启。",
                [[btn("娱乐菜单", "娱乐菜单"), btn("回首页", "首页")]],
            )
        )
        return False
    if await ensure_ready():
        return True
    await bot.send(
        tip(
            SYNCING_HINT,
            [[btn("今日小猪", "今日小猪"), btn("本群小猪排行", "小猪排行")], [btn("回首页", "首页")]],
        )
    )
    return False


@sv_pig.on_fullmatch(("今日小猪", "今天是什么小猪", "猪来"), block=True)
async def pig_today(bot: Bot, ev: Event) -> None:
    """今日小猪：每天一只，重复查看不改结果。"""
    if not await _ready(bot):
        return

    result = await today_pig(str(ev.user_id), str(ev.bot_id), gid(ev))
    if result is None:
        await bot.send(
            tip(
                "小猪图鉴暂时不可用，等会儿再来。",
                [[btn("娱乐菜单", "娱乐菜单"), btn("回首页", "首页")]],
            )
        )
        return
    await _send(
        bot,
        await today_panel(
            result, user_id=str(ev.user_id), group_name=group_name(ev)
        ),
    )


@sv_pig.on_command("随机小猪", block=True)
async def pig_random(bot: Bot, ev: Event) -> None:
    """随机看一只猪：不写图鉴，也不影响今日结果。"""
    if not await _ready(bot):
        return

    delivery = await random_panel()
    if delivery is None:
        await bot.send(
            tip(
                "小猪图鉴暂时不可用，等会儿再来。",
                [[btn("娱乐菜单", "娱乐菜单"), btn("回首页", "首页")]],
            )
        )
        return
    await _send(bot, delivery)


@sv_pig.on_fullmatch(("猪圈", "小猪图鉴", "我的猪圈"), block=True)
async def pig_sty(bot: Bot, ev: Event) -> None:
    """我的猪圈：收藏率 + 本命猪 + 立绘拼图。"""
    await _send(bot, await pigsty(str(ev.user_id), str(ev.bot_id)))


@sv_pig.on_fullmatch(("烤猪", "今日烤猪"), block=True)
async def pig_roast_self(bot: Bot, ev: Event) -> None:
    """烤自己的今日小猪：每天一次加餐成长。"""
    await _send(bot, await roast_self(str(ev.user_id), str(ev.bot_id), gid(ev)))


@sv_pig.on_command("烤群友", block=True)
async def pig_roast_other(bot: Bot, ev: Event) -> None:
    """烤群友：需要 @ 目标。

    ``ev.at`` 由框架从消息里解析；解析不到时给出用法提示，
    不要静默失败（原版这里最容易变成「点了没反应」）。
    """
    target_id = ev.at or ""
    await _send(
        bot,
        await roast_other(
            str(ev.user_id),
            str(ev.bot_id),
            gid(ev),
            target_id,
            short_uid(target_id, "群友"),
        ),
    )


@sv_pig.on_command("加急生火", block=True)
async def pig_roast_urgent(bot: Bot, ev: Event) -> None:
    """加急生火：每天一次，必中。"""
    target_id = ev.at or ""
    await _send(
        bot,
        await roast_other(
            str(ev.user_id),
            str(ev.bot_id),
            gid(ev),
            target_id,
            short_uid(target_id, "群友"),
            urgent=True,
        ),
    )


@sv_pig.on_fullmatch(("昨日小猪", "昨天的小猪"), block=True)
async def pig_yesterday(bot: Bot, ev: Event) -> None:
    """昨日回顾：昨天没抽会免费补签。"""
    await _send(bot, await yesterday_pig(str(ev.user_id), str(ev.bot_id), gid(ev)))


@sv_pig.on_fullmatch(("小猪排行", "猪圈排行"), block=True)
async def pig_rank(bot: Bot, ev: Event) -> None:
    """本群今日：抽猪人数 + 被烤榜。"""
    if not cfg_bool("pig_enable"):
        await bot.send(
            tip(
                "小猪功能未开启。",
                [[btn("娱乐菜单", "娱乐菜单"), btn("回首页", "首页")]],
            )
        )
        return
    await _send(
        bot,
        await group_rank(
            str(ev.bot_id),
            gid(ev),
            group_label=group_name(ev),
            user_id=str(ev.user_id),
        ),
    )


@sv_pig.on_command("小猪图鉴详情", block=True)
async def pig_lookup(bot: Bot, ev: Event) -> None:
    """按名字或 ID 查一只猪。"""
    keyword = ev.text.strip()
    if not keyword:
        await bot.send(
            tip(
                "用法：小猪图鉴详情 <名字>",
                [[btn("今日小猪", "今日小猪"), btn("本群小猪排行", "小猪排行")], [btn("回首页", "首页")]],
            )
        )
        return
    await _send(bot, await lookup_panel(keyword))


@sv_pig_admin.on_fullmatch(("同步小猪资源", "刷新小猪资源"), block=True)
async def pig_sync(bot: Bot, ev: Event) -> None:
    """手动同步资源（仅主人）。原版是 SUPERUSER 才能跑。"""
    if ev.user_pm != 0:
        await bot.send(
            tip(
                "只有主人可以同步小猪资源。",
                [[btn("娱乐菜单", "娱乐菜单"), btn("回首页", "首页")]],
            )
        )
        return

    result = await sync()
    content = "\n".join(
        [
            "## 🐷 小猪资源同步",
            "",
            f"- 资源版本：`{result['version'] or '未知'}`",
            f"- 文件总数：{result['total']}",
            f"- 新下载：**{result['downloaded']}**",
            f"- 已是最新：{result['skipped']}",
            f"- 失败：{result['failed']}",
            "",
            f"- 图鉴：**{len(catalog())}** 只",
            "",
            f"> 目录：`{result['dir']}`",
        ]
    )
    await bot.send(
        panel(
            content,
            [
                [btn("今日小猪", "今日小猪"), btn("本群小猪排行", "小猪排行")],
                [btn("回首页", "首页")],
            ],
        )
    )


@sv_pig_admin.on_fullmatch(("强制同步小猪资源",), block=True)
async def pig_sync_force(bot: Bot, ev: Event) -> None:
    """忽略本地文件全量重下（仅主人）。"""
    if ev.user_pm != 0:
        await bot.send(
            tip(
                "只有主人可以同步小猪资源。",
                [[btn("娱乐菜单", "娱乐菜单"), btn("回首页", "首页")]],
            )
        )
        return

    await bot.send(
        tip(
            "开始全量重下小猪资源，请稍等……",
            [[btn("今日小猪", "今日小猪"), btn("本群小猪排行", "小猪排行")], [btn("回首页", "首页")]],
        )
    )
    result = await sync(force=True)
    await bot.send(
        panel(
            f"## 🐷 同步完成\n\n"
            f"> 下载 {result['downloaded']} / 跳过 {result['skipped']} / "
            f"失败 {result['failed']}，图鉴 {len(catalog())} 只。",
            [
                [btn("今日小猪", "今日小猪"), btn("本群小猪排行", "小猪排行")],
                [btn("回首页", "首页")],
            ],
        )
    )
