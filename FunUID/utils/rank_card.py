import asyncio
from io import BytesIO
from typing import List, Tuple, Optional, Sequence
from dataclasses import dataclass

from PIL import Image, ImageDraw

from gsuid_core.logger import logger
from gsuid_core.models import Message
from gsuid_core.utils.fonts.fonts import core_font
from gsuid_core.utils.image.utils import sget
from gsuid_core.utils.image.convert import convert_img

from .msg import nav as _nav, panel as _panel
from .namefilter import mask_name
from .event_fields import short_uid
from ..utils.profiles import profile_map
from ..utils.textutil import strip_emoji

W = 1440
PAD = 26
HEADER_H = 96
BANNER_H = 104
COL_GAP = 18
ROW_H = 52
ROW_GAP = 6
COLUMNS = 3
AVATAR = 34
BG_TOP = (246, 249, 253)
BG_MID = (241, 246, 252)
BG_BOTTOM = (236, 242, 250)
CARD_BG = (255, 255, 255)
CARD_EDGE = (232, 238, 246)
INK = (43, 52, 64)
MUTED = (128, 138, 152)
DASH = (232, 238, 246)
ACCENT_BAR = (27, 47, 107)
CROWN_LINE = (208, 220, 236)
CROWN_FILL = (232, 240, 250)
CROWN_INK = (86, 132, 205)
VALUE_FG = (31, 43, 58)
MEDAL_FG = (160, 82, 45)
MEDALS = ('🥇', '🥈', '🥉')
BADGE_COLORS = ((245, 197, 66), (209, 214, 224), (224, 161, 101))
RANK_LIMIT = 50
_EMOJI_RANGES = ((126976, 129791), (127744, 128511), (9728, 10175), (11008, 11263), (65039, 65039), (8205, 8205))
def _plain(text: str) -> str:
    cleaned = str(text).replace('**', '').replace('`', '').replace('__', '')
    return strip_emoji(cleaned)

@dataclass
class RankRow:
    user_id: str
    name: str
    value: int | str

@dataclass
class RankDelivery:
    image: Optional[bytes]
    messages: List[Message]
def my_rank_line(rank: int, value: int | str, unit: str='分', *, with_di: bool=True, comma: bool=True) -> str:
    shown = f'{value:,}' if comma and isinstance(value, (int, float)) else str(value)
    if rank <= 0:
        if with_di:
            return f'> 你的排名：未上榜  ·  {shown}{unit}'
        return f'> 你的排名: 未上榜 · {shown}{unit}'
    if with_di:
        return f'> 你的排名：第{rank}名  ·  {shown}{unit}'
    return f'> 你的排名: {rank}名 · {shown}{unit}'
async def _prepare(rows: Sequence[RankRow], bot_id: str) -> Tuple[List[RankRow], dict[str, Optional[Image.Image]]]:
    profiles = await profile_map(bot_id, [row.user_id for row in rows]) if bot_id else {}
    fixed: List[RankRow] = []
    urls: dict[str, str] = {}
    for row in rows:
        url, nickname = profiles.get(row.user_id, ('', ''))
        shown = nickname or row.name
        fixed.append(RankRow(row.user_id, strip_emoji(mask_name(shown)), row.value))
        if url:
            urls[row.user_id] = url
    avatars: dict[str, Optional[Image.Image]] = {row.user_id: None for row in fixed}
    avatars.update(await _fetch_avatars(urls))
    return (fixed, avatars)
async def fetch_avatar_small(url: str, size: int) -> Optional[Image.Image]:
    resp = await sget(url, use_cache=True)
    def _decode() -> Image.Image:
        image = Image.open(BytesIO(resp.content)).convert('RGBA')
        try:
            image.thumbnail((size, size), Image.Resampling.LANCZOS)
        except BaseException:
            image.close()
            raise
        return image
    return await asyncio.to_thread(_decode)
async def _fetch_avatars(urls: dict[str, str], size: int=AVATAR) -> dict[str, Optional[Image.Image]]:
    semaphore = asyncio.Semaphore(8)
    async def one(url: str) -> Tuple[str, Optional[Image.Image]]:
        async with semaphore:
            return (url, await fetch_avatar_small(url, size))
    unique = sorted(set(urls.values()))
    pairs = await asyncio.gather(*(one(url) for url in unique), return_exceptions=True)
    fetched: dict[str, Optional[Image.Image]] = {}
    for item in pairs:
        if isinstance(item, BaseException):
            continue
        url, image = item
        fetched[url] = image
    return {uid: fetched.get(url) for uid, url in urls.items()}
def _circle_avatar(avatar: Optional[Image.Image], size: int, fallback: str) -> Image.Image:
    if avatar is None:
        piece = Image.new('RGBA', (size, size), (0, 0, 0, 0))
        draw = ImageDraw.Draw(piece)
        draw.ellipse((0, 0, size - 1, size - 1), fill=(230, 238, 250, 255))
        draw.text((size // 2, size // 2), fallback[:1] or '?', font=core_font(int(size * 0.52)), fill=(120, 140, 175),
            anchor='mm')
        return piece
    square = avatar.convert('RGBA')
    side = min(square.width, square.height)
    left = (square.width - side) // 2
    top = (square.height - side) // 2
    square = square.crop((left, top, left + side, top + side)).resize((size, size), Image.Resampling.LANCZOS)
    mask = Image.new('L', (size, size), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size - 1, size - 1), fill=255)
    square.putalpha(mask)
    return square
def _paper_bg(size: Tuple[int, int]) -> Image.Image:
    width, height = size
    canvas = Image.new('RGB', (width, height), BG_MID)
    draw = ImageDraw.Draw(canvas)
    for y in range(height):
        ratio = y / max(1, height - 1)
        color = tuple((int(BG_TOP[i] + (BG_BOTTOM[i] - BG_TOP[i]) * ratio) for i in range(3)))
        draw.line([(0, y), (width, y)], fill=color)
    return canvas.convert('RGBA')
def _band(size: Tuple[int, int]) -> Image.Image:
    width, height = size
    band = Image.new('RGBA', (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(band)
    left, mid_c, right = ((32, 48, 58), (44, 74, 74), (61, 90, 76))
    for x in range(width):
        ratio = x / max(1, width - 1)
        if ratio < 0.55:
            step = ratio / 0.55
            color = tuple((int(left[i] + (mid_c[i] - left[i]) * step) for i in range(3)))
        else:
            step = (ratio - 0.55) / 0.45
            color = tuple((int(mid_c[i] + (right[i] - mid_c[i]) * step) for i in range(3)))
        draw.line([(x, 0), (x, height)], fill=(*color, 255))
    return band
def _crown(draw: ImageDraw.ImageDraw, center: Tuple[int, int], radius: int) -> None:
    cx, cy = center
    draw.ellipse([cx - radius, cy - radius, cx + radius, cy + radius], fill=CROWN_FILL, outline=CROWN_LINE)
    w = radius // 2
    top = cy - w // 2
    bottom = cy + w
    left = cx - w
    right = cx + w
    draw.polygon([(left, bottom), (left, top), (cx - w // 2, cy), (cx, top - w // 3), (cx + w // 2, cy), (right, top), (
        right, bottom)], fill=CROWN_INK)
def _dashed_line(draw: ImageDraw.ImageDraw, start: Tuple[int, int], end: Tuple[int, int]) -> None:
    x1, y1 = start
    x2, _y2 = end
    dash, gap = (7, 6)
    x = x1
    while x < x2:
        draw.line([(x, y1), (min(x + dash, x2), y1)], fill=DASH, width=1)
        x += dash + gap
def _badge(draw: ImageDraw.ImageDraw, center: Tuple[int, int], index: int) -> None:
    if index < len(BADGE_COLORS):
        radius = 13
        draw.ellipse([center[0] - radius, center[1] - radius, center[0] + radius, center[1] + radius], fill=
            BADGE_COLORS[index])
        draw.text(center, str(index + 1), font=core_font(16), fill=(255, 255, 255), anchor='mm')
        return
    draw.text(center, str(index + 1), font=core_font(18), fill=MUTED, anchor='mm')
def _clip_name(draw: ImageDraw.ImageDraw, name: str, font, max_w: int) -> str:
    if max_w <= 0:
        return ''
    if draw.textlength(name, font=font) <= max_w:
        return name
    while name and draw.textlength(name + '…', font=font) > max_w:
        name = name[:-1]
    return f'{name}…' if name else '…'
def _render_rank_card(title: str, subtitle: str, rows: Sequence[RankRow], avatars: dict[str, Optional[Image.Image]],
    unit: str='') -> Image.Image:
    title = _plain(strip_emoji(title)) or '排行榜'
    subtitle = _plain(strip_emoji(subtitle))
    total = len(rows)
    columns = COLUMNS if total > 17 else 2 if total > 9 else 1
    per_col = max(1, (total + columns - 1) // columns)
    col_w = (W - PAD * 2 - (columns - 1) * COL_GAP) // columns
    height = HEADER_H + per_col * (ROW_H + ROW_GAP) + PAD
    canvas = _paper_bg((W, height))
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle([PAD, PAD + 6, PAD + 7, PAD + 42], radius=3, fill=ACCENT_BAR)
    draw.text((PAD + 22, PAD), title, font=core_font(34), fill=INK)
    if subtitle:
        draw.text((PAD + 24, PAD + 48), subtitle, font=core_font(18), fill=MUTED)
    _crown(draw, (W - PAD - 34, PAD + 34), 30)
    name_font = core_font(20)
    value_font = core_font(22)
    for index, row in enumerate(rows):
        col = index // per_col
        line = index % per_col
        x = PAD + col * (col_w + COL_GAP)
        y = HEADER_H + line * (ROW_H + ROW_GAP)
        mid = y + ROW_H // 2
        draw.rounded_rectangle([x, y, x + col_w, y + ROW_H], radius=10, fill=CARD_BG, outline=CARD_EDGE)
        _badge(draw, (x + 30, mid), index)
        avatar_img = _circle_avatar(avatars.get(row.user_id), AVATAR, _plain(row.name))
        canvas.alpha_composite(avatar_img, (x + 52, mid - AVATAR // 2))
        value_text = f'{row.value}{unit}'
        value_w = int(draw.textlength(value_text, font=value_font))
        draw.text((x + col_w - 16, mid), value_text, font=value_font, fill=VALUE_FG, anchor='rm')
        name_x = x + 52 + AVATAR + 12
        max_w = x + col_w - 16 - value_w - 14 - name_x
        name = _plain(row.name) or row.user_id
        name = _clip_name(draw, name, name_font, max_w)
        draw.text((name_x, mid), name, font=name_font, fill=INK, anchor='lm')
    return canvas.convert('RGB')
async def rank_card(title: str, subtitle: str, rows: Sequence[RankRow], bot_id: str='', unit: str='') -> bytes:
    fixed_rows, avatars = await _prepare(rows, bot_id)
    logger.debug(f'[FunUID] 排行榜出图：{title}，{len(fixed_rows)} 行')
    canvas = await asyncio.to_thread(_render_rank_card, title, subtitle, fixed_rows, avatars, unit)
    return await convert_img(canvas)
def _render_dual_rank(title: str, subtitle: str, left: 'DualPanel', right: 'DualPanel', avatars: dict) -> Image.Image:
    title = _plain(strip_emoji(title)) or '排行榜'
    subtitle = _plain(strip_emoji(subtitle))
    lines = max(len(left.rows), len(right.rows), 1)
    panel_w = (W - PAD * 2 - COL_GAP) // 2
    height = HEADER_H + 58 + lines * (ROW_H + ROW_GAP) + PAD
    canvas = _paper_bg((W, height))
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle([PAD, PAD + 6, PAD + 7, PAD + 42], radius=3, fill=ACCENT_BAR)
    draw.text((PAD + 22, PAD), title, font=core_font(34), fill=INK)
    if subtitle:
        draw.text((PAD + 24, PAD + 48), subtitle, font=core_font(17), fill=MUTED)
    _crown(draw, (W - PAD - 34, PAD + 34), 30)
    name_font = core_font(19)
    value_font = core_font(21)
    band_top = HEADER_H + 14
    for panel_index, panel in enumerate((left, right)):
        px = PAD + panel_index * (panel_w + COL_GAP)
        band = _band((panel_w, 36))
        mask = Image.new('L', band.size, 0)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, panel_w - 1, 35], radius=8, fill=255)
        band.putalpha(mask)
        canvas.alpha_composite(band, (px, band_top))
        draw = ImageDraw.Draw(canvas)
        draw.text((px + 14, band_top + 18), _plain(panel.title), font=core_font(19), fill=(253, 250, 243), anchor='lm')
        for index, row in enumerate(panel.rows):
            y = band_top + 46 + index * (ROW_H + ROW_GAP)
            mid = y + ROW_H // 2
            draw.rounded_rectangle([px, y, px + panel_w, y + ROW_H], radius=10, fill=CARD_BG, outline=CARD_EDGE)
            _badge(draw, (px + 28, mid), index)
            avatar_img = _circle_avatar(avatars.get(row.user_id), AVATAR, _plain(row.name))
            canvas.alpha_composite(avatar_img, (px + 50, mid - AVATAR // 2))
            value_text = f'{row.value}{panel.unit}'
            value_w = int(draw.textlength(value_text, font=value_font))
            draw.text((px + panel_w - 14, mid), value_text, font=value_font, fill=VALUE_FG, anchor='rm')
            name_x = px + 50 + AVATAR + 10
            max_w = px + panel_w - 14 - value_w - 10 - name_x
            name = _plain(row.name) or row.user_id
            name = _clip_name(draw, name, name_font, max_w)
            draw.text((name_x, mid), name, font=name_font, fill=INK, anchor='lm')
    return canvas.convert('RGB')

@dataclass
class DualPanel:
    title: str
    rows: List[RankRow]
    unit: str = ''
async def dual_rank_card(title: str, subtitle: str, left: DualPanel, right: DualPanel, bot_id: str='') -> bytes:
    fixed_left, avatars_left = await _prepare(left.rows, bot_id)
    fixed_right, avatars_right = await _prepare(right.rows, bot_id)
    avatars = {**avatars_left, **avatars_right}
    logger.debug(f'[FunUID] 双榜出图：{title}，{len(fixed_left)} + {len(fixed_right)} 行')
    canvas = await asyncio.to_thread(_render_dual_rank, title, subtitle, DualPanel(left.title, list(fixed_left), left
        .unit), DualPanel(right.title, list(fixed_right), right.unit), avatars)
    return await convert_img(canvas)
async def send_rank(bot, delivery: RankDelivery) -> None:
    from .msg import with_image
    messages = with_image(delivery.image, delivery.messages)
    if messages:
        await bot.send(messages)
async def record_rank_view(record, bot_id: str, user_id: str, group_id: str, metric: str, titles: Tuple[str, str],
    sort_label: str, unit: str, fallback: str, empty_tail: str, nav_rows, fmt_value=None) -> RankDelivery:
    if group_id:
        rows_db = await record.top_group(bot_id, group_id, RANK_LIMIT)
        title, kind = titles[0], '本群'
    else:
        rows_db = await record.top(bot_id, RANK_LIMIT)
        title, kind = titles[1], '全服'
    rows = [RankRow(row.user_id, row.nickname or short_uid(row.user_id, fallback),
        fmt_value(getattr(row, metric)) if fmt_value else getattr(row, metric)) for row in rows_db]
    if not rows:
        return RankDelivery(None, _panel(f'{kind}{empty_tail}', _nav(nav_rows)))
    image = await rank_card(title, f'{kind} Top {len(rows)}（{sort_label}）', rows, bot_id, unit)
    my_value = my_rank = 0
    if user_id:
        if group_id:
            group_best = await record.group_best_of(user_id, bot_id, group_id)
            my_value = getattr(group_best, metric) if group_best is not None else 0
            my_rank = await record.rank_group_of(user_id, bot_id, group_id)
        else:
            best = await record.best_of(user_id, bot_id)
            my_value = getattr(best, metric) if best is not None else 0
            my_rank = await record.rank_of(user_id, bot_id)
    if fmt_value:
        my_value = fmt_value(my_value)
    return RankDelivery(image, _panel(my_rank_line(my_rank, my_value, unit), _nav(nav_rows)))
async def sum_rank_view(record, bot_id: str, user_id: str, group_id: str, titles: Tuple[str, str], sort_label: str,
    unit: str, fallback: str, empty_tail: str, nav_rows, global_value=None, card_unit=None, empty_nav=None,
    card=None) -> RankDelivery:
    if group_id:
        rows_db = await record.top_group(bot_id, group_id, RANK_LIMIT)
        rows = [RankRow(row.user_id, row.nickname or short_uid(row.user_id, fallback), row.score) for row in rows_db]
        title, kind = titles[0], '本群'
    else:
        rows_raw = await record.top(bot_id, RANK_LIMIT)
        rows = [RankRow(uid, name or short_uid(uid, fallback), score) for uid, name, score, *_ in rows_raw]
        title, kind = titles[1], '全服'
    if not rows:
        return RankDelivery(None, _panel(f'{kind}{empty_tail}', _nav(nav_rows if empty_nav is None else empty_nav)))
    shown_unit = unit if card_unit is None else card_unit
    image = await (card or rank_card)(title, f'{kind} Top {len(rows)}（{sort_label}）', rows, bot_id, shown_unit)
    my_value = my_rank = 0
    if user_id:
        if group_id:
            mine = await record.get_score(user_id, bot_id, group_id)
            my_value = mine.score if mine is not None else 0
            my_rank = await record.rank_group_of(user_id, bot_id, group_id)
        else:
            my_rank = await record.rank_of(user_id, bot_id)
            if global_value:
                val = global_value(user_id, bot_id, my_rank)
            elif callable(getattr(record, 'total_of', None)):
                val = record.total_of(user_id, bot_id)
            else:
                val = next((r.value for r in rows if r.user_id == user_id), 0)
            my_value = await val if asyncio.iscoroutine(val) else val
    return RankDelivery(image, _panel(my_rank_line(my_rank, my_value, unit), _nav(nav_rows)))
def _banner_card(width: int, height: int, pad: int, banner_h: int, radius: int, kicker: str, title: str,
    subtitle: str):
    canvas = _paper_bg((width, height))
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle([pad, pad, width - pad, height - pad], radius=radius, fill=CARD_BG, outline=CARD_EDGE)
    band = _band((width - pad * 2, banner_h))
    mask = Image.new('L', band.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, band.width - 1, banner_h * 2], radius=radius, fill=255)
    band.putalpha(mask)
    canvas.alpha_composite(band, (pad, pad))
    draw = ImageDraw.Draw(canvas)
    draw.text((pad + 26, pad + 16), kicker, font=core_font(13), fill=(201, 185, 143))
    draw.text((pad + 26, pad + 36), title, font=core_font(30), fill=(253, 250, 243))
    draw.text((pad + 26, pad + 70), subtitle, font=core_font(16), fill=(207, 216, 207))
    return (canvas, draw)
