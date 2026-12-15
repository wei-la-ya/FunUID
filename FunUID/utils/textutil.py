import re

_EMOJI_RE = re.compile('[🀀-\U0001faff⬀-⯿🇦-🇿️\u200d⃣©®™ℹ↔-↙↩↪⌚⌛⌨⏏⏩-⏺Ⓜ▪▫▶◀◻-◾⤴⤵〰〽㊗㊙]')
_KEEP_SYMBOLS = set('★☆✓✔✗✘✚✱✳✴✵✶✷✸✹')
_PICTO_LOW, _PICTO_HIGH = (9728, 10175)

def strip_emoji(text: object) -> str:
    raw = '' if text is None else str(text)
    raw = _EMOJI_RE.sub('', raw)
    raw = ''.join((char for char in raw if not (_PICTO_LOW <= ord(char) <= _PICTO_HIGH and char not in _KEEP_SYMBOLS)))
    return re.sub('\\s{2,}', ' ', raw).strip()
