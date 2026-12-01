"""背包（行囊）卡片：把抽象的「×3」变成能看的像素图标。

一片网格：图标 + 名字 + 数量。图标来自 ``utils/sprites.py``（离线生成的 sprite），
没有图的条目（鱼饵、碎片这类不是 `FunItem` 的东西）画一个圆角占位块 + 首字，
不留空洞。

配色沿用 ``dex_card`` / ``rank_card`` 同一套（米色纸 + 深青横幅 + 米白卡）。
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
COLUMNS = 6
CELL_W = 138
CELL_H = 132
GAP = 10
ICON = 64

PLACEHOLDER = (238, 230, 214)
PLACEHOLDER_INK = (150, 134, 104)

# (sprite id 或 None, 名字, 数量文字)
Entry = Tuple[Optional[str], str, str]


def _draw_cell(
    canvas: Image.Image,
    draw: ImageDraw.ImageDraw,
    left: int,
    top: int,
    entry: Entry,
) -> None:
    sprite_id, name, amount = entry
    right, bottom = left + CELL_W, top + CELL_H
    draw.rounded_rectangle(
        [left, top, right, bottom], radius=12, fill=CARD_BG, outline=CARD_EDGE
    )

    picture = sprite_icon(sprite_id, size=ICON) if sprite_id else None
    center_x = (left + right) // 2
    if picture is not None:
        canvas.alpha_composite(picture, (center_x - ICON // 2, top + 10))
    else:
        draw.rounded_rectangle(
            [center_x - 22, top + 16, center_x + 22, top + 60],
            radius=8,
            fill=PLACEHOLDER,
        )
        draw.text(
            (center_x, top + 38),
            _plain(name)[:1] or "?",
            font=core_font(22),
            fill=PLACEHOLDER_INK,
            anchor="mm",
        )

    label = _plain(name)
    if len(label) > 6:
        label = f"{label[:6]}…"
    draw.text((center_x, top + 84), label, font=core_font(16), fill=INK, anchor="mm")
    draw.text((center_x, top + 108), amount, font=core_font(15), fill=MUTED, anchor="mm")


def _render(title: str, subtitle: str, entries: Sequence[Entry]) -> Image.Image:
    rows = (len(entries) + COLUMNS - 1) // COLUMNS
    grid_h = rows * CELL_H + max(0, rows - 1) * GAP
    height = BANNER_H + PAD * 2 + grid_h + 28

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
    draw.text((PAD + 26, PAD + 16), "FUNUID 行囊", font=core_font(13), fill=(201, 185, 143))
    draw.text((PAD + 26, PAD + 36), title, font=core_font(30), fill=(253, 250, 243))
    draw.text((PAD + 26, PAD + 70), subtitle, font=core_font(16), fill=(207, 216, 207))

    grid_top = PAD + BANNER_H + 16
    for index, entry in enumerate(entries):
        row, col = divmod(index, COLUMNS)
        left = PAD + 12 + col * (CELL_W + GAP)
        top = grid_top + row * (CELL_H + GAP)
        _draw_cell(canvas, draw, left, top, entry)

    return canvas.convert("RGB")


async def bag_card(
    title: str, subtitle: str, entries: Sequence[Entry]
) -> Optional[bytes]:
    """出图；一条东西都没有就返回 None，让调用方只发文字。"""
    if not entries:
        return None
    canvas = await asyncio.to_thread(_render, title, subtitle, entries)
    return await convert_img(canvas)


def entries_of(rows: List[Tuple[str, str, int]]) -> List[Entry]:
    """把 ``[(sprite_id, 名字, 数量)]`` 转成卡片条目（数量 0 的丢掉）。"""
    return [
        (sprite_id, name, f"×{count}")
        for sprite_id, name, count in rows
        if count > 0
    ]
