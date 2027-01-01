import asyncio
from io import BytesIO
from typing import List

from PIL import Image, ImageDraw
from gsuid_core.utils.fonts.fonts import core_font

from .data import FISH_BY_ID
from .fish_meta import (RARITY_COLORS, dex_number, format_caught_at, format_length, format_quality, format_weight,
    water_title)
from .sprites import strip
from .textutil import strip_emoji

W, H = 900, 1200
CARD = (250, 247, 239, 255)
INK = (30, 44, 54)
MUTED = (108, 122, 128)
EDGE = (228, 222, 207)
BG_TOP = (17, 38, 54)
BG_BOTTOM = (27, 74, 84)
CARD_LABELS = {'common': '常见', 'uncommon': '少见', 'rare': '稀有', 'epic': '珍稀', 'legend': '传说',
    'treasure': '珍品', 'mythic': '神话', 'relic': '遗珍'}


def _background() -> Image.Image:
    canvas = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)
    for y in range(H):
        ratio = y / (H - 1)
        color = tuple(int(BG_TOP[index] + (BG_BOTTOM[index] - BG_TOP[index]) * ratio) for index in range(3))
        draw.line([(0, y), (W, y)], fill=(*color, 255))
    return canvas


def _glow(canvas: Image.Image, center: tuple[int, int], radius: int, color: tuple[int, int, int]) -> None:
    layer = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    for step in range(8, 0, -1):
        r = int(radius * step / 8)
        alpha = 7 + (8 - step) * 3
        draw.ellipse([center[0] - r, center[1] - r, center[0] + r, center[1] + r], fill=(*color, alpha))
    canvas.alpha_composite(layer)


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, max_width: int) -> List[str]:
    lines: List[str] = []
    current = ''
    for char in text:
        if char == '\n':
            lines.append(current)
            current = ''
            continue
        if current and draw.textlength(current + char, font=font) > max_width:
            lines.append(current)
            current = char
        else:
            current += char
    if current or not lines:
        lines.append(current)
    return lines


def _fit_size(draw: ImageDraw.ImageDraw, text: str, size: int, max_width: int, minimum: int = 22) -> int:
    while size > minimum and draw.textlength(text, font=core_font(size)) > max_width:
        size -= 2
    return size


def render_fish_share(catch: object) -> bytes:
    canvas = _background()
    _glow(canvas, (170, 150), 250, (105, 196, 180))
    _glow(canvas, (760, 960), 300, (238, 178, 99))
    draw = ImageDraw.Draw(canvas)
    fish = FISH_BY_ID.get(str(getattr(catch, 'fish_id', '')))
    if fish is None:
        raise ValueError('未知鱼种')
    rarity = fish.rarity
    accent = RARITY_COLORS.get(rarity, RARITY_COLORS['common'])
    label = CARD_LABELS.get(rarity, '普通')
    name = strip_emoji(fish.name)
    quality = float(getattr(catch, 'quality'))
    weight = float(getattr(catch, 'weight_g'))
    length = float(getattr(catch, 'length_cm'))
    age = int(getattr(catch, 'age_months'))
    stage = str(getattr(catch, 'stage'))
    sex = str(getattr(catch, 'sex'))
    value = int(getattr(catch, 'value'))
    water = str(getattr(catch, 'water'))
    caught_at = int(getattr(catch, 'caught_at'))
    nickname = strip_emoji(str(getattr(catch, 'nickname', '') or '匿名钓手'))[:18]
    token = str(getattr(catch, 'token', '')).upper()
    draw.text((56, 48), 'FunUID  ·  渔获分享', font=core_font(25), fill=(206, 227, 228), anchor='la')
    draw.text((W - 56, 48), f'NO. {token or "--------"}', font=core_font(21), fill=(158, 192, 196), anchor='ra')
    draw.rounded_rectangle([50, 128, W - 50, 1064], radius=36, fill=CARD, outline=(*accent, 255), width=3)
    draw.ellipse([100, 172, 124, 196], fill=accent)
    draw.text((138, 168), f'{label}  ·  图鉴编号 {dex_number(fish.id)}', font=core_font(28), fill=INK)
    quality_text = f'品质 {format_quality(quality)}'
    draw.text((W - 100, 166), quality_text, font=core_font(32), fill=accent, anchor='ra')
    circle_cx, circle_cy = W // 2, 408
    draw.ellipse([circle_cx - 188, circle_cy - 188, circle_cx + 188, circle_cy + 188], fill=(236, 240, 227, 255),
        outline=(217, 222, 206, 255), width=2)
    picture = strip(fish.id, max_width=390, max_height=270)
    if picture is not None:
        image = picture.copy()
        x = circle_cx - image.width // 2
        y = circle_cy - image.height // 2
        canvas.alpha_composite(image, (x, y))
    else:
        draw.text((circle_cx, circle_cy), fish.emoji, font=core_font(140), fill=INK, anchor='mm')
    name_size = _fit_size(draw, name, 64, 680, 34)
    draw.text((W // 2 + 2, 640), name, font=core_font(name_size), fill=(191, 202, 184), anchor='mm')
    draw.text((W // 2, 636), name, font=core_font(name_size), fill=INK, anchor='mm')
    desc_font = core_font(26)
    y = 690
    for line in _wrap(draw, strip_emoji(fish.desc), desc_font, 630)[:2]:
        draw.text((W // 2, y), line, font=desc_font, fill=MUTED, anchor='mm')
        y += 40
    draw.line([102, 790, W - 102, 790], fill=EDGE, width=2)
    metrics = [
        ('重量', format_weight(weight)),
        ('体长', format_length(length)),
        ('月龄', f'{stage} · {age}月'),
        ('性别', sex),
    ]
    col_w = (W - 204) // 4
    for index, (title, content) in enumerate(metrics):
        center_x = 102 + col_w * index + col_w // 2
        draw.text((center_x, 832), title, font=core_font(22), fill=MUTED, anchor='mm')
        content_size = _fit_size(draw, content, 30, col_w - 8, 19)
        draw.text((center_x, 875), content, font=core_font(content_size), fill=INK, anchor='mm')
        if index < len(metrics) - 1:
            x = 102 + col_w * (index + 1)
            draw.line([x, 815, x, 892], fill=EDGE, width=2)
    draw.line([102, 918, W - 102, 918], fill=EDGE, width=2)
    draw.text((102, 959), '市场估价', font=core_font(25), fill=MUTED, anchor='lm')
    draw.text((W - 102, 959), f'{value} 积分', font=core_font(39), fill=accent, anchor='rm')
    draw.text((102, 1016), f'{water_title(water)}', font=core_font(28), fill=INK, anchor='lm')
    draw.text((W - 102, 1016), format_caught_at(caught_at), font=core_font(25), fill=MUTED, anchor='rm')
    draw.text((W // 2, 1112), f'钓手  {nickname}', font=core_font(28), fill=(222, 235, 233), anchor='mm')
    draw.text((W // 2, 1152), '每一条渔获，都有自己的故事。', font=core_font(21), fill=(151, 184, 189), anchor='mm')
    buffer = BytesIO()
    canvas.convert('RGB').save(buffer, format='PNG')
    return buffer.getvalue()


async def fish_share_image(catch: object) -> bytes:
    return await asyncio.to_thread(render_fish_share, catch)
