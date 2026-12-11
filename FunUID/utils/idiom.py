"""FunUID 成语接龙：群聊多人一局制，内置近 5 万条词库，允许同音接。

**规则**

- `#成语接龙`：开局。系统随机给一个**有后继可接**的起始成语，全群共享一条链。
- `#接龙 成语`：接一个成语。判定依次是
  1. 词库里有没有 → 没有就提示（不结束链）；
  2. 本轮用没用过 → 用过就提示；
  3. 首字接不接得上（同字，或开同音时首音节 == 上一个末音节）→ 接不上就提示；
  4. 都通过 → 链 append、写战绩、发积分、**重挂断链定时器**、回成功面板。
- `#接龙提示`：给一个当前可接的成语示例，帮卡住的人。
- `#结束接龙`：主动结束本轮并结算。
- 断链超时：``idiom_timeout`` 秒没人接上 → 结算公告（链长 / 参与人数）、摘局、记冷却。
- `#成语接龙排行` / `#本群成语接龙排行`：按接龙成功数出图（单位「个」）。

**工程实现（沿用 xieyin / gomoku 做法）**

- 局内状态放进程内存（``ROUNDS`` key=(bot_id, group_id)，私聊按人隔离），重启即作废；
- 战绩落 ``FunIdiomScore``，积分走 ``award_points``；
- 断链定时器用 ``TaskGroup.schedule`` + 身份判断防误杀（每次成功接龙重挂，照 gomoku ``_arm``）；
- 开局冷却用 ``RoundCooldown("idiom_cooldown")``；
- 不出图，纯文本面板；所有回复开头艾特触发人（私聊不艾特）。
"""

import time
import random
import asyncio
import unicodedata
from typing import Set, Dict, List, Tuple, Optional
from pathlib import Path
from dataclasses import field, dataclass

from gsuid_core.bot import Bot
from gsuid_core.logger import logger
from gsuid_core.models import Message

from ..utils.msg import btn, tip, panel, cmd_text, at_panel_head
from ..utils.points import point_line, award_points
from ..funuid_config import cfg_int, cfg_bool
from ..utils.cooldown import RoundCooldown
from ..utils.lifecycle import TaskGroup
from ..utils.rank_card import (
    RANK_LIMIT,
    RankRow,
    RankDelivery,
    rank_card,
    my_rank_line,
)
from ..utils.event_fields import short_uid
from ..utils.database.models import FunIdiomScore
from ..utils.resource.RESOURCE_PATH import PLUGIN_ROOT

IDIOMS_PATH: Path = PLUGIN_ROOT / "resources" / "idiom" / "idioms.txt"

# 群 key -> 进行中的一局（私聊 key 的第二维是 "d:<user_id>"，按人隔离）
ROUNDS: Dict[Tuple[str, str], "Round"] = {}
# 开局冷却（一局结束记一次）
COOLDOWN = RoundCooldown("idiom_cooldown")
# 断链定时器必须持有引用，否则可能被 GC
TASKS = TaskGroup("成语接龙")
# 正在开局的群：冷却可配成 0，靠它挡住同一秒内的第二次开局
_PENDING: Set[Tuple[str, str]] = set()

# 词库：word -> (首音节, 尾音节)，模块级缓存只加载一次
_WORDS: Dict[str, Tuple[str, str]] = {}
# 首音节 / 首字 -> 成语列表（找后继、出提示用）
_BY_FIRST_SYL: Dict[str, List[str]] = {}
_BY_FIRST_CHAR: Dict[str, List[str]] = {}
# 有后继可接的起始成语候选（同音开 / 关两套，避免开局即死路）
_STARTABLE_HOMO: List[str] = []
_STARTABLE_STRICT: List[str] = []
_LOADED = False


@dataclass
class Round:
    """进行中的一局：全群共享一条链。"""

    key: Tuple[str, str]
    bot: Optional[Bot]
    bot_id: str
    group_id: str
    group_chat: bool
    starter_id: str
    chain: List[str]
    used: Set[str]
    started_at: float
    # 成功接龙过的人（user_id -> 昵称），结算「参与人数」用
    participants: Dict[str, str] = field(default_factory=dict)
    task: Optional[asyncio.Task] = None


# ---------------- 词库 ----------------


def _parse_line(line: str) -> Optional[Tuple[str, str, str]]:
    """一行 ``成语 首音节 尾音节``；结构不对就丢掉。"""
    parts = line.rsplit(" ", 2)
    if len(parts) != 3:
        return None
    word, first, last = (part.strip() for part in parts)
    if not word or not first or not last:
        return None
    return word, first, last


def _build(raw: str) -> None:
    """把词库文本灌进模块级缓存，并预计算首字 / 首音节索引与起始候选。"""
    global _WORDS, _BY_FIRST_SYL, _BY_FIRST_CHAR, _STARTABLE_HOMO, _STARTABLE_STRICT

    words: Dict[str, Tuple[str, str]] = {}
    by_syl: Dict[str, List[str]] = {}
    by_char: Dict[str, List[str]] = {}
    for line in raw.splitlines():
        parsed = _parse_line(line)
        if parsed is None:
            continue
        word, first, last = parsed
        if word in words:
            continue
        words[word] = (first, last)
        by_syl.setdefault(first, []).append(word)
        by_char.setdefault(word[0], []).append(word)

    _WORDS = words
    _BY_FIRST_SYL = by_syl
    _BY_FIRST_CHAR = by_char
    # 同字可接：末字在首字集合里；同音可接：末音节在首音节集合里
    _STARTABLE_STRICT = [word for word in words if word[-1] in by_char]
    _STARTABLE_HOMO = [
        word for word, (_first, last) in words.items() if word[-1] in by_char or last in by_syl
    ]


def _load_and_build() -> None:
    """读词库 + 建索引（同步，整体放工作线程，避免首次加载卡事件循环）。"""
    raw = IDIOMS_PATH.read_text(encoding="utf-8")
    _build(raw)


async def idioms() -> Dict[str, Tuple[str, str]]:
    """读词库（首次调用加载，之后走内存）；坏词库不炸开局。"""
    global _LOADED
    if _LOADED:
        return _WORDS

    _LOADED = True
    if not IDIOMS_PATH.exists():
        logger.warning(f"[FunUID] 成语接龙词库缺失: {IDIOMS_PATH}")
        return _WORDS
    try:
        await asyncio.to_thread(_load_and_build)
    except OSError as exc:
        logger.warning(f"[FunUID] 成语接龙词库加载失败: {exc}")
        return _WORDS
    return _WORDS


def _pick_start() -> Optional[str]:
    """随机挑一个有后继可接的起始成语（按当前同音开关选候选池）。"""
    pool = _STARTABLE_HOMO if cfg_bool("idiom_homophone") else _STARTABLE_STRICT
    return random.choice(pool) if pool else None


def _successors(prev: str, used: Set[str]) -> List[str]:
    """当前可接的成语（同字 + 同音，去掉本轮用过的）。"""
    last_char = prev[-1]
    last_syl = _WORDS[prev][1]
    pool = set(_BY_FIRST_CHAR.get(last_char, ()))
    if cfg_bool("idiom_homophone"):
        pool |= set(_BY_FIRST_SYL.get(last_syl, ()))
    pool -= used
    return sorted(pool)


# ---------------- 工具 ----------------


def _key(bot_id: str, group_id: str, user_id: str = "") -> Tuple[str, str]:
    # 私聊没有群维度：按人隔离，否则所有私聊共用一个空群 key 会互相挡局
    if group_id:
        return (bot_id, group_id)
    return (bot_id, f"d:{user_id}")


def _timeout_seconds() -> int:
    return max(1, cfg_int("idiom_timeout"))


def _normalize(text: str) -> str:
    """去所有空白 + 全角转半角，玩家多打的空格 / 全角不影响判定。"""
    raw = unicodedata.normalize("NFKC", str(text or ""))
    return "".join(char for char in raw if not char.isspace())


def _require(prev: str, homo: bool) -> str:
    """「要接 X 字 / 音开头」的文案。"""
    last_char = prev[-1]
    last_syl = _WORDS[prev][1]
    if homo:
        return f"要接『{last_char}』字（或同音 {last_syl}）开头的成语"
    return f"要接『{last_char}』字开头的成语"


def _next_text(prev: str, homo: bool) -> str:
    last_char = prev[-1]
    last_syl = _WORDS[prev][1]
    if homo:
        return f"接『{last_char}』字（同音 {last_syl} 也可）开头"
    return f"接『{last_char}』字开头"


def _at_tip(content: str, rows, user_id: str, group_chat: bool) -> List[Message]:
    at, at_msgs = at_panel_head(user_id, group_chat)
    return at_msgs + tip(f"{at}{content}", rows)


def _at_panel(content: str, rows, user_id: str, group_chat: bool) -> List[Message]:
    at, at_msgs = at_panel_head(user_id, group_chat)
    return at_msgs + panel(f"{at}{content}", rows)


# 接龙 / 提示按钮：接龙要玩家补成语，enter=False 只填输入框
def _play_rows(with_end: bool = False) -> List[List]:
    rows = [[btn("接龙", "接龙 ", enter=False), btn("提示", "接龙提示")]]
    if with_end:
        rows.append([btn("结束接龙", "结束接龙")])
    return rows


def _disabled(user_id: str, group_chat: bool) -> List[Message]:
    return _at_tip("成语接龙功能未开启。", [[btn("娱乐菜单", "娱乐菜单")]], user_id, group_chat)


def _no_round(user_id: str, group_chat: bool) -> List[Message]:
    return _at_tip(
        f"当前没有进行中的接龙，发 `{cmd_text('成语接龙')}` 开局。",
        [[btn("成语接龙", "成语接龙"), btn("成语接龙排行", "成语接龙排行")]],
        user_id,
        group_chat,
    )


# ---------------- 断链定时器 ----------------


def _cancel(running: Round) -> None:
    TASKS.cancel(running.task)
    running.task = None


def _arm(running: Round) -> None:
    """挂上「断链超时」定时器（每次成功接龙都重挂，照 gomoku _arm）。"""
    _cancel(running)
    running.task = TASKS.schedule(_expire(running))


async def _expire(running: Round) -> None:
    """超时结算：只杀自己这一局的**当前**定时器，防误杀重挂后的新局。"""
    await asyncio.sleep(_timeout_seconds())
    if ROUNDS.get(running.key) is not running or running.task is not asyncio.current_task():
        return
    running.task = None
    messages = _settle(running, f"⏰ {_timeout_seconds()} 秒没人接上，断链了。", running.starter_id)
    if running.bot is not None:
        await running.bot.send(messages)


def _settle(running: Round, reason: str, at_user_id: str) -> List[Message]:
    """结束本轮：撤定时器、记冷却、摘局，回结算公告。"""
    _cancel(running)
    COOLDOWN.mark(running.key)
    if ROUNDS.get(running.key) is running:
        ROUNDS.pop(running.key, None)

    chain_len = len(running.chain)
    content = "\n".join(
        [
            "## 🔗 成语接龙 · 本轮结束",
            "",
            f"> {reason}",
            f"> 本轮最长链：**{chain_len}** 个成语",
            f"> 参与人数：**{len(running.participants)}** 人",
            f"> 最后一个成语：「{running.chain[-1]}」",
        ]
    )
    return _at_panel(
        content,
        [
            [btn("再来一局", "成语接龙"), btn("成语接龙排行", "成语接龙排行")],
            [btn("娱乐菜单", "娱乐菜单")],
        ],
        at_user_id,
        running.group_chat,
    )


# ---------------- 开局 ----------------


async def start(
    bot: Optional[Bot],
    bot_id: str,
    group_id: str,
    user_id: str,
    nickname: str = "",
    group_chat: bool = True,
) -> List[Message]:
    """`#成语接龙`：开局。已有一局就提示进行中（不顶掉旧局，避免误丢链）。"""
    if not cfg_bool("idiom_enable"):
        return _disabled(user_id, group_chat)

    key = _key(bot_id, group_id, user_id)
    left = COOLDOWN.left(key)
    if left > 0:
        return _at_tip(
            f"⏳ 开局太快了，{int(left) + 1} 秒后再来。",
            [[btn("成语接龙排行", "成语接龙排行"), btn("娱乐菜单", "娱乐菜单")]],
            user_id,
            group_chat,
        )
    if ROUNDS.get(key) is not None:
        busy = (
            "⏳ 你还有上一局接龙没结束，先接完这局吧。"
            if not group_id
            else "⏳ 本群已有一局接龙在进行，先接完这局吧。"
        )
        return _at_tip(busy, _play_rows(with_end=True), user_id, group_chat)
    if key in _PENDING:
        return _at_tip("⏳ 正在开局，稍等一下再发。", _play_rows(), user_id, group_chat)

    # 同步占位：检查完立刻占住（下面要 await 读词库，期间别的请求会看到它）
    _PENDING.add(key)
    try:
        words = await idioms()
        if not words:
            return _at_tip("词库为空，暂时开不了局。", [[btn("娱乐菜单", "娱乐菜单")]], user_id, group_chat)
        word = _pick_start()
        if word is None:
            return _at_tip("词库里找不到有后继的起始成语。", [[btn("娱乐菜单", "娱乐菜单")]], user_id, group_chat)

        running = Round(
            key=key,
            bot=bot,
            bot_id=bot_id,
            group_id=group_id,
            group_chat=group_chat,
            starter_id=user_id,
            chain=[word],
            used={word},
            started_at=time.monotonic(),
        )
        homo = cfg_bool("idiom_homophone")
        last_char = word[-1]
        last_syl = words[word][1]
        req = (
            f"接它的末字『{last_char}』（同音 {last_syl} 也可）开头的成语"
            if homo
            else f"接它的末字『{last_char}』开头的成语"
        )
        content = "\n".join(
            [
                "## 🔗 成语接龙",
                "",
                f"起始成语：**{word}**",
                "",
                f"> {req}，发 `{cmd_text('接龙 成语')}`",
                f"> 断链限时：**{_timeout_seconds()} 秒**没人接上就结算",
            ]
        )
        messages = _at_panel(content, _play_rows(with_end=True), user_id, group_chat)
        ROUNDS[key] = running
        _arm(running)
        return messages
    finally:
        _PENDING.discard(key)


# ---------------- 接龙 ----------------


async def join(
    user_id: str,
    nickname: str,
    bot_id: str,
    group_id: str,
    text: str,
    group_chat: bool = True,
) -> List[Message]:
    """`#接龙 成语`：接一个成语。失败不结束链，成功重挂断链定时器。"""
    if not cfg_bool("idiom_enable"):
        return _disabled(user_id, group_chat)

    key = _key(bot_id, group_id, user_id)
    running = ROUNDS.get(key)
    if running is None:
        return _no_round(user_id, group_chat)

    word = _normalize(text)
    if not word:
        return _at_tip(f"🏃 请输入：`{cmd_text('接龙 成语')}`", _play_rows(), user_id, group_chat)

    words = await idioms()
    # 判定依次：词库有没有 → 本轮用没用过 → 首字接不接得上
    if word not in words:
        return _at_tip(f"❌ 词库里没有这个成语「{word}」，换一个试试。", _play_rows(), user_id, group_chat)
    if word in running.used:
        return _at_tip("❌ 这个成语本轮用过了，换一个。", _play_rows(), user_id, group_chat)

    prev = running.chain[-1]
    homo = cfg_bool("idiom_homophone")
    # 同字，或开同音时首音节 == 上一个末音节
    if not (word[0] == prev[-1] or (homo and words[word][0] == words[prev][1])):
        return _at_tip(f"❌ 接不上！{_require(prev, homo)}。", _play_rows(), user_id, group_chat)

    # 成功：check 与 append 之间没有 await，两人同时接同一个词也不会双计
    running.chain.append(word)
    running.used.add(word)
    running.participants[user_id] = nickname or short_uid(user_id, "选手")
    chain_len = len(running.chain)

    await FunIdiomScore.add_success(user_id, bot_id, group_id, chain_len, nickname)
    gain, total = await award_points(user_id, bot_id, group_id, cfg_int("point_idiom"), nickname)
    _arm(running)

    content = "\n".join(
        [
            "✅ 接上了！",
            "",
            f"**{word}**",
            "",
            f"> 当前链长：**{chain_len}** 个成语",
            f"> {point_line(gain, total)}",
            f"> 下一个：{_next_text(word, homo)}",
        ]
    )
    return _at_panel(content, _play_rows(), user_id, group_chat)


# ---------------- 提示 / 结束 ----------------


async def hint(bot_id: str, group_id: str, user_id: str = "", group_chat: bool = True) -> List[Message]:
    """`#接龙提示`：给一个当前可接的成语示例。"""
    if not cfg_bool("idiom_enable"):
        return _disabled(user_id, group_chat)

    key = _key(bot_id, group_id, user_id)
    running = ROUNDS.get(key)
    if running is None:
        return _no_round(user_id, group_chat)

    await idioms()
    prev = running.chain[-1]
    candidates = _successors(prev, running.used)
    homo = cfg_bool("idiom_homophone")
    if not candidates:
        return _at_tip(
            f"💡 暂时找不到可接的成语了，等断链结算或发 `{cmd_text('结束接龙')}`。",
            [[btn("结束接龙", "结束接龙"), btn("接龙", "接龙 ", enter=False)]],
            user_id,
            group_chat,
        )
    example = random.choice(candidates)
    content = "\n".join(
        [
            "## 💡 接龙提示",
            "",
            f"> 当前{_require(prev, homo)}",
            f"> 示例：**{example}**",
        ]
    )
    return _at_panel(content, _play_rows(), user_id, group_chat)


async def end(bot_id: str, group_id: str, user_id: str = "", group_chat: bool = True) -> List[Message]:
    """`#结束接龙`：主动结束本轮并结算（合作玩法，群里任何人都能结束）。"""
    if not cfg_bool("idiom_enable"):
        return _disabled(user_id, group_chat)

    key = _key(bot_id, group_id, user_id)
    running = ROUNDS.get(key)
    if running is None:
        return _no_round(user_id, group_chat)
    return _settle(running, "✅ 本轮接龙已结束。", user_id)


# ---------------- 排行榜 ----------------


async def rank_view(
    bot_id: str, user_id: str = "", group_id: str = "", nickname: str = ""
) -> RankDelivery:
    """成语接龙排行（出图，按接龙成功数）：``group_id`` 为空 = 全服，否则本群。"""
    if group_id:
        rows_db = await FunIdiomScore.top_group(bot_id, group_id, RANK_LIMIT)
        rows = [
            RankRow(row.user_id, row.nickname or short_uid(row.user_id, "选手"), row.score)
            for row in rows_db
        ]
        title = "🏆 本群成语接龙排行"
        subtitle = f"本群 Top {len(rows)}（按接龙成功数）"
    else:
        rows_raw = await FunIdiomScore.top(bot_id, RANK_LIMIT)
        rows = [RankRow(uid, name or short_uid(uid, "选手"), score) for uid, name, score in rows_raw]
        title = "🏆 成语接龙全服排行"
        subtitle = f"全服 Top {len(rows)}（按接龙成功数）"

    if not rows:
        where = "本群" if group_id else "全服"
        return RankDelivery(
            None,
            panel(
                f"{where}还没有成语接龙战绩，发 `{cmd_text('成语接龙')}` 来一局吧~",
                [
                    [btn("成语接龙", "成语接龙"), btn("全服排行", "成语接龙排行")],
                    [btn("本群排行", "本群成语接龙排行"), btn("娱乐菜单", "娱乐菜单")],
                ],
            ),
        )

    image = await rank_card(title, subtitle, rows, bot_id, "个")

    # 名次按全量算，图片只是固定前 50
    my_value = 0
    my_rank = 0
    if user_id:
        if group_id:
            my_row = await FunIdiomScore.get_score(user_id, bot_id, group_id)
            my_value = my_row.score if my_row is not None else 0
            my_rank = await FunIdiomScore.rank_group_of(user_id, bot_id, group_id)
        else:
            # 全服总分：top 已按人跨群汇总，从榜单里取自己的汇总值
            my_value = next((score for uid, _name, score in rows_raw if uid == user_id), 0)
            my_rank = await FunIdiomScore.rank_of(user_id, bot_id)

    return RankDelivery(
        image,
        panel(
            my_rank_line(my_rank, my_value, "个"),
            [
                [btn("成语接龙", "成语接龙"), btn("全服排行", "成语接龙排行")],
                [btn("本群排行", "本群成语接龙排行"), btn("娱乐菜单", "娱乐菜单")],
            ],
        ),
    )
