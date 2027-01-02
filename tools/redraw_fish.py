"""用 gpt-image-2.6 批量重绘真实鱼类像素图。

每次请求生成 6×4 共 24 条鱼，原图存到 .preview/fish_generation/sheets，
按固定网格裁切、去白底、保留主体，再覆盖 resources/fish_sprites/{id}.png。

用法（密钥只放环境变量，不写文件）::

    export NEWAPI_KEY=sk-...
    python tools/redraw_fish.py --water pond
    python tools/redraw_fish.py --all
    python tools/redraw_fish.py --extract-only --water pond

环境变量：
    NEWAPI_BASE  接口根地址，默认 https://newapi-shanghai.qianye.host
    NEWAPI_KEY   API Key
    NEWAPI_MODEL 默认 gpt-image-2.6
"""
import argparse
import base64
import io
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import List, Tuple

from PIL import Image, ImageDraw, ImageFont

PLUGIN_DIR = Path(__file__).resolve().parents[1]
if str(PLUGIN_DIR) not in sys.path:
    sys.path.insert(0, str(PLUGIN_DIR))

from FunUID.utils.data import BASE_FISH, WATERS  # noqa: E402
from FunUID.utils.fish_meta import SIZE_TIER_GUIDES, size_tier_index, size_tier_label, size_tier_pixels  # noqa: E402

OUT_DIR = PLUGIN_DIR / "resources" / "fish_sprites"
PREVIEW_DIR = PLUGIN_DIR / ".preview" / "fish_generation"
SHEET_DIR = PREVIEW_DIR / "sheets"
COLS, ROWS = 6, 4
PER_SHEET = COLS * ROWS
SHEET_SIZE = "1536x1024"
ICON_SIZE = 64


def water_batches() -> dict[str, List]:
    return {water: [fish for fish in BASE_FISH if fish.water == water] for water in WATERS}


def build_prompt(water: str, batch: List, cols: int = COLS, rows: int = ROWS) -> str:
    w = WATERS[water]
    lines = []
    for index, fish in enumerate(batch, 1):
        visual = fish.desc.replace("。", "").replace("，", ", ").strip()
        tier = size_tier_label(fish)
        guide = SIZE_TIER_GUIDES[size_tier_index(fish)]
        lines.append(f"{index}. [{tier} | {fish.length_cm:g}cm | {fish.weight_g:g}g | {guide}] "
            f"{fish.scientific} ({fish.name}) — {visual}")
    listing = "\n".join(lines)
    return (
        f"Create a {cols} columns by {rows} rows pixel-art sprite sheet containing {len(batch)} DIFFERENT real aquatic species. "
        f"One species per cell in exact row-major order. No cell is empty or skipped, and do not reorder species. "
        f"The grid must be exact: {cols} equal columns and {rows} equal rows.\n\n"
        f"Habitat theme: {w.name} — {w.desc}.\n\n"
        "Species in exact row-major order:\n"
        f"{listing}\n\n"
        "Art direction:\n"
        "- Cozy 16-bit retro game inventory icons; crisp hard square pixels, thick dark-brown 1-2px outline, "
        "limited natural palette, subtle scales/fins/shell texture, no anti-aliased smooth vector look.\n"
        "- Accurately preserve each real animal's recognizable silhouette, body proportions, fin shape, bill, barbels, "
        "antennae, claws, shell, spots or stripes. Do not make different species look like recolors of one generic fish.\n"
        "- Each entry begins with its real body-size class, standard length and weight. Use that size class to guide "
        "visual mass and proportions: micro species delicate and small, medium species ordinary table-fish size, "
        "giant and colossal species powerful and imposing. Draw every sprite at a consistent readable working size "
        "inside its own cell; final size-class scaling within the 64px icon is applied after extraction.\n"
        "- Side profile for fish, cetaceans, eels and crustaceans; three-quarter or top view only where appropriate "
        "for turtles, frogs, rays, octopus, squid and flatfish.\n"
        "- Every sprite is centered in its own cell, fully visible, with at least 18% pure-white margin on all sides. "
        "Long sturgeons, oarfishes, eels and squid must be compact enough to fit inside one cell without touching its borders. "
        "Never let a pixel cross the invisible midpoint between cells.\n"
        "- Pure solid white background #FFFFFF. Absolutely no text, letters, numbers, captions, labels, grid lines, "
        "cell borders, frames, watermark, shadow, glow, bubbles, water, plants or scenery.\n"
        "- Return one image only."
    )


def call_image_api(prompt: str, model: str, key: str, base: str) -> Tuple[Image.Image, dict]:
    url = base.rstrip("/") + "/v1/images/generations"
    payload = json.dumps({"model": model, "prompt": prompt, "size": SHEET_SIZE, "quality": "medium", "n": 1}).encode()
    req = urllib.request.Request(url, data=payload, headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=300) as resp:
            data = json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        body = exc.read().decode(errors="replace").replace(key, "***")
        raise RuntimeError(f"HTTP {exc.code}: {body[:500]}") from exc
    item = (data.get("data") or [{}])[0]
    b64 = item.get("b64_json")
    if not b64:
        raise RuntimeError("响应里没有 b64_json")
    raw = base64.b64decode(b64)
    image = Image.open(io.BytesIO(raw)).convert("RGB")
    usage = {"usage": data.get("usage"), "model": data.get("model") or model, "size": data.get("size") or SHEET_SIZE,
        "quality": data.get("quality") or "medium", "created": data.get("created"), "revised_prompt": item.get("revised_prompt")}
    return image, usage


def extract_icons(sheet: Image.Image, cols: int = COLS, rows: int = ROWS) -> List[Image.Image]:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from gen_sprites import _blobs, _pad_square, _slice
    rgba = sheet.convert("RGBA")
    width, height = rgba.size
    pixels = rgba.load()
    seen = bytearray(width * height)
    stack = []
    for x in range(width):
        for y in (0, height - 1):
            if min(pixels[x, y][:3]) >= 238 and not seen[y * width + x]:
                seen[y * width + x] = 1
                stack.append((x, y))
    for y in range(height):
        for x in (0, width - 1):
            if min(pixels[x, y][:3]) >= 238 and not seen[y * width + x]:
                seen[y * width + x] = 1
                stack.append((x, y))
    while stack:
        x, y = stack.pop()
        r, g, b, _a = pixels[x, y]
        pixels[x, y] = (r, g, b, 0)
        for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if 0 <= nx < width and 0 <= ny < height and not seen[ny * width + nx]:
                if min(pixels[nx, ny][:3]) >= 238:
                    seen[ny * width + nx] = 1
                    stack.append((nx, ny))
    blobs = _blobs(rgba)
    picked = []
    for x0, y0, x1, y1, area, _cells in blobs:
        bw, bh = x1 - x0 + 1, y1 - y0 + 1
        if area < max(120, width * height * 0.00035):
            continue
        if (bw <= 3 and bh >= height * 0.25) or (bh <= 3 and bw >= width * 0.25):
            continue
        picked.append((x0, y0, x1, y1, area))
    expected = cols * rows
    if len(picked) == expected:
        cell_w, cell_h = width / cols, height / rows
        assigned = {}
        ok = True
        for blob in picked:
            cx, cy = (blob[0] + blob[2]) / 2, (blob[1] + blob[3]) / 2
            col, row = min(cols - 1, int(cx / cell_w)), min(rows - 1, int(cy / cell_h))
            index = row * cols + col
            if index in assigned:
                ok = False
                break
            assigned[index] = blob
        if ok and len(assigned) == expected:
            icons = []
            for index in range(expected):
                x0, y0, x1, y1, _area = assigned[index]
                # 用整个连通域裁切，不按格子边界硬切，保留嘴、须、尾和触腕。
                piece = rgba.crop((max(0, x0 - 1), max(0, y0 - 1), min(width, x1 + 2), min(height, y1 + 2)))
                icons.append(_pad_square(piece, margin=0.08).resize((ICON_SIZE, ICON_SIZE), Image.Resampling.LANCZOS))
            return icons
    # 模型漏画/粘连时保留旧方案，由调用方检查异常。
    return _slice(sheet, cols, rows)[:expected]


def icon_quality(icon: Image.Image) -> Tuple[float, int, int, int]:
    rgba = icon.convert("RGBA")
    px = rgba.load()
    total = rgba.width * rgba.height
    opaque = sum(1 for y in range(rgba.height) for x in range(rgba.width) if px[x, y][3] > 40)
    bbox = rgba.getbbox()
    if bbox is None:
        return 0.0, 0, 0, 0
    width, height = bbox[2] - bbox[0], bbox[3] - bbox[1]
    margin = min(bbox[0], bbox[1], rgba.width - bbox[2], rgba.height - bbox[3])
    return opaque / total, width, height, margin


def apply_size_tier(icon: Image.Image, fish) -> Image.Image:
    """归一化到 64 像素后，按真实体型档限制鱼体最大边长并居中。"""
    rgba = icon.convert("RGBA")
    bbox = rgba.getbbox()
    if bbox is None:
        return Image.new("RGBA", (ICON_SIZE, ICON_SIZE), (0, 0, 0, 0))
    trimmed = rgba.crop(bbox)
    target = max(1, size_tier_pixels(fish))
    ratio = min(target / trimmed.width, target / trimmed.height)
    size = (max(1, round(trimmed.width * ratio)), max(1, round(trimmed.height * ratio)))
    scaled = trimmed.resize(size, Image.Resampling.LANCZOS)
    canvas = Image.new("RGBA", (ICON_SIZE, ICON_SIZE), (0, 0, 0, 0))
    canvas.alpha_composite(scaled, ((ICON_SIZE - size[0]) // 2, (ICON_SIZE - size[1]) // 2))
    return canvas


def save_contact(batch: List, icons: List[Image.Image], tag: str, save_dir: Path, cols: int = COLS) -> None:
    scale, pad, label_h = 3, 12, 20
    cell = ICON_SIZE * scale + pad * 2
    rows = max(1, (len(batch) + cols - 1) // cols)
    canvas = Image.new("RGB", (cols * cell, rows * (cell + label_h)), (247, 242, 231))
    draw = ImageDraw.Draw(canvas)
    try:
        font = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 13)
    except OSError:
        font = ImageFont.load_default()
    for index, (fish, icon) in enumerate(zip(batch, icons)):
        row, col = divmod(index, cols)
        x = col * cell + pad
        y = row * (cell + label_h) + pad
        enlarged = icon.resize((ICON_SIZE * scale, ICON_SIZE * scale), Image.Resampling.NEAREST)
        canvas.paste(enlarged, (x, y), enlarged)
        draw.text((col * cell + cell // 2, row * (cell + label_h) + cell + 2),
            f"{fish.id} {fish.name} {size_tier_label(fish)}",
            font=font, fill=(42, 51, 59), anchor="ma")
    canvas.save(save_dir / f"contact_{tag}.png")


def process_chunk(water: str, chunk_index: int, extract_only: bool, force: bool, save_dir: Path,
    tail: bool = False, redraw: bool = False) -> dict:
    all_batch = water_batches()[water]
    if tail:
        batch = all_batch[-6:]
        cols, rows = 3, 2
        tag = f"{water}_tail_{batch[-1].id}"
    else:
        batch = all_batch[chunk_index * PER_SHEET:(chunk_index + 1) * PER_SHEET]
        if len(batch) != PER_SHEET:
            raise RuntimeError(f"{water} 第 {chunk_index + 1} 批不足 {PER_SHEET} 条")
        cols, rows = COLS, ROWS
        tag = water if chunk_index == 0 else f"{water}_{chunk_index + 1}"
    targets_exist = all((OUT_DIR / f"{fish.id}.png").exists() for fish in batch)
    if targets_exist and not force and not extract_only and not redraw:
        print(f"[{tag}] {len(batch)} 张目标图已存在，跳过（--force 可重做）")
        return {"water": water, "tag": tag, "count": 0, "bad": [], "skipped": True}
    sheet_path = SHEET_DIR / f"{tag}.png"
    meta_path = SHEET_DIR / f"{tag}.json"
    if not sheet_path.exists() or redraw:
        if extract_only:
            raise FileNotFoundError(sheet_path)
        key = os.environ.get("NEWAPI_KEY", "")
        if not key:
            raise RuntimeError("缺少 NEWAPI_KEY 环境变量")
        base = os.environ.get("NEWAPI_BASE", "https://newapi-shanghai.qianye.host")
        model = os.environ.get("NEWAPI_MODEL", "gpt-image-2.6")
        prompt = build_prompt(water, batch, cols, rows)
        started = time.time()
        image, meta = call_image_api(prompt, model, key, base)
        SHEET_DIR.mkdir(parents=True, exist_ok=True)
        image.save(sheet_path)
        meta.update({"water": water, "tag": tag, "cols": cols, "rows": rows,
            "elapsed": round(time.time() - started, 1), "ids": [f.id for f in batch]})
        meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[{tag}] 已生成 {sheet_path.name}，耗时 {meta['elapsed']}s，usage={meta.get('usage')}")
    sheet = Image.open(sheet_path).convert("RGB")
    icons = [apply_size_tier(icon, fish) for fish, icon in zip(batch, extract_icons(sheet, cols, rows))]
    save_contact(batch, icons, tag, save_dir, cols)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    report = []
    seen = {}
    for fish, icon in zip(batch, icons):
        ratio, width, height, margin = icon_quality(icon)
        digest = str(hash(icon.tobytes()))
        duplicate = digest in seen
        seen[digest] = fish.id
        target = OUT_DIR / f"{fish.id}.png"
        icon.save(target)
        report.append({"id": fish.id, "name": fish.name, "opaque_ratio": round(ratio, 3), "bbox_width": width,
            "bbox_height": height, "margin": margin, "size_tier": size_tier_label(fish),
            "target_px": size_tier_pixels(fish), "duplicate": duplicate})
    (save_dir / f"report_{tag}.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    # 小体型鱼在 64px 画布中占比本来较低，按档位校验最大边、边距和空白，而不是沿用满幅阈值。
    bad = [r for r in report if r["duplicate"] or r["opaque_ratio"] < 0.02 or r["margin"] < 1
        or abs(max(r["bbox_width"], r["bbox_height"]) - r["target_px"]) > 2]
    print(f"[{tag}] 切出 {len(icons)} 张，疑似异常 {len(bad)} 张")
    for row in bad:
        print("  CHECK", row)
    return {"water": water, "tag": tag, "count": len(icons), "bad": bad}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--water", choices=list(WATERS))
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--extract-only", action="store_true")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--redraw", action="store_true", help="忽略已有拼图，重新调用图像接口生成")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--tail", action="store_true", help="只重画该水域最后 6 种，用 3×2 大格避免长鱼被裁切")
    args = parser.parse_args()
    waters = list(WATERS) if args.all else [args.water] if args.water else []
    if not waters:
        parser.error("请指定 --water 或 --all")
    if args.dry_run:
        for water in waters:
            batch = water_batches()[water][-6:] if args.tail else water_batches()[water][:PER_SHEET]
            cols, rows = (3, 2) if args.tail else (COLS, ROWS)
            print(f"\n===== {water} =====\n{build_prompt(water, batch, cols, rows)}")
        return 0
    PREVIEW_DIR.mkdir(parents=True, exist_ok=True)
    results = []
    for water in waters:
        if args.tail:
            results.append(process_chunk(water, 0, args.extract_only, args.force, PREVIEW_DIR, tail=True,
                redraw=args.redraw))
            continue
        chunks = max(1, (len(water_batches()[water]) + PER_SHEET - 1) // PER_SHEET)
        for chunk_index in range(chunks):
            results.append(process_chunk(water, chunk_index, args.extract_only, args.force, PREVIEW_DIR,
                redraw=args.redraw))
    print(json.dumps(results, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
