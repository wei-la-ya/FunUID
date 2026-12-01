"""钓鱼图鉴卡：米色纸张底 + 深青横幅 + 网格。

格子里的图来自 ``utils/sprites.py``（离线用图像模型生成的像素 sprite）：

- **已解锁**：彩色 sprite
- **未解锁**：由同一张 sprite 算出的纯黑剪影（轮廓是真的，比手画椭圆像样）
- 没有 sprite 时退化成老样子：已解锁只写文字，未解锁画几何黑块

配色与 ``rank_card`` 同一套（取自同仓库 ``WorkBuddyGateway``）：

- 底：``#fbf8f1 → #f5efe2 → #efe6d5`` 米色渐变 + 每 34px 一条极淡横线
- 卡：``#fffdf7``，描边 ``#e4dac6``
- 横幅：``#20303a → #3d5a4c``，标题 ``#fdfaf3``
"""

import asyncio
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

from PIL import Image, ImageDraw

from gsuid_core.models import Message
from gsuid_core.utils.fonts.fonts import core_font
from gsuid_core.utils.image.convert import convert_img

from ..utils.data import Fish, rarity_of
from ..utils.sprites import icon as sprite_icon
from ..utils.sprites import variant_index
from ..utils.rank_card import CARD_BG, CARD_EDGE, INK, MUTED, _band, _paper_bg, _plain

W = 940
PAD = 26
BANNER_H = 96
RADIUS = 20
COLUMNS = 5
CELL = 176
GAP = 12
ICON = 86
ICON_TOP = 10

# 变体段：一行 8 个小格，只放图标 + 名字（不放星级），这样 9 个变体不会拖太长
VCOLS = 8
VCELL_W = 101
VCELL_H = 88
VICON = 46
VICON_TOP = 6
VGAP = 8

SILHOUETTE = (26, 24, 22)
STAR_FG = (176, 132, 58)


@dataclass
class DexDelivery:
    """图鉴图 + 图下面那行收集进度。"""

    image: bytes
    messages: List[Message]


def _is_item(fish: Fish) -> bool:
    return "-i" in fish.id


def _paste_icon(
    canvas: Image.Image,
    box: Tuple[int, int, int, int],
    fish: Fish,
    locked: bool,
    size: int = ICON,
    top_offset: int = ICON_TOP,
) -> bool:
    """把 sprite 贴到格子顶部；没有图就返回 False，让调用方走老画法。"""
    image: Optional[Image.Image] = sprite_icon(fish.id, size=size, locked=locked)
    if image is None:
        return False
    left, top, right, bottom = box
    x = (left + right) // 2 - size // 2
    canvas.alpha_composite(image, (x, top + top_offset))
    return True


def _draw_silhouette(draw: ImageDraw.ImageDraw, box: Tuple[int, int, int, int], item: bool) -> None:
    """没有 sprite 时的兜底：未解锁画纯黑轮廓，不写名字。"""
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
    with_icon: bool,
) -> None:
    """已解锁格子上的文字（背景块由调用方先画，免得盖住图标）。"""
    left, top, right, bottom = box

    name_y = top + (116 if with_icon else 40)
    star_y = top + (142 if with_icon else 76)
    count_y = top + (164 if with_icon else 112)

    name = _plain(fish.name)
    if len(name) > 6:
        name = f"{name[:6]}…"
    draw.text(
        ((left + right) // 2, name_y),
        name,
        font=core_font(20),
        fill=INK,
        anchor="mm",
    )

    # MiSans 没有彩色 emoji 字形：用 ★ 而不是 ⭐
    stars = "★" * len(rarity_of(fish.rarity).stars)
    draw.text(
        ((left + right) // 2, star_y),
        stars,
        font=core_font(15),
        fill=STAR_FG,
        anchor="mm",
    )

    draw.text(
        ((left + right) // 2, count_y),
        f"×{count}" if count > 1 else "已收集",
        font=core_font(15),
        fill=MUTED,
        anchor="mm",
    )


def _draw_variant(
    canvas: Image.Image,
    draw: ImageDraw.ImageDraw,
    box: Tuple[int, int, int, int],
    fish: Fish,
    unlocked: bool,
    count: int,
) -> None:
    """变体小格：图标 + 名字（星级省略，节省高度）。"""
    left, top, right, bottom = box
    if unlocked:
        draw.rounded_rectangle(
            list(box), radius=10, fill=CARD_BG, outline=CARD_EDGE
        )
        shown = _paste_icon(
            canvas, box, fish, locked=False, size=VICON, top_offset=VICON_TOP
        )
        name = _plain(fish.name)
        if len(name) > 5:
            name = name[:5]
        draw.text(
            ((left + right) // 2, top + 62),
            name,
            font=core_font(13),
            fill=INK,
            anchor="mm",
        )
        if count > 1:
            draw.text(
                ((left + right) // 2, top + 78),
                f"×{count}",
                font=core_font(11),
                fill=MUTED,
                anchor="mm",
            )
        if not shown:
            draw.text(
                ((left + right) // 2, top + 30),
                "·",
                font=core_font(20),
                fill=MUTED,
                anchor="mm",
            )
        return

    # 未解锁：小剪影，也铺一层浅卡片底，保证网格是齐的
    draw.rounded_rectangle(
        list(box), radius=10, fill=(246, 242, 233), outline=(233, 226, 213)
    )
    shown = _paste_icon(
        canvas, box, fish, locked=True, size=VICON, top_offset=VICON_TOP
    )
    if not shown:
        cx = (left + right) // 2
        draw.ellipse(
            [cx - 16, top + 14, cx + 16, top + 44], fill=SILHOUETTE
        )


def _render(
    water_name: str,
    entries: Sequence[Tuple[Fish, bool, int]],
    owned: int,
    total: int,
) -> Image.Image:
    # 本体（大格，带星级）+ 同族变体（小格）
    bases = [entry for entry in entries if variant_index(entry[0].id) is None]
    variants = [entry for entry in entries if variant_index(entry[0].id) is not None]

    base_rows = (len(bases) + COLUMNS - 1) // COLUMNS
    variant_rows = (len(variants) + VCOLS - 1) // VCOLS
    grid_h = base_rows * CELL + max(0, base_rows - 1) * GAP
    variant_h = variant_rows * VCELL_H + max(0, variant_rows - 1) * VGAP
    height = (
        BANNER_H
        + PAD * 2
        + grid_h
        + (variant_h + 52 if variants else 0)
        + 28
    )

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

    for index, (fish, unlocked, count) in enumerate(bases):
        row, col = divmod(index, COLUMNS)
        left = PAD + 12 + col * (cell_w + GAP)
        top = grid_top + row * (CELL + GAP)
        box = (left, top, left + cell_w, top + CELL)

        if unlocked:
            # 顺序很重要：先铺卡片底 → 再贴图标 → 最后写字
            draw.rounded_rectangle(
                list(box), radius=12, fill=CARD_BG, outline=CARD_EDGE
            )
            shown = _paste_icon(canvas, box, fish, locked=False)
            _draw_unlocked(draw, box, fish, count, with_icon=shown)
        else:
            shown = _paste_icon(canvas, box, fish, locked=True)
            if not shown:
                _draw_silhouette(draw, box, _is_item(fish))

    if variants:
        section_top = grid_top + grid_h + 20
        draw.text(
            (PAD + 24, section_top),
            "同族变体　" + "　".join(
                _plain(fish.name) for fish, _u, _c in bases[:1]
            ),
            font=core_font(15),
            fill=MUTED,
        )
        start = section_top + 26
        for index, (fish, unlocked, count) in enumerate(variants):
            row, col = divmod(index, VCOLS)
            left = PAD + 12 + col * (VCELL_W + VGAP)
            top = start + row * (VCELL_H + VGAP)
            _draw_variant(
                canvas, draw, (left, top, left + VCELL_W, top + VCELL_H),
                fish, unlocked, count,
            )

    return canvas.convert("RGB")


async def dex_card(
    water_name: str,
    entries: Sequence[Tuple[Fish, bool, int]],
    owned: int,
    total: int,
) -> bytes:
    canvas = await asyncio.to_thread(_render, water_name, entries, owned, total)
    return await convert_img(canvas)
