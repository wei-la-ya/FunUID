"""FunUID 扫雷棋盘出图（PIL）：N×N 方格 + 坐标轴 + 凸起/已翻/标旗/雷。

照 ``gomoku.board_image`` 的视觉语言（米色纸张底 + 白卡片），但扫雷格是**方格**
不是交叉点：

- 未翻：凸起灰底（上/左高光、下/右暗边）；
- 已翻：浅底，数字用经典配色（1 蓝 2 绿 3 红 …），0 不画字；
- 标旗：画三角旗（core_font 是 MiSans，没有 ⚑ 字形，画图形最稳）；
- 踩雷结算：揭示全部雷（画 ●），踩中的那颗红底；
- 最后一手在格子右上角点个红点（不挡数字）。

渲染放工作线程（``asyncio.to_thread``），编码走 ``convert_img``。
"""

import asyncio
from typing import Set, Dict, List

from PIL import Image, ImageDraw

from gsuid_core.utils.fonts.fonts import core_font
from gsuid_core.utils.image.convert import convert_img

from .rank_card import INK, MUTED, CARD_BG, CARD_EDGE, _paper_bg

# 格子状态（与 mine.py 共用；定义在这里避免 mine ↔ mine_card 循环导入）
HIDDEN, OPEN, FLAG = 0, 1, 2

COLS = "ABCDEFGHIJKLMNOP"

PAD = 30
LABEL = 42
CELL = 56
RADIUS = 18

# 经典扫雷数字配色（1~8）
NUM_COLORS = {
    1: (25, 84, 166),
    2: (34, 124, 54),
    3: (200, 40, 40),
    4: (24, 32, 110),
    5: (128, 32, 32),
    6: (24, 124, 124),
    7: (32, 34, 38),
    8: (120, 126, 134),
}

HIDDEN_FILL = (206, 212, 220)
HIDDEN_LIGHT = (234, 238, 244)
HIDDEN_DARK = (150, 158, 170)
OPEN_FILL = (244, 246, 249)
GRID_LINE = (214, 220, 228)
MINE_FILL = (32, 34, 38)
BOOM_FILL = (232, 120, 100)
LAST_MARK = (226, 98, 74)
FLAG_RED = (214, 60, 50)


def _flag(draw: ImageDraw.ImageDraw, cx: int, cy: int) -> None:
    """三角旗：旗杆 + 红三角 + 底座。"""
    pole = cx - 6
    draw.line([(pole, cy - 15), (pole, cy + 13)], fill=INK, width=3)
    draw.polygon([(pole, cy - 15), (pole + 17, cy - 8), (pole, cy - 1)], fill=FLAG_RED)
    draw.line([(cx - 12, cy + 13), (cx + 11, cy + 13)], fill=INK, width=3)


def _mine(draw: ImageDraw.ImageDraw, cx: int, cy: int) -> None:
    """雷：实心圆 + 四向引信 + 高光。"""
    radius = 13
    for dx, dy in ((0, -1), (0, 1), (-1, 0), (1, 0)):
        draw.line(
            [(cx + dx * radius, cy + dy * radius), (cx + dx * (radius + 6), cy + dy * (radius + 6))],
            fill=MINE_FILL,
            width=3,
        )
    draw.ellipse([cx - radius, cy - radius, cx + radius, cy + radius], fill=MINE_FILL)
    draw.ellipse([cx - 7, cy - 8, cx - 2, cy - 3], fill=(238, 240, 244))


def _render(
    size: int,
    board: List[int],
    mines: Set[int],
    numbers: Dict[int, int],
    last: int,
    reveal: bool,
) -> Image.Image:
    grid = size * CELL
    ox = PAD + LABEL
    oy = PAD + LABEL
    width = ox + grid + PAD
    height = oy + grid + PAD

    canvas = _paper_bg((width, height))
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle([8, 8, width - 8, height - 8], radius=RADIUS, fill=CARD_BG, outline=CARD_EDGE)

    axis_font = core_font(20)
    for step in range(size):
        draw.text(
            (ox + step * CELL + CELL // 2, PAD + LABEL // 2),
            COLS[step],
            font=axis_font,
            fill=MUTED,
            anchor="mm",
        )
        draw.text(
            (PAD + LABEL // 2, oy + step * CELL + CELL // 2),
            str(step + 1),
            font=axis_font,
            fill=MUTED,
            anchor="mm",
        )

    num_font = core_font(28)
    for index in range(size * size):
        row, col = divmod(index, size)
        x0 = ox + col * CELL
        y0 = oy + row * CELL
        x1 = x0 + CELL
        y1 = y0 + CELL
        cx = x0 + CELL // 2
        cy = y0 + CELL // 2
        state = board[index]
        # 踩雷结算：未翻 / 标旗的雷格也揭示出来
        show_mine = reveal and index in mines

        if state == OPEN or show_mine:
            fill = BOOM_FILL if (show_mine and index == last) else OPEN_FILL
            draw.rectangle([x0, y0, x1, y1], fill=fill, outline=GRID_LINE)
            if show_mine:
                _mine(draw, cx, cy)
            else:
                count = numbers.get(index, 0)
                if count > 0:
                    draw.text((cx, cy), str(count), font=num_font, fill=NUM_COLORS.get(count, INK), anchor="mm")
        else:
            draw.rectangle([x0, y0, x1, y1], fill=HIDDEN_FILL, outline=HIDDEN_DARK)
            draw.line([(x0 + 1, y0 + 1), (x1 - 1, y0 + 1)], fill=HIDDEN_LIGHT, width=2)
            draw.line([(x0 + 1, y0 + 1), (x0 + 1, y1 - 1)], fill=HIDDEN_LIGHT, width=2)
            if state == FLAG:
                _flag(draw, cx, cy)

        # 最后一手红点（右上角）；踩中的雷已用红底标记，不再叠点
        if index == last and not show_mine:
            draw.ellipse([x1 - 13, y0 + 4, x1 - 4, y0 + 13], fill=LAST_MARK)

    return canvas.convert("RGB")


async def board_image(
    size: int,
    board: List[int],
    mines: Set[int],
    numbers: Dict[int, int],
    last: int = -1,
    reveal: bool = False,
) -> bytes:
    """棋盘图：网格 + 坐标轴 + 格子状态；``reveal=True`` 时揭示全部雷（踩雷结算）。"""
    canvas = await asyncio.to_thread(_render, size, board, mines, numbers, last, reveal)
    return await convert_img(canvas)
