"""FunUID 2048 棋盘出图：4×4 圆角方块，经典 2048 配色，顶部标题 + 当前分数。

渲染（PIL）放工作线程：``board_image`` 先 ``asyncio.to_thread(render_board, ...)``
再 ``convert_img``，与 gomoku / rank_card 同一套做法，不卡事件循环。
"""

import asyncio
from typing import List, Tuple

from PIL import Image, ImageDraw

from gsuid_core.utils.fonts.fonts import core_font
from gsuid_core.utils.image.convert import convert_img

from .rank_card import INK, MUTED, CARD_BG, CARD_EDGE, _paper_bg

SIZE = 4
CELL = 110
GAP = 12
PAD = 24
HEADER = 100
# 棋盘外框：4 个方块 + 5 条间隔（四周也留一条）
GRID = SIZE * CELL + (SIZE + 1) * GAP
W = PAD * 2 + GRID
H = HEADER + GRID + PAD
RADIUS = 18

# 棋盘底（经典 2048 的棕灰）
BOARD_BG = (187, 173, 160)

# 方块底色：2/4 浅色，越高越深；空位浅灰。参考经典 2048 配色。
TILE_COLORS = {
    0: (205, 193, 180),
    2: (238, 228, 218),
    4: (237, 224, 200),
    8: (242, 177, 121),
    16: (245, 149, 99),
    32: (246, 124, 95),
    64: (246, 94, 59),
    128: (237, 207, 114),
    256: (237, 204, 97),
    512: (237, 200, 80),
    1024: (237, 197, 63),
    2048: (237, 194, 46),
}
# 超过 2048 的方块统一深色底
SUPER_BG = (60, 58, 50)
DARK_TEXT = (119, 110, 101)
LIGHT_TEXT = (249, 246, 242)


def _tile_color(value: int) -> Tuple[int, int, int]:
    return TILE_COLORS.get(value, SUPER_BG)


def _text_color(value: int) -> Tuple[int, int, int]:
    return DARK_TEXT if value in (2, 4) else LIGHT_TEXT


def _num_size(digits: int) -> int:
    if digits <= 2:
        return 50
    if digits == 3:
        return 42
    if digits == 4:
        return 34
    return 28


def render_board(board: List[int], score: int) -> Image.Image:
    """画一盘 2048：标题 + 分数 + 4×4 圆角方块（同步，供工作线程调用）。"""
    canvas = _paper_bg((W, H))
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle([8, 8, W - 8, H - 8], radius=RADIUS, fill=CARD_BG, outline=CARD_EDGE)

    top = max(board) if board else 0
    draw.text((PAD + 6, PAD + 20), "2048", font=core_font(48), fill=INK, anchor="lm")
    draw.text((W - PAD - 6, PAD + 24), f"分数 {score}", font=core_font(26), fill=MUTED, anchor="rm")
    draw.text((W - PAD - 6, PAD + 60), f"最高 {top}", font=core_font(18), fill=MUTED, anchor="rm")

    bx, by = PAD, HEADER
    draw.rounded_rectangle([bx, by, bx + GRID, by + GRID], radius=14, fill=BOARD_BG)

    for index, value in enumerate(board):
        row, col = divmod(index, SIZE)
        x = bx + GAP + col * (CELL + GAP)
        y = by + GAP + row * (CELL + GAP)
        draw.rounded_rectangle([x, y, x + CELL, y + CELL], radius=12, fill=_tile_color(value))
        if value:
            text = str(value)
            draw.text(
                (x + CELL // 2, y + CELL // 2),
                text,
                font=core_font(_num_size(len(text))),
                fill=_text_color(value),
                anchor="mm",
            )
    return canvas


async def board_image(board: List[int], score: int) -> bytes:
    """棋盘图字节：渲染挪进工作线程，再转成发送用的图片格式。"""
    canvas = await asyncio.to_thread(render_board, board, score)
    return await convert_img(canvas)
