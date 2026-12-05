"""FunUID 小猪资源：从官方资源清单同步图鉴与立绘。

原版（rollpig-plus）的资源走 Cloud 清单增量同步：``manifest.json`` 里列出
每个文件的相对路径 / 大小 / sha256，插件只下缺的和变了的。

这里保留同一套思路，但落点改成 **本插件自己的数据目录**：

```
data/FunUID/pig_resources/
├── manifest.json          ← 上次同步的清单（也算版本标记）
├── pig.json               ← 图鉴（官方版 231 只，比内置的 165 只新）
├── pig_rules.json         ← 可烤 / 熟食 / 已吃等规则
├── pig_ex_variants.json   ← EX 差分：立绘 + 差分文案
└── images/                ← 立绘（png）
```

**为什么放 data 而不是 resources**：这是「会更新」的运行期资源，
和插件代码分开才不会在升级插件时被覆盖。

网络失败一律走 ``asyncio.gather(..., return_exceptions=True)`` 取异常，
不用 ``try/except``（插件红线，见 DESIGN §2.1）。本地文件的读写/解析容错
不在此列：损坏文件只告警并回落，不崩命令。
"""

import os
import json
import asyncio
import hashlib
from typing import Dict, List, Tuple, Optional, TypedDict
from pathlib import Path
from dataclasses import dataclass

import httpx

from gsuid_core.logger import logger

from ..funuid_config import cfg_str, cfg_bool
from ..utils.lifecycle import track_tasks
from ..utils.resource.RESOURCE_PATH import MAIN_PATH, PLUGIN_ROOT

MANIFEST_DEFAULT = "https://pig.felislab.cc/resources/rollpig/manifest.json"
USER_AGENT = "FunUID (+gsuid_core plugin)"

RESOURCE_DIR: Path = MAIN_PATH / "pig_resources"
IMAGE_DIR: Path = RESOURCE_DIR / "images"
MANIFEST_PATH: Path = RESOURCE_DIR / "manifest.json"
BUNDLED_CATALOG: Path = PLUGIN_ROOT / "resources" / "pig.json"

# 路径逃逸校验用的绝对根（resolve 一次，清单里每项都对照它）
_RESOURCE_ROOT: Path = RESOURCE_DIR.resolve()

# 手动同步与 ensure_ready 的后台同步共用一把锁，避免并发写同一批文件
_SYNC_LOCK = asyncio.Lock()

# 一次并发下载多少个文件
BATCH = 8


class Pig(TypedDict):
    """图鉴里的一只猪。"""

    id: str
    name: str
    description: str
    analysis: str


class VariantLevel(TypedDict):
    """某个 EX 等级对应的差分（文案必有，立绘可能没有）。"""

    image: str
    description: str
    analysis: str


class SyncResult(TypedDict):
    """一次同步的结果，命令层直接拿去拼消息。"""

    ok: bool
    version: str
    total: int
    downloaded: int
    skipped: int
    failed: int
    dir: str


@dataclass
class Appearance:
    """某只猪在某个 EX 等级下「应该长什么样、说什么话」。"""

    description: str
    analysis: str
    image: Optional[Path]


_CATALOG: List[Pig] = []
_CATALOG_SOURCE = ""
_VARIANTS: Dict[str, Dict[int, VariantLevel]] = {}
_VARIANTS_SOURCE = ""
_IMAGE_INDEX: Dict[str, str] = {}
_INDEX_SOURCE = ""
_SYNC_TASK: Optional[asyncio.Task] = None
track_tasks("pig_sync", lambda: [_SYNC_TASK] if _SYNC_TASK is not None else [])


# ---------------- 路径与清单 ----------------


def manifest_url() -> str:
    configured = cfg_str("pig_resource_url").strip()
    return configured or MANIFEST_DEFAULT


def catalog_path() -> Path:
    """优先用同步下来的图鉴，没有再退回插件内置的那份。"""
    synced = RESOURCE_DIR / "pig.json"
    if synced.exists():
        return synced
    return BUNDLED_CATALOG


def has_images() -> bool:
    return IMAGE_DIR.is_dir() and any(IMAGE_DIR.iterdir())


# ---------------- 解析 ----------------


class FileEntry(TypedDict):
    path: str
    size: int
    sha256: str


def _safe_relative(path: str) -> Optional[Path]:
    """相对路径 → 资源目录内的绝对路径；越界（``..``、盘符、绝对路径）拒绝。"""
    if not (".." in path or path.startswith("/") or path.startswith("\\")):
        target = (RESOURCE_DIR / path).resolve()
        if target.is_relative_to(_RESOURCE_ROOT):
            return target
    logger.warning(f"[FunUID] 小猪资源路径越界，已跳过: {path}")
    return None


def _as_entry(item: object) -> Optional[FileEntry]:
    """把清单里的一项规范成 ``FileEntry``；路径可疑的一律丢掉。"""
    if not isinstance(item, dict):
        return None

    path = item.get("path")
    size = item.get("size")
    digest = item.get("sha256")
    if not isinstance(path, str) or not path:
        return None
    if _safe_relative(path) is None:
        return None
    if not isinstance(size, int) or size < 0:
        return None
    return {"path": path, "size": size, "sha256": digest if isinstance(digest, str) else ""}


def _collect_entries(manifest: object) -> Tuple[List[FileEntry], str]:
    """从清单里捞出所有要下载的文件与资源版本号。"""
    if not isinstance(manifest, dict):
        return [], ""

    version = manifest.get("resource_version")
    entries: List[FileEntry] = []

    for key in ("images", "variant_images"):
        value = manifest.get(key)
        if isinstance(value, list):
            entries.extend(entry for entry in map(_as_entry, value) if entry is not None)

    single = _as_entry(manifest.get("pig_json"))
    if single is not None:
        entries.append(single)

    optional = manifest.get("optional_files")
    if isinstance(optional, dict):
        for value in optional.values():
            entry = _as_entry(value)
            if entry is not None:
                entries.append(entry)

    return entries, version if isinstance(version, str) else ""


def _as_pig(item: object) -> Optional[Pig]:
    if not isinstance(item, dict):
        return None

    raw_id = item.get("id")
    name = item.get("name")
    if not isinstance(raw_id, str) or not raw_id or not isinstance(name, str) or not name:
        return None

    description = item.get("description")
    analysis = item.get("analysis")
    return {
        "id": raw_id,
        "name": name.strip(),
        "description": description.strip() if isinstance(description, str) else "",
        "analysis": analysis.strip() if isinstance(analysis, str) else "",
    }


def _as_variant_level(item: object) -> Optional[VariantLevel]:
    if not isinstance(item, dict):
        return None

    image = item.get("image")
    description = item.get("description")
    analysis = item.get("analysis")
    if not isinstance(description, str) and not isinstance(analysis, str):
        return None
    return {
        "image": image.strip() if isinstance(image, str) else "",
        "description": description.strip() if isinstance(description, str) else "",
        "analysis": analysis.strip() if isinstance(analysis, str) else "",
    }


# ---------------- 读取（带缓存） ----------------


def _load_json(path: Path) -> object:
    """读 JSON；损坏/读不了只告警并返回 None，不崩所有小猪命令。"""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        logger.warning(f"[FunUID] 小猪资源文件损坏或不可读: {path}（{exc}）")
        return None


def catalog() -> List[Pig]:
    """图鉴（同步目录优先，否则内置）。文件换了会自动重读。"""
    global _CATALOG, _CATALOG_SOURCE

    path = catalog_path()
    key = str(path)
    if _CATALOG and _CATALOG_SOURCE == key:
        return _CATALOG

    _CATALOG_SOURCE = key
    _CATALOG = []
    if not path.exists():
        return _CATALOG

    raw = _load_json(path)
    if not isinstance(raw, list) and path != BUNDLED_CATALOG and BUNDLED_CATALOG.exists():
        # 同步下来的图鉴坏了：退回插件内置那份，命令还能玩
        raw = _load_json(BUNDLED_CATALOG)
    if not isinstance(raw, list):
        return _CATALOG
    _CATALOG = [pig for pig in map(_as_pig, raw) if pig is not None]
    return _CATALOG


def pig_of(pig_id: str) -> Optional[Pig]:
    for pig in catalog():
        if pig["id"] == pig_id:
            return pig
    return None


def variants() -> Dict[str, Dict[int, VariantLevel]]:
    """EX 差分表：``{pig_id: {level: VariantLevel}}``。"""
    global _VARIANTS, _VARIANTS_SOURCE

    path = RESOURCE_DIR / "pig_ex_variants.json"
    key = str(path)
    if _VARIANTS and _VARIANTS_SOURCE == key:
        return _VARIANTS

    _VARIANTS_SOURCE = key
    _VARIANTS = {}
    if not path.exists():
        return _VARIANTS

    raw = _load_json(path)
    if not isinstance(raw, dict):
        return _VARIANTS
    pigs = raw.get("pigs")
    if not isinstance(pigs, dict):
        return _VARIANTS

    for pig_id, payload in pigs.items():
        if not isinstance(pig_id, str) or not isinstance(payload, dict):
            continue
        levels = payload.get("levels")
        if not isinstance(levels, dict):
            continue
        table: Dict[int, VariantLevel] = {}
        for raw_level, value in levels.items():
            if not raw_level.isdigit():
                continue
            level = _as_variant_level(value)
            if level is not None:
                table[int(raw_level)] = level
        if table:
            _VARIANTS[pig_id] = table
    return _VARIANTS


def _image_index() -> Dict[str, str]:
    """``pig_id -> 文件名``，从同步时保存的清单里读（清单缺失时按 ``<id>.png`` 猜）。"""
    global _IMAGE_INDEX, _INDEX_SOURCE

    key = str(MANIFEST_PATH)
    if _IMAGE_INDEX and _INDEX_SOURCE == key:
        return _IMAGE_INDEX

    _INDEX_SOURCE = key
    _IMAGE_INDEX = {}
    if not MANIFEST_PATH.exists():
        return _IMAGE_INDEX

    raw = _load_json(MANIFEST_PATH)
    if not isinstance(raw, dict):
        return _IMAGE_INDEX
    images = raw.get("images")
    if not isinstance(images, list):
        return _IMAGE_INDEX

    for item in images:
        if not isinstance(item, dict):
            continue
        pig_id = item.get("id")
        filename = item.get("filename")
        if isinstance(pig_id, str) and isinstance(filename, str) and pig_id and filename:
            _IMAGE_INDEX[pig_id] = filename
    return _IMAGE_INDEX


def image_path(pig_id: str, level: int = 0) -> Optional[Path]:
    """立绘路径：优先取「不超过当前等级的最高差分」，否则取基础立绘。"""
    levels = variants().get(pig_id, {})
    chosen = 0
    for candidate in sorted(levels):
        if candidate <= level and levels[candidate]["image"]:
            chosen = candidate

    if chosen:
        variant = IMAGE_DIR / levels[chosen]["image"]
        if variant.exists():
            return variant

    filename = _image_index().get(pig_id, f"{pig_id}.png")
    base = IMAGE_DIR / filename
    return base if base.exists() else None


def appearance(pig: Pig, level: int) -> Appearance:
    """按 EX 等级取「立绘 + 文案」；差分文案存在时覆盖基础文案。"""
    levels = variants().get(pig["id"], {})
    chosen = 0
    for candidate in sorted(levels):
        if candidate <= level:
            chosen = candidate

    description = pig["description"]
    analysis = pig["analysis"]
    if chosen:
        variant = levels[chosen]
        if variant["description"]:
            description = variant["description"]
        if variant["analysis"]:
            analysis = variant["analysis"]

    return Appearance(description=description, analysis=analysis, image=image_path(pig["id"], level))


# ---------------- 同步 ----------------


async def _get(client: httpx.AsyncClient, url: str) -> httpx.Response:
    return await client.get(url)


async def _parse_json(text: str) -> object:
    return json.loads(text)


def _sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _target_path(relative: str) -> Optional[Path]:
    """把清单里的相对路径映射到资源目录；越界的直接拒绝。"""
    return _safe_relative(relative)


async def _download_one(client: httpx.AsyncClient, base: str, entry: FileEntry) -> str:
    """下载单个文件，返回 ``downloaded`` / ``skipped`` / ``failed``。"""
    target = _target_path(entry["path"])
    if target is None:
        return "failed"

    if target.exists() and target.stat().st_size == entry["size"]:
        # 尺寸相同也可能是坏文件：manifest 给了 hash 就再校验一次，坏了重下自愈
        if not entry["sha256"]:
            return "skipped"
        try:
            if _sha256(await asyncio.to_thread(target.read_bytes)) == entry["sha256"]:
                return "skipped"
        except OSError:
            pass  # 读不了就当坏了，走重下

    (response,) = await asyncio.gather(_get(client, f"{base}/{entry['path']}"), return_exceptions=True)
    if isinstance(response, BaseException) or response.status_code != 200:
        logger.warning(f"[FunUID] 小猪资源下载失败: {entry['path']}")
        return "failed"

    payload = response.content
    if entry["sha256"] and _sha256(payload) != entry["sha256"]:
        logger.warning(f"[FunUID] 小猪资源校验失败: {entry['path']}")
        return "failed"

    target.parent.mkdir(parents=True, exist_ok=True)
    # 先写临时文件再原子替换：中途断电/并发读不会读到半截文件
    tmp = target.with_name(f".{target.name}.tmp")
    await asyncio.to_thread(tmp.write_bytes, payload)
    await asyncio.to_thread(os.replace, tmp, target)
    return "downloaded"


async def sync(force: bool = False) -> SyncResult:
    """按清单同步资源。``force=True`` 时忽略本地文件直接重下。

    模块级锁单飞：手动同步与 ``ensure_ready`` 的后台同步不会并发写同一批文件。
    """
    async with _SYNC_LOCK:
        return await _sync_locked(force)


async def _sync_locked(force: bool) -> SyncResult:
    url = manifest_url()
    base = url.rsplit("/", 1)[0]
    result = SyncResult(
        ok=False, version="", total=0, downloaded=0, skipped=0, failed=0, dir=str(RESOURCE_DIR)
    )

    if force:
        _forget_cache()

    async with httpx.AsyncClient(
        timeout=30.0, follow_redirects=True, headers={"User-Agent": USER_AGENT}
    ) as client:
        (manifest_response,) = await asyncio.gather(_get(client, url), return_exceptions=True)
        if isinstance(manifest_response, BaseException) or manifest_response.status_code != 200:
            logger.warning(f"[FunUID] 小猪资源清单获取失败: {url}")
            return result

        (manifest,) = await asyncio.gather(
            _parse_json(manifest_response.text), return_exceptions=True
        )
        if isinstance(manifest, BaseException):
            logger.warning("[FunUID] 小猪资源清单解析失败")
            return result

        entries, version = _collect_entries(manifest)
        result["version"] = version
        result["total"] = len(entries)
        if not entries:
            return result

        counts = {"downloaded": 0, "skipped": 0, "failed": 0}
        for start in range(0, len(entries), BATCH):
            batch = entries[start : start + BATCH]
            outcomes = await asyncio.gather(
                *(_download_one(client, base, entry) for entry in batch)
            )
            for outcome in outcomes:
                counts[outcome] = counts.get(outcome, 0) + 1

        RESOURCE_DIR.mkdir(parents=True, exist_ok=True)
        # 清单也走临时文件 + 原子替换，避免读到半截 JSON
        tmp = MANIFEST_PATH.with_name(".manifest.json.tmp")
        await asyncio.to_thread(
            tmp.write_text, json.dumps(manifest, ensure_ascii=False), encoding="utf-8"
        )
        await asyncio.to_thread(os.replace, tmp, MANIFEST_PATH)

    result["downloaded"] = counts["downloaded"]
    result["skipped"] = counts["skipped"]
    result["failed"] = counts["failed"]
    result["ok"] = counts["failed"] == 0
    _forget_cache()
    logger.info(
        f"[FunUID] 小猪资源同步完成 version={result['version']} "
        f"下载 {result['downloaded']} / 跳过 {result['skipped']} / 失败 {result['failed']}"
    )
    return result


def _forget_cache() -> None:
    """同步后让图鉴 / 差分 / 图片索引重新读盘。"""
    global _CATALOG, _CATALOG_SOURCE, _VARIANTS, _VARIANTS_SOURCE
    global _IMAGE_INDEX, _INDEX_SOURCE

    _CATALOG = []
    _CATALOG_SOURCE = ""
    _VARIANTS = {}
    _VARIANTS_SOURCE = ""
    _IMAGE_INDEX = {}
    _INDEX_SOURCE = ""


def _retire(task: asyncio.Task) -> None:
    if not task.cancelled():
        task.exception()


async def ensure_ready() -> bool:
    """命令入口用：资源齐了返回 True；没齐就后台拉一次并返回 False。"""
    global _SYNC_TASK

    if catalog_path().exists() and has_images():
        return True

    if not cfg_bool("pig_resource_auto_sync"):
        return False

    if _SYNC_TASK is None or _SYNC_TASK.done():
        _SYNC_TASK = asyncio.create_task(sync())
        _SYNC_TASK.add_done_callback(_retire)
    return False
