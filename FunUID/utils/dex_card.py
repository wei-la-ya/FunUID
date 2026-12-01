"""钓鱼图鉴卡：按**稀有度分段**出图，未解锁只有黑色剪影。

为什么分段：图鉴 1300+ 条，全塞一张图又长又密。现在按
**普通 → 稀有 → 史诗 → 传说 → 珍品** 分成五段，每段一行标题 + 若干格子
（8 列小格，图标 + 名字），既能一眼看出"我这一档还差多少"，也不会把消息拉成面条。

图来自 ``utils/sprites``（离线生成的像素 sprite）；变体鱼用本体图程序化换色，
所以 1300+ 条每条都有自己的图，未解锁就是同一张图的纯黑剪影。

配色沿用 ``rank_card``：米色纸底 + 深青横幅 + 米白卡。
"""

import asyncio
from typing import List, Optional, Sequence, Tuple

from PIL import Image, ImageDraw

from gsuid_core.models import Message
from gsuid_core.utils.fonts.fonts import core_font
from gsuid_core.utils.image.convert import convert_img

from ..utils.data import Fish, rarity_of
from ..utils.sprites import icon as sprite_icon
from ..utils.rank_card import CARD_BG, CARD_EDGE, INK, MUTED, _band, _paper_bg, _plain

W = 940
PAD = 26
BANNER_H = 96
RADIUS = 20

COLS = 8
CELL_W = 101
CELL_H = 96
GAP = 8
ICON = 48
ICON_TOP = 6

SECTION_HEAD = 34
SILHOUETTE = (26, 24, 22)
STAR_FG = (176, 132, 58)

# 段序：从最常见到最稀有
RARITY_ORDER: Sequence[str] = ("common", "rare", "epic", "legend", "treasure")


class DexDelivery:
    """图鉴图 + 图下面那行说明。"""

    def __init__(self, image: bytes, messages: List[Message]) -> None:
        self.image = image
        self.messages = messages


Entry = Tuple[Fish, bool, int]


def _paste_icon(
    canvas: Image.Image,
    box: Tuple[int, int, int, int],
    fish: Fish,
    locked: bool,
) -> bool:
    """贴 sprite；没有图返回 False，让调用方画个占位。"""
    image: Optional[Image.Image] = sprite_icon(fish.id, size=ICON, locked=locked)
    if image is None:
        return False
    left, top, right, bottom = box
    canvas.alpha_composite(image, ((left + right) // 2 - ICON // 2, top + ICON_TOP))
    return True


def _draw_cell(
    canvas: Image.Image,
    draw: ImageDraw.ImageDraw,
    box: Tuple[int, int, int, int],
    fish: Fish,
    unlocked: bool,
    count: int,
) -> None:
    left, top, right, bottom = box
    center_x = (left + right) // 2

    if unlocked:
        draw.rounded_rectangle(list(box), radius=10, fill=CARD_BG, outline=CARD_EDGE)
        shown = _paste_icon(canvas, box, fish, locked=False)
        name = _plain(fish.name)
        draw.text(
            (center_x, top + 74),
            name if len(name) <= 5 else name[:5],
            font=core_font(13),
            fill=INK,
            anchor="mm",
        )
        if count > 1:
            draw.text(
                (center_x, top + 88), f"×{count}", font=core_font(11), fill=MUTED, anchor="mm"
            )
        if not shown:  # 没图就画个点占位
            draw.text((center_x, top + 30), "·", font=core_font(20), fill=MUTED, anchor="mm")
        return

    # 未解锁：浅底 + 纯黑剪影，不写名字
    draw.rounded_rectangle(
        list(box), radius=10, fill=(246, 242, 233), outline=(233, 226, 213)
    )
    if not _paste_icon(canvas, box, fish, locked=True):
        draw.ellipse([center_x - 16, top + 16, center_x + 16, top + 46], fill=SILHOUETTE)


def _render(
    title: str,
    subtitle: str,
    groups: Sequence[Tuple[str, Sequence[Entry]]],
) -> Image.Image:
    heights = []
    for _label, entries in groups:
        rows = (len(entries) + COLS - 1) // COLS
        heights.append(SECTION_HEAD + rows * CELL_H + max(0, rows - 1) * GAP)
    grid_h = sum(heights) + max(0, len(groups) - 1) * 14
    height = BANNER_H + PAD * 2 + grid_h + 24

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
    draw.text((PAD + 26, PAD + 16), "FUNUID 图鉴", font=core_font(13), fill=(201, 185, 143))
    draw.text((PAD + 26, PAD + 36), _plain(title), font=core_font(30), fill=(253, 250, 243))
    draw.text((PAD + 26, PAD + 70), _plain(subtitle), font=core_font(16), fill=(207, 216, 207))

    top = PAD + BANNER_H + 14
    for index, (label, entries) in enumerate(groups):
        owned = sum(1 for _fish, unlocked, _c in entries if unlocked)
        draw.text(
            (PAD + 24, top + 12),
            _plain(label),
            font=core_font(17),
            fill=INK,
            anchor="lm",
        )
        draw.text(
            (W - PAD - 24, top + 12),
            f"{owned} / {len(entries)}",
            font=core_font(15),
            fill=MUTED,
            anchor="rm",
        )
        draw.line(
            [PAD + 24, top + 28, W - PAD - 24, top + 28], fill=(233, 226, 213), width=1
        )

        start = top + SECTION_HEAD
        for i, (fish, unlocked, count) in enumerate(entries):
            row, col = divmod(i, COLS)
            left = PAD + 12 + col * (CELL_W + GAP)
            cell_top = start + row * (CELL_H + GAP)
            _draw_cell(
                canvas,
                draw,
                (left, cell_top, left + CELL_W, cell_top + CELL_H),
                fish,
                unlocked,
                count,
            )
        top += heights[index] + 14

    return canvas.convert("RGB")


async def dex_card(
    title: str,
    subtitle: str,
    groups: Sequence[Tuple[str, Sequence[Entry]]],
) -> bytes:
    """出图。``groups`` 是 ``[(段标题, [(鱼, 已解锁, 数量)])]``。"""
    canvas = await asyncio.to_thread(_render, title, subtitle, groups)
    return await convert_img(canvas)


def group_by_rarity(entries: Sequence[Entry]) -> List[Tuple[str, List[Entry]]]:
    """把一组图鉴条目按稀有度分段（段序：普通→珍品，空段丢掉）。"""
    buckets: dict = {key: [] for key in RARITY_ORDER}
    for entry in entries:
        buckets.setdefault(entry[0].rarity, []).append(entry)
    out: List[Tuple[str, List[Entry]]] = []
    for key in RARITY_ORDER:
        items = buckets.get(key) or []
        if not items:
            continue
        rarity = rarity_of(key)
        out.append((f"{rarity.stars} {rarity.label}", items))
    return out
