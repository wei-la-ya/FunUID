"""FunUID 今日超能力命令 —— 命令词与语义严格对齐 ``today-superpower-plugin``。

原版（``apps/todaySuperPower.js`` + ``apps/reviewPm.js``）：
  ``#今日超能力`` / ``#昨日超能力`` / ``#明日超能力``（可加「刷新」，主人限定）
  ``#按下`` / ``#不按``
  ``#评论 <内容>``
  ``#查看评论`` / ``#点赞评论 <id>`` / ``#点踩评论 <id>``
  ``#通过评论 <id>`` / ``#一键通过评论`` / ``#拒绝评论 <id>``（主人）
  ``#待审核评论``（主人）
  私聊别名：``#通过审核 <id>`` / ``#拒绝审核 <id>`` / ``#查看待审核``（主人）
"""

from typing import List, Optional

from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.config import core_config
from gsuid_core.logger import logger
from gsuid_core.models import Event, Message
from gsuid_core.subscribe import gs_subscribe
from gsuid_core.utils.message import send_msg_to_master
from gsuid_core.message_models import Button
from gsuid_core.utils.database.models import Subscribe

from ..utils import superpower as sp
from ..utils.msg import btn, tip, panel, cmd_text, text_msg as text_msg, with_image
from ..funuid_config import cfg_str, cfg_bool
from ..utils.adapter import is_rich, adapter_context
from ..utils.botfilter import FunSV
from ..utils.event_fields import sender_avatar
from ..utils.database.models import FunSuperpowerComment

# 所有人可用
sv_superpower: SV = FunSV("FunUID 超能力", pm=6, priority=5)
# 审核类命令：仅主人（pm=0）
sv_superpower_review: SV = FunSV("FunUID 超能力审核", pm=0, priority=5)
# 「#超能力联系主人」注册的推送地点（Subscribe 表里的一类任务）
REVIEW_TARGET_TASK = "FunUID超能力审核地点"


def _question_buttons() -> List[List[Button]]:
    """题目下方的按钮，版式对齐截图：按下 / 评论 / 不按，再一行查看评论。"""
    return [
        [btn("✅ 按下", "按下"), btn("📝 评论", "评论 ", action=2, enter=False), btn("❌ 不按", "不按")],
        [btn("📖 查看评论", "查看评论")],
    ]


def _panel(text: str, rows: Optional[List[List[Button]]] = None) -> List[Message]:
    return panel(text, rows if rows is not None else _question_buttons())


@sv_superpower.on_regex(r"(刷新)?[今昨明][日天]超能力$", block=True)
async def superpower_show(bot: Bot, ev: Event) -> None:
    """今日 / 昨日 / 明日超能力；带「刷新」时主人可强制换题。"""
    if not cfg_bool("superpower_enable"):
        return

    raw = ev.raw_text.strip()
    bot_id = str(ev.bot_id)
    refresh = "刷新" in raw

    # 原版：只有主人能刷新
    if refresh and ev.user_pm != 0:
        refresh = False

    if "今" in raw:
        if refresh:
            await sp.refresh_day(bot_id, sp.day_key(0))
        await bot.send(_panel(await sp.today_text(bot_id)))
        return

    if "昨" in raw:
        # 昨日是只读视图，不给按钮（原版也只是回一段文字）
        await bot.send(
            tip(
                await sp.yesterday_text(bot_id),
                [[btn("今日超能力", "今日超能力"), btn("查看评论", "查看评论")], [btn("回首页", "首页")]],
            )
        )
        return

    if refresh:
        await sp.refresh_day(bot_id, sp.day_key(1))
    await bot.send(
        tip(
            await sp.tomorrow_text(bot_id),
            [[btn("今日超能力", "今日超能力"), btn("查看评论", "查看评论")], [btn("回首页", "首页")]],
        )
    )


@sv_superpower.on_fullmatch(("按下", "不按"))
async def superpower_action(bot: Bot, ev: Event) -> None:
    """按下 / 不按。回复里带「你选择了 X」（原版 getMsg(select) 的效果）。"""
    if not cfg_bool("superpower_enable"):
        return

    action = "press" if ev.command == "按下" else "notPress"
    select = await sp.set_action(str(ev.bot_id), str(ev.user_id), action)
    await bot.send(_panel(await sp.today_text(str(ev.bot_id), select)))


@sv_superpower.on_command("评论", block=True)
async def superpower_comment(bot: Bot, ev: Event) -> None:
    """提交评论。

    顺序与原版完全一致：空内容静默返回 → 黑名单 → 长度 → 内容审核 →
    落库 → 私聊主人 → 「评论已提交，等待审核~」。
    """
    if not cfg_bool("superpower_enable"):
        return

    message = ev.text.strip()
    if not message:
        return

    user_id = str(ev.user_id)
    bot_id = str(ev.bot_id)

    if sp.is_blacklisted(user_id):
        await bot.send(
            tip(
                sp.BLACKLISTED,
                [[btn("今日超能力", "今日超能力"), btn("查看评论", "查看评论")], [btn("回首页", "首页")]],
            )
        )
        return

    if sp.too_long(message):
        await bot.send(
            tip(
                sp.TOO_LONG,
                [[btn("今日超能力", "今日超能力"), btn("查看评论", "查看评论")], [btn("回首页", "首页")]],
            )
        )
        return

    result = sp.moderate(message)
    if not result["allowed"]:
        await bot.send(
            tip(
                result["reply"],
                [[btn("今日超能力", "今日超能力"), btn("查看评论", "查看评论")], [btn("回首页", "首页")]],
            )
        )
        return

    seq = await sp.add_review(bot_id, user_id, message, sender_avatar(ev))
    if seq is None:
        logger.warning("[FunUID] 超能力评论落库失败")
        await bot.send(
            tip(
                sp.COMMIT_FAILED,
                [[btn("今日超能力", "今日超能力"), btn("查看评论", "查看评论")], [btn("回首页", "首页")]],
            )
        )
        return
    logger.info(f"[FunUID] 超能力评论已落库 #{seq} user={user_id} 内容={message[:30]}")

    if not await _notify_master(seq, message, bot, ev):
        await bot.send(
            tip(
                sp.NO_MASTER,
                [[btn("今日超能力", "今日超能力"), btn("查看评论", "查看评论")], [btn("回首页", "首页")]],
            )
        )
        return

    await bot.send(
        panel(
            sp.COMMIT_OK,
            [[btn("查看评论", "查看评论"), btn("今日超能力", "今日超能力")]],
        )
    )


@sv_superpower_review.on_fullmatch(("超能力联系主人", "超能力设置审核地点"), block=True)
async def superpower_contact_master(bot: Bot, ev: Event) -> None:
    """把当前私聊设为超能力评论的待审推送地点（主人）。

    审核推送固定走私聊：群里发本命令只提示，不登记群会话。
    """
    if not cfg_bool("superpower_enable"):
        return

    if str(ev.user_type or "") != "direct":
        await bot.send(
            tip(
                "待审评论固定推送到主人私聊。请在私聊里发送本命令指定推送会话；"
                "审核命令（通过/拒绝/待审）在群里也能直接用。"
            )
        )
        return

    # 只保留最新注册的这一处，避免多个私聊同时收到待审
    await Subscribe.delete_row(task_name=REVIEW_TARGET_TASK)
    await gs_subscribe.add_subscribe("session", REVIEW_TARGET_TASK, ev)

    await bot.send(
        panel(
            "\n".join(
                [
                    "## ✅ 已设置待审推送地点",
                    "",
                    f"> 之后 `{cmd_text('评论')}` 提交的内容会推送到本私聊，带「通过 / 拒绝」按钮。",
                ]
            ),
            [[btn("今日超能力", "今日超能力"), btn("查看评论", "查看评论")]],
        )
    )


async def _notify_master(
    seq: int, message: str, bot: Optional[Bot] = None, ev: Optional[Event] = None
) -> bool:
    """私聊主人待审通知。

    与原版一致：**没有配置主人时**，看 ``allowPendingWhenNoMaster`` 决定是
    照常收下（只 warn）还是回「评论失败：未配置主人 QQ。」。
    返回 True 表示调用方可以继续回「评论已提交，等待审核~」。
    """
    if not cfg_bool("superpower_pm_enable"):
        logger.info("[FunUID] 超能力待审通知已关闭（superpower_pm_enable=false）")
        return True

    template = cfg_str("superpower_pm_template")
    content = template.replace("{id}", str(seq)).replace("{msg}", sp.safe_comment(message))
    # 模板是部署者可改的配置，默认值里写死了 # 前缀：只对本插件自己的两个审核命令
    # 按 Core 当前前缀重拼，模板里别处一个字不动（默认配置下输出与原来一致）。
    for command in ("通过审核", "拒绝审核"):
        content = content.replace(f"#{command}", cmd_text(command))

    masters = core_config.get_config("masters")
    if not masters:
        logger.warning("[FunUID] 未配置主人，超能力评论已入待审但无人可审")
        return cfg_bool("superpower_allow_no_master")

    # 1) 最先看「#超能力联系主人」注册的私聊（审核推送固定私聊；
    #    历史遗留的群登记忽略）
    targets = await gs_subscribe.get_subscribe(REVIEW_TARGET_TASK)
    target = next(
        (t for t in reversed(list(targets or [])) if str(t.user_type) == "direct"),
        None,
    )
    if target is not None:
        # 私聊消息不能带 permisson=0/specify_user_ids，否则按钮点不动
        owner = _owner_for(str(target.user_type), masters, str(target.user_id))
        logger.info(
            f"[FunUID] 超能力待审 #{seq} 推送到注册地点 "
            f"{target.group_id or target.user_id}（{target.user_type}）"
        )
        # 消息形态按**收件方**适配器构造：评论可能来自 OneBot 群，
        # 主人的审核会话却是 QQ 私聊（跨适配器推送不能跟着提交方降级）
        with adapter_context(str(target.bot_id or ""), str(target.user_type) == "direct"):
            review_msg = panel(content, _review_rows([seq], owner))
        await target.send(review_msg)
        return True

    # 2) 退回主人私聊
    subs = await gs_subscribe.get_subscribe("主人用户")
    if not subs:
        # 没有「主人用户」订阅时 send_msg_to_master 会静默丢弃，主人永远收不到
        logger.warning(
            "[FunUID] 找不到「主人用户」订阅，私聊推送不可用；"
            "回落到当前会话（按钮限主人点击）"
        )
        if bot is not None and cfg_bool("superpower_review_in_group"):
            owner = _owner_for(str(ev.user_type), masters) if ev is not None else ""
            await bot.send(panel(content, _review_rows([seq], owner)))
            return True
        return False

    logger.info(f"[FunUID] 超能力待审 #{seq} 推送给主人（订阅 {len(subs)} 条）")
    # 主人可能分布在多个适配器：只要有一个非富适配器就按纯文本构造，
    # 保证所有主人都能读到命令提示（富适配器上纯文本也完全可用）
    form_bot = next(
        (str(s.bot_id) for s in subs if not is_rich(str(s.bot_id))),
        str(subs[0].bot_id),
    )
    with adapter_context(form_bot, True):
        master_msg = panel(content, _review_rows([seq]))
    await send_msg_to_master(master_msg)
    return True


def _owner_for(user_type: str, masters: List[str], fallback_user_id: str = "") -> str:
    """决定按钮要不要限定「只有某人可点」。

    私聊里必须返回空：QQ 的 permisson=0 + specify_user_ids 在私聊会话中
    对不上号，按钮会直接点不动。
    """
    if str(user_type) == "direct":
        return ""
    return masters[0] if masters else fallback_user_id


def _review_rows(segs: List[int], owner: str = "") -> List[List[Button]]:
    """每条待审评论给「通过 / 拒绝」两个按钮。

    QQ 键盘最多 5 行，所以：≤4 条时逐条排 + 一行操作；>4 条时排前 3 条，
    余下并成一个跳转「全部待审」的按钮。
    """
    rows: List[List[Button]] = []
    shown = segs if len(segs) <= 4 else segs[:3]
    for seq in shown:
        rows.append(
            [
                btn(f"✅ 通过 #{seq}", f"通过评论 {seq}", owner=owner),
                btn(f"❌ 拒绝 #{seq}", f"拒绝评论 {seq}", owner=owner),
            ]
        )
    rest = len(segs) - len(shown)
    if rest > 0:
        rows.append([btn(f"…还有 {rest} 条", "待审核评论")])
    rows.append([btn("📋 全部待审", "待审核评论"), btn("✅ 一键通过", "一键通过评论")])
    return rows[:5]


@sv_superpower.on_fullmatch("查看评论")
async def superpower_view(bot: Bot, ev: Event) -> None:
    """查看已通过的评论（原版是出图，失败时退化成文本）。"""
    if not cfg_bool("superpower_enable"):
        return

    bot_id = str(ev.bot_id)
    approved = await sp.list_approved(bot_id)
    image = await sp.get_review_img(bot_id)
    logger.info(f"[FunUID] 查看评论 bot={bot_id} 已通过={len(approved)} 有图={image is not None}")

    if image is None:
        await bot.send(
            panel(
                sp.NO_COMMENT,
                [[btn("今日超能力", "今日超能力")]],
            )
        )
        return

    # 图 + 点赞踩按钮同一条消息：每条评论一行。
    # 桥接只把前 5 行键盘挂进正文，第 6 行会拆成一条空白消息：
    # >4 条时只排前 3 条赞踩 + 「还有N条」+ 底部行 = 5 行。
    show = 3 if len(approved) > 4 else 4
    rows: List[List[Button]] = []
    for row in approved[:show]:
        rows.append(
            [
                btn(f"👍 赞 #{row.seq}", f"点赞评论 {row.seq}"),
                btn(f"👎 踩 #{row.seq}", f"点踩评论 {row.seq}"),
            ]
        )
    if len(approved) > 4:
        rows.append(
            [btn(f"…还有 {len(approved) - show} 条（点我填编号）", "点赞评论 ", action=2, enter=False)]
        )
    rows.append(
        [
            btn("今日超能力", "今日超能力"),
            btn("📝 评论", "评论 ", action=2, enter=False),
        ]
    )

    await bot.send(
        with_image(
            image,
            panel(
                f"> 点下面的按钮给对应评论点赞 / 点踩（共 {len(approved)} 条）",
                rows,
            ),
        )
    )



@sv_superpower.on_command(("点赞评论", "点踩评论"), block=True)
async def superpower_react(bot: Bot, ev: Event) -> None:
    """点赞评论 <id> / 点踩评论 <id>。"""
    if not cfg_bool("superpower_enable"):
        return

    raw = ev.text.strip()
    if not raw.isdigit():
        await bot.send(
            tip(
                "要{}哪一条呢?".format("点赞" if ev.command == "点赞评论" else "点踩"),
                [[btn("今日超能力", "今日超能力"), btn("查看评论", "查看评论")], [btn("回首页", "首页")]],
            )
        )
        return

    kind = "like" if ev.command == "点赞评论" else "dislike"
    op = "点赞" if kind == "like" else "点踩"
    ok, total = await sp.add_like(str(ev.bot_id), int(raw), str(ev.user_id), kind)

    if total is None:
        await bot.send(
            tip(
                sp.NOT_FOUND,
                [[btn("今日超能力", "今日超能力"), btn("查看评论", "查看评论")], [btn("回首页", "首页")]],
            )
        )
        return
    if not ok:
        await bot.send(
            tip(
                f"已经对这条评论{op}过了~",
                [[btn("今日超能力", "今日超能力"), btn("查看评论", "查看评论")], [btn("回首页", "首页")]],
            )
        )
        return
    await bot.send(
        panel(
            f"{op}成功~",
            [[btn("查看评论", "查看评论"), btn("今日超能力", "今日超能力")]],
        )
    )


@sv_superpower_review.on_command(("通过评论", "拒绝评论"), block=True)
async def superpower_review(bot: Bot, ev: Event) -> None:
    """通过评论 <id> / 拒绝评论 <id>（主人）。"""
    raw = ev.text.strip()
    if not raw.isdigit():
        await bot.send(
            tip(
                f"{sp.NEED_ID}，例：{ev.command} 3",
                [[btn("今日超能力", "今日超能力"), btn("查看评论", "查看评论")], [btn("回首页", "首页")]],
            )
        )
        return

    status = "approved" if ev.command == "通过评论" else "rejected"
    row = await sp.review_comment(str(ev.bot_id), int(raw), status)
    logger.info(
        f"[FunUID] 审核 #{raw} → {status} 结果="
        f"{'None' if row is None else row.status}"
    )
    if row is None:
        await bot.send(
            tip(
                sp.NOT_FOUND,
                [[btn("今日超能力", "今日超能力"), btn("查看评论", "查看评论")], [btn("回首页", "首页")]],
            )
        )
        return
    if row.status != status:
        await bot.send(
            tip(
                f"该评论已审核，结果：{row.status}",
                [[btn("今日超能力", "今日超能力"), btn("查看评论", "查看评论")], [btn("回首页", "首页")]],
            )
        )
        return
    await bot.send(
        tip(
            f"已{'通过' if status == 'approved' else '拒绝'} #{raw}",
            [[btn("今日超能力", "今日超能力"), btn("查看评论", "查看评论")], [btn("回首页", "首页")]],
        )
    )


@sv_superpower_review.on_fullmatch("一键通过评论")
async def superpower_pass_all(bot: Bot, ev: Event) -> None:
    """一键通过评论（主人）。"""
    count = await sp.pass_all(str(ev.bot_id))
    await bot.send(
        tip(
            f"已通过 {count} 条评论~",
            [[btn("今日超能力", "今日超能力"), btn("查看评论", "查看评论")], [btn("回首页", "首页")]],
        )
    )


@sv_superpower_review.on_fullmatch("待审核评论")
async def superpower_pending(bot: Bot, ev: Event) -> None:
    """待审核评论（主人）。"""
    rows = await sp.list_pending(str(ev.bot_id))
    if not rows:
        await bot.send(
            panel("没有待审核评论哦~", [[btn("今日超能力", "今日超能力")]])
        )
        return
    await bot.send(
        panel(
            f"待审核评论：\n{sp.pending_text(rows)}",
            _review_rows([row.seq for row in rows]),
        )
    )


# ---- 私聊别名（原版 apps/reviewPm.js）----


@sv_superpower_review.on_command(("通过审核", "拒绝审核"), block=True)
async def superpower_review_pm(bot: Bot, ev: Event) -> None:
    """通过审核 <id> / 拒绝审核 <id>（原版私聊命令）。"""
    raw = ev.text.strip()
    if not raw.isdigit():
        await bot.send(
            tip(
                f"请带上评论 id，例：{cmd_text('通过审核 3')}",
                [[btn("今日超能力", "今日超能力"), btn("查看评论", "查看评论")], [btn("回首页", "首页")]],
            )
        )
        return

    status = "approved" if ev.command == "通过审核" else "rejected"
    row = await sp.review_comment(str(ev.bot_id), int(raw), status)
    if row is None:
        await bot.send(
            tip(
                sp.NOT_FOUND,
                [[btn("今日超能力", "今日超能力"), btn("查看评论", "查看评论")], [btn("回首页", "首页")]],
            )
        )
        return
    if row.status != status:
        await bot.send(
            tip(
                f"该评论已审核，结果：{row.status}",
                [[btn("今日超能力", "今日超能力"), btn("查看评论", "查看评论")], [btn("回首页", "首页")]],
            )
        )
        return
    await bot.send(
        tip(
            f"已{'通过' if status == 'approved' else '拒绝'} #{raw}",
            [[btn("今日超能力", "今日超能力"), btn("查看评论", "查看评论")], [btn("回首页", "首页")]],
        )
    )


@sv_superpower_review.on_fullmatch("查看待审核")
async def superpower_pending_pm(bot: Bot, ev: Event) -> None:
    """查看待审核（原版私聊命令）。"""
    rows: List[FunSuperpowerComment] = await sp.list_pending(str(ev.bot_id))
    if not rows:
        await bot.send(
            panel(
                "没有待审核评论~",
                [[btn("今日超能力", "今日超能力")]],
            )
        )
        return
    await bot.send(
        panel(
            f"待审核：\n{sp.pending_text(rows)}",
            _review_rows([row.seq for row in rows]),
        )
    )
