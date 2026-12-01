"""通用列表卡：左侧小图标 + 若干文本列，风格与排行/图鉴同一套。

商店和仓库都是"一行一个东西 + 几个数字"，与其各写一份排版，不如共用这一个：

- 底：米色纸 + 极淡横线（``rank_card._paper_bg``）
- 横幅：深青渐变 + 圆角（``rank_card._band``）
- 行：米白卡 + 描边，隔行淡底
- 左侧 40px 图标来自 ``utils/sprites``（没有图就画首字占位块）

配色、字体、圆角全部复用 ``rank_card`` 的常量，所以放进同一串消息里不会突兀。
"""

import asyncio
from typing import List, Optional, Sequence, Tuple

from PIL import Image, ImageDraw

from gsuid_core.utils.fonts.fonts import core_font
from gsuid_core.utils.image.convert import convert_img

from ..utils.sprites import icon as sprite_icon
from ..utils.rank_card import CARD_BG, CARD_EDGE, INK, MUTED, _band, _paper_bg, _plain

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
    for text, cell_w, mode in zip(cells, widths, align):
        anchor = "lm" if mode == "left" else "rm"
        px = x if mode == "left" else x + cell_w - 8
        draw.text(
            (px, top + ROW_H // 2),
            _plain(str(text)),
            font=core_font(17),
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


def columns(widths: Sequence[int]) -> List[int]:
    """把剩余宽度按比例分给各列（第一列是图标，已固定）。"""
    return list(widths)
