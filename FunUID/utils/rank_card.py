"""排行榜卡：米色纸张底 + 深青横幅，头像 + 名字 + 数值，两列排满 50 位。

配色取自同仓库的 ``WorkBuddyGateway``（同一套视觉语言）：

- 页面底：``#fbf8f1 → #f5efe2 → #efe6d5`` 米色渐变 + 每 34px 一条极淡横线
- 卡片：``#fffdf7``，描边 ``#e4dac6``
- 横幅：``#20303a → #2c4a4a → #3d5a4c`` 深青，标题 ``#fdfaf3``、小标 ``#c9b98f``
- 正文 ``#221f1a``，次要 ``#8a7f6d``，分隔虚线 ``#e6dcc8``

头像走 core 的 ``sget`` 磁盘缓存（TTL 2 天），解码/缩放在工作线程里做，
取不到就用首字圆片兜底。
"""

import asyncio
from io import BytesIO
from typing import List, Tuple, Optional, Sequence
from dataclasses import dataclass

from PIL import Image, ImageDraw

from gsuid_core.logger import logger
from gsuid_core.models import Message
from gsuid_core.utils.fonts.fonts import core_font
from gsuid_core.utils.image.utils import sget
from gsuid_core.utils.image.convert import convert_img

from .namefilter import mask_name
from ..utils.profiles import profile_map
from ..utils.textutil import strip_emoji

W = 1440
PAD = 26
HEADER_H = 96
# 图鉴（dex_card）还在用旧的横幅头，保留这两个符号
BANNER_H = 104
COL_GAP = 18
ROW_H = 52
ROW_GAP = 6
COLUMNS = 3
AVATAR = 34

# 米色纸张底（同 WorkBuddyGateway）
BG_TOP = (246, 249, 253)
BG_MID = (241, 246, 252)
BG_BOTTOM = (236, 242, 250)
CARD_BG = (255, 255, 255)
CARD_EDGE = (232, 238, 246)
INK = (43, 52, 64)
MUTED = (128, 138, 152)
DASH = (232, 238, 246)

ACCENT_BAR = (27, 47, 107)
CROWN_LINE = (208, 220, 236)
CROWN_FILL = (232, 240, 250)
CROWN_INK = (86, 132, 205)

VALUE_FG = (31, 43, 58)
MEDAL_FG = (160, 82, 45)

MEDALS = ("🥇", "🥈", "🥉")

# 前三名画成圆形徽章（core_font 是 MiSans，没有彩色 emoji 字形，
# 直接画 🥇 会得到豆腐块）
BADGE_COLORS = ((245, 197, 66), (209, 214, 224), (224, 161, 101))

# 榜单只展示前 N 位
RANK_LIMIT = 50

# 头像不做进程内缓存：core 的 sget 自带磁盘缓存（TTL 2 天），库里只存 URL。
# 拉到的头像立即缩到实际显示尺寸，避免内存里攒几百张 640px 大图。

_EMOJI_RANGES = (
    (0x1F000, 0x1FAFF),
    (0x1F300, 0x1F5FF),
    (0x2600, 0x27BF),
    (0x2B00, 0x2BFF),
    (0xFE0F, 0xFE0F),
    (0x200D, 0x200D),
)


def _plain(text: str) -> str:
    """剥掉 emoji 与 Markdown 记号：图里只留能画出来的字。

    统一走 ``textutil.strip_emoji``（原先这里自己维护一份范围表，漏了 keycap、
    ㊗、™、▶ 这些，图上就出现豆腐块；而且它把 ★☆ 也一起删了，星级显示不出来）。
    """
    cleaned = str(text).replace("**", "").replace("`", "").replace("__", "")
    return strip_emoji(cleaned)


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
    """用预缓存的 URL / 昵称补齐，再按 URL 拉头像（并发，取到即缩小）。

    - 名字优先用 ``FunUserProfile`` 里最新的昵称（业务表里的是当时的快照，可能已改名）
    - 头像只按库里的 URL 拉；没有 URL 就画首字圆片，不再靠 QQ 号瞎猜
    """
    profiles = await profile_map(bot_id, [row.user_id for row in rows]) if bot_id else {}

    fixed: List[RankRow] = []
    urls: dict[str, str] = {}
    for row in rows:
        url, nickname = profiles.get(row.user_id, ("", ""))
        shown = nickname or row.name
        # 违规昵称在榜单上统一显示 ***；emoji 留着会渲染成豆腐块，一并清掉
        fixed.append(RankRow(row.user_id, strip_emoji(mask_name(shown)), row.value))
        if url:
            urls[row.user_id] = url

    avatars: dict[str, Optional[Image.Image]] = {row.user_id: None for row in fixed}
    avatars.update(await _fetch_avatars(urls))
    return fixed, avatars


async def fetch_avatar_small(url: str, size: int) -> Optional[Image.Image]:
    """按 URL 取头像并缩到 ``size``：core 磁盘缓存取字节，**解码/缩放在工作线程**。

    不用 ``get_qq_avatar``：它在事件循环里解码 640px RGBA（一张榜 50 个头像
    就是几百毫秒的全局卡顿）。这里走同一个 ``sget`` 缓存，只把 CPU 部分挪进线程。
    失败（网络/坏图）直接抛，由调用方的 gather(return_exceptions=True) 兜底。
    """
    resp = await sget(url, use_cache=True)

    def _decode() -> Image.Image:
        image = Image.open(BytesIO(resp.content)).convert("RGBA")
        try:
            # thumbnail 原地缩小并释放全尺寸像素；失败时关掉原图再抛
            image.thumbnail((size, size), Image.Resampling.LANCZOS)
        except BaseException:
            image.close()
            raise
        return image

    return await asyncio.to_thread(_decode)


async def _fetch_avatars(urls: dict[str, str]) -> dict[str, Optional[Image.Image]]:
    """按 URL 并发拉头像；同一 URL 本批只下一次，取到立即缩到榜单尺寸。

    不做进程内缓存（core 的 sget 自带磁盘缓存）：缓存几百张 640px RGBA
    会吃掉几百 MB 内存。这里缩到 ``AVATAR``（单榜/双榜都用它），原图随即释放。
    """
    semaphore = asyncio.Semaphore(8)

    async def one(url: str) -> Tuple[str, Optional[Image.Image]]:
        async with semaphore:
            return url, await fetch_avatar_small(url, AVATAR)

    unique = sorted(set(urls.values()))
    pairs = await asyncio.gather(*(one(url) for url in unique), return_exceptions=True)

    fetched: dict[str, Optional[Image.Image]] = {}
    for item in pairs:
        if isinstance(item, BaseException):
            continue
        url, image = item
        fetched[url] = image

    return {uid: fetched.get(url) for uid, url in urls.items()}


def _circle_avatar(avatar: Optional[Image.Image], size: int, fallback: str) -> Image.Image:
    """裁成圆形；没有头像就画一个带首字的圆片。"""
    if avatar is None:
        piece = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        draw = ImageDraw.Draw(piece)
        draw.ellipse((0, 0, size - 1, size - 1), fill=(230, 238, 250, 255))
        draw.text(
            (size // 2, size // 2),
            fallback[:1] or "?",
            font=core_font(int(size * 0.52)),
            fill=(120, 140, 175),
            anchor="mm",
        )
        return piece

    square = avatar.convert("RGBA")
    side = min(square.width, square.height)
    left = (square.width - side) // 2
    top = (square.height - side) // 2
    square = square.crop((left, top, left + side, top + side)).resize(
        (size, size), Image.Resampling.LANCZOS
    )

    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size - 1, size - 1), fill=255)
    square.putalpha(mask)
    return square


# ---------------- 绘制 ----------------


def _paper_bg(size: Tuple[int, int]) -> Image.Image:
    """浅蓝白渐变底（对齐参考图）。"""
    width, height = size
    canvas = Image.new("RGB", (width, height), BG_MID)
    draw = ImageDraw.Draw(canvas)
    for y in range(height):
        ratio = y / max(1, height - 1)
        color = tuple(
            int(BG_TOP[i] + (BG_BOTTOM[i] - BG_TOP[i]) * ratio) for i in range(3)
        )
        draw.line([(0, y), (width, y)], fill=color)
    return canvas.convert("RGBA")


def _band(size: Tuple[int, int]) -> Image.Image:
    """深青横幅（图鉴卡仍在用）：左→中→右三段渐变。"""
    width, height = size
    band = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(band)
    left, mid_c, right = (32, 48, 58), (44, 74, 74), (61, 90, 76)
    for x in range(width):
        ratio = x / max(1, width - 1)
        if ratio < 0.55:
            step = ratio / 0.55
            color = tuple(int(left[i] + (mid_c[i] - left[i]) * step) for i in range(3))
        else:
            step = (ratio - 0.55) / 0.45
            color = tuple(
                int(mid_c[i] + (right[i] - mid_c[i]) * step) for i in range(3)
            )
        draw.line([(x, 0), (x, height)], fill=(*color, 255))
    return band


def _crown(draw: ImageDraw.ImageDraw, center: Tuple[int, int], radius: int) -> None:
    """右上角圆形王冠角标。"""
    cx, cy = center
    draw.ellipse(
        [cx - radius, cy - radius, cx + radius, cy + radius],
        fill=CROWN_FILL,
        outline=CROWN_LINE,
    )
    w = radius // 2
    top = cy - w // 2
    bottom = cy + w
    left = cx - w
    right = cx + w
    draw.polygon(
        [
            (left, bottom),
            (left, top),
            (cx - w // 2, cy),
            (cx, top - w // 3),
            (cx + w // 2, cy),
            (right, top),
            (right, bottom),
        ],
        fill=CROWN_INK,
    )


def _dashed_line(draw: ImageDraw.ImageDraw, start: Tuple[int, int], end: Tuple[int, int]) -> None:
    x1, y1 = start
    x2, _y2 = end
    dash, gap = 7, 6
    x = x1
    while x < x2:
        draw.line([(x, y1), (min(x + dash, x2), y1)], fill=DASH, width=1)
        x += dash + gap


def _badge(draw: ImageDraw.ImageDraw, center: Tuple[int, int], index: int) -> None:
    """前三名金色/银色/铜色圆片 + 白色序号，其余只写灰色序号。"""
    if index < len(BADGE_COLORS):
        radius = 13
        draw.ellipse(
            [
                center[0] - radius,
                center[1] - radius,
                center[0] + radius,
                center[1] + radius,
            ],
            fill=BADGE_COLORS[index],
        )
        draw.text(
            center,
            str(index + 1),
            font=core_font(16),
            fill=(255, 255, 255),
            anchor="mm",
        )
        return
    draw.text(
        center,
        str(index + 1),
        font=core_font(18),
        fill=MUTED,
        anchor="mm",
    )


def _clip_name(draw: ImageDraw.ImageDraw, name: str, font, max_w: int) -> str:
    """无条件按可用宽度截断名字并补省略号，避免数值极长时全名压到数值上。"""
    if max_w <= 0:
        return ""
    if draw.textlength(name, font=font) <= max_w:
        return name
    while name and draw.textlength(name + "…", font=font) > max_w:
        name = name[:-1]
    return f"{name}…" if name else "…"


def _render_rank_card(
    title: str,
    subtitle: str,
    rows: Sequence[RankRow],
    avatars: dict[str, Optional[Image.Image]],
    unit: str = "",
) -> Image.Image:
    """对齐参考图：左侧竖条标题 + TOP 副标题 + 右上王冠，三列白卡片。"""
    title = _plain(strip_emoji(title)) or "排行榜"
    subtitle = _plain(strip_emoji(subtitle))

    total = len(rows)
    columns = COLUMNS if total > 17 else (2 if total > 9 else 1)
    per_col = max(1, (total + columns - 1) // columns)
    col_w = (W - PAD * 2 - (columns - 1) * COL_GAP) // columns
    height = HEADER_H + per_col * (ROW_H + ROW_GAP) + PAD

    canvas = _paper_bg((W, height))
    draw = ImageDraw.Draw(canvas)

    # 标题区：竖条 + 主标题 + 副标题 + 王冠
    draw.rounded_rectangle(
        [PAD, PAD + 6, PAD + 7, PAD + 42], radius=3, fill=ACCENT_BAR
    )
    draw.text((PAD + 22, PAD), title, font=core_font(34), fill=INK)
    if subtitle:
        draw.text((PAD + 24, PAD + 48), subtitle, font=core_font(18), fill=MUTED)
    _crown(draw, (W - PAD - 34, PAD + 34), 30)

    name_font = core_font(20)
    value_font = core_font(22)

    for index, row in enumerate(rows):
        col = index // per_col
        line = index % per_col
        x = PAD + col * (col_w + COL_GAP)
        y = HEADER_H + line * (ROW_H + ROW_GAP)
        mid = y + ROW_H // 2

        draw.rounded_rectangle(
            [x, y, x + col_w, y + ROW_H],
            radius=10,
            fill=CARD_BG,
            outline=CARD_EDGE,
        )

        _badge(draw, (x + 30, mid), index)

        avatar_img = _circle_avatar(
            avatars.get(row.user_id), AVATAR, _plain(row.name)
        )
        canvas.alpha_composite(avatar_img, (x + 52, mid - AVATAR // 2))

        value_text = f"{row.value}{unit}"
        value_w = int(draw.textlength(value_text, font=value_font))
        draw.text(
            (x + col_w - 16, mid),
            value_text,
            font=value_font,
            fill=VALUE_FG,
            anchor="rm",
        )

        name_x = x + 52 + AVATAR + 12
        max_w = x + col_w - 16 - value_w - 14 - name_x
        name = _plain(row.name) or row.user_id
        name = _clip_name(draw, name, name_font, max_w)
        draw.text((name_x, mid), name, font=name_font, fill=INK, anchor="lm")

    return canvas.convert("RGB")


async def rank_card(
    title: str,
    subtitle: str,
    rows: Sequence[RankRow],
    bot_id: str = "",
    unit: str = "",
) -> bytes:
    """把榜单渲染成图：名字与头像 URL 取预缓存，再按 URL 拉头像。"""
    fixed_rows, avatars = await _prepare(rows, bot_id)
    logger.debug(f"[FunUID] 排行榜出图：{title}，{len(fixed_rows)} 行")
    canvas = await asyncio.to_thread(
        _render_rank_card, title, subtitle, fixed_rows, avatars, unit
    )
    return await convert_img(canvas)


def _render_dual_rank(
    title: str,
    subtitle: str,
    left: "DualPanel",
    right: "DualPanel",
    avatars: dict,
) -> Image.Image:
    """一左一右两块榜（同一张图）。"""
    title = _plain(strip_emoji(title)) or "排行榜"
    subtitle = _plain(strip_emoji(subtitle))

    lines = max(len(left.rows), len(right.rows), 1)
    panel_w = (W - PAD * 2 - COL_GAP) // 2
    height = HEADER_H + 58 + lines * (ROW_H + ROW_GAP) + PAD
    canvas = _paper_bg((W, height))
    draw = ImageDraw.Draw(canvas)

    draw.rounded_rectangle([PAD, PAD + 6, PAD + 7, PAD + 42], radius=3, fill=ACCENT_BAR)
    draw.text((PAD + 22, PAD), title, font=core_font(34), fill=INK)
    if subtitle:
        draw.text((PAD + 24, PAD + 48), subtitle, font=core_font(17), fill=MUTED)
    _crown(draw, (W - PAD - 34, PAD + 34), 30)

    name_font = core_font(19)
    value_font = core_font(21)
    band_top = HEADER_H + 14

    for panel_index, panel in enumerate((left, right)):
        px = PAD + panel_index * (panel_w + COL_GAP)
        band = _band((panel_w, 36))
        mask = Image.new("L", band.size, 0)
        ImageDraw.Draw(mask).rounded_rectangle(
            [0, 0, panel_w - 1, 35], radius=8, fill=255
        )
        band.putalpha(mask)
        canvas.alpha_composite(band, (px, band_top))
        draw = ImageDraw.Draw(canvas)
        draw.text(
            (px + 14, band_top + 18),
            _plain(panel.title),
            font=core_font(19),
            fill=(253, 250, 243),
            anchor="lm",
        )

        for index, row in enumerate(panel.rows):
            y = band_top + 46 + index * (ROW_H + ROW_GAP)
            mid = y + ROW_H // 2
            draw.rounded_rectangle(
                [px, y, px + panel_w, y + ROW_H],
                radius=10,
                fill=CARD_BG,
                outline=CARD_EDGE,
            )
            _badge(draw, (px + 28, mid), index)
            avatar_img = _circle_avatar(avatars.get(row.user_id), AVATAR, _plain(row.name))
            canvas.alpha_composite(avatar_img, (px + 50, mid - AVATAR // 2))

            value_text = f"{row.value}{panel.unit}"
            value_w = int(draw.textlength(value_text, font=value_font))
            draw.text(
                (px + panel_w - 14, mid), value_text, font=value_font, fill=VALUE_FG, anchor="rm"
            )

            name_x = px + 50 + AVATAR + 10
            max_w = px + panel_w - 14 - value_w - 10 - name_x
            name = _plain(row.name) or row.user_id
            name = _clip_name(draw, name, name_font, max_w)
            draw.text((name_x, mid), name, font=name_font, fill=INK, anchor="lm")

    return canvas.convert("RGB")


@dataclass
class DualPanel:
    """双榜的一栏：标题 + 行 + 单位。"""

    title: str
    rows: List[RankRow]
    unit: str = ""


async def dual_rank_card(
    title: str,
    subtitle: str,
    left: DualPanel,
    right: DualPanel,
    bot_id: str = "",
) -> bytes:
    """一左一右两块榜，同一张图（左：主榜，右：副榜）。"""
    fixed_left, avatars_left = await _prepare(left.rows, bot_id)
    fixed_right, avatars_right = await _prepare(right.rows, bot_id)
    avatars = {**avatars_left, **avatars_right}
    logger.debug(
        f"[FunUID] 双榜出图：{title}，{len(fixed_left)} + {len(fixed_right)} 行"
    )
    canvas = await asyncio.to_thread(
        _render_dual_rank,
        title,
        subtitle,
        DualPanel(left.title, list(fixed_left), left.unit),
        DualPanel(right.title, list(fixed_right), right.unit),
        avatars,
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
