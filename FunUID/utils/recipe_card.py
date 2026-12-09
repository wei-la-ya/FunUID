"""菜谱卡片：把「吃什么」的做法画成图，风格对齐排行榜底图。

排版（自上而下）：

1. 顶部：竖条 + 菜名 + 分类/难度/热量/时间
2. 材料：一行行小字
3. 做法：编号 + 自动折行
4. 小贴士（有才画）
"""

import asyncio
from typing import List, Tuple, Sequence

from PIL import Image, ImageDraw, ImageFont

from gsuid_core.logger import logger
from gsuid_core.utils.fonts.fonts import core_font
from gsuid_core.utils.image.convert import convert_img

from .textutil import strip_emoji
from .rank_card import INK, MUTED, BG_TOP, CARD_BG, BG_BOTTOM, CARD_EDGE, ACCENT_BAR

W = 900
PAD = 28
CARD_RADIUS = 14
LINE_H = 30
SMALL_H = 26


def _wrap(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont,
    max_width: int,
) -> List[str]:
    """按像素宽度折行（逐字符，对中文友好）。"""
    lines: List[str] = []
    current = ""
    for char in str(text):
        if char == "\n":
            lines.append(current)
            current = ""
            continue
        candidate = current + char
        if draw.textlength(candidate, font=font) > max_width and current:
            lines.append(current)
            current = char
        else:
            current = candidate
    if current:
        lines.append(current)
    return lines or [""]


_EMOJI_HINT = "🍽️"


def _strip_emoji(text: str) -> str:
    """core_font 没有彩色 emoji 字形，表情会变豆腐块。

    统一走 ``textutil.strip_emoji``：BMP 段的 ☀⭐❤ 也清掉，★☆✓ 白名单保留。
    """
    return strip_emoji(text)


def _render(
    title: str,
    meta: str,
    ingredients: Sequence[str],
    steps: Sequence[str],
    tips: Sequence[str],
) -> Image.Image:
    title = _strip_emoji(title).strip() or "菜谱"
    meta = _strip_emoji(meta)
    title_font = core_font(34)
    meta_font = core_font(18)
    head_font = core_font(22)
    body_font = core_font(20)

    scratch = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    inner_w = W - PAD * 2 - 28

    # 步骤带编号，折行后悬挂缩进；「▍」开头的是小节头，不编号
    step_lines: List[str] = []
    indent = "　　"
    num = 0
    for step in steps:
        if step.startswith("▍"):
            step_lines.extend(_wrap(scratch, step[1:], body_font, inner_w))
            continue
        num += 1
        prefix = f"{num}. "
        prefix_w = int(scratch.textlength(prefix + "", font=body_font))
        wrapped = _wrap(scratch, step, body_font, inner_w - 12 - prefix_w)
        for pos, line in enumerate(wrapped):
            if pos == 0:
                step_lines.append(prefix + line)
            else:
                step_lines.append(indent + line)

    tip_lines: List[str] = []
    for tip in tips:
        tip_lines.extend(_wrap(scratch, f"· {_strip_emoji(tip)}", meta_font, inner_w))

    ing_lines: List[str] = []
    if ingredients:
        ing_lines = _wrap(scratch, "、".join(ingredients), body_font, inner_w)

    height = PAD + 52  # 标题区
    height += 60 + 16  # meta
    if ing_lines:
        height += 56 + len(ing_lines) * LINE_H + 16
    if step_lines:
        height += 56 + len(step_lines) * LINE_H + 16
    if tip_lines:
        height += 44 + len(tip_lines) * SMALL_H + 16
    height += PAD

    canvas = Image.new("RGB", (W, height), BG_TOP)
    draw = ImageDraw.Draw(canvas)
    for y in range(height):
        ratio = y / max(1, height - 1)
        draw.line(
            [(0, y), (W, y)],
            fill=tuple(
                int(BG_TOP[i] + (BG_BOTTOM[i] - BG_TOP[i]) * ratio) for i in range(3)
            ),
        )

    # 标题区
    draw.rounded_rectangle([PAD, PAD + 4, PAD + 7, PAD + 40], radius=3, fill=ACCENT_BAR)
    draw.text((PAD + 22, PAD), title, font=title_font, fill=INK)
    draw.text((PAD + 24, PAD + 46), meta, font=meta_font, fill=MUTED)

    y = PAD + 52 + 60 + 16

    def card(top: int, lines: int, line_h: int) -> None:
        draw.rounded_rectangle(
            [PAD, top, W - PAD, top + 44 + lines * line_h + 12],
            radius=CARD_RADIUS,
            fill=CARD_BG,
            outline=CARD_EDGE,
        )

    def section(name: str, top: int, rows: Sequence[str], line_h: int) -> int:
        card(top, len(rows), line_h)
        draw.text((PAD + 16, top + 12), name, font=head_font, fill=ACCENT_BAR)
        cursor = top + 46
        for row in rows:
            draw.text((PAD + 16, cursor), row, font=body_font if line_h == LINE_H else meta_font, fill=INK)
            cursor += line_h
        return top + 44 + len(rows) * line_h + 12 + 16

    if ing_lines:
        y = section("材料", y, ing_lines, LINE_H)
    if step_lines:
        y = section("做法", y, step_lines, LINE_H)
    if tip_lines:
        y = section("小贴士", y, tip_lines, SMALL_H)

    return canvas


async def recipe_card(
    title: str,
    meta: str,
    ingredients: Sequence[str],
    steps: Sequence[str],
    tips: Sequence[str] = (),
) -> bytes:
    """画一张菜谱卡，返回图片字节。"""
    logger.debug(f"[FunUID] 菜谱出图：{title}，步骤 {len(steps)} 条")
    canvas = await asyncio.to_thread(
        _render, title, meta, list(ingredients), list(steps), list(tips)
    )
    return await convert_img(canvas)


__all__: Tuple[str, ...] = ("recipe_card",)
