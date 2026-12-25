import math
import asyncio
from io import BytesIO
from typing import List, Tuple, Sequence
from dataclasses import dataclass

from PIL import Image, ImageDraw

from gsuid_core.utils.fonts.fonts import core_font

BG = (248, 249, 247)
HEADER_BG = (54, 62, 66)
HEADER_TEXT = (255, 255, 255)
INK = (38, 43, 47)
NAME_BG = (231, 234, 231)
GREEN = (180, 220, 180)
YELLOW = (244, 216, 133)
RED = (238, 187, 181)
WIN_GREEN = (53, 132, 83)
STAR_YELLOW = (255, 193, 7)

STATUS_COLORS = {'ok': GREEN, 'part': YELLOW, 'no': RED, 'unknown': NAME_BG}

PAD = 28
HEADER_H = 42
GAP = 6
ROW_GAP = 10
RADIUS = 8
LINE_PITCH = 26
BASE_ROW_H = 66
COL_WIDTHS: Tuple[int, ...] = (136, 106, 106, 106, 106, 106, 192)
HEADERS: Tuple[str, ...] = ('共鸣者', '星级', '属性', '武器', '性别', '定位', '战斗特性')
NO_EXTRA_LABEL = '无额外标签'


@dataclass(frozen=True)
class TableRow:
    name: str
    star: str
    element: str
    weapon: str
    gender: str
    pos: Tuple[str, ...]
    feat: Tuple[str, ...]
    marks: Tuple[str, ...]  # 依次对应 星级/属性/武器/性别/定位/战斗特性 六项
    won: bool = False


def _font(size: int, weight: float):
    try:
        return core_font(size, weight)
    except TypeError:
        return core_font(size)


def _center_text(draw: ImageDraw.ImageDraw, cx: float, cy: float, text: str, font, fill) -> None:
    if not text:
        return
    bx0, by0, bx1, by1 = draw.textbbox((0, 0), text, font=font, anchor='lt')
    draw.text((cx - (bx1 - bx0) / 2 - bx0, cy - (by1 - by0) / 2 - by0), text, font=font, fill=fill, anchor='lt')


def _draw_check(draw: ImageDraw.ImageDraw, x1: int, y0: int) -> None:
    pts = [(x1 - 14, y0 + 5), (x1 - 11, y0 + 8), (x1 - 5, y0 + 2)]
    draw.line(pts, fill=INK, width=2, joint='curve')


def _corner_glyph(draw: ImageDraw.ImageDraw, ch: str, x1: int, y0: int) -> None:
    font = _font(14, 600)
    bx0, by0, bx1, by1 = draw.textbbox((0, 0), ch, font=font, anchor='lt')
    draw.text((x1 - 15 - bx0, y0 + 2 - by0), ch, font=font, fill=INK, anchor='lt')


def _draw_star(draw: ImageDraw.ImageDraw, cx: float, cy: float, outer: float=8.5, inner: float=3.7) -> None:
    pts: List[Tuple[float, float]] = []
    for i in range(10):
        angle = -math.pi / 2 + i * math.pi / 5
        radius = outer if i % 2 == 0 else inner
        pts.append((cx + radius * math.cos(angle), cy + radius * math.sin(angle)))
    draw.polygon(pts, fill=STAR_YELLOW)


def _cell_lines(lines: Sequence[str]) -> List[str]:
    return [str(line) for line in lines if str(line)] or [NO_EXTRA_LABEL]


def row_height(row: TableRow) -> int:
    max_lines = max(len(_cell_lines(row.pos)), len(_cell_lines(row.feat)))
    return max(BASE_ROW_H, LINE_PITCH * max_lines + 14)


def render_table(rows: Sequence[TableRow]) -> bytes:
    width = PAD * 2 + sum(COL_WIDTHS) + GAP * (len(COL_WIDTHS) - 1)
    heights = [row_height(r) for r in rows]
    rows_h = sum(heights) + ROW_GAP * max(0, len(rows) - 1)
    height = PAD * 2 + HEADER_H + (GAP + rows_h if rows else 0)
    canvas = Image.new('RGB', (width, height), BG)
    draw = ImageDraw.Draw(canvas)
    head_font = _font(21, 630)
    name_font = _font(21, 630)
    body_font = _font(21, 400)

    xs: List[int] = []
    x = PAD
    for w in COL_WIDTHS:
        xs.append(x)
        x += w + GAP

    for idx, label in enumerate(HEADERS):
        x0, w = xs[idx], COL_WIDTHS[idx]
        draw.rounded_rectangle([x0, PAD, x0 + w, PAD + HEADER_H], radius=RADIUS, fill=HEADER_BG)
        _center_text(draw, x0 + w / 2, PAD + HEADER_H / 2, label, head_font, HEADER_TEXT)

    y = PAD + HEADER_H + GAP
    for r, h in zip(rows, heights):
        if r.won:
            draw.rounded_rectangle([xs[0] - 4, y - 4, xs[-1] + COL_WIDTHS[-1] + 4, y + h + 4],
                radius=RADIUS + 3, outline=WIN_GREEN, width=3)
        draw.rounded_rectangle([xs[0], y, xs[0] + COL_WIDTHS[0], y + h], radius=RADIUS, fill=NAME_BG)
        _center_text(draw, xs[0] + COL_WIDTHS[0] / 2, y + h / 2, r.name, name_font, INK)
        if r.won:
            _draw_star(draw, xs[0] + 13, y + 14)

        pos_lines = list(r.pos) if r.pos else []
        feat_lines = list(r.feat) if r.feat else []
        values: Tuple[List[str], ...] = ([r.star], [r.element], [r.weapon], [r.gender], pos_lines, feat_lines)
        for col, (lines_raw, status) in enumerate(zip(values, r.marks), start=1):
            x0, w = xs[col], COL_WIDTHS[col]
            lines = _cell_lines(lines_raw)
            draw.rounded_rectangle([x0, y, x0 + w, y + h], radius=RADIUS, fill=STATUS_COLORS.get(status, NAME_BG))
            cy = y + h / 2
            for li, line in enumerate(lines):
                ly = cy + (li - (len(lines) - 1) / 2) * LINE_PITCH
                _center_text(draw, x0 + w / 2, ly, line, body_font, INK)
            x1 = x0 + w
            if status == 'ok':
                _draw_check(draw, x1, y)
            elif status == 'part':
                _corner_glyph(draw, '≈', x1, y)
            elif status == 'no':
                _corner_glyph(draw, '×', x1, y)
        y += h + ROW_GAP

    buf = BytesIO()
    canvas.save(buf, format='PNG', optimize=True)
    return buf.getvalue()


async def table_image(rows: Sequence[TableRow]) -> bytes:
    return await asyncio.to_thread(render_table, rows)
