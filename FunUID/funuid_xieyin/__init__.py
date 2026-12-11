"""FunUID 谐音梗命令（玩法对齐 xyg-plugin）。

| 命令 | 行为 |
| --- | --- |
| `#谐音梗挑战` | 出新题（覆盖旧题，100 秒限时） |
| `抢答 <答案>` | 抢答：答错不结束，答对结算本题（不自动开下一题） |
| `猜 <答案>` | `抢答` 的兼容别名（须空格分隔，且本群有进行中对局才响应） |
| `#查看答案` | 公布答案并自动开下一题 |
| `#谐音梗排行榜` | 全局 TOP10 |
| `#我的战绩` / `#游玩次数` | 答对 / 抢答 / 被抢答 / 答错 |
| `#结束挑战` | 关闭当前题 |

**注意 `抢答` 的写法**：谐音梗只认 ``抢答 <答案>``（带空格才算答题），
裸 `抢答` 不触发任何玩法，避免误触。
"""

import re

from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event

from ..utils.msg import btn, tip, panel, cmd_text, text_msg as text_msg, with_image
from ..utils.xieyin import (
    Delivery,
    rank as rank,
    guess,
    reveal,
    my_stats,
    rank_view,
    has_running,
    new_question,
    end_challenge,
    ensure_assets,
)
from ..utils.botfilter import FunSV
from ..utils.rank_card import send_rank
from ..utils.event_fields import gid, is_private, sender_name

sv_xieyin: SV = FunSV("FunUID 谐音梗", pm=6, priority=5)
# 图包同步是主人操作：独立 pm=0 SV（handler 内再留一道 user_pm 校验）
sv_xieyin_admin: SV = FunSV("FunUID 谐音梗管理", pm=0, priority=5)

# xyg 的抢答正则：抢答 + **至少一个空白** + 答案。
# 不能用 \s*：那样「抢答机多少钱」这种闲聊也会触发答题。
ANSWER_PATTERN = r"^抢答\s+(.+)$"

# 「猜」别名同样要求空格分隔：on_command 是 startswith 匹配，
# 「猜你喜欢」也会进处理函数，所以函数内再用这条正则把无空格的挡掉。
GUESS_PATTERN = re.compile(r"^[#/]?猜\s+(.+)$")


async def _send_all(bot: Bot, deliveries: list[Delivery]) -> None:
    """按顺序发多条（结果 + 下一题），每条都是「图 + 面板」**合成一条消息**。

    早先是「先发图片、再发正文」两条：适配器对「图片段 + markdown 段」混发会吞正文，
    所以拆开绕过去。但 ``msg.with_image`` 正是为这件事写的 —— 它把 markdown 段降级成
    text 段，合并后一条消息就能同时带图、文案和按钮（钓鱼/开箱都用这套）。
    """
    for delivery in deliveries:
        await bot.send(with_image(delivery.image, delivery.messages))


@sv_xieyin.on_fullmatch(("谐音梗挑战", "谐音梗", "谐音梗出题"), block=True)
async def xieyin_new(bot: Bot, ev: Event) -> None:
    """出一题：图 + 题面 + 按钮**一条消息**（with_image 合并）。"""
    delivery = await new_question(
        bot, str(ev.bot_id), gid(ev), starter_id=str(ev.user_id)
    )
    await bot.send(with_image(delivery.image, delivery.messages))


@sv_xieyin.on_regex(ANSWER_PATTERN, block=True)
async def xieyin_rob(bot: Bot, ev: Event) -> None:
    """`抢答 <答案>`：正则带分组，答案从 regex_group 取。"""
    text = ev.regex_group[0] if ev.regex_group else ev.text
    await _send_all(
        bot,
        await guess(
            bot,
            str(ev.user_id),
            sender_name(ev),
            str(ev.bot_id),
            gid(ev),
            text,
        ),
    )


@sv_xieyin.on_command("猜", block=True)
async def xieyin_guess(bot: Bot, ev: Event) -> None:
    """`猜 <答案>`：老命令，保留兼容。

    两道闸，避免与其他玩法 / 日常聊天冲突：
    1. 必须空格分隔（``猜 答案``），「猜你喜欢」这类句子静默跳过；
    2. 本群没有进行中的谐音梗对局时也静默跳过，不回「当前没有题目」。
    """
    match = GUESS_PATTERN.match(ev.raw_text.strip())
    if match is None:
        return
    if not has_running(str(ev.bot_id), gid(ev), str(ev.user_id)):
        return
    text = match.group(1).strip()
    if text.startswith("谐音梗"):
        text = text[len("谐音梗") :].strip()
    await _send_all(
        bot,
        await guess(
            bot,
            str(ev.user_id),
            sender_name(ev),
            str(ev.bot_id),
            gid(ev),
            text,
        ),
    )


@sv_xieyin.on_fullmatch(("查看答案", "#查看答案", "谐音梗答案"), block=True)
async def xieyin_answer(bot: Bot, ev: Event) -> None:
    """公布答案并自动开下一题（群聊里只有出题人能点，私聊不限制）。"""
    await _send_all(
        bot,
        await reveal(
            bot,
            str(ev.bot_id),
            gid(ev),
            user_id=str(ev.user_id),
            group_chat=not is_private(ev),
        ),
    )


@sv_xieyin.on_fullmatch(("谐音梗排行榜", "谐音梗排行", "谐音梗榜"), block=True)
async def xieyin_rank(bot: Bot, ev: Event) -> None:
    """全服排行（出图，跨群按人汇总）。"""
    await send_rank(
        bot,
        await rank_view(str(ev.bot_id), str(ev.user_id), nickname=sender_name(ev)),
    )


@sv_xieyin.on_fullmatch(("本群谐音梗排行", "本群谐音梗榜"), block=True)
async def xieyin_rank_group(bot: Bot, ev: Event) -> None:
    """本群排行：私聊没有群维度，只提示去看全服榜。"""
    if is_private(ev):
        await bot.send(
            panel(
                f"私聊没有本群排行，发 `{cmd_text('谐音梗排行榜')}` 看全服榜。",
                [[btn("全服排行", "谐音梗排行榜"), btn("谐音梗挑战", "谐音梗挑战")]],
            )
        )
        return
    await send_rank(
        bot,
        await rank_view(
            str(ev.bot_id), str(ev.user_id), gid(ev), sender_name(ev)
        ),
    )


@sv_xieyin.on_fullmatch(("我的战绩", "游玩次数", "谐音梗战绩"), block=True)
async def xieyin_stats(bot: Bot, ev: Event) -> None:
    """我的战绩。"""
    await bot.send(
        await my_stats(str(ev.user_id), str(ev.bot_id), sender_name(ev))
    )


@sv_xieyin_admin.on_fullmatch(("同步谐音梗图", "同步谐音梗图片", "同步谐音梗资源"), block=True)
async def xieyin_sync_images(bot: Bot, ev: Event) -> None:
    """主人专用：从外置资源库强制刷新题图 + 题库（仓库不带图，本地缺失时启动也会自动补）。"""
    if ev.user_pm != 0:
        await bot.send(
            tip(
                "只有主人可以同步谐音梗资源。",
                [[btn("谐音梗挑战", "谐音梗挑战"), btn("谐音梗排行榜", "谐音梗排行榜")], [btn("回首页", "首页")]],
            )
        )
        return

    await bot.send(
        tip(
            "开始从外置资源库同步谐音梗题图与题库，请稍等……",
            [[btn("谐音梗挑战", "谐音梗挑战"), btn("谐音梗排行榜", "谐音梗排行榜")], [btn("回首页", "首页")]],
        )
    )
    changed, images, failed = await ensure_assets(force=True)
    await bot.send(
        panel(
            "\n".join(
                [
                    "## 🖼️ 谐音梗资源同步",
                    "",
                    f"> 本次更新 **{changed}** 次　本地图片 **{images}** 张　失败 **{failed}**",
                    "",
                    "> 题库与图片 URL 表一并刷新；之后再出题优先用本地图，不用每次联网。",
                ]
            ),
            [[btn("谐音梗挑战", "谐音梗挑战"), btn("回首页", "首页")]],
        )
    )


@sv_xieyin.on_fullmatch(("结束挑战", "谐音梗结束"), block=True)
async def xieyin_end(bot: Bot, ev: Event) -> None:
    """结束当前题。"""
    await bot.send(
        await end_challenge(
            str(ev.bot_id),
            gid(ev),
            str(ev.user_id),
            group_chat=not is_private(ev),
        )
    )
