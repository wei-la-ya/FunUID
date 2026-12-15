import re
from typing import List, Tuple, Optional

from PIL import ImageDraw, ImageFont

_EMOJI_PATHS = ('C:/Windows/Fonts/seguiemj.ttf', '/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf',
    '/usr/share/fonts/noto/NotoColorEmoji.ttf', '/usr/share/fonts/google-noto-emoji/NotoColorEmoji.ttf',
    '/System/Library/Fonts/Apple Color Emoji.ttc')
_EMOJI_CHAR = re.compile('[🀀-\U0001faff⬀-⯿🇦-🇿☀-➿↔-↙↩↪⌚⌛⌨⏏⏩-⏺Ⓜ▪▫▶◀◻-◾⤴⤵〰〽㊗㊙]')
_FONT_CACHE: dict = {}
_AVAILABLE: Optional[bool] = None

def emoji_font(size: int) -> Optional[ImageFont.FreeTypeFont]:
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
        except Exception:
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
    runs: List[Tuple[str, bool]] = []
    for char in str(text):
        flag = is_emoji(char)
        if runs and runs[-1][1] == flag:
            runs[-1] = (runs[-1][0] + char, flag)
        else:
            runs.append((char, flag))
    return runs

def rich_width(draw: ImageDraw.ImageDraw, text: str, font, size: int) -> int:
    total = 0.0
    for run, flag in split_runs(text):
        use = emoji_font(size) if flag else None
        total += draw.textlength(run, font=use or font)
    return int(total)

def draw_rich(draw: ImageDraw.ImageDraw, xy: Tuple[int, int], text: str, font, size: int, fill) -> int:
    x, y = xy
    for run, flag in split_runs(text):
        use = emoji_font(size) if flag else None
        if use is not None:
            draw.text((x, y), run, font=use, embedded_color=True)
        else:
            draw.text((x, y), run, font=font, fill=fill)
        x += int(draw.textlength(run, font=use or font))
    return x

def wrap_rich(draw: ImageDraw.ImageDraw, text: str, font, size: int, max_width: int) -> List[str]:
    lines: List[str] = []
    current = ''
    committed = 0.0
    tail = ''
    tail_flag = False
    tail_w = 0.0
    for char in str(text).replace('\r', ' '):
        if char == '\n':
            lines.append(current)
            current, tail, tail_flag, tail_w, committed = ('', '', False, 0.0, 0.0)
            continue
        flag = is_emoji(char)
        use = emoji_font(size) if flag else None
        if current and flag == tail_flag:
            merged = tail + char
            merged_w = draw.textlength(merged, font=use or font)
            if int(committed + merged_w) > max_width:
                lines.append(current)
                char_w = draw.textlength(char, font=use or font)
                current, tail, tail_flag, tail_w, committed = (char, char, flag, char_w, 0.0)
            else:
                current, tail, tail_w = (current + char, merged, merged_w)
        elif current:
            char_w = draw.textlength(char, font=use or font)
            if int(committed + tail_w + char_w) > max_width:
                lines.append(current)
                current, tail, tail_flag, tail_w, committed = (char, char, flag, char_w, 0.0)
            else:
                current = current + char
                committed += tail_w
                tail, tail_flag, tail_w = (char, flag, char_w)
        else:
            char_w = draw.textlength(char, font=use or font)
            current, tail, tail_flag, tail_w, committed = (char, char, flag, char_w, 0.0)
    if current or not lines:
        lines.append(current)
    return [line for line in lines if line] or ['']

def clip_rich(draw: ImageDraw.ImageDraw, text: str, font, size: int, max_width: int) -> str:
    if rich_width(draw, text, font, size) <= max_width:
        return text
    out = text
    while out and rich_width(draw, out + '…', font, size) > max_width:
        out = out[:-1]
    return f'{out}…' if out else '…'
