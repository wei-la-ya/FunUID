import random
from typing import Tuple, Optional
from pathlib import Path
from functools import lru_cache

from PIL import Image, ImageEnhance

from .resource.RESOURCE_PATH import PLUGIN_ROOT

SPRITE_DIR: Path = PLUGIN_ROOT / 'resources' / 'fish_sprites'
SILHOUETTE_RGB = (26, 24, 22)
VARIANT_STYLE: Tuple[Tuple[float, float, float, float, float, float, float, bool], ...] = ((1.0, 0.98, 0.92, 0.95, 1.0,
    1.0, 1.0, True), (0.82, 0.95, 1.15, 0.35, 1.15, 1.0, 1.0, False), (1.28, 0.72, 0.68, 1.25, 1.05, 1.1, 1.0, False), (
    0.62, 0.62, 0.72, 0.9, 0.62, 1.05, 1.0, False), (0.92, 0.98, 1.06, 0.55, 1.06, 0.85, 1.0, False), (1.05, 0.98, 1.22,
    1.1, 1.22, 1.05, 1.0, False), (1.18, 1.06, 0.72, 0.85, 0.92, 1.05, 1.0, False), (1.1, 1.02, 1.02, 1.4, 1.06, 1.15,
    1.08, False), (0.98, 0.98, 1.02, 1.0, 0.95, 1.05, 1.18, False))

def base_sprite_id(fish_id: str) -> str:
    if '-i' in fish_id:
        tail = fish_id.rsplit('-i', 1)[-1]
        return f'item-{tail}'
    marker = fish_id.find('v')
    if marker > 0 and fish_id[marker + 1:].isdigit():
        return fish_id[:marker]
    return fish_id

def variant_index(fish_id: str) -> Optional[int]:
    marker = fish_id.find('v')
    if marker > 0 and fish_id[marker + 1:].isdigit():
        return int(fish_id[marker + 1:])
    return None

def sprite_path(fish_id: str) -> Optional[Path]:
    path = SPRITE_DIR / f'{base_sprite_id(fish_id)}.png'
    return path if path.exists() else None

@lru_cache(maxsize=256)
def _load(path_str: str) -> Optional[Image.Image]:
    try:
        return Image.open(path_str).convert('RGBA')
    except Exception:
        return None

def _add_spots(image: Image.Image, seed: str) -> Image.Image:
    rng = random.Random(seed)
    width, height = image.size
    pixels = image.load()
    for _ in range(14):
        x = rng.randrange(6, max(7, width - 6))
        y = rng.randrange(6, max(7, height - 6))
        r, g, b, a = pixels[x, y]
        if a < 200:
            continue
        for dx, dy in ((0, 0), (1, 0), (0, 1), (1, 1)):
            if x + dx < width and y + dy < height:
                pixels[x + dx, y + dy] = (int(r * 0.55), int(g * 0.5), int(b * 0.45), a)
    return image

@lru_cache(maxsize=256)
def _styled(path_str: str, index: int) -> Optional[Image.Image]:
    base = _load(path_str)
    if base is None:
        return None
    if not 1 <= index <= len(VARIANT_STYLE):
        return base
    red, green, blue, sat, bright, contrast, scale, spots = VARIANT_STYLE[index - 1]
    image = base.copy()
    if (red, green, blue) != (1.0, 1.0, 1.0):
        channels = image.split()
        tinted = [channel.point(lambda value, k=k: min(255, int(value * k))) for channel, k in zip(channels[:3], (red,
            green, blue))]
        image = Image.merge('RGBA', (*tinted, channels[3]))
    if sat != 1.0:
        image = ImageEnhance.Color(image).enhance(sat)
    if bright != 1.0:
        image = ImageEnhance.Brightness(image).enhance(bright)
    if contrast != 1.0:
        image = ImageEnhance.Contrast(image).enhance(contrast)
    if scale != 1.0:
        width, height = image.size
        zoomed = image.resize((int(width * scale), int(height * scale)), Image.Resampling.NEAREST)
        left = (zoomed.width - width) // 2
        top = (zoomed.height - height) // 2
        image = zoomed.crop((left, top, left + width, top + height))
    if spots:
        image = _add_spots(image, path_str + str(index))
    return image

def sprite(fish_id: str) -> Optional[Image.Image]:
    path = sprite_path(fish_id)
    if path is None:
        return None
    index = variant_index(fish_id)
    if index is None:
        return _load(str(path))
    return _styled(str(path), index)

@lru_cache(maxsize=256)
def _silhouette_cached(path_str: str, index: int) -> Optional[Image.Image]:
    image = _styled(path_str, index) if index else _load(path_str)
    if image is None:
        return None
    solid = Image.new('RGBA', image.size, (*SILHOUETTE_RGB, 255))
    solid.putalpha(image.getchannel('A'))
    return solid

def silhouette(fish_id: str) -> Optional[Image.Image]:
    path = sprite_path(fish_id)
    if path is None:
        return None
    return _silhouette_cached(str(path), variant_index(fish_id) or 0)

def icon(fish_id: str, size: int=64, locked: bool=False) -> Optional[Image.Image]:
    image = silhouette(fish_id) if locked else sprite(fish_id)
    if image is None:
        return None
    if image.size == (size, size):
        return image
    resample = Image.Resampling.NEAREST if size > image.width else Image.Resampling.LANCZOS
    return image.resize((size, size), resample)

def strip(fish_id: str, max_width: int=240, max_height: int=140, locked: bool=False) -> Optional[Image.Image]:
    image = silhouette(fish_id) if locked else sprite(fish_id)
    if image is None:
        return None
    bbox = image.getbbox()
    if bbox is None:
        return image
    cropped = image.crop(bbox)
    scale = min(max_width / cropped.width, max_height / cropped.height)
    size = (max(1, int(round(cropped.width * scale))), max(1, int(round(cropped.height * scale))))
    resample = Image.Resampling.NEAREST if scale >= 1 else Image.Resampling.LANCZOS
    return cropped.resize(size, resample)

def has_sprites() -> bool:
    return SPRITE_DIR.exists() and any(SPRITE_DIR.glob('*.png'))
