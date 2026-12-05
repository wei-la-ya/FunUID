"""每日一题卡片：与排行榜同一套视觉语言（浅蓝白纸底 + 深青横幅 + 白卡片）。

代码区用随包等宽字体 DejaVuSansMono（保证缩进/列对齐），语法高亮走
**单遍 token 化**直接画彩色文本——不经过 HTML，不存在原版「顺序正则二次
匹配撕坏 span 标签、把 class="num">1 漏进代码区」的缺陷。
"""

import re
from io import BytesIO
from typing import List, Tuple
from pathlib import Path
from functools import lru_cache

from PIL import Image, ImageDraw

from gsuid_core.utils.fonts.fonts import core_font

from .codequiz import Question
from .rank_card import (
    INK,
    MUTED,
    CARD_BG,
    CARD_EDGE,
    ACCENT_BAR,
    _band,
    _plain,
    _paper_bg,
)

W = 960
PAD = 26
GAP = 18
RADIUS = 14
MONO_PATH = Path(__file__).resolve().parents[1] / "resources" / "fonts" / "DejaVuSansMono.ttf"

# 浅底语法配色（对比度足够）
C_KW = (124, 58, 237)
C_STR = (180, 83, 9)
C_NUM = (21, 128, 61)
C_CM = (107, 114, 128)
C_FN = (161, 98, 7)
CODE_BG = (246, 248, 252)
CODE_EDGE = (226, 232, 242)
OK_FILL = (232, 244, 236)
OK_EDGE = (134, 200, 160)
OK_INK = (22, 128, 61)
BAD_FILL = (248, 235, 235)
BAD_EDGE = (220, 150, 150)
BAD_INK = (185, 28, 28)
HINT_FILL = (253, 246, 227)
HINT_EDGE = (230, 200, 120)
HINT_INK = (146, 100, 10)

_JS_KW = (
    "const", "let", "var", "function", "return", "if", "else", "for", "while", "class", "new",
    "this", "typeof", "instanceof", "console", "log", "async", "await", "import", "export",
    "default", "from", "true", "false", "null", "undefined", "try", "catch", "throw", "delete",
    "switch", "case", "break", "continue", "extends", "super", "static", "get", "set", "of", "in", "void",
)
_PY_KW = (
    "def", "class", "return", "if", "elif", "else", "for", "while", "in", "not", "and", "or",
    "True", "False", "None", "import", "from", "as", "try", "except", "finally", "with", "lambda",
    "yield", "pass", "raise", "assert", "del", "global", "nonlocal", "print", "len", "range",
    "list", "dict", "set", "tuple", "str", "int", "float", "bool", "map", "filter", "zip",
    "enumerate", "isinstance", "sum", "max", "min", "sorted",
)


@lru_cache(maxsize=16)
def _mono(size: int):
    from PIL import ImageFont

    return ImageFont.truetype(str(MONO_PATH), size)


def _kw_pattern(lang: str) -> str:
    kws = _JS_KW if lang == "js" else _PY_KW
    return "|".join(sorted((re.escape(k) for k in kws), key=len, reverse=True))


def _spans(line: str, lang: str) -> List[Tuple[str, Tuple[int, int, int]]]:
    """单遍切词：注释/字符串/数字/关键字/函数名，其余默认色。不二次处理。"""
    comment = r"//.*$" if lang == "js" else r"#.*$"
    pattern = re.compile(
        rf"(?P<cm>{comment})"
        r"|(?P<str>\"\"\"[\s\S]*?\"\"\"|'''[\s\S]*?'''|\"(?:[^\"\\]|\\.)*\"|'(?:[^'\\]|\\.)*'|`(?:[^`\\]|\\.)*`)"
        r"|(?P<num>\b\d+(?:\.\d+)?\b)"
        rf"|(?P<kw>\b(?:{_kw_pattern(lang)})\b)"
        r"|(?P<fn>[A-Za-z_$][A-Za-z0-9_$]*(?=\s*\())"
    )
    colors = {"cm": C_CM, "str": C_STR, "num": C_NUM, "kw": C_KW, "fn": C_FN}
    out: List[Tuple[str, Tuple[int, int, int]]] = []
    pos = 0
    for m in pattern.finditer(line):
        if m.start() > pos:
            out.append((line[pos:m.start()], INK))
        out.append((m.group(0), colors[m.lastgroup]))
        pos = m.end()
    if pos < len(line):
        out.append((line[pos:], INK))
    return out or [("", INK)]


def _wrap_mono(text: str, font, max_width: int) -> List[str]:
    """等宽文本换行：续行与首行同 x（悬挂缩进），保列对齐。"""
    probe = ImageDraw.Draw(Image.new("RGB", (8, 8)))
    out: List[str] = []
    for raw in text.split("\n"):
        cur = ""
        for ch in raw:
            if probe.textlength(cur + ch, font=font) > max_width and cur:
                out.append(cur)
                cur = ch
            else:
                cur += ch
        out.append(cur)
    return out


def _code_size(lines: List[str], max_width: int) -> int:
    for size in (20, 19, 18, 17, 16, 15, 14):
        font = _mono(size)
        probe = ImageDraw.Draw(Image.new("RGB", (8, 8)))
        if max(probe.textlength(ln, font=font) for ln in lines) <= max_width:
            return size
    return 14


def _card(draw: ImageDraw.ImageDraw, box: Tuple[int, int, int, int], fill=CARD_BG, edge=CARD_EDGE) -> None:
    draw.rounded_rectangle(box, radius=RADIUS, fill=fill, outline=edge, width=1)


def _header(canvas: Image.Image, draw: ImageDraw.ImageDraw, y: int, title: str, badge: str) -> int:
    h = 74
    band = _band((W - 2 * PAD, h))
    mask = Image.new("L", band.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, band.size[0], band.size[1]), radius=RADIUS, fill=255)
    canvas.paste(band, (PAD, y), mask)
    draw.text((PAD + 22, y + 24), _plain(title), font=core_font(22), fill=(253, 250, 243))
    bf = core_font(14)
    bw = draw.textlength(badge, font=bf)
    bx = W - PAD - 22 - bw - 24
    draw.rounded_rectangle((bx, y + 22, bx + bw + 24, y + 52), radius=15, fill=(253, 250, 243))
    draw.text((bx + 12, y + 28), badge, font=bf, fill=(32, 48, 58))
    return y + h + GAP


def _code_card(draw: ImageDraw.ImageDraw, y: int, code: str, lang: str) -> int:
    lines = code.split("\n")
    inner_w = W - 2 * PAD - 44
    size = _code_size(lines, inner_w - 24)
    font = _mono(size)
    line_h = size + 10
    body_h = len(lines) * line_h + 28
    h = 46 + body_h + 18
    _card(draw, (PAD, y, W - PAD, y + h))
    draw.text((PAD + 22, y + 13), "代码", font=core_font(18), fill=INK)
    badge = "JavaScript" if lang == "js" else "Python"
    bf = core_font(15)
    bw = draw.textlength(badge, font=bf)
    draw.rounded_rectangle((W - PAD - 22 - bw - 20, y + 12, W - PAD - 22, y + 38), radius=13, fill=ACCENT_BAR)
    draw.text((W - PAD - 22 - bw - 10, y + 17), badge, font=bf, fill=(255, 255, 255))
    cx, cy = PAD + 22, y + 46
    _card(draw, (cx, cy, W - PAD - 22, cy + body_h), fill=CODE_BG, edge=CODE_EDGE)
    draw.rectangle((cx, cy + 6, cx + 3, cy + body_h - 6), fill=ACCENT_BAR)
    ty = cy + 14
    for ln in lines:
        x = cx + 18
        for text, color in _spans(ln, lang):
            if text:
                draw.text((x, ty), text, font=font, fill=color)
                x += draw.textlength(text, font=font)
        ty += line_h
    return y + h + GAP


def _options_card(draw: ImageDraw.ImageDraw, y: int, q: Question, user_ans: str = "", correct: bool = False) -> int:
    font = _mono(18)
    line_h = 28
    rows: List[int] = []
    for opt in q.options:
        n = max(1, len(_wrap_mono(opt.text, font, W - 2 * PAD - 124)))
        rows.append(max(52, n * line_h + 22))
    h = 46 + sum(rows) + 12 * (len(rows) - 1) + 18
    _card(draw, (PAD, y, W - PAD, y + h))
    draw.text((PAD + 22, y + 13), "选项", font=core_font(18), fill=INK)
    oy = y + 46
    for opt, rh in zip(q.options, rows):
        fill, edge, tag_fill = CARD_BG, CARD_EDGE, ACCENT_BAR
        if user_ans:
            if opt.tag == q.answer:
                fill, edge, tag_fill = OK_FILL, OK_EDGE, OK_INK
            elif opt.tag == user_ans and not correct:
                fill, edge, tag_fill = BAD_FILL, BAD_EDGE, BAD_INK
        _card(draw, (PAD + 22, oy, W - PAD - 22, oy + rh), fill=fill, edge=edge)
        draw.rounded_rectangle(
            (PAD + 34, oy + (rh - 32) // 2, PAD + 66, oy + (rh - 32) // 2 + 32),
            radius=9, fill=tag_fill,
        )
        tf = core_font(18)
        tw = draw.textlength(opt.tag, font=tf)
        draw.text((PAD + 50 - tw / 2, oy + (rh - 32) // 2 + 6), opt.tag, font=tf, fill=(255, 255, 255))
        wrapped = _wrap_mono(opt.text, font, W - 2 * PAD - 124)
        ty = oy + (rh - len(wrapped) * line_h) // 2
        for ln in wrapped:
            draw.text((PAD + 80, ty), ln, font=font, fill=INK)
            ty += line_h
        oy += rh + 12
    return y + h + GAP


def _wrap(text: str, font, max_width: int) -> List[str]:
    probe = ImageDraw.Draw(Image.new("RGB", (8, 8)))
    lines: List[str] = []
    for raw in text.split("\n"):
        cur = ""
        for ch in raw:
            if probe.textlength(cur + ch, font=font) > max_width and cur:
                lines.append(cur)
                cur = ch
            else:
                cur += ch
        lines.append(cur)
    return lines


def _explain_card(draw: ImageDraw.ImageDraw, y: int, text: str) -> int:
    font = core_font(18)
    lines = _wrap(_plain(text), font, W - 2 * PAD - 44)
    h = 50 + len(lines) * 30 + 18
    _card(draw, (PAD, y, W - PAD, y + h))
    draw.text((PAD + 22, y + 14), "解析", font=core_font(18), fill=INK)
    ty = y + 50
    for ln in lines:
        draw.text((PAD + 22, ty), ln, font=font, fill=INK)
        ty += 30
    return y + h + GAP


def _footer(draw: ImageDraw.ImageDraw, y: int, lang: str) -> int:
    name = "JavaScript每日一题" if lang == "js" else "Python每日一题"
    text = f"每日一题 · {name}"
    font = core_font(14)
    tw = draw.textlength(text, font=font)
    draw.text(((W - tw) / 2, y), text, font=font, fill=MUTED)
    return y + 30


def _to_bytes(canvas: Image.Image) -> bytes:
    buf = BytesIO()
    canvas.convert("RGB").save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def render_question(q: Question, timeout_s: int) -> bytes:
    hint = f"发 #答A / #答B / #答C / #答D 选择答案（限时 {timeout_s} 秒）"
    hf = core_font(17)
    hint_lines = _wrap(hint, hf, W - 2 * PAD - 44)
    hint_h = 22 + len(hint_lines) * 28 + 16
    total = PAD + 74 + GAP + 400 + 400 + hint_h + GAP + 30 + PAD  # 上限画布，最后裁
    canvas = _paper_bg((W, total))
    draw = ImageDraw.Draw(canvas)
    y = PAD
    y = _header(canvas, draw, y, q.title, "JavaScript" if q.lang == "js" else "Python")
    y = _code_card(draw, y, q.code, q.lang)
    y = _options_card(draw, y, q)
    _card(draw, (PAD, y, W - PAD, y + hint_h), fill=HINT_FILL, edge=HINT_EDGE)
    ty = y + 16
    for ln in hint_lines:
        tw = draw.textlength(ln, font=hf)
        draw.text(((W - tw) / 2, ty), ln, font=hf, fill=HINT_INK)
        ty += 28
    y += hint_h + GAP
    y = _footer(draw, y, q.lang)
    return _to_bytes(canvas.crop((0, 0, W, y + PAD)))


def render_result(q: Question, user_ans: str, correct: bool) -> bytes:
    total = 2400
    canvas = _paper_bg((W, total))
    draw = ImageDraw.Draw(canvas)
    y = PAD
    head_h = 92
    fill, edge, ink = (OK_FILL, OK_EDGE, OK_INK) if correct else (BAD_FILL, BAD_EDGE, BAD_INK)
    _card(draw, (PAD, y, W - PAD, y + head_h), fill=fill, edge=edge)
    cx, cy = PAD + 46, y + head_h // 2
    draw.ellipse((cx - 26, cy - 26, cx + 26, cy + 26), fill=ink)
    if correct:
        draw.line([(cx - 12, cy), (cx - 3, cy + 10), (cx + 14, cy - 10)], fill=(255, 255, 255), width=5)
    else:
        draw.line([(cx - 10, cy - 10), (cx + 10, cy + 10)], fill=(255, 255, 255), width=5)
        draw.line([(cx - 10, cy + 10), (cx + 10, cy - 10)], fill=(255, 255, 255), width=5)
    draw.text((PAD + 92, y + 18), "回答正确" if correct else "回答错误", font=core_font(28), fill=ink)
    name = "JavaScript每日一题" if q.lang == "js" else "Python每日一题"
    draw.text((PAD + 92, y + 56), f"每日一题 · {name}", font=core_font(15), fill=MUTED)
    y += head_h + GAP
    y = _code_card(draw, y, q.code, q.lang)
    y = _options_card(draw, y, q, user_ans=user_ans, correct=correct)
    # 答案对比
    box_h = 108
    _card(draw, (PAD, y, W - PAD, y + box_h + 46))
    draw.text((PAD + 22, y + 13), "答案对比", font=core_font(18), fill=INK)
    bw = (W - 2 * PAD - 44 - 16) // 2
    for i, (label, value, good) in enumerate((("你的答案", user_ans, correct), ("正确答案", q.answer, True))):
        bx = PAD + 22 + i * (bw + 16)
        f, e, ic = (OK_FILL, OK_EDGE, OK_INK) if good else (BAD_FILL, BAD_EDGE, BAD_INK)
        _card(draw, (bx, y + 46, bx + bw, y + 46 + box_h), fill=f, edge=e)
        lf = core_font(15)
        lw = draw.textlength(label, font=lf)
        draw.text((bx + (bw - lw) / 2, y + 58), label, font=lf, fill=MUTED)
        vf = core_font(40)
        vw = draw.textlength(value, font=vf)
        draw.text((bx + (bw - vw) / 2, y + 82), value, font=vf, fill=ic)
    y += box_h + 46 + GAP
    y = _explain_card(draw, y, q.explanation)
    y = _footer(draw, y, q.lang)
    return _to_bytes(canvas.crop((0, 0, W, y + PAD)))
