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

TZ = timezone(timedelta(hours=8))
YESTERDAY_EMPTY = '昨日没有超能力哦~'
TOO_LONG = '评论内容过长,请重新输入~'
BLACKLISTED = '你已被管理员禁止评论。'
COMMIT_FAILED = '评论失败，请稍后重试~'
COMMIT_OK = '评论已提交，等待审核~'
NO_MASTER = '评论失败：未配置主人 QQ。'
NO_COMMENT = '还没有评论哦~'
NOT_FOUND = '没有这条评论~'
NEED_ID = '请带上评论 id'
BUILTIN_BAN_WORDS = ['色情', '黄片', '裸聊', '约炮', '一夜情', '援交', 'porn', 'sex', 'nude', '赌博', '博彩', '百家乐',
    '澳门威尼斯', '网赌', 'casino', 'gambling', '毒品', '冰毒', '海洛因', '大麻', 'k粉', 'drug', 'cocaine', 'heroin',
    '反动', '法轮', '藏独', '台独', '操你妈', '草泥马']
TLD_PATTERN = ('\\b[a-z0-9-]+(\\.[a-z0-9-]+)*\\.(com|cn|net|org|io|tv|xyz|top|me|info|biz|gov|edu|app|dev|co|u'
    'k|jp|tw|hk|kr|de|fr|ru|br|in|au|ca|us|cc|ws|name|pro|museum|coop|aero|asia|tel|local|lan|inter'
    'nal|test|example|invalid|localhost)\\b')
HTTP_PATTERN = 'https?:\\/\\/[^\\s\\u4e00-\\u9fa5]+'

class Question(TypedDict):
    will: str
    but: str

def day_key(offset: int=0) -> str:
    return (datetime.now(TZ) + timedelta(days=offset)).strftime('%Y-%m-%d')

def _as_question(item: object) -> Optional[Question]:
    if not isinstance(item, dict):
        return None
    if 'will' not in item or 'but' not in item:
        return None
    will = item['will']
    but = item['but']
    if not isinstance(will, str) or not isinstance(but, str):
        return None
    return {'will': will, 'but': but}

def _load_bank() -> Tuple[List[Question], List[Question]]:
    if SUPERPOWER_PATH.exists():
        try:
            bank_text = SUPERPOWER_PATH.read_text(encoding='utf-8')
        except OSError:
            bank_text = ''
        unused, used = _parse_bank(bank_text)
        if unused or used:
            return (unused, used)
    if SEED_PATH.exists():
        SUPERPOWER_PATH.parent.mkdir(parents=True, exist_ok=True)
        seed_text = SEED_PATH.read_text(encoding='utf-8')
        SUPERPOWER_PATH.write_text(seed_text, encoding='utf-8')
        return _parse_bank(seed_text)
    SUPERPOWER_PATH.parent.mkdir(parents=True, exist_ok=True)
    SUPERPOWER_PATH.write_text(json.dumps({'unused': [], 'used': []}, ensure_ascii=False), encoding='utf-8')
    return ([], [])

def _parse_bank(raw_text: str) -> Tuple[List[Question], List[Question]]:
    try:
        raw = json.loads(raw_text)
    except ValueError:
        logger.warning('[FunUID] 超能力题库 JSON 损坏，回落 seed 重建')
        return ([], [])
    if not isinstance(raw, dict):
        return ([], [])

    def collect(key: str) -> List[Question]:
        if key not in raw:
            return []
        value = raw[key]
        if not isinstance(value, list):
            return []
        return [question for question in map(_as_question, value) if question is not None]
    return (collect('unused'), collect('used'))

def _save_bank(unused: List[Question], used: List[Question]) -> None:
    tmp = SUPERPOWER_PATH.with_name(f'.{SUPERPOWER_PATH.name}.tmp')
    tmp.write_text(json.dumps({'unused': unused, 'used': used}, ensure_ascii=False), encoding='utf-8')
    os.replace(tmp, SUPERPOWER_PATH)
_BANK_LOCK = asyncio.Lock()

async def random_super_power() -> Question:
    async with _BANK_LOCK:
        unused, used = await asyncio.to_thread(_load_bank)
        if not unused:
            unused = list(used)
            used = []
        if not unused:
            logger.warning('[FunUID] 超能力题库为空，请检查 resources/superpower_seed.json')
            return {'will': '题库为空', 'but': '请检查插件 resources/superpower_seed.json'}
        index = random.randrange(len(unused))
        question = unused.pop(index)
        used.append(question)
        await asyncio.to_thread(_save_bank, unused, used)
        return question
_DAY_LOCKS: Dict[Tuple[str, str], asyncio.Lock] = {}
_DAY_LOCKS_MAX = 256

def _day_lock(bot_id: str, day: str) -> asyncio.Lock:
    key = (bot_id, day)
    lock = _DAY_LOCKS.get(key)
    if lock is not None:
        return lock
    if len(_DAY_LOCKS) >= _DAY_LOCKS_MAX:
        for old_key, old_lock in list(_DAY_LOCKS.items()):
            if not old_lock.locked():
                _DAY_LOCKS.pop(old_key, None)
    return _DAY_LOCKS.setdefault(key, asyncio.Lock())

async def ensure_day(bot_id: str, day: str) -> FunSuperpower:
    existing = await FunSuperpower.get_day(bot_id, day)
    if existing is not None:
        return existing
    async with _day_lock(bot_id, day):
        existing = await FunSuperpower.get_day(bot_id, day)
        if existing is not None:
            return existing
        question = await random_super_power()
        return await FunSuperpower.put_day(bot_id, day, question['will'], question['but'])

async def refresh_day(bot_id: str, day: str) -> FunSuperpower:
    question = await random_super_power()
    return await FunSuperpower.put_day(bot_id, day, question['will'], question['but'])

async def today_record(bot_id: str) -> FunSuperpower:
    return await ensure_day(bot_id, day_key(0))

async def tomorrow_record(bot_id: str) -> FunSuperpower:
    return await ensure_day(bot_id, day_key(1))

def build_question_text(will: str, but: str, press: int, not_press: int, select: str='') -> str:
    tip = f'>你选择了{select}\n\n' if select else ''
    return (f'#❓你会按下按钮吗?\n{will}\n\n#❗但是:\n{but}\n\n{tip}>已有{press}人按下,已有{not_press}'
        f'人不按\n\n>仅供娱乐，请勿实践!')

async def text_of_day(bot_id: str, day: str, select: str='', empty: str='') -> str:
    record = await FunSuperpower.get_day(bot_id, day)
    if record is None:
        return empty if empty else YESTERDAY_EMPTY
    press, not_press = await FunSuperpowerVote.tally(bot_id, day)
    return build_question_text(record.will, record.but, press, not_press, select)

async def today_text(bot_id: str, select: str='') -> str:
    await today_record(bot_id)
    return await text_of_day(bot_id, day_key(0), select)

async def yesterday_text(bot_id: str) -> str:
    return await text_of_day(bot_id, day_key(-1))

async def tomorrow_text(bot_id: str) -> str:
    await tomorrow_record(bot_id)
    return await text_of_day(bot_id, day_key(1))

async def set_action(bot_id: str, user_id: str, action: str) -> str:
    await today_record(bot_id)
    await FunSuperpowerVote.set_choice(bot_id, day_key(0), user_id, action)
    return '按下' if action == 'press' else '不按'

async def my_choice(bot_id: str, user_id: str) -> Optional[str]:
    return await FunSuperpowerVote.get_choice(bot_id, day_key(0), user_id)

def detect_ban_words(text: str, builtin: List[str], user_words: List[str]) -> bool:
    lowered = text.lower()
    for word in builtin + user_words:
        if word and word.lower() in lowered:
            return True
    return False

def detect_url(text: str, short_links: List[str], extra_words: List[str]) -> bool:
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
    allowed: bool
    reason: str
    reply: str

def moderate(text: str) -> ModerationResult:
    builtin = list(BUILTIN_BAN_WORDS) if cfg_bool('superpower_builtin') else []
    user_words = cfg_list('superpower_banwords')
    if detect_ban_words(text, builtin, user_words):
        return {'allowed': False, 'reason': 'ban', 'reply': cfg_str('superpower_ban_reply')}
    if cfg_bool('superpower_url_enable'):
        if detect_url(text, cfg_list('superpower_shorts'), cfg_list('superpower_url_patterns')):
            return {'allowed': False, 'reason': 'url', 'reply': cfg_str('superpower_url_reply')}
    return {'allowed': True, 'reason': '', 'reply': ''}

def is_blacklisted(user_id: str) -> bool:
    return user_id in cfg_list('superpower_blacklist')

def too_long(text: str) -> bool:
    limit = cfg_int('superpower_length')
    return limit > 0 and len(text) > limit

async def add_review(bot_id: str, user_id: str, message: str, avatar: str='', status: str='') -> Optional[int]:
    await today_record(bot_id)
    final_status = status if status else cfg_str('superpower_default_status')
    if final_status not in ('pending', 'approved', 'rejected'):
        final_status = 'pending'
    row = await FunSuperpowerComment.add_comment(bot_id, day_key(0), user_id, avatar, message, final_status, int(time
        .time()))
    return row.seq if row is not None else None

async def list_approved(bot_id: str) -> List[FunSuperpowerComment]:
    return await FunSuperpowerComment.list_by_status(bot_id, day_key(0), 'approved')

async def list_pending(bot_id: str) -> List[FunSuperpowerComment]:
    return await FunSuperpowerComment.list_by_status(bot_id, day_key(0), 'pending')

async def review_comment(bot_id: str, seq: int, status: str) -> Optional[FunSuperpowerComment]:
    return await FunSuperpowerComment.review_comment(bot_id, day_key(0), seq, status)

async def pass_all(bot_id: str) -> int:
    return await FunSuperpowerComment.pass_all(bot_id, day_key(0))

async def add_like(bot_id: str, seq: int, user_id: str, kind: str) -> Tuple[bool, Optional[int]]:
    ok, row = await FunSuperpowerComment.toggle_like(bot_id, day_key(0), seq, user_id, kind)
    if row is None:
        return (ok, None)
    return (ok, like_count(row) if kind == 'like' else dislike_count(row))

def safe_comment(text: str) -> str:
    cleaned = re.sub('<qqbot-[^>]*>', '', str(text or ''))
    cleaned = re.sub('<@!?[0-9A-Za-z]+>', '', cleaned)
    out = []
    for line in cleaned.splitlines():
        if re.match('^\\s*(#|>|\\||```)', line):
            line = '\u200b' + line
        out.append(line)
    return '\n'.join(out)

def pending_text(rows: List[FunSuperpowerComment]) -> str:
    return '\n'.join((f'#{row.seq}  {safe_comment(row.message)}' for row in rows))

def fallback_text(rows: List[FunSuperpowerComment]) -> str:
    return '\n'.join((f'#{row.seq}: {safe_comment(row.message)}' for row in rows))
REVIEW_W = 940
REVIEW_PER_COL = 20
REVIEW_MAX_COLS = 3

async def _fetch_review_avatars(rows: List[FunSuperpowerComment]) -> List[Optional[Image.Image]]:
    semaphore = asyncio.Semaphore(8)
    urls = sorted({row.avatar for row in rows if row.avatar})

    async def one(url: str) -> Tuple[str, Optional[Image.Image]]:
        async with semaphore:
            return (url, await fetch_avatar_small(url, 60))
    pairs = await asyncio.gather(*(one(url) for url in urls), return_exceptions=True)
    fetched: dict[str, Optional[Image.Image]] = {}
    for item in pairs:
        if isinstance(item, BaseException):
            continue
        url, image = item
        fetched[url] = image
    return [fetched.get(row.avatar) if row.avatar else None for row in rows]
BG_TOP = (251, 248, 241)
BG_BOTTOM = (239, 230, 213)
CARD_FILL = (255, 253, 248)
INK = (38, 40, 44)
MUTED = (128, 122, 110)
ACCENT = (32, 48, 58)
VOTE_LABEL = {'press': '按下', 'notPress': '不按'}

async def get_review_img(bot_id: str) -> Optional[bytes]:
    approved = await list_approved(bot_id)
    if not approved:
        return None
    day = day_key(0)
    choices = await FunSuperpowerVote.choices_of(bot_id, day)
    names = await FunUserProfile.names_of(bot_id, [row.user_id for row in approved if row.user_id])
    return await draw_review_cards(approved, names, choices)

async def draw_review_cards(rows: List[FunSuperpowerComment], names: Optional[Dict[str, str]]=None, choices: Optional[
    Dict[str, str]]=None) -> bytes:
    names = names or {}
    choices = choices or {}
    avatars = await _fetch_review_avatars(rows)
    img = await asyncio.to_thread(_render_review_cards, rows, names, choices, avatars)
    return await convert_img(img)

def _render_review_cards(rows: List[FunSuperpowerComment], names: Dict[str, str], choices: Dict[str, str],
    avatars: List[Optional[Image.Image]]) -> Image.Image:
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
    per_col = max(1, (len(rows) + cols - 1) // cols)
    col_w = (REVIEW_W - pad * 2 - (cols - 1) * col_gap) // cols
    scratch = ImageDraw.Draw(Image.new('RGB', (10, 10)))
    text_x = 12 + avatar + 9
    text_w = col_w - 12 - text_x - 10
    bodies: List[List[str]] = []
    heights: List[int] = []
    for row in rows:
        lines = wrap_rich(scratch, row.message, body_font, body_size, text_w)
        bodies.append(lines)
        heights.append(max(row_pad * 2 + 20 + len(lines) * line_h, avatar + row_pad * 2))
    col_heights = [0] * cols
    for index, height in enumerate(heights):
        col_heights[index // per_col] += height + 8
    total_h = head_h + max(col_heights or [0]) + pad
    img = Image.new('RGB', (REVIEW_W, total_h), BG_TOP)
    draw = ImageDraw.Draw(img)
    for y in range(total_h):
        step = y / max(1, total_h - 1)
        draw.line([(0, y), (REVIEW_W, y)], fill=tuple((int(BG_TOP[i] + (BG_BOTTOM[i] - BG_TOP[i]) * step) for i in
            range(3))))
    band = _band((REVIEW_W - pad * 2, head_h - 14))
    img.paste(band, (pad, 8))
    draw = ImageDraw.Draw(img)
    draw.text((pad + 20, 18), '今日超能力评论', font=core_font(26), fill=(253, 250, 243))
    draw.text((pad + 20, 54), f'通过 {len(rows)} 条\u3000{cols} 列 · 每列最多 {per_col} 条', font=core_font(13), fill=(
        207, 216, 207))
    col_top = [head_h] * cols
    for index, row in enumerate(rows):
        col = index // per_col
        height = heights[index]
        left = pad + col * (col_w + col_gap)
        top = col_top[col]
        right = left + col_w
        draw.rounded_rectangle((left, top, right, top + height), radius=9, fill=CARD_FILL, outline=(226, 216, 198))
        draw.text((left + 10, top + 8), f'#{row.seq}', font=meta_font, fill=MUTED)
        name = names.get(row.user_id) or '匿名'
        name = clip_rich(draw, name, name_font, 15, col_w - 150)
        draw_rich(draw, (left + 40, top + 6), name, name_font, 15, ACCENT)
        choice = choices.get(row.user_id, '')
        label = VOTE_LABEL.get(choice, '未选')
        lw = draw.textlength(label, font=meta_font)
        draw.text((right - 10 - lw, top + 8), label, font=meta_font, fill=ACCENT if choice else MUTED)
        likes = f'赞{like_count(row)} 踩{dislike_count(row)}'
        lw2 = draw.textlength(likes, font=meta_font)
        draw.text((right - 10 - lw - 10 - lw2, top + 8), likes, font=meta_font, fill=MUTED)
        avatar_img = avatars[index] if index < len(avatars) else None
        ax, ay = (left + 12, top + 26)
        if avatar_img is not None:
            thumb = avatar_img.convert('RGB').resize((avatar, avatar))
            mask = Image.new('L', (avatar, avatar), 0)
            ImageDraw.Draw(mask).ellipse((0, 0, avatar - 1, avatar - 1), fill=255)
            img.paste(thumb, (ax, ay), mask)
        else:
            draw.ellipse((ax, ay, ax + avatar, ay + avatar), fill=(222, 214, 200))
        for pos, line in enumerate(bodies[index]):
            draw_rich(draw, (left + text_x, ay + pos * line_h), line, body_font, body_size, INK)
        col_top[col] = top + height + 8
    return img
