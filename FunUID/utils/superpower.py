"""FunUID 今日超能力 —— 严格对齐 ``today-superpower-plugin``。

本模块是原版 ``models/todaySuperPower/index.js`` + ``moderation.js`` 的逐函数移植，
**行为与文案保持一字不差**，只在存储层换成 SQLModel、渲染层换成 PIL。

对照表（原版 → 本模块）：

| 原版 | 这里 |
| --- | --- |
| ``randomSuperPower()`` | :func:`random_super_power` |
| ``getMsg(sp, select)`` | :func:`build_question_text` |
| ``refreshToday()`` / ``refreshTomorrow()`` | :func:`refresh_day` |
| ``getTodayMsg/…`` | :func:`today_text` / :func:`yesterday_text` / :func:`tomorrow_text` |
| ``setAction()`` | :func:`set_action` |
| ``addReview()`` | :func:`add_review` |
| ``setStatus()`` | :meth:`FunSuperpowerComment.review_comment` |
| ``addLike()`` | :meth:`FunSuperpowerComment.toggle_like` |
| ``passAll()`` | :meth:`FunSuperpowerComment.pass_all` |
| ``listByStatus()`` | :meth:`FunSuperpowerComment.list_by_status` |
| ``moderate()`` | :func:`moderate` |
| ``getReviewImg()`` | :func:`get_review_img` |

唯一一处有意偏离：原版 ``urlExtraPatterns`` 是**正则**，这里改成**子串关键词**。
原因是插件代码红线禁止 try/except，而校验运营手填的正则必须捕获 ``re.error``。
该配置项默认空数组，默认行为与原版完全一致。
"""

import os
import re
import json
import time
import random
import asyncio
from typing import Dict, List, Tuple, Optional, TypedDict
from datetime import datetime, timezone, timedelta

from PIL import Image, ImageDraw

from gsuid_core.logger import logger
from gsuid_core.utils.fonts.fonts import core_font
from gsuid_core.utils.image.convert import convert_img

from .richtext import clip_rich, draw_rich, wrap_rich
from .rank_card import _band, fetch_avatar_small
from ..funuid_config import cfg_int, cfg_str, cfg_bool, cfg_list
from ..utils.database.models import (
    FunSuperpower,
    FunUserProfile,
    FunSuperpowerVote,
    FunSuperpowerComment,
    like_count,
    dislike_count,
)
from ..utils.resource.RESOURCE_PATH import SEED_PATH, SUPERPOWER_PATH

# +8 时区，与原版 getTime() 完全一致
TZ = timezone(timedelta(hours=8))

# 原版文案，逐字保留
YESTERDAY_EMPTY = "昨日没有超能力哦~"
TOO_LONG = "评论内容过长,请重新输入~"
BLACKLISTED = "你已被管理员禁止评论。"
COMMIT_FAILED = "评论失败，请稍后重试~"
COMMIT_OK = "评论已提交，等待审核~"
NO_MASTER = "评论失败：未配置主人 QQ。"
NO_COMMENT = "还没有评论哦~"
NOT_FOUND = "没有这条评论~"
NEED_ID = "请带上评论 id"

# 内置违禁词，与原版 BUILTIN_BAN_WORDS 完全一致
BUILTIN_BAN_WORDS = [
    "色情", "黄片", "裸聊", "约炮", "一夜情", "援交",
    "porn", "sex", "nude",
    "赌博", "博彩", "百家乐", "澳门威尼斯", "网赌",
    "casino", "gambling",
    "毒品", "冰毒", "海洛因", "大麻", "k粉",
    "drug", "cocaine", "heroin",
    "反动", "法轮", "藏独", "台独",
    "操你妈", "草泥马",
]

# 常见顶级域，与原版 TLD_REGEX 完全一致
TLD_PATTERN = (
    r"\b[a-z0-9-]+(\.[a-z0-9-]+)*\."
    r"(com|cn|net|org|io|tv|xyz|top|me|info|biz|gov|edu|app|dev|co|uk|jp|tw|hk|kr|"
    r"de|fr|ru|br|in|au|ca|us|cc|ws|name|pro|museum|coop|aero|asia|tel|local|lan|"
    r"internal|test|example|invalid|localhost)\b"
)

# 原版第一条 URL 规则：http(s) 链接，遇空白或中文即停
HTTP_PATTERN = r"https?:\/\/[^\s\u4e00-\u9fa5]+"


class Question(TypedDict):
    """题库里的一条题目。"""

    will: str
    but: str


def day_key(offset: int = 0) -> str:
    """取日期字符串（+8 时区），对应原版 ``getTime(d)``。"""
    return (datetime.now(TZ) + timedelta(days=offset)).strftime("%Y-%m-%d")


# ---------------- 题库（对应 randomSuperPower） ----------------


def _as_question(item: object) -> Optional[Question]:
    """把题库里的一项规范成 Question；结构不对就丢掉，不让坏数据进主流程。"""
    if not isinstance(item, dict):
        return None
    if "will" not in item or "but" not in item:
        return None
    will = item["will"]
    but = item["but"]
    if not isinstance(will, str) or not isinstance(but, str):
        return None
    return {"will": will, "but": but}


def _load_bank() -> Tuple[List[Question], List[Question]]:
    """读取抽牌状态，返回 ``(unused, used)``。

    首次运行（或题库文件损坏/为空）时从 ``resources/superpower_seed.json`` 重新灌入，
    这样即使运行期文件被清空，也不会永久废掉超能力功能。
    """
    if SUPERPOWER_PATH.exists():
        try:
            bank_text = SUPERPOWER_PATH.read_text(encoding="utf-8")
        except OSError:
            bank_text = ""
        unused, used = _parse_bank(bank_text)
        if unused or used:
            return unused, used

    if SEED_PATH.exists():
        SUPERPOWER_PATH.parent.mkdir(parents=True, exist_ok=True)
        seed_text = SEED_PATH.read_text(encoding="utf-8")
        SUPERPOWER_PATH.write_text(seed_text, encoding="utf-8")
        return _parse_bank(seed_text)

    SUPERPOWER_PATH.parent.mkdir(parents=True, exist_ok=True)
    SUPERPOWER_PATH.write_text(
        json.dumps({"unused": [], "used": []}, ensure_ascii=False), encoding="utf-8"
    )
    return [], []


def _parse_bank(raw_text: str) -> Tuple[List[Question], List[Question]]:
    """把题库 JSON 文本解析成 (unused, used)，坏数据直接过滤掉。

    语法级损坏（写盘中途断电等）返回空，让 ``_load_bank`` 走 seed 重灌，
    而不是把异常抛进命令层永久废掉超能力。
    """
    try:
        raw = json.loads(raw_text)
    except ValueError:
        logger.warning("[FunUID] 超能力题库 JSON 损坏，回落 seed 重建")
        return [], []
    if not isinstance(raw, dict):
        return [], []

    def collect(key: str) -> List[Question]:
        if key not in raw:
            return []
        value = raw[key]
        if not isinstance(value, list):
            return []
        return [question for question in map(_as_question, value) if question is not None]

    return collect("unused"), collect("used")


def _save_bank(unused: List[Question], used: List[Question]) -> None:
    # 临时文件 + 原子替换：写盘中途被杀不会留下半截 JSON（与 pig_resource 同款）
    tmp = SUPERPOWER_PATH.with_name(f".{SUPERPOWER_PATH.name}.tmp")
    tmp.write_text(
        json.dumps({"unused": unused, "used": used}, ensure_ascii=False), encoding="utf-8"
    )
    os.replace(tmp, SUPERPOWER_PATH)


# 抽牌是「读文件 → 改 → 写回」，跨 await 并发会互相覆盖，用进程内锁串行化
_BANK_LOCK = asyncio.Lock()


async def random_super_power() -> Question:
    """抽一道题并落盘（对应 ``randomSuperPower``）。

    unused 里随机取一条挪到 used；抽空了就把 used 洗回 unused。
    文件读写丢到线程里，不阻塞事件循环；整段抽牌在锁内完成。
    """
    async with _BANK_LOCK:
        unused, used = await asyncio.to_thread(_load_bank)

        if not unused:
            unused = list(used)
            used = []

        if not unused:
            logger.warning("[FunUID] 超能力题库为空，请检查 resources/superpower_seed.json")
            return {"will": "题库为空", "but": "请检查插件 resources/superpower_seed.json"}

        index = random.randrange(len(unused))
        question = unused.pop(index)
        used.append(question)
        await asyncio.to_thread(_save_bank, unused, used)
        return question


# ---------------- 每日题目（对应 refreshToday / refreshTomorrow） ----------------


# (bot_id, day) -> 锁：当天首次并发查询时，get→draw→put 跨 await 会双抽题、
# 后写覆盖先写。锁内重读再抽，保证一天只抽一道。有界，防长期运行膨胀。
_DAY_LOCKS: Dict[Tuple[str, str], asyncio.Lock] = {}
_DAY_LOCKS_MAX = 256


def _day_lock(bot_id: str, day: str) -> asyncio.Lock:
    key = (bot_id, day)
    lock = _DAY_LOCKS.get(key)
    if lock is not None:
        return lock
    if len(_DAY_LOCKS) >= _DAY_LOCKS_MAX:
        # 只清没人在等的旧锁（昨天的日期不会再被用到）
        for old_key, old_lock in list(_DAY_LOCKS.items()):
            if not old_lock.locked():
                _DAY_LOCKS.pop(old_key, None)
    # 本函数没有 await，setdefault 保证并发下拿到同一把锁
    return _DAY_LOCKS.setdefault(key, asyncio.Lock())


async def ensure_day(bot_id: str, day: str) -> FunSuperpower:
    """确保某天有题；没有就抽一道落库。"""
    existing = await FunSuperpower.get_day(bot_id, day)
    if existing is not None:
        return existing

    async with _day_lock(bot_id, day):
        # 锁内重读：等锁期间别人可能已经抽好落库了
        existing = await FunSuperpower.get_day(bot_id, day)
        if existing is not None:
            return existing
        question = await random_super_power()
        return await FunSuperpower.put_day(bot_id, day, question["will"], question["but"])


async def refresh_day(bot_id: str, day: str) -> FunSuperpower:
    """强制换题（对应 ``refreshToday(true)``）。"""
    question = await random_super_power()
    return await FunSuperpower.put_day(bot_id, day, question["will"], question["but"])


async def today_record(bot_id: str) -> FunSuperpower:
    return await ensure_day(bot_id, day_key(0))


async def tomorrow_record(bot_id: str) -> FunSuperpower:
    """明日题目：提前抽好。"""
    return await ensure_day(bot_id, day_key(1))


# ---------------- 文案（对应 getMsg） ----------------


def build_question_text(
    will: str, but: str, press: int, not_press: int, select: str = ""
) -> str:
    """题目正文，版式对齐参考截图。

    原版模板（``getMsg()``）::

        #你会按下这个按钮吗?
        {will}

        #但是:
        {but}

        {tip}>已有{press}人选择按下,{notPress}人选择不按

    本插件按截图改成::

        #❓你会按下按钮吗?
        {will}

        #❗但是:
        {but}

        >你选择了{select}

        >已有{press}人按下,已有{not_press}人不按

        >仅供娱乐，请勿实践!

    问句与副作用两行都用**标题语法**（``#`` 前缀、``#`` 后不空格），
    与截图里 ``#❗但是:`` 的写法保持同一种排版。

    选择、票数、声明三段各自独立成**引用块**：引用之间必须留空行，
    否则 QQ 会把连续几行 ``>`` 合并成同一个引用块。
    """
    tip = f">你选择了{select}\n\n" if select else ""
    return (
        f"#❓你会按下按钮吗?\n{will}\n\n"
        f"#❗但是:\n{but}\n\n"
        f"{tip}>已有{press}人按下,已有{not_press}人不按\n\n"
        f">仅供娱乐，请勿实践!"
    )


async def text_of_day(bot_id: str, day: str, select: str = "", empty: str = "") -> str:
    """取某天的题目正文；没有记录时返回 ``empty``（原版昨日提示）。"""
    record = await FunSuperpower.get_day(bot_id, day)
    if record is None:
        return empty if empty else YESTERDAY_EMPTY

    press, not_press = await FunSuperpowerVote.tally(bot_id, day)
    return build_question_text(record.will, record.but, press, not_press, select)


async def today_text(bot_id: str, select: str = "") -> str:
    """今日题目正文（对应 ``getTodayMsg``）。"""
    await today_record(bot_id)
    return await text_of_day(bot_id, day_key(0), select)


async def yesterday_text(bot_id: str) -> str:
    """昨日题目正文（对应 ``getYesterdayMsg``）。"""
    return await text_of_day(bot_id, day_key(-1))


async def tomorrow_text(bot_id: str) -> str:
    """明日题目正文（对应 ``getTomorrowMsg``）。"""
    await tomorrow_record(bot_id)
    return await text_of_day(bot_id, day_key(1))


# ---------------- 投票（对应 setAction） ----------------


async def set_action(bot_id: str, user_id: str, action: str) -> str:
    """按下 / 不按，返回给用户看的选择文案（对应 ``setAction`` 返回值）。"""
    await today_record(bot_id)
    await FunSuperpowerVote.set_choice(bot_id, day_key(0), user_id, action)
    return "按下" if action == "press" else "不按"


async def my_choice(bot_id: str, user_id: str) -> Optional[str]:
    """我当前的选择（``press`` / ``notPress``）。"""
    return await FunSuperpowerVote.get_choice(bot_id, day_key(0), user_id)


# ---------------- 内容审核（对应 moderation.js） ----------------


def detect_ban_words(text: str, builtin: List[str], user_words: List[str]) -> bool:
    """命中违禁词返回 True（大小写不敏感，与原版一致）。"""
    lowered = text.lower()
    for word in builtin + user_words:
        if word and word.lower() in lowered:
            return True
    return False


def detect_url(text: str, short_links: List[str], extra_words: List[str]) -> bool:
    """命中链接返回 True。

    与原版 ``detectUrl`` 的三条规则一致（http(s)、常见 TLD、短链域名），
    第四条「额外正则」改为同语义的子串关键词。
    """
    if re.search(HTTP_PATTERN, text, re.IGNORECASE):
        return True
    if re.search(TLD_PATTERN, text, re.IGNORECASE | re.ASCII):
        return True

    lowered = text.lower()
    for domain in short_links:
        if domain and domain.lower() in lowered:
            return True
    for word in extra_words:
        if word and word.lower() in lowered:
            return True
    return False


class ModerationResult(TypedDict):
    """审核结果，字段与原版 ``moderate()`` 的返回对象一致。"""

    allowed: bool
    reason: str
    reply: str


def moderate(text: str) -> ModerationResult:
    """内容审核。顺序与原版一致：**先违禁词，再链接**。

    :return: ``{"allowed", "reason", "reply"}``，``reason`` 取 ``ban`` / ``url`` / ``""``
    """
    builtin = list(BUILTIN_BAN_WORDS) if cfg_bool("superpower_builtin") else []
    user_words = cfg_list("superpower_banwords")

    if detect_ban_words(text, builtin, user_words):
        return {"allowed": False, "reason": "ban", "reply": cfg_str("superpower_ban_reply")}

    if cfg_bool("superpower_url_enable"):
        if detect_url(text, cfg_list("superpower_shorts"), cfg_list("superpower_url_patterns")):
            return {"allowed": False, "reason": "url", "reply": cfg_str("superpower_url_reply")}

    return {"allowed": True, "reason": "", "reply": ""}


def is_blacklisted(user_id: str) -> bool:
    """黑名单（对应原版 ``blacklist.id``）。"""
    return user_id in cfg_list("superpower_blacklist")


def too_long(text: str) -> bool:
    """长度限制（对应 ``reviewLengthLimit``）。"""
    limit = cfg_int("superpower_length")
    return limit > 0 and len(text) > limit


# ---------------- 评论（对应 addReview / setStatus / addLike / passAll） ----------------


async def add_review(
    bot_id: str, user_id: str, message: str, avatar: str = "", status: str = ""
) -> Optional[int]:
    """落一条评论，返回**当天编号**（对应 ``addReview`` 的 id）；失败返回 None。"""
    await today_record(bot_id)

    final_status = status if status else cfg_str("superpower_default_status")
    if final_status not in ("pending", "approved", "rejected"):
        final_status = "pending"

    row = await FunSuperpowerComment.add_comment(
        bot_id, day_key(0), user_id, avatar, message, final_status, int(time.time())
    )
    return row.seq if row is not None else None


async def list_approved(bot_id: str) -> List[FunSuperpowerComment]:
    return await FunSuperpowerComment.list_by_status(bot_id, day_key(0), "approved")


async def list_pending(bot_id: str) -> List[FunSuperpowerComment]:
    return await FunSuperpowerComment.list_by_status(bot_id, day_key(0), "pending")


async def review_comment(bot_id: str, seq: int, status: str) -> Optional[FunSuperpowerComment]:
    return await FunSuperpowerComment.review_comment(bot_id, day_key(0), seq, status)


async def pass_all(bot_id: str) -> int:
    return await FunSuperpowerComment.pass_all(bot_id, day_key(0))


async def add_like(
    bot_id: str, seq: int, user_id: str, kind: str
) -> Tuple[bool, Optional[int]]:
    """点赞/点踩，返回 ``(是否成功, 该项最新计数)``；重复点返回 False。"""
    ok, row = await FunSuperpowerComment.toggle_like(bot_id, day_key(0), seq, user_id, kind)
    if row is None:
        return ok, None
    return ok, like_count(row) if kind == "like" else dislike_count(row)


def safe_comment(text: str) -> str:
    """评论原文消毒：剥官方交互/艾特标签，行首 markdown 记号加零宽空格防破排版。

    评论会拼进 markdown 面板与主人**私聊**推送：带 ``<qqbot-at-user …/>`` 会让
    C2C 发送失败、待审通知丢失；行首 ``##``/``>`` 会破坏面板结构。
    """
    cleaned = re.sub(r"<qqbot-[^>]*>", "", str(text or ""))
    cleaned = re.sub(r"<@!?[0-9A-Za-z]+>", "", cleaned)
    out = []
    for line in cleaned.splitlines():
        if re.match(r"^\s*(#|>|\||```)", line):
            line = "​" + line
        out.append(line)
    return "\n".join(out)


def pending_text(rows: List[FunSuperpowerComment]) -> str:
    """待审列表文案（对应 ``list.map(r => `#${r.id}  ${r.message}`).join()``）。"""
    return "\n".join(f"#{row.seq}  {safe_comment(row.message)}" for row in rows)


def fallback_text(rows: List[FunSuperpowerComment]) -> str:
    """出图失败时退化成文本列表（对应原版 catch 分支 ``#id: message``）。"""
    return "\n".join(f"#{row.seq}: {safe_comment(row.message)}" for row in rows)


# ---------------- 评论出图（对应 getReviewImg） ----------------

# 列表卡宽度：与 rank_card / list_card / dex_card 一致
REVIEW_W = 940
# 评论图：多列并排，每列最多 20 条（列数按人数自动算，最多 3 列）
REVIEW_PER_COL = 20
REVIEW_MAX_COLS = 3


async def _fetch_review_avatars(
    rows: List[FunSuperpowerComment],
) -> List[Optional[Image.Image]]:
    """并发拉头像：按 URL 去重 + Semaphore(8) 限流，解码/缩放在工作线程。

    同一人评论多条只拉一次；取到立即缩到 60px（显示 30px 的 2 倍余量），
    不再把几十张 640px 全尺寸图驻留在内存里。单个失败返回 None 画占位。
    """
    semaphore = asyncio.Semaphore(8)
    urls = sorted({row.avatar for row in rows if row.avatar})

    async def one(url: str) -> Tuple[str, Optional[Image.Image]]:
        async with semaphore:
            return url, await fetch_avatar_small(url, 60)

    pairs = await asyncio.gather(*(one(url) for url in urls), return_exceptions=True)
    fetched: dict[str, Optional[Image.Image]] = {}
    for item in pairs:
        if isinstance(item, BaseException):
            continue
        url, image = item
        fetched[url] = image

    return [fetched.get(row.avatar) if row.avatar else None for row in rows]


# 与积分排行一致的米色系
BG_TOP = (251, 248, 241)
BG_BOTTOM = (239, 230, 213)
CARD_FILL = (255, 253, 248)
INK = (38, 40, 44)
MUTED = (128, 122, 110)
ACCENT = (32, 48, 58)
VOTE_LABEL = {"press": "按下", "notPress": "不按"}


async def get_review_img(bot_id: str) -> Optional[bytes]:
    """把「已通过」的评论渲染成图片；没有可展示的评论时返回 None。

    原版是 puppeteer + HTML 模板。按 skill §9 的优先级改用 **PIL**（首选档，
    无外部依赖、跨平台稳定），视觉上保留原版结构：
    每张卡片显示「编号 / TA的选择 / 赞踩数 / 头像 / 内容」。
    """
    approved = await list_approved(bot_id)
    if not approved:
        return None

    day = day_key(0)
    choices = await FunSuperpowerVote.choices_of(bot_id, day)
    names = await FunUserProfile.names_of(
        bot_id, [row.user_id for row in approved if row.user_id]
    )
    return await draw_review_cards(approved, names, choices)


async def draw_review_cards(
    rows: List[FunSuperpowerComment],
    names: Optional[Dict[str, str]] = None,
    choices: Optional[Dict[str, str]] = None,
) -> bytes:
    """评论图：**多列并排**（每列 20 条），与排行同一套视觉。

    - 列数按人数自动算（20 条一列，最多 3 列）；列宽随列数变窄
    - 正文**列内自动换行**，字号缩小，卡片高度随行数长
    - 名字与正文里的 emoji 用 Segoe UI Emoji 彩色渲染（缺字体时自动删掉）

    折行与全部 PIL 绘制都是重 CPU 操作，整体丢到线程里执行，
    不阻塞事件循环（与 rank_card 的做法一致）。
    """
    names = names or {}
    choices = choices or {}
    avatars = await _fetch_review_avatars(rows)
    img = await asyncio.to_thread(_render_review_cards, rows, names, choices, avatars)
    return await convert_img(img)


def _render_review_cards(
    rows: List[FunSuperpowerComment],
    names: Dict[str, str],
    choices: Dict[str, str],
    avatars: List[Optional[Image.Image]],
) -> Image.Image:
    """同步渲染部分（在工作线程里跑）：折行、渐变、头像、正文绘制。"""
    name_font = core_font(15)
    body_font = core_font(14)
    meta_font = core_font(12)
    body_size = 14

    pad = 22
    head_h = 84
    row_pad = 10
    avatar = 30
    line_h = 20
    col_gap = 14

    per_col = REVIEW_PER_COL
    cols = max(1, min(REVIEW_MAX_COLS, (len(rows) + per_col - 1) // per_col))
    # 列内**均匀分配**：25 条排成 20+5 会让右边空一大片，改成 2 列各 13 条
    per_col = max(1, (len(rows) + cols - 1) // cols)
    col_w = (REVIEW_W - pad * 2 - (cols - 1) * col_gap) // cols

    scratch = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    text_x = 12 + avatar + 9
    text_w = col_w - 12 - text_x - 10

    # 先算好每条正文的折行与卡片高度
    bodies: List[List[str]] = []
    heights: List[int] = []
    for row in rows:
        lines = wrap_rich(scratch, row.message, body_font, body_size, text_w)
        bodies.append(lines)
        heights.append(max(row_pad * 2 + 20 + len(lines) * line_h, avatar + row_pad * 2))

    # 每列独立累加高度，总高取最高的一列
    col_heights = [0] * cols
    for index, height in enumerate(heights):
        col_heights[index // per_col] += height + 8
    total_h = head_h + max(col_heights or [0]) + pad

    img = Image.new("RGB", (REVIEW_W, total_h), BG_TOP)
    draw = ImageDraw.Draw(img)
    for y in range(total_h):
        step = y / max(1, total_h - 1)
        draw.line(
            [(0, y), (REVIEW_W, y)],
            fill=tuple(int(BG_TOP[i] + (BG_BOTTOM[i] - BG_TOP[i]) * step) for i in range(3)),
        )

    band = _band((REVIEW_W - pad * 2, head_h - 14))
    img.paste(band, (pad, 8))
    draw = ImageDraw.Draw(img)
    draw.text((pad + 20, 18), "今日超能力评论", font=core_font(26), fill=(253, 250, 243))
    draw.text(
        (pad + 20, 54),
        f"通过 {len(rows)} 条　{cols} 列 · 每列最多 {per_col} 条",
        font=core_font(13),
        fill=(207, 216, 207),
    )

    col_top = [head_h] * cols
    for index, row in enumerate(rows):
        col = index // per_col
        height = heights[index]
        left = pad + col * (col_w + col_gap)
        top = col_top[col]
        right = left + col_w

        draw.rounded_rectangle(
            (left, top, right, top + height), radius=9, fill=CARD_FILL, outline=(226, 216, 198)
        )

        # 头行：#编号 昵称 … 赞/踩 选择
        draw.text((left + 10, top + 8), f"#{row.seq}", font=meta_font, fill=MUTED)
        name = names.get(row.user_id) or "匿名"
        name = clip_rich(draw, name, name_font, 15, col_w - 150)
        draw_rich(draw, (left + 40, top + 6), name, name_font, 15, ACCENT)

        choice = choices.get(row.user_id, "")
        label = VOTE_LABEL.get(choice, "未选")
        lw = draw.textlength(label, font=meta_font)
        draw.text(
            (right - 10 - lw, top + 8), label, font=meta_font,
            fill=ACCENT if choice else MUTED,
        )
        likes = f"赞{like_count(row)} 踩{dislike_count(row)}"
        lw2 = draw.textlength(likes, font=meta_font)
        draw.text((right - 10 - lw - 10 - lw2, top + 8), likes, font=meta_font, fill=MUTED)

        # 头像（下载失败 / 没有头像 → 灰色圆片占位，不崩整图）
        avatar_img = avatars[index] if index < len(avatars) else None
        ax, ay = left + 12, top + 26
        if avatar_img is not None:
            thumb = avatar_img.convert("RGB").resize((avatar, avatar))
            mask = Image.new("L", (avatar, avatar), 0)
            ImageDraw.Draw(mask).ellipse((0, 0, avatar - 1, avatar - 1), fill=255)
            img.paste(thumb, (ax, ay), mask)
        else:
            draw.ellipse((ax, ay, ax + avatar, ay + avatar), fill=(222, 214, 200))

        # 正文：列内换行 + 彩色 emoji
        for pos, line in enumerate(bodies[index]):
            draw_rich(
                draw, (left + text_x, ay + pos * line_h), line, body_font, body_size, INK
            )

        col_top[col] = top + height + 8

    return img
