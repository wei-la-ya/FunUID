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
        lines.append(f"{index}. {fish.scientific} ({fish.name}) — {visual}")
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
    # 复用现有实现的去白底、保留最大主体、方形留边逻辑。
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from gen_sprites import _slice
    icons = _slice(sheet, cols, rows)
    if len(icons) != cols * rows:
        raise RuntimeError(f"裁切数量错误：{len(icons)}")
    return icons


def icon_quality(icon: Image.Image) -> Tuple[float, int]:
    rgba = icon.convert("RGBA")
    px = rgba.load()
    total = rgba.width * rgba.height
    opaque = sum(1 for y in range(rgba.height) for x in range(rgba.width) if px[x, y][3] > 40)
    return opaque / total, rgba.getbbox()[2] - rgba.getbbox()[0] if rgba.getbbox() else 0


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
        draw.text((col * cell + cell // 2, row * (cell + label_h) + cell + 2), f"{fish.id} {fish.name}",
            font=font, fill=(42, 51, 59), anchor="ma")
    canvas.save(save_dir / f"contact_{tag}.png")


def process_water(water: str, extract_only: bool, force: bool, save_dir: Path, tail: bool = False) -> dict:
    batch = water_batches()[water]
    if tail:
        batch = batch[-6:]
        cols, rows = 3, 2
        tag = f"{water}_tail"
    else:
        if len(batch) != PER_SHEET:
            raise RuntimeError(f"{water} 应有 {PER_SHEET} 条，实际 {len(batch)}")
        cols, rows = COLS, ROWS
        tag = water
    sheet_path = SHEET_DIR / f"{tag}.png"
    meta_path = SHEET_DIR / f"{tag}.json"
    if not sheet_path.exists():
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
    icons = extract_icons(sheet, cols, rows)
    save_contact(batch, icons, tag, save_dir, cols)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    report = []
    seen = {}
    for fish, icon in zip(batch, icons):
        ratio, width = icon_quality(icon)
        digest = str(hash(icon.tobytes()))
        duplicate = digest in seen
        seen[digest] = fish.id
        target = OUT_DIR / f"{fish.id}.png"
        icon.save(target)
        report.append({"id": fish.id, "name": fish.name, "opaque_ratio": round(ratio, 3), "bbox_width": width,
            "duplicate": duplicate})
    (save_dir / f"report_{tag}.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    bad = [r for r in report if r["opaque_ratio"] < 0.08 or r["bbox_width"] < 20 or r["duplicate"]]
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
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--tail", action="store_true", help="只重画该水域最后 6 种，用 3×2 大格避免长鱼被裁切")
    args = parser.parse_args()
    waters = list(WATERS) if args.all else [args.water] if args.water else []
    if not waters:
        parser.error("请指定 --water 或 --all")
    if args.dry_run:
        for water in waters:
            batch = water_batches()[water][-6:] if args.tail else water_batches()[water]
            cols, rows = (3, 2) if args.tail else (COLS, ROWS)
            print(f"\n===== {water} =====\n{build_prompt(water, batch, cols, rows)}")
        return 0
    PREVIEW_DIR.mkdir(parents=True, exist_ok=True)
    results = []
    for water in waters:
        results.append(process_water(water, args.extract_only, args.force, PREVIEW_DIR, tail=args.tail))
    print(json.dumps(results, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
