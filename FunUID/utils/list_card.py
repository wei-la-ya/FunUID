"""通用列表卡：左侧小图标 + 若干文本列，风格与排行/图鉴同一套。

商店和仓库都是"一行一个东西 + 几个数字"，与其各写一份排版，不如共用这一个：

- 底：米色纸 + 极淡横线（``rank_card._paper_bg``）
- 横幅：深青渐变 + 圆角（``rank_card._band``）
- 行：米白卡 + 描边，隔行淡底
- 左侧 40px 图标来自 ``utils/sprites``（没有图就画首字占位块）

配色、字体、圆角全部复用 ``rank_card`` 的常量，所以放进同一串消息里不会突兀。
"""

import asyncio
from typing import List, Tuple, Optional, Sequence

from PIL import Image, ImageDraw

from gsuid_core.utils.fonts.fonts import core_font
from gsuid_core.utils.image.convert import convert_img

from ..utils.sprites import icon as sprite_icon
from ..utils.rank_card import INK, MUTED, CARD_BG, CARD_EDGE, _band, _plain, _paper_bg

W = 940
PAD = 26
BANNER_H = 96
RADIUS = 20
ROW_H = 58
ICON = 40
ICON_PAD = 12

PLACEHOLDER = (238, 230, 214)
PLACEHOLDER_INK = (150, 134, 104)
ROW_ALT = (250, 246, 237)

# 一行：(图标 id 或 None, [各列文本])
Row = Tuple[Optional[str], Sequence[str]]


def _draw_row(
    canvas: Image.Image,
    draw: ImageDraw.ImageDraw,
    left: int,
    top: int,
    width: int,
    row: Row,
    widths: Sequence[int],
    align: Sequence[str],
    index: int,
) -> None:
    icon_id, cells = row
    bottom = top + ROW_H
    draw.rounded_rectangle(
        [left, top, left + width, bottom],
        radius=10,
        fill=ROW_ALT if index % 2 else CARD_BG,
        outline=CARD_EDGE,
    )

    picture = sprite_icon(icon_id, size=ICON) if icon_id else None
    icon_cx = left + ICON_PAD + ICON // 2
    if picture is not None:
        canvas.alpha_composite(picture, (icon_cx - ICON // 2, top + (ROW_H - ICON) // 2))
    else:
        draw.rounded_rectangle(
            [icon_cx - 16, top + 9, icon_cx + 16, bottom - 9],
            radius=7,
            fill=PLACEHOLDER,
        )
        # 占位块取第一列里第一个汉字（跳过「12.」这种编号，不然显示成数字）
        label = next(
            (ch for ch in _plain(cells[0]) if "\u4e00" <= ch <= "\u9fff"), "?"
        ) if cells else "?"
        draw.text(
            (icon_cx, top + ROW_H // 2),
            label,
            font=core_font(16),
            fill=PLACEHOLDER_INK,
            anchor="mm",
        )

    x = left + ICON_PAD * 2 + ICON
    cell_font = core_font(17)
    for text, cell_w, mode in zip(cells, widths, align):
        anchor = "lm" if mode == "left" else "rm"
        px = x if mode == "left" else x + cell_w - 8
        shown = _plain(str(text))
        # 按列宽截断补省略号：长商品名/极长数值不能溢出压到下一列
        limit = cell_w - 12
        if limit > 0 and draw.textlength(shown, font=cell_font) > limit:
            while shown and draw.textlength(shown + "…", font=cell_font) > limit:
                shown = shown[:-1]
            shown = f"{shown}…" if shown else "…"
        draw.text(
            (px, top + ROW_H // 2),
            shown,
            font=cell_font,
            fill=INK if mode == "left" else MUTED,
            anchor=anchor,
        )
        x += cell_w


def _render(
    title: str,
    subtitle: str,
    headers: Sequence[str],
    widths: Sequence[int],
    align: Sequence[str],
    rows: Sequence[Row],
) -> Image.Image:
    height = BANNER_H + PAD * 2 + (len(rows) + 1) * (ROW_H + 6) + 20
    canvas = _paper_bg((W, height))
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle(
        [PAD, PAD, W - PAD, height - PAD], radius=RADIUS, fill=CARD_BG, outline=CARD_EDGE
    )

    band = _band((W - PAD * 2, BANNER_H))
    mask = Image.new("L", band.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        [0, 0, band.width - 1, BANNER_H * 2], radius=RADIUS, fill=255
    )
    band.putalpha(mask)
    canvas.alpha_composite(band, (PAD, PAD))

    draw = ImageDraw.Draw(canvas)
    draw.text((PAD + 26, PAD + 16), "FUNUID", font=core_font(13), fill=(201, 185, 143))
    draw.text((PAD + 26, PAD + 36), _plain(title), font=core_font(30), fill=(253, 250, 243))
    draw.text((PAD + 26, PAD + 70), _plain(subtitle), font=core_font(16), fill=(207, 216, 207))

    # 表头
    left = PAD + 12
    width = W - PAD * 2 - 24
    head_top = PAD + BANNER_H + 10
    x = left + ICON_PAD * 2 + ICON
    for text, cell_w, mode in zip(headers, widths, align):
        anchor = "lm" if mode == "left" else "rm"
        px = x if mode == "left" else x + cell_w - 8
        draw.text((px, head_top + 10), _plain(text), font=core_font(14), fill=MUTED, anchor=anchor)
        x += cell_w

    top = head_top + 30
    for index, row in enumerate(rows):
        _draw_row(canvas, draw, left, top + index * (ROW_H + 6), width, row, widths, align, index)

    return canvas.convert("RGB")


async def list_card(
    title: str,
    subtitle: str,
    headers: Sequence[str],
    widths: Sequence[int],
    align: Sequence[str],
    rows: Sequence[Row],
) -> Optional[bytes]:
    """出图；一条都没有返回 None（调用方自己发文字）。"""
    if not rows:
        return None
    canvas = await asyncio.to_thread(_render, title, subtitle, headers, widths, align, rows)
    return await convert_img(canvas)


# ---------------------------------------------------------------- 格子卡

GRID_COLS = 5
CELL_W = 164
CELL_H = 130
CELL_GAP = 10
CELL_ICON = 58

# 一格：(图标 id 或 None, 角标文字, 名字, 价格文字)
Cell = Tuple[Optional[str], str, str, str]


def _draw_cell(
    canvas: Image.Image,
    draw: ImageDraw.ImageDraw,
    left: int,
    top: int,
    cell: Cell,
) -> None:
    icon_id, badge, name, price = cell
    right, bottom = left + CELL_W, top + CELL_H
    draw.rounded_rectangle(
        [left, top, right, bottom], radius=12, fill=CARD_BG, outline=CARD_EDGE
    )

    # 左上角编号
    if badge:
        draw.text(
            (left + 10, top + 8), _plain(badge), font=core_font(13), fill=MUTED
        )

    picture = sprite_icon(icon_id, size=CELL_ICON) if icon_id else None
    center_x = (left + right) // 2
    if picture is not None:
        canvas.alpha_composite(picture, (center_x - CELL_ICON // 2, top + 8))
    else:
        draw.rounded_rectangle(
            [center_x - 22, top + 18, center_x + 22, top + 62],
            radius=8,
            fill=PLACEHOLDER,
        )
        label = next((ch for ch in _plain(name) if "\u4e00" <= ch <= "\u9fff"), "?")
        draw.text(
            (center_x, top + 40), label, font=core_font(20), fill=PLACEHOLDER_INK, anchor="mm"
        )

    short = _plain(name)
    if len(short) > 5:
        short = f"{short[:5]}"
    draw.text((center_x, top + 84), short, font=core_font(14), fill=INK, anchor="mm")
    draw.text((center_x, top + 108), price, font=core_font(12), fill=MUTED, anchor="mm")


def _render_grid(
    title: str, subtitle: str, cells: Sequence[Cell], note: str
) -> Image.Image:
    rows = (len(cells) + GRID_COLS - 1) // GRID_COLS
    grid_h = rows * CELL_H + max(0, rows - 1) * CELL_GAP
    height = BANNER_H + PAD * 2 + grid_h + (34 if note else 0) + 20

    canvas = _paper_bg((W, height))
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle(
        [PAD, PAD, W - PAD, height - PAD], radius=RADIUS, fill=CARD_BG, outline=CARD_EDGE
    )
    band = _band((W - PAD * 2, BANNER_H))
    mask = Image.new("L", band.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        [0, 0, band.width - 1, BANNER_H * 2], radius=RADIUS, fill=255
    )
    band.putalpha(mask)
    canvas.alpha_composite(band, (PAD, PAD))

    draw = ImageDraw.Draw(canvas)
    draw.text((PAD + 26, PAD + 16), "FUNUID", font=core_font(13), fill=(201, 185, 143))
    draw.text((PAD + 26, PAD + 36), _plain(title), font=core_font(30), fill=(253, 250, 243))
    draw.text((PAD + 26, PAD + 70), _plain(subtitle), font=core_font(16), fill=(207, 216, 207))

    grid_top = PAD + BANNER_H + 16
    for index, cell in enumerate(cells):
        row, col = divmod(index, GRID_COLS)
        left = PAD + 12 + col * (CELL_W + CELL_GAP)
        top = grid_top + row * (CELL_H + CELL_GAP)
        _draw_cell(canvas, draw, left, top, cell)

    if note:
        draw.text(
            (PAD + 24, grid_top + grid_h + 10),
            _plain(note),
            font=core_font(14),
            fill=MUTED,
        )
    return canvas.convert("RGB")


async def grid_card(
    title: str, subtitle: str, cells: Sequence[Cell], note: str = ""
) -> Optional[bytes]:
    """格子卡：一件一格（5 列），用于商品这类"多但每格信息少"的列表。"""
    if not cells:
        return None
    canvas = await asyncio.to_thread(_render_grid, title, subtitle, cells, note)
    return await convert_img(canvas)


# ---------------------------------------------------------------- 分段清单卡

# 一段：(段标题, 列头, 列宽, 对齐, 行)
Section = Tuple[str, Sequence[str], Sequence[int], Sequence[str], Sequence[Row]]


def _render_sections(
    title: str, subtitle: str, sections: Sequence[Section]
) -> Image.Image:
    total_rows = sum(len(rows) for _t, _h, _w, _a, rows in sections)
    height = BANNER_H + PAD * 2 + total_rows * (ROW_H + 6) + len(sections) * 62 + 16

    canvas = _paper_bg((W, height))
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle(
        [PAD, PAD, W - PAD, height - PAD], radius=RADIUS, fill=CARD_BG, outline=CARD_EDGE
    )
    band = _band((W - PAD * 2, BANNER_H))
    mask = Image.new("L", band.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        [0, 0, band.width - 1, BANNER_H * 2], radius=RADIUS, fill=255
    )
    band.putalpha(mask)
    canvas.alpha_composite(band, (PAD, PAD))

    draw = ImageDraw.Draw(canvas)
    draw.text((PAD + 26, PAD + 16), "FUNUID", font=core_font(13), fill=(201, 185, 143))
    draw.text((PAD + 26, PAD + 36), _plain(title), font=core_font(30), fill=(253, 250, 243))
    draw.text((PAD + 26, PAD + 70), _plain(subtitle), font=core_font(16), fill=(207, 216, 207))

    left = PAD + 12
    width = W - PAD * 2 - 24
    top = PAD + BANNER_H + 10

    for section_title, headers, widths, align, rows in sections:
        draw.text((left + 8, top + 4), _plain(section_title), font=core_font(16), fill=INK)
        top += 26
        x = left + ICON_PAD * 2 + ICON
        for text, cell_w, mode in zip(headers, widths, align):
            anchor = "lm" if mode == "left" else "rm"
            px = x if mode == "left" else x + cell_w - 8
            draw.text((px, top + 8), _plain(text), font=core_font(13), fill=MUTED, anchor=anchor)
            x += cell_w
        top += 24
        for index, row in enumerate(rows):
            _draw_row(
                canvas, draw, left, top + index * (ROW_H + 6), width, row, widths, align, index
            )
        top += len(rows) * (ROW_H + 6) + 12

    return canvas.convert("RGB")


async def section_card(
    title: str, subtitle: str, sections: Sequence[Section]
) -> Optional[bytes]:
    """分段清单卡：一张图里放几组小表（每组自己的表头）。"""
    if not any(rows for *_head, rows in sections):
        return None
    canvas = await asyncio.to_thread(_render_sections, title, subtitle, sections)
    return await convert_img(canvas)


def columns(widths: Sequence[int]) -> List[int]:
    """把剩余宽度按比例分给各列（第一列是图标，已固定）。"""
    return list(widths)
