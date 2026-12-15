import math
import asyncio
from typing import List, Tuple, Optional, Sequence
from pathlib import Path
from dataclasses import dataclass

from PIL import Image, ImageDraw, ImageFilter

from gsuid_core.utils.fonts.fonts import core_font
from gsuid_core.utils.image.convert import convert_img

from .textutil import strip_emoji

W = 760
PAD = 28
BANNER_H = 96
RADIUS = 22
PAGE_BG = (238, 241, 246)
CARD_BG = (255, 255, 255)
TITLE_FG = (255, 255, 255)
NAME_FG = (31, 36, 48)
BODY_FG = (72, 79, 94)
MUTED_FG = (140, 146, 160)
DIVIDER = (232, 235, 241)
ACCENT_PIG = ((255, 183, 77), (255, 138, 101))
ACCENT_ROAST = ((239, 83, 80), (255, 138, 101))
ACCENT_YESTERDAY = ((92, 107, 181), (129, 140, 220))
ACCENT_CATALOG = ((56, 142, 60), (129, 199, 132))
ACCENT_SCHULTE = ((233, 30, 99), (255, 138, 178))
ACCENT_SHORE = ((0, 150, 199), (79, 195, 247))
ACCENT_XIEYIN = ((124, 77, 255), (179, 136, 255))
NAME_MAX = 12

def _plain(text: str) -> str:
    cleaned = str(text).replace('**', '').replace('`', '').replace('__', '')
    return strip_emoji(cleaned)

def _gradient(size: Tuple[int, int], colors: Tuple[Tuple[int, int, int], Tuple[int, int, int]]) -> Image.Image:
    left, right = colors
    strip = Image.new('RGB', (2, 1))
    strip.putpixel((0, 0), left)
    strip.putpixel((1, 0), right)
    return strip.resize(size, Image.Resampling.BILINEAR)

def _wrap(draw: ImageDraw.ImageDraw, text: str, font, max_width: int, max_lines: int=0) -> List[str]:
    if not text:
        return []
    lines: List[str] = []
    current = ''
    for char in text:
        candidate = current + char
        if draw.textlength(candidate, font=font) <= max_width or not current:
            current = candidate
            continue
        lines.append(current)
        current = char
        if max_lines and len(lines) >= max_lines:
            break
    if max_lines and len(lines) >= max_lines:
        tail = lines[-1]
        while tail and draw.textlength(f'{tail}…', font=font) > max_width:
            tail = tail[:-1]
        lines[-1] = f'{tail}…' if tail else '…'
    elif current:
        lines.append(current)
    return lines

def _clip(text: str, limit: int=NAME_MAX) -> str:
    return text if len(text) <= limit else f'{text[:limit - 1]}…'

def _round_image(path: Optional[Path], box: int, radius: int=20, bg: Tuple[int, int, int]=CARD_BG) -> Optional[Image
    .Image]:
    if path is None or not path.exists():
        return None
    with Image.open(path) as raw:
        image = raw.convert('RGBA')
    image.thumbnail((box, box), Image.Resampling.LANCZOS)
    canvas = Image.new('RGBA', image.size, (*bg, 255))
    canvas.alpha_composite(image)
    mask = Image.new('L', image.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, image.width - 1, image.height - 1], radius=radius, fill=255)
    canvas.putalpha(mask)
    return canvas

def _shadow(canvas: Image.Image, box: Sequence[int], radius: int=RADIUS) -> None:
    layer = Image.new('RGBA', canvas.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    draw.rounded_rectangle([box[0], box[1] + 4, box[2], box[3] + 4], radius=radius, fill=(20, 26, 40, 26))
    layer = layer.filter(ImageFilter.GaussianBlur(8))
    canvas.alpha_composite(layer)

def _pill(draw: ImageDraw.ImageDraw, origin: Tuple[int, int], text: str, font, bg: Tuple[int, int, int], fg: Tuple[int,
    int, int]=TITLE_FG) -> int:
    width = int(draw.textlength(_plain(text), font=font)) + 26
    height = font.size + 14
    x, y = origin
    draw.rounded_rectangle([x, y, x + width, y + height], radius=height // 2, fill=bg)
    draw.text((x + width // 2, y + height // 2), _plain(text), font=font, fill=fg, anchor='mm')
    return width

def _banner(canvas: Image.Image, title: str, subtitle: str, colors) -> None:
    banner = _gradient((canvas.width, BANNER_H), colors)
    canvas.paste(banner, (0, 0))
    draw = ImageDraw.Draw(canvas)
    draw.text((PAD, 34), _plain(title), font=core_font(34), fill=TITLE_FG)
    if subtitle:
        draw.text((PAD, 70), _plain(subtitle), font=core_font(18), fill=(255, 255, 255))

def _render_pig_card(title: str, subtitle: str, colors, pig_name: str, ex: int, copies: int, description: str,
    analysis: str, growth: str, image_path: Optional[Path]) -> Image.Image:
    description = _plain(description)
    analysis = _plain(analysis)
    growth = _plain(growth)
    probe = Image.new('RGB', (W, 10))
    probe_draw = ImageDraw.Draw(probe)
    body_font = core_font(23)
    analysis_font = core_font(21)
    text_w = W - PAD * 2
    art_box = 250
    art_x = PAD + 24
    right_x = art_x + art_box + 26
    right_w = W - PAD - 24 - right_x
    right_lines = _wrap(probe_draw, description, body_font, right_w, 5)
    analysis_lines = _wrap(probe_draw, analysis, analysis_font, text_w, 8)
    growth_lines = _wrap(probe_draw, growth, core_font(22), text_w, 2)
    top = BANNER_H + PAD
    text_y = top + max(art_box + 34, 148 + len(right_lines) * 32 + 10)
    height = text_y
    if analysis_lines:
        height += 26 + len(analysis_lines) * 32
    if growth_lines:
        height += 18 + len(growth_lines) * 32
    height += PAD + 12
    canvas = Image.new('RGB', (W, max(height, 430)), PAGE_BG).convert('RGBA')
    _shadow(canvas, [PAD, top, W - PAD, height - PAD])
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle([PAD, top, W - PAD, height - PAD], radius=RADIUS, fill=CARD_BG)
    _banner(canvas, title, subtitle, colors)
    draw = ImageDraw.Draw(canvas)
    art = _round_image(image_path, art_box)
    art_y = top + 22
    if art is None:
        draw.rounded_rectangle([art_x, art_y, art_x + art_box, art_y + art_box], radius=20, fill=(244, 246, 250))
        draw.text((art_x + art_box // 2, art_y + art_box // 2), '猪', font=core_font(64), fill=MUTED_FG, anchor='mm')
    else:
        canvas.alpha_composite(art, (art_x + (art_box - art.width) // 2, art_y))
    draw.text((right_x, top + 34), _clip(_plain(pig_name)), font=core_font(40), fill=NAME_FG)
    badge_font = core_font(22)
    pill_w = _pill(draw, (right_x, top + 96), f'EX Lv.{ex}', badge_font, colors[0], (255, 255, 255))
    draw.text((right_x + pill_w + 16, top + 96 + (badge_font.size + 14) // 2), f'累计抽到 {copies} 次', font=core_font(
        20), fill=MUTED_FG, anchor='lm')
    for index, line in enumerate(right_lines):
        draw.text((right_x, top + 148 + index * 32), line, font=body_font, fill=BODY_FG)
    y = text_y
    if analysis_lines:
        draw.line([PAD + 24, y, W - PAD - 24, y], fill=DIVIDER, width=2)
        y += 22
        for line in analysis_lines:
            draw.text((PAD + 24, y), line, font=analysis_font, fill=(120, 126, 140))
            y += 32
    if growth_lines:
        y += 10
        for line in growth_lines:
            draw.text((PAD + 24, y), line, font=core_font(22), fill=colors[0])
            y += 32
    return canvas.convert('RGB')

def _render_result_card(title: str, subtitle: str, colors, headline: str, lines: Sequence[str], image_path: Optional[
    Path]=None) -> Image.Image:
    probe = Image.new('RGB', (W, 10))
    probe_draw = ImageDraw.Draw(probe)
    head_font = core_font(28)
    body_font = core_font(22)
    has_art = image_path is not None and image_path.exists()
    art_box = 190 if has_art else 0
    text_w = W - PAD * 2 - (art_box + 24 if has_art else 0)
    head_lines = _wrap(probe_draw, _plain(headline), head_font, text_w, 3)
    body_lines = [_wrap(probe_draw, _plain(line), body_font, W - PAD * 2, 2) for line in lines]
    top = BANNER_H + PAD
    content_h = max(art_box, len(head_lines) * 40 + sum((len(group) for group in body_lines)) * 30 + 24)
    height = top + content_h + PAD * 2
    canvas = Image.new('RGB', (W, height), PAGE_BG).convert('RGBA')
    _shadow(canvas, [PAD, top, W - PAD, height - PAD])
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle([PAD, top, W - PAD, height - PAD], radius=RADIUS, fill=CARD_BG)
    _banner(canvas, title, subtitle, colors)
    draw = ImageDraw.Draw(canvas)
    text_x = PAD + 24
    if has_art:
        art = _round_image(image_path, art_box)
        if art is not None:
            canvas.alpha_composite(art, (PAD + 22, top + 24))
        text_x = PAD + 24 + art_box + 24
    y = top + 24
    for line in head_lines:
        draw.text((text_x, y), line, font=head_font, fill=NAME_FG)
        y += 40
    y += 6
    for group in body_lines:
        for line in group:
            draw.text((text_x, y), line, font=body_font, fill=BODY_FG)
            y += 30
    return canvas.convert('RGB')

def _render_catalog(entries: Sequence['SheetEntry'], title: str, subtitle: str, colors, owned: int, total: int
    ) -> Image.Image:
    cols = 5
    cell_w, cell_h, gap = (132, 178, 14)
    rows = max(1, math.ceil(len(entries) / cols))
    grid_w = cols * cell_w + (cols - 1) * gap
    top = BANNER_H + PAD
    bar_h = 46
    grid_top = top + bar_h + 18
    width = max(W, grid_w + PAD * 2)
    height = grid_top + rows * cell_h + (rows - 1) * gap + PAD
    canvas = Image.new('RGB', (width, height), PAGE_BG).convert('RGBA')
    draw = ImageDraw.Draw(canvas)
    _banner(canvas, title, subtitle, colors)
    draw = ImageDraw.Draw(canvas)
    percent = 0 if total <= 0 else min(100, int(owned / total * 100))
    draw.text((PAD, top + 12), f'已收集 {owned} / {total}\u3000{percent}%', font=core_font(21), fill=NAME_FG, anchor=
        'lm')
    bar_top = top + 30
    bar_h_real = 18
    draw.rounded_rectangle([PAD, bar_top, width - PAD, bar_top + bar_h_real], radius=9, fill=(226, 231, 239))
    fill_w = int((width - PAD * 2) * percent / 100)
    if fill_w > 0:
        draw.rounded_rectangle([PAD, bar_top, PAD + max(fill_w, 18), bar_top + bar_h_real], radius=9, fill=colors[0])
    name_font = core_font(19)
    level_font = core_font(16)
    for index, entry in enumerate(entries):
        col = index % cols
        row = index // cols
        x = PAD + col * (cell_w + gap)
        y = grid_top + row * (cell_h + gap)
        draw.rounded_rectangle([x, y, x + cell_w, y + cell_h], radius=16, fill=CARD_BG)
        art = _round_image(entry.path, cell_w - 26, 12)
        if art is not None:
            canvas.alpha_composite(art, (x + (cell_w - art.width) // 2, y + 12))
        draw.text((x + cell_w // 2, y + cell_h - 42), _clip(_plain(entry.name), 6), font=name_font, fill=NAME_FG,
            anchor='mm')
        draw.text((x + cell_w // 2, y + cell_h - 20), f'EX Lv.{entry.level}', font=level_font, fill=MUTED_FG, anchor=
            'mm')
    return canvas.convert('RGB')

@dataclass
class SheetEntry:
    name: str
    level: int
    path: Optional[Path]

async def pig_card(pig_name: str, ex: int, copies: int, description: str, analysis: str, growth: str,
    image_path: Optional[Path], subtitle: str='') -> bytes:
    canvas = await asyncio.to_thread(_render_pig_card, '🐷 今日小猪', subtitle, ACCENT_PIG, pig_name, ex, copies,
        description, analysis, growth, image_path)
    return await convert_img(canvas)

async def random_pig_card(pig_name: str, description: str, analysis: str, image_path: Optional[Path], total: int
    ) -> bytes:
    canvas = await asyncio.to_thread(_render_pig_card, '🐖 随机小猪', f'图鉴共 {total} 只', ACCENT_CATALOG, pig_name, 0,
        0, description, analysis, '发「今日小猪」抽今天的那只。', image_path)
    return await convert_img(canvas)

async def result_card(title: str, headline: str, lines: Sequence[str], colors=ACCENT_ROAST, subtitle: str='',
    image_path: Optional[Path]=None) -> bytes:
    canvas = await asyncio.to_thread(_render_result_card, title, subtitle, colors, headline, list(lines), image_path)
    return await convert_img(canvas)

async def roast_card(headline: str, lines: Sequence[str], image_path: Optional[Path]=None, title: str='🔥 烤群友'
    ) -> bytes:
    return await result_card(title, headline, lines, ACCENT_ROAST, image_path=image_path)

async def yesterday_card(pig_name: str, description: str, stats: Sequence[str], image_path: Optional[Path], makeup: bool
    ) -> bytes:
    subtitle = '昨天忘了抽，已免费补签' if makeup else '昨天的记录'
    canvas = await asyncio.to_thread(_render_result_card, '🐷 昨日小猪', subtitle, ACCENT_YESTERDAY, pig_name, [
        description, *stats], image_path)
    return await convert_img(canvas)

async def catalog_card(entries: Sequence[SheetEntry], owned: int, total: int) -> bytes:
    canvas = await asyncio.to_thread(_render_catalog, list(entries), '🐷 我的猪圈', '', ACCENT_CATALOG, owned, total)
    return await convert_img(canvas)

async def read_image(path: Path) -> bytes:
    return await asyncio.to_thread(path.read_bytes)
