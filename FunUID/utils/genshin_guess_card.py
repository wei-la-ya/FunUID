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

BAND_TEXT = (253, 250, 243)
BAND_INK = (32, 48, 58)
WHITE = (255, 255, 255)

STATUS_STYLE = {
    'ok': (OK_FILL, OK_EDGE, OK_INK),
    'no': (BAD_FILL, BAD_EDGE, BAD_INK),
    'unknown': (CODE_BG, CODE_EDGE, MUTED),
}

W = 1280
PAD = 26
RADIUS = 14
HEADER_H = 74
ROW_H = 72
ROW_GAP = 12
HEADERS: Tuple[str, ...] = ('角色', '地区', '元素', '武器', '上线年份', '生日月份', '普通材料', '天赋书')
ROW_W = W - PAD * 2
NAME_OFFSET = 18
NAME_ZONE = 176
ATTR_X0 = NAME_OFFSET + NAME_ZONE
ATTR_GAP = 8
ATTR_WIDTHS: Tuple[int, ...] = (150, 100, 150, 136, 136, 160, 138)
assert ATTR_X0 + sum(ATTR_WIDTHS) + ATTR_GAP * (len(ATTR_WIDTHS) - 1) == ROW_W - 16


@dataclass(frozen=True)
class TableRow:
    name: str
    region: str
    element: str
    weapon: str
    year_text: str
    month_text: str
    normal: str
    book: str
    marks: Tuple[str, ...]  # 依次对应 地区/元素/武器/上线年份/生日月份/普通材料/天赋书 七项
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


def render_table(rows: Sequence[TableRow], badge: str='', title: str='猜原神') -> bytes:
    head_label_y = PAD + HEADER_H + 14
    first_row_y = head_label_y + 46
    rows_span = (ROW_H + ROW_GAP) * len(rows)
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
    pill_text = badge or '七项线索'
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
    for row in rows:
        if row.won:
            draw.rounded_rectangle((PAD, y, W - PAD, y + ROW_H), radius=RADIUS, fill=OK_FILL, outline=OK_EDGE, width=2)
        else:
            draw.rounded_rectangle((PAD, y, W - PAD, y + ROW_H), radius=RADIUS, fill=CARD_BG, outline=CARD_EDGE)
        mid = y + ROW_H / 2
        draw.text((PAD + NAME_OFFSET, mid), row.name, font=name_font, fill=(OK_INK if row.won else INK), anchor='lm')
        if row.won:
            _check_circle(draw, PAD + ATTR_X0 - 22, int(mid))

        values = (row.region, row.element, row.weapon, row.year_text, row.month_text, row.normal, row.book)
        for (ax, aw), text, status in zip(positions, values, row.marks):
            fill, edge, bar = STATUS_STYLE.get(status, STATUS_STYLE['unknown'])
            cy0, cy1 = y + 8, y + ROW_H - 8
            draw.rounded_rectangle((ax, cy0, ax + aw, cy1), radius=10, fill=fill, outline=edge)
            draw.rounded_rectangle((ax + 5, cy0 + 7, ax + 8, cy1 - 7), radius=2, fill=bar)
            _center_text(draw, ax + aw / 2 + 3, (cy0 + cy1) / 2, text, body_font, INK)
        y += ROW_H + ROW_GAP

    footer_text = 'FunUID · 猜原神'
    ff = core_font(14)
    tw = draw.textlength(footer_text, font=ff)
    draw.text(((W - tw) / 2, footer_y), footer_text, font=ff, fill=MUTED)

    buf = BytesIO()
    canvas.convert('RGB').save(buf, format='PNG', optimize=True)
    return buf.getvalue()


async def table_image(rows: Sequence[TableRow], badge: str='', title: str='猜原神') -> bytes:
    return await asyncio.to_thread(render_table, rows, badge, title)
