"""钓鱼图鉴卡：米色纸张底 + 深青横幅 + 网格；未解锁只画黑色轮廓。

配色与 ``rank_card`` 同一套（取自同仓库 ``WorkBuddyGateway``）：

- 底：``#fbf8f1 → #f5efe2 → #efe6d5`` 米色渐变 + 每 34px 一条极淡横线
- 卡：``#fffdf7``，描边 ``#e4dac6``
- 横幅：``#20303a → #3d5a4c``，标题 ``#fdfaf3``
- 未解锁：整块近黑轮廓（鱼画椭圆带尾巴，物品画圆角方块），不写名字
"""

import asyncio
from dataclasses import dataclass
from typing import List, Sequence, Tuple

from PIL import Image, ImageDraw

from gsuid_core.models import Message
from gsuid_core.utils.fonts.fonts import core_font
from gsuid_core.utils.image.convert import convert_img

from ..utils.data import Fish, rarity_of
from ..utils.rank_card import CARD_BG, CARD_EDGE, INK, MUTED, _band, _paper_bg, _plain

W = 940
PAD = 26
BANNER_H = 96
RADIUS = 20
COLUMNS = 5
CELL = 158
GAP = 12

SILHOUETTE = (26, 24, 22)
STAR_FG = (176, 132, 58)


@dataclass
class DexDelivery:
    """图鉴图 + 图下面那行收集进度。"""

    image: bytes
    messages: List[Message]


def _is_item(fish: Fish) -> bool:
    return "-i" in fish.id


def _draw_silhouette(draw: ImageDraw.ImageDraw, box: Tuple[int, int, int, int], item: bool) -> None:
    """未解锁：纯黑轮廓，不写名字。"""
    left, top, right, bottom = box
    if item:
        draw.rounded_rectangle([left, top, right, bottom], radius=10, fill=SILHOUETTE)
        return
    # 鱼：椭圆身体 + 三角尾巴
    body_h = (bottom - top) * 2 // 3
    body_top = top + (bottom - top - body_h) // 2
    draw.ellipse([left, body_top, right - 22, body_top + body_h], fill=SILHOUETTE)
    draw.polygon(
        [
            (right - 26, body_top + body_h // 2),
            (right, body_top - 6),
            (right, body_top + body_h + 6),
        ],
        fill=SILHOUETTE,
    )


def _draw_unlocked(
    draw: ImageDraw.ImageDraw,
    box: Tuple[int, int, int, int],
    fish: Fish,
    count: int,
) -> None:
    left, top, right, bottom = box
    draw.rounded_rectangle([left, top, right, bottom], radius=12, fill=CARD_BG, outline=CARD_EDGE)

    name = _plain(fish.name)
    if len(name) > 6:
        name = f"{name[:6]}…"
    draw.text(
        ((left + right) // 2, top + 40),
        name,
        font=core_font(20),
        fill=INK,
        anchor="mm",
    )

    # MiSans 没有彩色 emoji 字形：用 ★ 而不是 ⭐
    stars = "★" * len(rarity_of(fish.rarity).stars)
    draw.text(
        ((left + right) // 2, top + 76),
        stars,
        font=core_font(15),
        fill=STAR_FG,
        anchor="mm",
    )

    draw.text(
        ((left + right) // 2, top + 112),
        f"×{count}" if count > 1 else "已收集",
        font=core_font(15),
        fill=MUTED,
        anchor="mm",
    )


def _render(
    water_name: str,
    entries: Sequence[Tuple[Fish, bool, int]],
    owned: int,
    total: int,
) -> Image.Image:
    rows = (len(entries) + COLUMNS - 1) // COLUMNS
    grid_h = rows * CELL + max(0, rows - 1) * GAP
    height = BANNER_H + PAD * 2 + grid_h + 28

    canvas = _paper_bg((W, height))
    draw = ImageDraw.Draw(canvas)

    draw.rounded_rectangle(
        [PAD, PAD, W - PAD, height - PAD],
        radius=RADIUS,
        fill=CARD_BG,
        outline=CARD_EDGE,
    )

    band = _band((W - PAD * 2, BANNER_H))
    mask = Image.new("L", band.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        [0, 0, band.width - 1, BANNER_H * 2], radius=RADIUS, fill=255
    )
    band.putalpha(mask)
    canvas.alpha_composite(band, (PAD, PAD))

    draw = ImageDraw.Draw(canvas)
    draw.text((PAD + 26, PAD + 16), "FUNUID 图鉴", font=core_font(13), fill=(201, 185, 143))
    draw.text((PAD + 26, PAD + 36), _plain(water_name) or "图鉴", font=core_font(30), fill=(253, 250, 243))
    draw.text(
        (PAD + 26, PAD + 70),
        f"收集 {owned} / {total}",
        font=core_font(16),
        fill=(207, 216, 207),
    )

    grid_top = PAD + BANNER_H + 16
    usable = W - PAD * 2 - 24
    cell_w = (usable - (COLUMNS - 1) * GAP) // COLUMNS

    for index, (fish, unlocked, count) in enumerate(entries):
        row, col = divmod(index, COLUMNS)
        left = PAD + 12 + col * (cell_w + GAP)
        top = grid_top + row * (CELL + GAP)
        box = (left, top, left + cell_w, top + CELL)

        if unlocked:
            _draw_unlocked(draw, box, fish, count)
        else:
            _draw_silhouette(draw, box, _is_item(fish))

    return canvas.convert("RGB")


async def dex_card(
    water_name: str,
    entries: Sequence[Tuple[Fish, bool, int]],
    owned: int,
    total: int,
) -> bytes:
    canvas = await asyncio.to_thread(_render, water_name, entries, owned, total)
    return await convert_img(canvas)
