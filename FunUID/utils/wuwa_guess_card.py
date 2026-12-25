import asyncio
from io import BytesIO
from typing import List, Tuple, Sequence
from dataclasses import dataclass

from PIL import Image, ImageDraw

from gsuid_core.utils.fonts.fonts import core_font

from .rank_card import INK, MUTED, CARD_BG, CARD_EDGE, ACCENT_BAR, _band, _paper_bg, _dashed_line

CODE_BG = (246, 248, 252)
CODE_EDGE = (226, 232, 242)
OK_FILL = (232, 244, 236)
OK_EDGE = (134, 200, 160)
OK_INK = (22, 128, 61)
BAD_FILL = (248, 235, 235)
BAD_EDGE = (220, 150, 150)
BAD_INK = (185, 28, 28)
HINT_FILL = (253, 246, 227)
HINT_EDGE = (230, 200, 120)
HINT_INK = (146, 100, 10)

BAND_TEXT = (253, 250, 243)
BAND_INK = (32, 48, 58)
WHITE = (255, 255, 255)

STATUS_STYLE = {
    'ok': (OK_FILL, OK_EDGE, OK_INK),
    'part': (HINT_FILL, HINT_EDGE, HINT_INK),
    'no': (BAD_FILL, BAD_EDGE, BAD_INK),
    'unknown': (CODE_BG, CODE_EDGE, MUTED),
}

W = 1080
PAD = 26
RADIUS = 14
HEADER_H = 74
ROW_GAP = 12
LINE_PITCH = 28
NO_EXTRA_LABEL = '无额外标签'
HEADERS: Tuple[str, ...] = ('共鸣者', '星级', '属性', '武器', '性别', '定位', '战斗特性')
ROW_W = W - PAD * 2
NAME_OFFSET = 18
NAME_ZONE = 156
ATTR_GAP = 8
ATTR_WIDTHS: Tuple[int, ...] = (96, 104, 116, 88, 158, 236)
ATTR_X0 = NAME_OFFSET + NAME_ZONE


@dataclass(frozen=True)
class TableRow:
    name: str
    star: str
    element: str
    weapon: str
    gender: str
    pos: Tuple[str, ...]
    feat: Tuple[str, ...]
    marks: Tuple[str, ...]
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


def _cell_lines(lines: Sequence[str]) -> List[str]:
    return [str(line) for line in lines if str(line)] or [NO_EXTRA_LABEL]


def row_height(row: TableRow) -> int:
    max_lines = max(len(_cell_lines(row.pos)), len(_cell_lines(row.feat)))
    return max(68, LINE_PITCH * max_lines + 28)


def _attr_positions() -> List[Tuple[int, int]]:
    out: List[Tuple[int, int]] = []
    x = PAD + ATTR_X0
    for w in ATTR_WIDTHS:
        out.append((x, w))
        x += w + ATTR_GAP
    return out


def _check_circle(draw: ImageDraw.ImageDraw, cx: int, cy: int) -> None:
    draw.ellipse((cx - 11, cy - 11, cx + 11, cy + 11), fill=OK_INK)
    draw.line([(cx - 5, cy), (cx - 1, cy + 4), (cx + 5, cy - 4)], fill=WHITE, width=3)


def render_table(rows: Sequence[TableRow], badge: str='', title: str='猜鸣潮') -> bytes:
    heights = [row_height(r) for r in rows]
    rows_span = sum(h + ROW_GAP for h in heights)
    head_label_y = PAD + HEADER_H + 14
    first_row_y = head_label_y + 46
    footer_y = (first_row_y + rows_span if rows else first_row_y) + 4
    height = footer_y + 44 + PAD

    canvas = _paper_bg((W, height))
    draw = ImageDraw.Draw(canvas)

    band = _band((W - 2 * PAD, HEADER_H))
    mask = Image.new('L', band.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, band.size[0], band.size[1]), radius=RADIUS, fill=255)
    canvas.paste(band, (PAD, PAD), mask)
    draw = ImageDraw.Draw(canvas)
    draw.text((PAD + 22, PAD + 24), title, font=core_font(22), fill=BAND_TEXT)
    pill_text = badge or '线索猜谜'
    bf = core_font(14)
    bw = draw.textlength(pill_text, font=bf)
    bx = W - PAD - 22 - bw - 24
    draw.rounded_rectangle((bx, PAD + 22, bx + bw + 24, PAD + 52), radius=15, fill=BAND_TEXT)
    draw.text((bx + 12, PAD + 28), pill_text, font=bf, fill=BAND_INK)

    head_font = core_font(16)
    label_cy = head_label_y + 15
    draw.text((PAD + NAME_OFFSET, label_cy), HEADERS[0], font=head_font, fill=ACCENT_BAR, anchor='lm')
    for (ax, aw), label in zip(_attr_positions(), HEADERS[1:]):
        draw.text((ax + aw / 2, label_cy), label, font=head_font, fill=ACCENT_BAR, anchor='mm')
    _dashed_line(draw, (PAD + 10, head_label_y + 36), (W - PAD - 10, head_label_y + 36))

    name_font = _font(20, 560)
    body_font = core_font(20)
    positions = _attr_positions()
    y = first_row_y
    for row, rh in zip(rows, heights):
        if row.won:
            draw.rounded_rectangle((PAD, y, W - PAD, y + rh), radius=RADIUS, fill=OK_FILL, outline=OK_EDGE, width=2)
        else:
            draw.rounded_rectangle((PAD, y, W - PAD, y + rh), radius=RADIUS, fill=CARD_BG, outline=CARD_EDGE)
        mid = y + rh / 2
        name_fill = OK_INK if row.won else INK
        draw.text((PAD + NAME_OFFSET, mid), row.name, font=name_font, fill=name_fill, anchor='lm')
        if row.won:
            draw_x = PAD + ATTR_X0 - 22
            _check_circle(draw, draw_x, int(mid))

        values: Tuple[List[str], ...] = (
            [row.star], [row.element], [row.weapon], [row.gender],
            list(row.pos), list(row.feat),
        )
        for (ax, aw), raw_lines, status in zip(positions, values, row.marks):
            lines = _cell_lines(raw_lines)
            fill, edge, bar = STATUS_STYLE.get(status, STATUS_STYLE['unknown'])
            cy0, cy1 = y + 8, y + rh - 8
            draw.rounded_rectangle((ax, cy0, ax + aw, cy1), radius=10, fill=fill, outline=edge)
            draw.rounded_rectangle((ax + 5, cy0 + 7, ax + 8, cy1 - 7), radius=2, fill=bar)
            text_cx = ax + aw / 2 + 3
            for li, line in enumerate(lines):
                ly = (cy0 + cy1) / 2 + (li - (len(lines) - 1) / 2) * LINE_PITCH
                _center_text(draw, text_cx, ly, line, body_font, INK)
        y += rh + ROW_GAP

    footer_text = 'FunUID · 猜鸣潮'
    ff = core_font(14)
    tw = draw.textlength(footer_text, font=ff)
    draw.text(((W - tw) / 2, footer_y), footer_text, font=ff, fill=MUTED)

    buf = BytesIO()
    canvas.convert('RGB').save(buf, format='PNG', optimize=True)
    return buf.getvalue()


async def table_image(rows: Sequence[TableRow], badge: str='', title: str='猜鸣潮') -> bytes:
    return await asyncio.to_thread(render_table, rows, badge, title)
