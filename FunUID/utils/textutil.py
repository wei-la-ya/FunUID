"""文字清洗：把 PIL 画不出来的 emoji 去掉，避免图里出现豆腐块（□）。

``core_font`` 是思源黑体，没有彩色 emoji 字形。以前排行/评论图里只要有人名字带
🍣、昵称带 🐟，那块就变成一个方框 —— 比直接不显示更难看。

范围说明（**刻意不碰 ★☆**）：

- ``U+1F000–U+1FAFF``：emoji 主体（含 🐟🍣🎣 这类）、旗帜、麻将牌
- ``U+2B00–U+2BFF``：⬛⬜⭐⭕ 这类符号
- ``U+FE0F`` / ``U+200D``：变体选择符与零宽连接符（拼 emoji 用的）
- ``U+2600–U+26FF``：☀☁☕♨ 这类，但**保留 ★(2605) ☆(2606)**，稀有度星级要用

``U+2190–U+21FF``（→ ← ）与 ``U+2700–U+27BF``（✓ ✗ ✂）字体有字形，不动。
"""

import re
from typing import Any

_EMOJI_RE = re.compile(
    "["
    "\U0001f000-\U0001faff"      # emoji 主体、旗帜、麻将牌
    "\U00002b00-\U00002bff"      # ⬛⬜⭐⭕
    "\U0001f1e6-\U0001f1ff"      # 区域旗帜（单个码位）
    "\U0000fe0f\U0000200d\U000020e3"  # 变体选择符 / 零宽连接符 / keycap
    "\u00a9\u00ae\u2122\u2139"   # © ® ™ ℹ
    "\u2194-\u2199\u21a9\u21aa"  # ↔ ↕ ↩ ↪
    "\u231a\u231b\u2328\u23cf\u23e9-\u23fa"  # ⌚⌛⌨⏏⏩~⏺
    "\u24c2"
    "\u25aa\u25ab\u25b6\u25c0\u25fb-\u25fe"  # ▪▫▶◀◻~◾
    "\u2934\u2935"
    "\u3030\u303d\u3297\u3299"   # 〰〽㊗㊙
    "]"
)

# U+2600–27BF 这一段混杂了 emoji（☀⚡♥♨）和字体能画的符号（★☆✓），
# 所以整段删、只留白名单里的——比逐个列 emoji 稳妥（漏一个就一个豆腐块）。
_KEEP_SYMBOLS = set("★☆✓✔✗✘✚✱✳✴✵✶✷✸✹")
_PICTO_LOW, _PICTO_HIGH = 0x2600, 0x27BF


def strip_emoji(text: Any) -> str:
    """去掉 emoji（保留文字、数字、★☆✓ 与箭头）。"""
    raw = "" if text is None else str(text)
    raw = _EMOJI_RE.sub("", raw)
    raw = "".join(
        char
        for char in raw
        if not (
            _PICTO_LOW <= ord(char) <= _PICTO_HIGH and char not in _KEEP_SYMBOLS
        )
    )
    # 去掉清理后残留的多余空格
    return re.sub(r"\s{2,}", " ", raw).strip()
