"""排行榜卡：米色纸张底 + 深青横幅，头像 + 名字 + 数值，两列排满 50 位。

配色取自同仓库的 ``WorkBuddyGateway``（同一套视觉语言）：

- 页面底：``#fbf8f1 → #f5efe2 → #efe6d5`` 米色渐变 + 每 34px 一条极淡横线
- 卡片：``#fffdf7``，描边 ``#e4dac6``
- 横幅：``#20303a → #2c4a4a → #3d5a4c`` 深青，标题 ``#fdfaf3``、小标 ``#c9b98f``
- 正文 ``#221f1a``，次要 ``#8a7f6d``，分隔虚线 ``#e6dcc8``

头像走 core 的 ``get_qq_avatar``（自带 HTTP 缓存），取不到就用首字圆片兜底。
"""

import asyncio
import base64
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

from PIL import Image, ImageDraw

from gsuid_core.models import Message
from gsuid_core.logger import logger
from gsuid_core.utils.fonts.fonts import core_font
from gsuid_core.utils.image.convert import convert_img
from gsuid_core.utils.image.image_tools import get_qq_avatar

from ..utils.profiles import profile_map

W = 940
PAD = 26
BANNER_H = 104
RADIUS = 20
COL_GAP = 18
ROW_H = 84
AVATAR = 58

# 米色纸张底（同 WorkBuddyGateway）
BG_TOP = (251, 248, 241)
BG_MID = (245, 239, 226)
BG_BOTTOM = (239, 230, 213)
CARD_BG = (255, 253, 247)
CARD_EDGE = (228, 218, 198)
INK = (34, 31, 26)
MUTED = (138, 127, 109)
DASH = (230, 220, 200)

BAND_LEFT = (32, 48, 58)
BAND_MID = (44, 74, 74)
BAND_RIGHT = (61, 90, 76)
BAND_TITLE = (253, 250, 243)
BAND_KICKER = (201, 185, 143)
BAND_SUB = (207, 216, 207)

VALUE_FG = (32, 48, 58)
MEDAL_FG = (160, 82, 45)

MEDALS = ("🥇", "🥈", "🥉")

# 前三名画成圆形徽章（core_font 是 MiSans，没有彩色 emoji 字形，
# 直接画 🥇 会得到豆腐块）
BADGE_COLORS = ((198, 158, 60), (150, 156, 164), (170, 116, 78))

# 榜单只展示前 N 位
RANK_LIMIT = 50

# 头像缓存：同一批榜单里一个人只拉一次
_AVATARS: dict[str, Optional[Image.Image]] = {}

_EMOJI_RANGES = (
    (0x1F000, 0x1FAFF),
    (0x1F300, 0x1F5FF),
    (0x2600, 0x27BF),
    (0x2B00, 0x2BFF),
    (0xFE0F, 0xFE0F),
    (0x200D, 0x200D),
)


def _plain(text: str) -> str:
    """剥掉 emoji 与 Markdown 记号：图里只留能画出来的字。"""
    cleaned = text.replace("**", "").replace("`", "").replace("__", "")
    return "".join(
        char
        for char in cleaned
        if not any(low <= ord(char) <= high for low, high in _EMOJI_RANGES)
    ).strip()


@dataclass
class RankRow:
    """榜单一行。"""

    user_id: str
    name: str
    value: int


@dataclass
class RankDelivery:
    """一张榜单图 + 图下面那句「你的排名」。"""

    image: Optional[bytes]
    messages: List[Message]


def my_rank_line(
    rank: int,
    value: int,
    unit: str = "分",
    *,
    with_di: bool = True,
    comma: bool = True,
) -> str:
    """图下面那句。

    - 积分榜：``你的排名：第12345名  ·  1,277分``
    - 功德榜：``你的排名: 123497名 · 1216437功德``（``with_di=False`` / ``comma=False``）
    """
    shown = f"{value:,}" if comma else str(value)
    if rank <= 0:
        if with_di:
            return f"> 你的排名：未上榜  ·  {shown}{unit}"
        return f"> 你的排名: 未上榜 · {shown}{unit}"
    if with_di:
        return f"> 你的排名：第{rank}名  ·  {shown}{unit}"
    return f"> 你的排名: {rank}名 · {shown}{unit}"


# ---------------- 头像 ----------------


async def _prepare(
    rows: Sequence[RankRow], bot_id: str
) -> Tuple[List[RankRow], dict[str, Optional[Image.Image]]]:
    """用预缓存的 URL / 昵称补齐，再按 URL 拉头像（并发 + 进程内缓存）。

    - 名字优先用 ``FunUserProfile`` 里最新的昵称（业务表里的是当时的快照，可能已改名）
    - 头像只按库里的 URL 拉；没有 URL 就画首字圆片，不再靠 QQ 号瞎猜
    """
    profiles = await profile_map(bot_id, [row.user_id for row in rows]) if bot_id else {}

    fixed: List[RankRow] = []
    urls: dict[str, str] = {}
    for row in rows:
        url, nickname = profiles.get(row.user_id, ("", ""))
        fixed.append(RankRow(row.user_id, nickname or row.name, row.value))
        if url:
            urls[row.user_id] = url

    avatars: dict[str, Optional[Image.Image]] = {row.user_id: None for row in fixed}
    avatars.update(await _fetch_avatars(urls))
    return fixed, avatars


async def _fetch_avatars(urls: dict[str, str]) -> dict[str, Optional[Image.Image]]:
    """按 URL 并发拉头像；同一 URL 只下一次。"""
    semaphore = asyncio.Semaphore(8)

    async def one(user_id: str, url: str) -> Tuple[str, Optional[Image.Image]]:
        async with semaphore:
            if url in _AVATARS:
                return user_id, _AVATARS[url]
            image = await get_qq_avatar(avatar_url=url)
            _AVATARS[url] = image
            return user_id, image

    pairs = await asyncio.gather(
        *(one(uid, url) for uid, url in urls.items()), return_exceptions=True
    )

    result: dict[str, Optional[Image.Image]] = {uid: None for uid in urls}
    for item in pairs:
        if isinstance(item, BaseException):
            continue
        user_id, image = item
        result[user_id] = image

    if len(_AVATARS) > 800:
        _AVATARS.clear()
    return result


def _circle_avatar(avatar: Optional[Image.Image], size: int, fallback: str) -> Image.Image:
    """裁成圆形；没有头像就画一个带首字的圆片。"""
    if avatar is None:
        piece = Image.new("RGBA", (size, size), (238, 232, 218, 255))
        draw = ImageDraw.Draw(piece)
        draw.text(
            (size // 2, size // 2),
            fallback[:1] or "?",
            font=core_font(int(size * 0.5)),
            fill=MUTED,
            anchor="mm",
        )
        return piece

    square = avatar.convert("RGBA")
    side = min(square.width, square.height)
    left = (square.width - side) // 2
    top = (square.height - side) // 2
    square = square.crop((left, top, left + side, top + side)).resize(
        (size, size), Image.LANCZOS
    )

    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size - 1, size - 1), fill=255)
    square.putalpha(mask)
    return square


# ---------------- 绘制 ----------------


def _paper_bg(size: Tuple[int, int]) -> Image.Image:
    """米色纸张底：纵向三段渐变 + 每 34px 一条极淡横线（仿 CSS repeating-linear）。"""
    width, height = size
    canvas = Image.new("RGB", (width, height), BG_MID)
    draw = ImageDraw.Draw(canvas)

    for y in range(height):
        ratio = y / max(1, height - 1)
        if ratio < 0.48:
            step = ratio / 0.48
            color = tuple(int(BG_TOP[i] + (BG_MID[i] - BG_TOP[i]) * step) for i in range(3))
        else:
            step = (ratio - 0.48) / 0.52
            color = tuple(int(BG_MID[i] + (BG_BOTTOM[i] - BG_MID[i]) * step) for i in range(3))
        draw.line([(0, y), (width, y)], fill=color)

    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    odraw = ImageDraw.Draw(overlay)
    for y in range(0, height, 34):
        odraw.line([(0, y), (width, y)], fill=(120, 100, 70, 12))
    return Image.alpha_composite(canvas.convert("RGBA"), overlay)


def _band(size: Tuple[int, int]) -> Image.Image:
    """深青横幅：左→中→右三段渐变。"""
    width, height = size
    band = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(band)
    for x in range(width):
        ratio = x / max(1, width - 1)
        if ratio < 0.55:
            step = ratio / 0.55
            color = tuple(int(BAND_LEFT[i] + (BAND_MID[i] - BAND_LEFT[i]) * step) for i in range(3))
        else:
            step = (ratio - 0.55) / 0.45
            color = tuple(int(BAND_MID[i] + (BAND_RIGHT[i] - BAND_MID[i]) * step) for i in range(3))
        draw.line([(x, 0), (x, height)], fill=(*color, 255))
    return band


def _dashed_line(draw: ImageDraw.ImageDraw, start: Tuple[int, int], end: Tuple[int, int]) -> None:
    x1, y1 = start
    x2, _y2 = end
    dash, gap = 7, 6
    x = x1
    while x < x2:
        draw.line([(x, y1), (min(x + dash, x2), y1)], fill=DASH, width=1)
        x += dash + gap


def _badge(draw: ImageDraw.ImageDraw, center: Tuple[int, int], rank: int) -> None:
    """前三名徽章：金 / 银 / 铜圆片 + 白色序号。"""
    radius = 15
    color = BADGE_COLORS[rank] if rank < len(BADGE_COLORS) else MUTED
    draw.ellipse(
        [
            center[0] - radius,
            center[1] - radius,
            center[0] + radius,
            center[1] + radius,
        ],
        fill=color,
    )
    draw.text(
        center,
        str(rank + 1),
        font=core_font(17),
        fill=(255, 253, 247),
        anchor="mm",
    )


def _render_rank_card(
    title: str,
    subtitle: str,
    rows: Sequence[RankRow],
    avatars: dict[str, Optional[Image.Image]],
) -> Image.Image:
    title = _plain(title) or "排行榜"
    subtitle = _plain(subtitle)

    columns = 2 if len(rows) > 12 else 1
    per_col = (len(rows) + columns - 1) // columns
    card_h = BANNER_H + PAD * 2 + max(per_col, 1) * ROW_H + 20

    canvas = _paper_bg((W, card_h))
    draw = ImageDraw.Draw(canvas)

    draw.rounded_rectangle(
        [PAD, PAD, W - PAD, card_h - PAD],
        radius=RADIUS,
        fill=CARD_BG,
        outline=CARD_EDGE,
        width=1,
    )

    band = _band((W - PAD * 2, BANNER_H))
    mask = Image.new("L", band.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        [0, 0, band.width - 1, BANNER_H * 2], radius=RADIUS, fill=255
    )
    band.putalpha(mask)
    canvas.alpha_composite(band, (PAD, PAD))

    draw = ImageDraw.Draw(canvas)
    draw.text((PAD + 26, PAD + 16), "FUNUID", font=core_font(13), fill=BAND_KICKER)
    draw.text((PAD + 26, PAD + 36), title, font=core_font(32), fill=BAND_TITLE)
    if subtitle:
        draw.text((PAD + 26, PAD + 76), subtitle, font=core_font(16), fill=BAND_SUB)

    col_w = (W - PAD * 2 - COL_GAP) // 2 if columns == 2 else W - PAD * 2
    top = PAD + BANNER_H + 16

    for index, row in enumerate(rows):
        col = index // per_col
        line = index % per_col
        x = PAD + col * (col_w + COL_GAP)
        y = top + line * ROW_H
        mid = y + ROW_H // 2

        if line > 0:
            _dashed_line(draw, (x + 10, y), (x + col_w - 10, y))

        if index < len(BADGE_COLORS):
            _badge(draw, (x + 26, mid), index)
        else:
            draw.text(
                (x + 26, mid),
                f"{index + 1}",
                font=core_font(20),
                fill=MUTED,
                anchor="mm",
            )

        avatar_img = _circle_avatar(avatars.get(row.user_id), AVATAR, _plain(row.name))
        canvas.alpha_composite(avatar_img, (x + 52, y + (ROW_H - AVATAR) // 2))

        name = _plain(row.name) or row.user_id
        name = name if len(name) <= 10 else f"{name[:9]}…"
        draw.text(
            (x + 52 + AVATAR + 14, mid),
            name,
            font=core_font(22),
            fill=INK,
            anchor="lm",
        )
        draw.text(
            (x + col_w - 14, mid),
            f"{row.value:,}",
            font=core_font(22),
            fill=VALUE_FG,
            anchor="rm",
        )

    return canvas.convert("RGB")


async def rank_card(
    title: str,
    subtitle: str,
    rows: Sequence[RankRow],
    bot_id: str = "",
) -> bytes:
    """把榜单渲染成图：名字与头像 URL 取预缓存，再按 URL 拉头像。"""
    fixed_rows, avatars = await _prepare(rows, bot_id)
    logger.debug(f"[FunUID] 排行榜出图：{title}，{len(fixed_rows)} 行")
    canvas = await asyncio.to_thread(
        _render_rank_card, title, subtitle, fixed_rows, avatars
    )
    return await convert_img(canvas)


async def send_rank(bot, delivery: RankDelivery) -> None:
    """图 + 「你的排名」**同一条消息**发出。

    正文用 ``text`` 段：``markdown`` 段和图片段混在一起时会被桥接端吞掉（小猪踩过），
    图片放最前面，文字跟在图下面。
    """
    # 必须走 with_image：markdown 段和图片段混发时会被桥接端吞掉，
    # 只剩图片，「你的排名」那句就没了。
    from .msg import with_image

    messages = with_image(delivery.image, delivery.messages)
    if messages:
        await bot.send(messages)
