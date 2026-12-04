"""富文本绘制：让 PIL 也能画出彩色 emoji。

``core_font``（思源黑体）没有 emoji 字形，直接画就是豆腐块。Windows 自带
``seguiemj.ttf``（Segoe UI Emoji），Pillow 支持用 ``embedded_color=True`` 画彩色字形，
所以这里按「emoji 片段 / 普通片段」切开、分别用两套字体绘制，x 坐标累加。

找不到 emoji 字体（比如 Linux 精简镜像）时返回 ``None``，调用方回退到「删掉 emoji」。
"""

import re
from typing import List, Tuple, Optional

from PIL import ImageDraw, ImageFont

# 按平台给候选路径：逐个尝试，全找不到就回落「删掉 emoji」。
# Linux 精简镜像 / macOS bitmap 字体字号受限时仍可能加载失败，降级逻辑不变。
_EMOJI_PATHS = (
    "C:/Windows/Fonts/seguiemj.ttf",
    "/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf",
    "/usr/share/fonts/noto/NotoColorEmoji.ttf",
    "/usr/share/fonts/google-noto-emoji/NotoColorEmoji.ttf",
    "/System/Library/Fonts/Apple Color Emoji.ttc",
)

# 单个 emoji 字符（与 textutil 的删除范围相反：这里是要"画出来"的）
_EMOJI_CHAR = re.compile(
    "["
    "\U0001f000-\U0001faff"
    "\U00002b00-\U00002bff"
    "\U0001f1e6-\U0001f1ff"
    "\u2600-\u27bf"
    "\u2194-\u2199\u21a9\u21aa"
    "\u231a\u231b\u2328\u23cf\u23e9-\u23fa"
    "\u24c2\u25aa\u25ab\u25b6\u25c0\u25fb-\u25fe"
    "\u2934\u2935\u3030\u303d\u3297\u3299"
    "]"
)

_FONT_CACHE: dict = {}
_AVAILABLE: Optional[bool] = None


def emoji_font(size: int) -> Optional[ImageFont.FreeTypeFont]:
    """按字号取 emoji 字体；系统没有就返回 None。"""
    global _AVAILABLE
    if _AVAILABLE is False:
        return None
    cached = _FONT_CACHE.get(size)
    if cached is not None:
        return cached
    font: Optional[ImageFont.FreeTypeFont] = None
    for path in _EMOJI_PATHS:
        try:
            font = ImageFont.truetype(path, size)
            break
        except Exception:  # noqa: BLE001 - 字体缺失是正常情况，试下一个候选
            continue
    if font is None:
        _AVAILABLE = False
        return None
    _AVAILABLE = True
    _FONT_CACHE[size] = font
    return font


def is_emoji(char: str) -> bool:
    return bool(_EMOJI_CHAR.match(char))


def split_runs(text: str) -> List[Tuple[str, bool]]:
    """切成 ``[(片段, 是否 emoji)]``，相邻同类字符合并。"""
    runs: List[Tuple[str, bool]] = []
    for char in str(text):
        flag = is_emoji(char)
        if runs and runs[-1][1] == flag:
            runs[-1] = (runs[-1][0] + char, flag)
        else:
            runs.append((char, flag))
    return runs


def rich_width(draw: ImageDraw.ImageDraw, text: str, font, size: int) -> int:
    """整段宽度（emoji 按 emoji 字体的实际宽度算）。"""
    total = 0.0
    for run, flag in split_runs(text):
        use = emoji_font(size) if flag else None
        total += draw.textlength(run, font=use or font)
    return int(total)


def draw_rich(
    draw: ImageDraw.ImageDraw,
    xy: Tuple[int, int],
    text: str,
    font,
    size: int,
    fill,
) -> int:
    """画一段富文本，返回结束时的 x 坐标。"""
    x, y = xy
    for run, flag in split_runs(text):
        use = emoji_font(size) if flag else None
        if use is not None:
            draw.text((x, y), run, font=use, embedded_color=True)
        else:
            draw.text((x, y), run, font=font, fill=fill)
        x += int(draw.textlength(run, font=use or font))
    return x


def wrap_rich(
    draw: ImageDraw.ImageDraw, text: str, font, size: int, max_width: int
) -> List[str]:
    """按像素宽度折行（emoji 计宽），返回每行文本。

    增量计宽：只重算「最后一个 run」的宽度，前面 run 的宽度累加缓存，
    避免每加一个字符就对整行候选重跑 ``rich_width``（O(n²)）。
    折行判定与整段重算完全一致（同样是各 run 宽度求和后取整比较）。
    """
    lines: List[str] = []
    current = ""
    committed = 0.0  # 当前行里除最后一个 run 外的宽度和
    tail = ""        # 当前行最后一个 run（同类字符合并）
    tail_flag = False
    tail_w = 0.0

    for char in str(text).replace("\r", " "):
        if char == "\n":
            lines.append(current)
            current, tail, tail_flag, tail_w, committed = "", "", False, 0.0, 0.0
            continue
        flag = is_emoji(char)
        use = emoji_font(size) if flag else None
        if current and flag == tail_flag:
            # 并入最后一个 run：只重算这一个 run 的宽度
            merged = tail + char
            merged_w = draw.textlength(merged, font=use or font)
            if int(committed + merged_w) > max_width:
                lines.append(current)
                char_w = draw.textlength(char, font=use or font)
                current, tail, tail_flag, tail_w, committed = char, char, flag, char_w, 0.0
            else:
                current, tail, tail_w = current + char, merged, merged_w
        elif current:
            # 开一个新 run：整行宽度 = 已缓存宽度和 + 新字符宽度
            char_w = draw.textlength(char, font=use or font)
            if int(committed + tail_w + char_w) > max_width:
                lines.append(current)
                current, tail, tail_flag, tail_w, committed = char, char, flag, char_w, 0.0
            else:
                current = current + char
                committed += tail_w
                tail, tail_flag, tail_w = char, flag, char_w
        else:
            char_w = draw.textlength(char, font=use or font)
            current, tail, tail_flag, tail_w, committed = char, char, flag, char_w, 0.0

    if current or not lines:
        lines.append(current)
    return [line for line in lines if line] or [""]


def clip_rich(
    draw: ImageDraw.ImageDraw, text: str, font, size: int, max_width: int
) -> str:
    """按宽度截断并补省略号（名字太长时用）。"""
    if rich_width(draw, text, font, size) <= max_width:
        return text
    out = text
    while out and rich_width(draw, out + "…", font, size) > max_width:
        out = out[:-1]
    return f"{out}…" if out else "…"
