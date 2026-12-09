"""钓鱼物品的像素 sprite 读取层。

图片是离线生成的（``tools/gen_sprites.py`` 调图像模型画精灵表、切格、抠白底），
落在 ``resources/fish_sprites/<id>.png``，这里是唯一的读取入口：

- **本体鱼 / 物品 / 消耗品**：直接用那张 PNG
- **变体鱼**（``p07v3`` 这种）：没有自己的 PNG，用本体图**程序化换色**得到 ——
  九个前缀各一套滤镜（斑/银/赤/暗/雾/星/古/王/巨），所以 1050 条图鉴每条都有图，
  而且不用再多调一次模型
- **未解锁**：由上面那张图算出的纯黑剪影（轮廓是真的，比手画几何块像样）
- **没有图**（还没生成 / 被删掉）：返回 ``None``，调用方回落 emoji
"""

import random
from typing import Tuple, Optional
from pathlib import Path
from functools import lru_cache

from PIL import Image, ImageEnhance

from .resource.RESOURCE_PATH import PLUGIN_ROOT

SPRITE_DIR: Path = PLUGIN_ROOT / "resources" / "fish_sprites"

# 未解锁时剪影的颜色（和 dex_card 里原来的黑轮廓同色）
SILHOUETTE_RGB = (26, 24, 22)

# 变体前缀顺序必须与 data.VARIANT_PREFIXES 一致（v1..v9）
# 每套 = (红增益, 绿增益, 蓝增益, 饱和度, 亮度, 对比度, 缩放, 斑点)
VARIANT_STYLE: Tuple[Tuple[float, float, float, float, float, float, float, bool], ...] = (
    (1.00, 0.98, 0.92, 0.95, 1.00, 1.00, 1.00, True),   # 斑：加斑点
    (0.82, 0.95, 1.15, 0.35, 1.15, 1.00, 1.00, False),  # 银：去色偏冷
    (1.28, 0.72, 0.68, 1.25, 1.05, 1.10, 1.00, False),  # 赤：偏红
    (0.62, 0.62, 0.72, 0.90, 0.62, 1.05, 1.00, False),  # 暗：压暗
    (0.92, 0.98, 1.06, 0.55, 1.06, 0.85, 1.00, False),  # 雾：灰蓝、低对比
    (1.05, 0.98, 1.22, 1.10, 1.22, 1.05, 1.00, False),  # 星：偏紫蓝提亮
    (1.18, 1.06, 0.72, 0.85, 0.92, 1.05, 1.00, False),  # 古：泛黄做旧
    (1.10, 1.02, 1.02, 1.40, 1.06, 1.15, 1.08, False),  # 王：高饱和 + 略放大
    (0.98, 0.98, 1.02, 1.00, 0.95, 1.05, 1.18, False),  # 巨：明显放大
)


def base_sprite_id(fish_id: str) -> str:
    """把图鉴 id 归一到 sprite id。

    - 水域物品 ``pond-i03`` → ``item-03``（十个通用物品每个水域都有，只画一份）
    - 变体鱼 ``p07v3`` → ``p07``
    """
    if "-i" in fish_id:
        tail = fish_id.rsplit("-i", 1)[-1]
        return f"item-{tail}"
    marker = fish_id.find("v")
    if marker > 0 and fish_id[marker + 1:].isdigit():
        return fish_id[:marker]
    return fish_id


def variant_index(fish_id: str) -> Optional[int]:
    """变体序号 1~9（本体/物品返回 None）。"""
    marker = fish_id.find("v")
    if marker > 0 and fish_id[marker + 1:].isdigit():
        return int(fish_id[marker + 1:])
    return None


def sprite_path(fish_id: str) -> Optional[Path]:
    """这个图鉴 id 对应的图片路径（没有就 None）。"""
    path = SPRITE_DIR / f"{base_sprite_id(fish_id)}.png"
    return path if path.exists() else None


@lru_cache(maxsize=256)
def _load(path_str: str) -> Optional[Image.Image]:
    try:
        return Image.open(path_str).convert("RGBA")
    except Exception:  # 图坏了就当没有，别让图鉴整张失败
        return None


def _add_spots(image: Image.Image, seed: str) -> Image.Image:
    """「斑」字辈：在鱼身上撒几颗更深的斑点（按 id 固定，不会每次刷新都变）。"""
    rng = random.Random(seed)
    width, height = image.size
    pixels = image.load()
    for _ in range(14):
        x = rng.randrange(6, max(7, width - 6))
        y = rng.randrange(6, max(7, height - 6))
        r, g, b, a = pixels[x, y]
        if a < 200:  # 只画在鱼身上
            continue
        for dx, dy in ((0, 0), (1, 0), (0, 1), (1, 1)):
            if x + dx < width and y + dy < height:
                pixels[x + dx, y + dy] = (
                    int(r * 0.55), int(g * 0.5), int(b * 0.45), a
                )
    return image


@lru_cache(maxsize=256)
def _styled(path_str: str, index: int) -> Optional[Image.Image]:
    """按变体序号给本体图套滤镜（结果缓存，同一张只算一次）。"""
    base = _load(path_str)
    if base is None:
        return None
    if not 1 <= index <= len(VARIANT_STYLE):
        return base
    red, green, blue, sat, bright, contrast, scale, spots = VARIANT_STYLE[index - 1]

    image = base.copy()
    if (red, green, blue) != (1.0, 1.0, 1.0):
        channels = image.split()
        tinted = [
            channel.point(lambda value, k=k: min(255, int(value * k)))
            for channel, k in zip(channels[:3], (red, green, blue))
        ]
        image = Image.merge("RGBA", (*tinted, channels[3]))
    if sat != 1.0:
        image = ImageEnhance.Color(image).enhance(sat)
    if bright != 1.0:
        image = ImageEnhance.Brightness(image).enhance(bright)
    if contrast != 1.0:
        image = ImageEnhance.Contrast(image).enhance(contrast)
    if scale != 1.0:
        width, height = image.size
        zoomed = image.resize(
            (int(width * scale), int(height * scale)), Image.Resampling.NEAREST
        )
        left = (zoomed.width - width) // 2
        top = (zoomed.height - height) // 2
        image = zoomed.crop((left, top, left + width, top + height))
    if spots:
        image = _add_spots(image, path_str + str(index))
    return image


def sprite(fish_id: str) -> Optional[Image.Image]:
    """原图（RGBA）；变体鱼返回换色后的版本。"""
    path = sprite_path(fish_id)
    if path is None:
        return None
    index = variant_index(fish_id)
    if index is None:
        return _load(str(path))
    return _styled(str(path), index)


@lru_cache(maxsize=256)
def _silhouette_cached(path_str: str, index: int) -> Optional[Image.Image]:
    """把图的 alpha 通道涂成纯色，得到剪影。"""
    image = _styled(path_str, index) if index else _load(path_str)
    if image is None:
        return None
    solid = Image.new("RGBA", image.size, (*SILHOUETTE_RGB, 255))
    solid.putalpha(image.getchannel("A"))
    return solid


def silhouette(fish_id: str) -> Optional[Image.Image]:
    """未解锁用的纯黑剪影。"""
    path = sprite_path(fish_id)
    if path is None:
        return None
    return _silhouette_cached(str(path), variant_index(fish_id) or 0)


def icon(fish_id: str, size: int = 64, locked: bool = False) -> Optional[Image.Image]:
    """按尺寸取图：``locked=True`` 给剪影。没有图返回 None（调用方回落 emoji）。

    **放大用 NEAREST**：源图是 64px 的像素画，放大到 96/176 时不插值，
    方块边缘才是干净的（LANCZOS 放大只会糊成一片）；缩小时才用平滑重采样。
    """
    image = silhouette(fish_id) if locked else sprite(fish_id)
    if image is None:
        return None
    if image.size == (size, size):
        return image
    resample = Image.Resampling.NEAREST if size > image.width else Image.Resampling.LANCZOS
    return image.resize((size, size), resample)


def strip(
    fish_id: str,
    max_width: int = 240,
    max_height: int = 140,
    locked: bool = False,
) -> Optional[Image.Image]:
    """**裁掉透明边再等比缩放**，宽高各设上限 —— 给"图 + 文案"的卡片用。

    之前的做法是把 64×64 的正方形整张贴上去：鱼是横的，上下全是透明留白，
    一张图就把消息撑得老高（还把消息推得很长）。这里按 alpha 裁到内容边界，
    再**取宽/高两个方向的较小缩放比**，所以：
    - 横的鱼 → 高度被压到 140 以内，宽度撑满
    - 方的物品 → 高度也是 140 以内，不会反过来把消息撑高
    """
    image = silhouette(fish_id) if locked else sprite(fish_id)
    if image is None:
        return None
    bbox = image.getbbox()
    if bbox is None:
        return image
    cropped = image.crop(bbox)
    scale = min(max_width / cropped.width, max_height / cropped.height)
    size = (
        max(1, int(round(cropped.width * scale))),
        max(1, int(round(cropped.height * scale))),
    )
    resample = Image.Resampling.NEAREST if scale >= 1 else Image.Resampling.LANCZOS
    return cropped.resize(size, resample)


def has_sprites() -> bool:
    """是否已经生成过任何 sprite（没生成时调用方直接用 emoji，别白跑一圈）。"""
    return SPRITE_DIR.exists() and any(SPRITE_DIR.glob("*.png"))
