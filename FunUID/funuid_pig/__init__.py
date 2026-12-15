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

sv_pig: SV = FunSV('FunUID 今日小猪', pm=6, priority=5)
sv_pig_admin: SV = FunSV('FunUID 小猪管理', pm=0, priority=5)
SYNCING_HINT = '小猪资源首次同步中，稍等十几秒再发一次。'

async def _send(bot: Bot, delivery: PigDelivery) -> None:
    messages: list[Message] = []
    for msg in delivery.messages:
        if msg.type == 'markdown' and isinstance(msg.data, dict):
            messages.append(text_msg(str(msg.data.get('content', ''))))
        else:
            messages.append(msg)
    if delivery.image is not None:
        encoded = base64.b64encode(delivery.image).decode()
        messages.insert(0, Message(type='image', data=f'base64://{encoded}'))
    if messages:
        await bot.send(messages)

async def _ready(bot: Bot) -> bool:
    if not cfg_bool('pig_enable'):
        await bot.send(tip('小猪功能未开启。', [[btn('娱乐菜单', '娱乐菜单'), btn('回首页', '首页')]]))
        return False
    if await ensure_ready():
        return True
    await bot.send(tip(SYNCING_HINT, [[btn('今日小猪', '今日小猪'), btn('本群小猪排行', '小猪排行')], [btn('回首页',
        '首页')]]))
    return False

@sv_pig.on_fullmatch(('今日小猪', '今天是什么小猪', '猪来'), block=True)
async def pig_today(bot: Bot, ev: Event) -> None:
    if not await _ready(bot):
        return
    result = await today_pig(str(ev.user_id), str(ev.bot_id), gid(ev))
    if result is None:
        await bot.send(tip('小猪图鉴暂时不可用，等会儿再来。', [[btn('娱乐菜单', '娱乐菜单'), btn('回首页', '首页')]]))
        return
    await _send(bot, await today_panel(result, user_id=str(ev.user_id), group_name=group_name(ev)))

@sv_pig.on_command('随机小猪', block=True)
async def pig_random(bot: Bot, ev: Event) -> None:
    if not await _ready(bot):
        return
    delivery = await random_panel()
    if delivery is None:
        await bot.send(tip('小猪图鉴暂时不可用，等会儿再来。', [[btn('娱乐菜单', '娱乐菜单'), btn('回首页', '首页')]]))
        return
    await _send(bot, delivery)

@sv_pig.on_fullmatch(('猪圈', '小猪图鉴', '我的猪圈'), block=True)
async def pig_sty(bot: Bot, ev: Event) -> None:
    await _send(bot, await pigsty(str(ev.user_id), str(ev.bot_id)))

@sv_pig.on_fullmatch(('烤猪', '今日烤猪'), block=True)
async def pig_roast_self(bot: Bot, ev: Event) -> None:
    await _send(bot, await roast_self(str(ev.user_id), str(ev.bot_id), gid(ev)))

@sv_pig.on_command('烤群友', block=True)
async def pig_roast_other(bot: Bot, ev: Event) -> None:
    target_id = ev.at or ''
    await _send(bot, await roast_other(str(ev.user_id), str(ev.bot_id), gid(ev), target_id, short_uid(target_id, '群友')
        ))

@sv_pig.on_command('加急生火', block=True)
async def pig_roast_urgent(bot: Bot, ev: Event) -> None:
    target_id = ev.at or ''
    await _send(bot, await roast_other(str(ev.user_id), str(ev.bot_id), gid(ev), target_id, short_uid(target_id, '群友'
        ), urgent=True))

@sv_pig.on_fullmatch(('昨日小猪', '昨天的小猪'), block=True)
async def pig_yesterday(bot: Bot, ev: Event) -> None:
    await _send(bot, await yesterday_pig(str(ev.user_id), str(ev.bot_id), gid(ev)))

@sv_pig.on_fullmatch(('小猪排行', '猪圈排行'), block=True)
async def pig_rank(bot: Bot, ev: Event) -> None:
    if not cfg_bool('pig_enable'):
        await bot.send(tip('小猪功能未开启。', [[btn('娱乐菜单', '娱乐菜单'), btn('回首页', '首页')]]))
        return
    await _send(bot, await group_rank(str(ev.bot_id), gid(ev), group_label=group_name(ev), user_id=str(ev.user_id)))

@sv_pig.on_command('小猪图鉴详情', block=True)
async def pig_lookup(bot: Bot, ev: Event) -> None:
    keyword = ev.text.strip()
    if not keyword:
        await bot.send(tip('用法：小猪图鉴详情 <名字>', [[btn('今日小猪', '今日小猪'), btn('本群小猪排行', '小猪排行')],
            [btn('回首页', '首页')]]))
        return
    await _send(bot, await lookup_panel(keyword))

@sv_pig_admin.on_fullmatch(('同步小猪资源', '刷新小猪资源'), block=True)
async def pig_sync(bot: Bot, ev: Event) -> None:
    if ev.user_pm != 0:
        await bot.send(tip('只有主人可以同步小猪资源。', [[btn('娱乐菜单', '娱乐菜单'), btn('回首页', '首页')]]))
        return
    result = await sync()
    content = '\n'.join(['## 🐷 小猪资源同步', '', f"- 资源版本：`{result['version'] or '未知'}`",
        f"- 文件总数：{result['total']}", f"- 新下载：**{result['downloaded']}**", f"- 已是最新：{result['skipped']}",
        f"- 失败：{result['failed']}", '', f'- 图鉴：**{len(catalog())}** 只', '', f"> 目录：`{result['dir']}`"])
    await bot.send(panel(content, [[btn('今日小猪', '今日小猪'), btn('本群小猪排行', '小猪排行')], [btn('回首页', '首页'
        )]]))

@sv_pig_admin.on_fullmatch(('强制同步小猪资源',), block=True)
async def pig_sync_force(bot: Bot, ev: Event) -> None:
    if ev.user_pm != 0:
        await bot.send(tip('只有主人可以同步小猪资源。', [[btn('娱乐菜单', '娱乐菜单'), btn('回首页', '首页')]]))
        return
    await bot.send(tip('开始全量重下小猪资源，请稍等……', [[btn('今日小猪', '今日小猪'), btn('本群小猪排行', '小猪排行')
        ], [btn('回首页', '首页')]]))
    result = await sync(force=True)
    await bot.send(panel(f"## 🐷 同步完成\n\n> 下载 {result['downloaded']} / 跳过 {result['skipped']} / 失败 "
        f"{result['failed']}，图鉴 {len(catalog())} 只。", [[btn('今日小猪', '今日小猪'), btn('本群小猪排行', '小猪排行'
        )], [btn('回首页', '首页')]]))
