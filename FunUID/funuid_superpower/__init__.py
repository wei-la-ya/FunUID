from typing import List, Optional

from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.config import core_config
from gsuid_core.logger import logger
from gsuid_core.models import Event, Message
from gsuid_core.subscribe import gs_subscribe
from gsuid_core.message_models import Button
from gsuid_core.utils.database.models import Subscribe

from ..utils import superpower as sp
from ..utils.msg import btn, tip, panel, cmd_text, text_msg as text_msg, with_image
from ..funuid_config import cfg_str, cfg_bool
from ..utils.adapter import adapter_context
from ..utils.botfilter import FunSV
from ..utils.event_fields import sender_avatar
from ..utils.database.models import FunSuperpowerComment

sv_superpower: SV = FunSV('FunUID 超能力', pm=6, priority=5)
sv_superpower_review: SV = FunSV('FunUID 超能力审核', pm=0, priority=5)
REVIEW_TARGET_TASK = 'FunUID超能力审核地点'
def _question_buttons() -> List[List[Button]]:
    return [[btn('✅ 按下', '按下'), btn('📝 评论', '评论 ', action=2, enter=False), btn('❌ 不按', '不按')], [btn(
        '📖 查看评论', '查看评论')]]
def _panel(text: str, rows: Optional[List[List[Button]]]=None) -> List[Message]:
    return panel(text, rows if rows is not None else _question_buttons())
@sv_superpower.on_regex('^[今昨明][日天]超能力$', block=True)
async def superpower_show(bot: Bot, ev: Event) -> None:
    if not cfg_bool('superpower_enable'):
        return
    raw = ev.raw_text.strip()
    bot_id = str(ev.bot_id)
    if '今' in raw:
        await bot.send(_panel(await sp.today_text(bot_id)))
        return
    if '昨' in raw:
        await bot.send(tip(await sp.yesterday_text(bot_id), [[btn('今日超能力', '今日超能力'), btn('查看评论',
            '查看评论')], [btn('回首页', '首页')]]))
        return
    await bot.send(tip(await sp.tomorrow_text(bot_id), [[btn('今日超能力', '今日超能力'), btn('查看评论', '查看评论')],
        [btn('回首页', '首页')]]))
@sv_superpower.on_fullmatch(('按下', '不按'))
async def superpower_action(bot: Bot, ev: Event) -> None:
    if not cfg_bool('superpower_enable'):
        return
    action = 'press' if ev.command == '按下' else 'notPress'
    select = await sp.set_action(str(ev.bot_id), str(ev.user_id), action)
    await bot.send(_panel(await sp.today_text(str(ev.bot_id), select)))
@sv_superpower.on_command('评论', block=True)
async def superpower_comment(bot: Bot, ev: Event) -> None:
    if not cfg_bool('superpower_enable'):
        return
    message = ev.text.strip()
    if not message:
        return
    user_id = str(ev.user_id)
    bot_id = str(ev.bot_id)
    if sp.is_blacklisted(user_id):
        await bot.send(tip(sp.BLACKLISTED, [[btn('今日超能力', '今日超能力'), btn('查看评论', '查看评论')], [btn(
            '回首页', '首页')]]))
        return
    if sp.too_long(message):
        await bot.send(tip(sp.TOO_LONG, [[btn('今日超能力', '今日超能力'), btn('查看评论', '查看评论')], [btn('回首页',
            '首页')]]))
        return
    result = sp.moderate(message)
    if not result['allowed']:
        await bot.send(tip(result['reply'], [[btn('今日超能力', '今日超能力'), btn('查看评论', '查看评论')], [btn(
            '回首页', '首页')]]))
        return
    row_id = await sp.add_review(bot_id, user_id, message, sender_avatar(ev))
    if row_id is None:
        logger.warning('[FunUID] 超能力评论落库失败')
        await bot.send(tip(sp.COMMIT_FAILED, [[btn('今日超能力', '今日超能力'), btn('查看评论', '查看评论')], [btn(
            '回首页', '首页')]]))
        return
    logger.info(f'[FunUID] 超能力评论已落库 #{row_id} user={user_id} 内容={message[:30]}')
    if not await _notify_master(row_id, message, bot, ev):
        await bot.send(tip(f"评论已提交到待审列表，但暂时没推送到主人，主人可发 `{cmd_text('待审核评论')}` 查看。", [[btn(
            '今日超能力', '今日超能力'), btn('查看评论', '查看评论')], [btn('回首页', '首页')]]))
        return
    await bot.send(panel(sp.COMMIT_OK, [[btn('查看评论', '查看评论'), btn('今日超能力', '今日超能力')]]))
@sv_superpower_review.on_fullmatch(('超能力联系主人', '超能力设置审核地点'), block=True)
async def superpower_contact_master(bot: Bot, ev: Event) -> None:
    if not cfg_bool('superpower_enable'):
        return
    if str(ev.user_type or '') != 'direct':
        await bot.send(tip(
            '待审评论固定推送到主人私聊。请在私聊里发送本命令指定推送会话；审核命令（通过/拒绝/待审）在群里也能直接用。'
            ))
        return
    await Subscribe.delete_row(task_name=REVIEW_TARGET_TASK)
    await gs_subscribe.add_subscribe('session', REVIEW_TARGET_TASK, ev)
    await bot.send(panel('\n'.join(['## ✅ 已设置待审推送地点', '',
        f"> 之后 `{cmd_text('评论')}` 提交的内容会推送到本私聊，带「通过 / 拒绝」按钮。"]), [[btn('今日超能力',
        '今日超能力'), btn('查看评论', '查看评论')]]))
@sv_superpower_review.on_fullmatch('刷新今日超能力', block=True)
async def superpower_refresh_today(bot: Bot, ev: Event) -> None:
    if not cfg_bool('superpower_enable'):
        return
    bot_id = str(ev.bot_id)
    await sp.refresh_day(bot_id, sp.day_key(0))
    refreshed = await sp.today_text(bot_id)
    await bot.send(_panel(f'## ✅ 今日超能力已刷新\n\n{refreshed}'))
async def _notify_master(row_id: int, message: str, bot: Optional[Bot]=None, ev: Optional[Event]=None) -> bool:
    if not cfg_bool('superpower_pm_enable'):
        logger.info('[FunUID] 超能力待审通知已关闭（superpower_pm_enable=false）')
        return True
    template = cfg_str('superpower_pm_template')
    content = template.replace('{id}', str(row_id)).replace('{msg}', sp.safe_comment(message))
    for command in ('通过审核', '拒绝审核'):
        content = content.replace(f'#{command}', cmd_text(command))
    masters = core_config.get_config('masters')
    if not masters:
        logger.warning('[FunUID] 未配置主人，超能力评论已入待审但无人可审')
        return cfg_bool('superpower_allow_no_master')
    targets = await gs_subscribe.get_subscribe(REVIEW_TARGET_TASK)
    target = next((t for t in reversed(list(targets or [])) if str(t.user_type) == 'direct'), None)
    if target is not None:
        owner = _owner_for(str(target.user_type), masters, str(target.user_id))
        with adapter_context(str(target.bot_id or ''), str(target.user_type) == 'direct', ws_bot_id=str(getattr(target,
            'WS_BOT_ID', '') or '')):
            review_msg = panel(content, _review_rows([row_id], owner))
        if await _try_subscribe_send(target, review_msg):
            logger.info(f'[FunUID] 超能力待审 #{row_id} 已推送到注册地点 {target.group_id or target.user_id}')
            return True
        logger.warning(f'[FunUID] 超能力待审 #{row_id} 推送到注册地点失败，改试主人订阅或当前会话')
    subs = await gs_subscribe.get_subscribe('主人用户')
    for sub in subs or []:
        form_bot = str(sub.bot_id or '')
        with adapter_context(form_bot, True, ws_bot_id=str(getattr(sub, 'WS_BOT_ID', '') or '')):
            master_msg = panel(content, _review_rows([row_id]))
        if await _try_subscribe_send(sub, master_msg):
            logger.info(f'[FunUID] 超能力待审 #{row_id} 已推送给主人订阅')
            return True
    if bot is not None and cfg_bool('superpower_review_in_group'):
        owner = _owner_for(str(ev.user_type), masters) if ev is not None else ''
        try:
            await bot.send(panel(content, _review_rows([row_id], owner)))
            return True
        except Exception as exc:
            logger.warning(f'[FunUID] 超能力待审 #{row_id} 会话兜底发送失败: {exc!r}')
    logger.warning(f'[FunUID] 超能力待审 #{row_id} 所有推送渠道均失败')
    return False
async def _try_subscribe_send(sub, messages) -> bool:
    try:
        ret = await sub.send(messages)
    except Exception as exc:
        logger.warning(f'[FunUID] 待审推送异常: {exc!r}')
        return False
    if ret == -1:
        logger.warning('[FunUID] 待审推送返回 -1（订阅连接离线或不匹配）')
        return False
    return True
def _owner_for(user_type: str, masters: List[str], fallback_user_id: str='') -> str:
    if str(user_type) == 'direct':
        return ''
    return masters[0] if masters else fallback_user_id
def _review_rows(row_ids: List[int], owner: str='') -> List[List[Button]]:
    rows: List[List[Button]] = []
    shown = row_ids if len(row_ids) <= 4 else row_ids[:3]
    for rid in shown:
        rows.append([btn(f'✅ 通过 #{rid}', f'通过评论 {rid}', owner=owner), btn(f'❌ 拒绝 #{rid}', f'拒绝评论 {rid}',
            owner=owner)])
    rest = len(row_ids) - len(shown)
    if rest > 0:
        rows.append([btn(f'…还有 {rest} 条', '待审核评论')])
    rows.append([btn('📋 全部待审', '待审核评论'), btn('✅ 一键通过', '一键通过评论')])
    return rows[:5]
def _parse_row_id(raw: str) -> Optional[int]:
    text = raw.strip()
    if not (text.isascii() and text.isdigit() and len(text) <= 12):
        return None
    return int(text)
@sv_superpower.on_fullmatch('查看评论')
async def superpower_view(bot: Bot, ev: Event) -> None:
    if not cfg_bool('superpower_enable'):
        return
    bot_id = str(ev.bot_id)
    approved = await sp.list_approved(bot_id)
    image = await sp.get_review_img(bot_id)
    logger.info(f'[FunUID] 查看评论 bot={bot_id} 已通过={len(approved)} 有图={image is not None}')
    if image is None:
        await bot.send(panel(sp.NO_COMMENT, [[btn('今日超能力', '今日超能力')]]))
        return
    show = 3 if len(approved) > 4 else 4
    rows: List[List[Button]] = []
    for row in approved[:show]:
        rows.append([btn(f'👍 赞 #{row.seq}', f'点赞评论 {row.seq} {row.id} {row.created_at}'), btn(
            f'👎 踩 #{row.seq}', f'点踩评论 {row.seq} {row.id} {row.created_at}')])
    if len(approved) > 4:
        rows.append([btn(f'…还有 {len(approved) - show} 条（点我填编号）', '点赞评论 ', action=2, enter=False)])
    rows.append([btn('今日超能力', '今日超能力'), btn('📝 评论', '评论 ', action=2, enter=False)])
    await bot.send(with_image(image, panel(f'> 点下面的按钮给对应评论点赞 / 点踩（共 {len(approved)} 条）', rows)))
@sv_superpower.on_command(('点赞评论', '点踩评论'), block=True)
async def superpower_react(bot: Bot, ev: Event) -> None:
    if not cfg_bool('superpower_enable'):
        return
    parts = ev.text.strip().split()
    if not (1 <= len(parts) <= 3 and all(p.isascii() and p.isdigit() for p in parts) and len(parts[0]) <= 9 and (
        len(parts) < 2 or len(parts[1]) <= 12) and (len(parts) < 3 or len(parts[2]) <= 12)):
        await bot.send(tip('要{}哪一条呢?'.format('点赞' if ev.command == '点赞评论' else '点踩'), [[btn('今日超能力',
            '今日超能力'), btn('查看评论', '查看评论')], [btn('回首页', '首页')]]))
        return
    kind = 'like' if ev.command == '点赞评论' else 'dislike'
    op = '点赞' if kind == 'like' else '点踩'
    row_id = int(parts[1]) if len(parts) >= 2 else None
    created_at = int(parts[2]) if len(parts) == 3 else 0
    ok, total = await sp.add_like(str(ev.bot_id), int(parts[0]), str(ev.user_id), kind, row_id=row_id, created_at=
        created_at)
    if total is None:
        await bot.send(tip(sp.NOT_FOUND, [[btn('今日超能力', '今日超能力'), btn('查看评论', '查看评论')], [btn('回首页',
            '首页')]]))
        return
    if not ok:
        await bot.send(tip(f'已经对这条评论{op}过了~', [[btn('今日超能力', '今日超能力'), btn('查看评论', '查看评论')],
            [btn('回首页', '首页')]]))
        return
    await bot.send(panel(f'{op}成功~', [[btn('查看评论', '查看评论'), btn('今日超能力', '今日超能力')]]))
@sv_superpower_review.on_command(('通过评论', '拒绝评论'), block=True)
async def superpower_review(bot: Bot, ev: Event) -> None:
    row_id = _parse_row_id(ev.text)
    if row_id is None:
        await bot.send(tip(f'{sp.NEED_ID}，例：{ev.command} 3', [[btn('今日超能力', '今日超能力'), btn('查看评论',
            '查看评论')], [btn('回首页', '首页')]]))
        return
    status = 'approved' if ev.command == '通过评论' else 'rejected'
    row = await sp.review_comment_by_id(row_id, status)
    logger.info(f"[FunUID] 审核 #{row_id} → {status} 结果={('None' if row is None else row.status)}")
    if row is None:
        await bot.send(tip(sp.NOT_FOUND, [[btn('今日超能力', '今日超能力'), btn('查看评论', '查看评论')], [btn('回首页',
            '首页')]]))
        return
    if row.status != status:
        await bot.send(tip(f'该评论已审核，结果：{row.status}', [[btn('今日超能力', '今日超能力'), btn('查看评论',
            '查看评论')], [btn('回首页', '首页')]]))
        return
    await bot.send(tip(f"已{('通过' if status == 'approved' else '拒绝')} #{row_id}", [[btn('今日超能力', '今日超能力'),
        btn('查看评论', '查看评论')], [btn('回首页', '首页')]]))
@sv_superpower_review.on_fullmatch('一键通过评论')
async def superpower_pass_all(bot: Bot, ev: Event) -> None:
    count = await sp.pass_all_review()
    await bot.send(tip(f'已通过 {count} 条评论~', [[btn('今日超能力', '今日超能力'), btn('查看评论', '查看评论')], [btn(
        '回首页', '首页')]]))
@sv_superpower_review.on_fullmatch('待审核评论')
async def superpower_pending(bot: Bot, ev: Event) -> None:
    rows = await sp.list_pending_review()
    if not rows:
        await bot.send(panel('没有待审核评论哦~', [[btn('今日超能力', '今日超能力')]]))
        return
    await bot.send(panel(f'待审核评论：\n{sp.pending_text(rows)}', _review_rows([int(row.seq) for row in rows if row.seq])))
@sv_superpower_review.on_command(('通过审核', '拒绝审核'), block=True)
async def superpower_review_pm(bot: Bot, ev: Event) -> None:
    row_id = _parse_row_id(ev.text)
    if row_id is None:
        await bot.send(tip(f"请带上评论编号，例：{cmd_text('通过审核 3')}", [[btn('今日超能力', '今日超能力'), btn(
            '查看评论', '查看评论')], [btn('回首页', '首页')]]))
        return
    status = 'approved' if ev.command == '通过审核' else 'rejected'
    row = await sp.review_comment_by_id(row_id, status)
    if row is None:
        await bot.send(tip(sp.NOT_FOUND, [[btn('今日超能力', '今日超能力'), btn('查看评论', '查看评论')], [btn('回首页',
            '首页')]]))
        return
    if row.status != status:
        await bot.send(tip(f'该评论已审核，结果：{row.status}', [[btn('今日超能力', '今日超能力'), btn('查看评论',
            '查看评论')], [btn('回首页', '首页')]]))
        return
    await bot.send(tip(f"已{('通过' if status == 'approved' else '拒绝')} #{row_id}", [[btn('今日超能力', '今日超能力'),
        btn('查看评论', '查看评论')], [btn('回首页', '首页')]]))
@sv_superpower_review.on_fullmatch('查看待审核')
async def superpower_pending_pm(bot: Bot, ev: Event) -> None:
    rows: List[FunSuperpowerComment] = await sp.list_pending_review()
    if not rows:
        await bot.send(panel('没有待审核评论~', [[btn('今日超能力', '今日超能力')]]))
        return
    await bot.send(panel(f'待审核：\n{sp.pending_text(rows)}', _review_rows([int(row.seq) for row in rows if row.seq])))
