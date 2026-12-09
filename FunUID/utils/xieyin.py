"""FunUID 谐音梗猜谜（玩法对齐 baiyifei61-cmd/xyg-plugin）。

**规则（与 xyg 一致）**

- `#谐音梗挑战`：出新题，**直接覆盖**当前题；每题 **100 秒**
- `抢答 <答案>`：答案去空格比较，原词或谐音后词都算对
  - 答对：关闭本题 → 答对 +1、抢答成功 +1 → 本轮其他参与者「被抢答」+1
    → 播报耗时 → **立刻发下一题**
  - 答错：答错 +1，把答题者记进本轮参与者，回「答案不对」+ 剩余秒数
- `#查看答案`：公布答案 → 关闭本题 → 立刻发下一题
- `#谐音梗排行榜`：**全局** TOP10（跨群按人汇总答对数）
- `#我的战绩` / `#游玩次数`：答对 / 抢答 / 被抢答 / 答错
- `#结束挑战`：关闭当前题

**工程实现（沿用本插件做法）**

- 局内状态（题目 / 参与者 / 计时）放进程内存，重启即作废
- 战绩落 ``FunXieyinScore``（字段对齐 xyg 的 ``scores`` 表）
- 图片优先本地图包，缺图按 ``resources/xieyin_image_urls.json`` 远程兜底
- 100 秒到点由后台任务公布答案（xyg 只在有人抢答时才发现超时，这里更主动）
"""

import os
import json
import time
import base64
import random
import shutil
import asyncio
import unicodedata
from typing import Set, Dict, List, Tuple, Optional, TypedDict
from pathlib import Path
from dataclasses import field, dataclass

import httpx

from gsuid_core.bot import Bot
from gsuid_core.logger import logger
from gsuid_core.models import Message
from gsuid_core.server import on_core_start

from ..utils.msg import btn, nav, tip, panel, at_head, text_msg, with_image, buttons_message
from ..utils.points import point_line, award_points
from ..funuid_config import cfg_int, cfg_str, cfg_bool
from ..utils.adapter import is_rich, is_private_context
from ..utils.cooldown import master_exempt
from ..utils.lifecycle import TaskGroup
from ..utils.rank_card import (
    RANK_LIMIT,
    RankRow,
    RankDelivery,
    rank_card,
    my_rank_line,
)
from ..utils.event_fields import short_uid
from ..utils.database.models import FunXieyinScore
from ..utils.resource.RESOURCE_PATH import MAIN_PATH, PLUGIN_ROOT


class Level(TypedDict):
    """题库里的一道题（字段名沿用原版，减少对照成本）。"""

    id: int
    answer: str
    pun_word: str
    punned: str
    category: str


@dataclass
class Round:
    """进行中的一局。"""

    level: Level
    started_at: float
    bot: Optional[Bot]
    # 本轮参与过抢答的人（答错才会进这里），用于「被抢答」结算
    participants: Dict[str, str] = field(default_factory=dict)
    solved: bool = False
    # 出题人：群聊里只有他能「结束挑战」
    starter_id: str = ""


@dataclass
class Delivery:
    """一次要发的东西：可选的双格图 + 文字面板。"""

    image: Optional[bytes]
    messages: List[Message]


LEVELS_PATH: Path = PLUGIN_ROOT / "resources" / "xieyin_levels.json"
URLS_PATH: Path = PLUGIN_ROOT / "resources" / "xieyin_image_urls.json"
DEFAULT_IMAGE_DIR: Path = PLUGIN_ROOT / "resources" / "xieyin_images"
# 题面配的横幅（回答正确 / 答案揭晓），随插件发布
BANNER_DIR: Path = PLUGIN_ROOT / "resources" / "xieyin_banner"
# 远程兜底图下载到这里，之后直接复用
REMOTE_DIR: Path = MAIN_PATH / "xieyin_remote"
USER_AGENT = "FunUID (+gsuid_core plugin)"
IMAGE_BUCKETS = (
    "1-1000",
    "1001-2000",
    "2001-3000",
    "3001-4000",
    "4001-5000",
    "5001-6000",
    "6001-7000",
    "7001-8000",
    "10001-12000",
)

# 群 key -> 进行中的一局
ROUNDS: Dict[str, Round] = {}
# 群 key -> 上次出题时间（monotonic）
COOLDOWN: Dict[str, float] = {}
# 后台任务（超时公布）必须持有引用，否则可能被 GC
TASKS = TaskGroup("谐音梗")
# 正在出题的群：同一秒内连点几次（或多个人同时发）时，靠它挡住第二次。
# 冷却秒数可配成 0，所以不能只依赖 COOLDOWN。
_PENDING: Set[str] = set()

_LEVELS: List[Level] = []
_LEVELS_LOADED = False
_IMAGES: Dict[int, Dict[int, Path]] = {}
_IMAGES_LOADED = False
_URLS: Dict[int, Tuple[str, str]] = {}
_URLS_LOADED = False


# ---------------- 题库与图片 ----------------


def _as_level(item: object) -> Optional[Level]:
    """把题库里的一项规范成 ``Level``；结构不对就丢掉。"""
    if not isinstance(item, dict):
        return None

    raw_id = item.get("id")
    answer = item.get("original_phrase")
    if not isinstance(raw_id, int) or not isinstance(answer, str) or not answer.strip():
        return None

    pun_word = item.get("pun_word")
    punned = item.get("punned_phrase")
    category = item.get("category")
    return {
        "id": raw_id,
        "answer": answer.strip(),
        "pun_word": pun_word.strip() if isinstance(pun_word, str) else "",
        "punned": punned.strip() if isinstance(punned, str) else "",
        "category": category.strip() if isinstance(category, str) else "",
    }


async def levels() -> List[Level]:
    """读取题库（首次调用时加载，之后走内存）；坏题库不炸出题。"""
    global _LEVELS, _LEVELS_LOADED
    if _LEVELS_LOADED:
        return _LEVELS

    _LEVELS_LOADED = True
    if not LEVELS_PATH.exists():
        return _LEVELS

    try:
        raw = json.loads(await asyncio.to_thread(LEVELS_PATH.read_text, encoding="utf-8"))
    except (OSError, ValueError) as exc:
        logger.warning(f"[FunUID] 谐音梗题库加载失败: {exc}")
        return _LEVELS
    if not isinstance(raw, list):
        return _LEVELS
    _LEVELS = [level for level in map(_as_level, raw) if level is not None]
    return _LEVELS


# 图包已离线压成 360px JPEG（仓库里只放这份，避免每次出题现缩）
IMAGE_SUFFIXES: Tuple[str, ...] = (".jpg", ".png")


def _scan_images(base: Path) -> Dict[int, Dict[int, Path]]:
    """扫 ``w{id}-1.jpg`` / ``w{id}-2.jpg``，还原原版的 imageMap。

    ``.jpg`` 优先（体积小、免现缩），``.png`` 作为兼容回退。
    """
    found: Dict[int, Dict[int, Path]] = {}
    for bucket in IMAGE_BUCKETS:
        folder = base / bucket
        if not folder.is_dir():
            continue
        for file in sorted(folder.iterdir()):
            name = file.name
            suffix = file.suffix.lower()
            if not name.startswith("w") or suffix not in IMAGE_SUFFIXES:
                continue
            head, _, tail = name[1 : -len(suffix)].partition("-")
            if not head.isdigit() or not tail.isdigit():
                continue
            index, part = int(head), int(tail)
            current = found.setdefault(index, {})
            # .jpg 覆盖 .png
            if part not in current or suffix == ".jpg":
                current[part] = file
    return found


async def image_map() -> Dict[int, Dict[int, Path]]:
    """图片映射（目录扫描丢到线程里，避免卡事件循环）。"""
    global _IMAGES, _IMAGES_LOADED
    if _IMAGES_LOADED:
        return _IMAGES

    _IMAGES_LOADED = True
    configured = cfg_str("xieyin_image_dir").strip()
    base = Path(configured) if configured else DEFAULT_IMAGE_DIR
    if not base.is_dir():
        return _IMAGES

    _IMAGES = await asyncio.to_thread(_scan_images, base)
    return _IMAGES


def image_urls() -> Dict[int, Tuple[str, str]]:
    """题库自带的图片 URL（xyg-plugin 的 ``levels.db`` 导出，只作兜底）。"""
    global _URLS, _URLS_LOADED
    if _URLS_LOADED:
        return _URLS

    _URLS_LOADED = True
    if not URLS_PATH.exists():
        return _URLS

    try:
        raw = json.loads(URLS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        logger.warning("[FunUID] 谐音梗图片 URL 表不可读，远程兜底关闭")
        return _URLS
    if not isinstance(raw, dict):
        return _URLS

    for key, value in raw.items():
        if not key.isdigit() or not isinstance(value, list) or len(value) != 2:
            continue
        first, second = value[0], value[1]
        if not isinstance(first, str) or not isinstance(second, str):
            continue
        if not first.startswith("http") or not second.startswith("http"):
            continue
        _URLS[int(key)] = (first, second)
    return _URLS


async def _fetch(client: httpx.AsyncClient, url: str) -> httpx.Response:
    return await client.get(url)


async def _download(url: str, target: Path) -> bool:
    """下一张图到缓存目录；校验 PNG 头，坏数据不落盘。"""
    async with httpx.AsyncClient(
        timeout=20.0, follow_redirects=True, headers={"User-Agent": USER_AGENT}
    ) as client:
        (response,) = await asyncio.gather(_fetch(client, url), return_exceptions=True)

    if isinstance(response, BaseException) or response.status_code != 200:
        return False
    payload = response.content
    if not payload.startswith(b"\x89PNG"):
        return False

    target.parent.mkdir(parents=True, exist_ok=True)
    # 临时文件 + 原子替换：中途断电不会把半截 PNG 永久留在缓存里
    tmp = target.with_name(f".{target.name}.tmp")
    await asyncio.to_thread(tmp.write_bytes, payload)
    await asyncio.to_thread(os.replace, tmp, target)
    return True


def cached_remote_pair(level_id: int) -> Optional[Dict[int, Path]]:
    """只用**已缓存**的高清原图（588×400），不联网。

    本地图包 ``resources/xieyin_images`` 是 200×114 的缩略图，发出去在手机上放大就糊；
    远程缓存 ``data/FunUID/xieyin_remote`` 里是同名的原图，优先用它。
    没缓存就返回 None，调用方退回本地缩略图（再没有才去下载）。
    """
    paths: Dict[int, Path] = {
        index: REMOTE_DIR / f"w{level_id}-{index}.png" for index in (1, 2)
    }
    return paths if all(path.exists() for path in paths.values()) else None


async def remote_pair(level_id: int) -> Optional[Dict[int, Path]]:
    """本地没图时的远程兜底：下载过就缓存，之后离线也能用。"""
    if not cfg_bool("xieyin_remote_image"):
        return None

    urls = (await asyncio.to_thread(image_urls)).get(level_id)
    if urls is None:
        return None

    paths: Dict[int, Path] = {}
    jobs = []
    for index, url in ((1, urls[0]), (2, urls[1])):
        target = REMOTE_DIR / f"w{level_id}-{index}.png"
        paths[index] = target
        if not target.exists():
            jobs.append((target, url))

    if jobs:
        # 两张图并发下载，别串行等
        results = await asyncio.gather(
            *(_download(url, target) for target, url in jobs)
        )
        if not all(results):
            return None
    return paths


async def sync_images(limit: int = 0) -> tuple[int, int, int]:
    """把题库里的图批量下载到本地缓存。

    返回 ``(已缓存, 新下载, 失败)``。``limit > 0`` 时只处理前 N 道题。
    """
    urls = await asyncio.to_thread(image_urls)
    levels_ = (await levels())[: limit if limit > 0 else len(await levels())]
    cached = downloaded = failed = 0

    for level in levels_:
        pair = urls.get(level["id"])
        if pair is None:
            continue
        ok = True
        for index, url in ((1, pair[0]), (2, pair[1])):
            target = REMOTE_DIR / f"w{level['id']}-{index}.png"
            if target.exists():
                cached += 1
                continue
            if await _download(url, target):
                downloaded += 1
            else:
                ok = False
                failed += 1
        if not ok:
            continue

    return cached, downloaded, failed


# ---------------- 外置资源（CNB git 浅克隆）：缺失才拉 ----------------


def _pack_repo() -> str:
    return cfg_str("xieyin_pack_repo").strip()


async def _git(*args: str) -> Tuple[int, str]:
    """跑 git 子进程（异步，不阻塞事件循环）；返回 (returncode, 输出)。"""
    proc = await asyncio.create_subprocess_exec(
        "git", *args,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
    )
    out, _ = await proc.communicate()
    return proc.returncode or 0, out.decode("utf-8", "replace")


def _count_images(base: Path) -> int:
    """数分桶里的题图（只扫 bucket，不碰 .git）。"""
    total = 0
    for bucket in IMAGE_BUCKETS:
        folder = base / bucket
        if folder.is_dir():
            total += sum(
                1 for p in folder.iterdir()
                if p.name.startswith("w") and p.suffix.lower() in IMAGE_SUFFIXES
            )
    return total


async def ensure_assets(force: bool = False) -> Tuple[int, int, int]:
    """git 浅克隆 / 增量 pull 外置题图到 ``resources/xieyin_images``（位置不变、无解压）。

    - 本地无图：``clone --depth 1``（只拉当前快照，不带历史）；
    - 已有 ``.git``：``fetch --depth 1`` 仅拉增量，远端没变就不动（**不是每次启动都下载**）；
    - 旧安装（纯文件无 ``.git``）：默认跳过，``force`` 时才接管为浅克隆。

    返回 ``(是否更新, 本地图片数, 失败数)``。未配置/离线时静默，不影响本地已有图。
    """
    repo = _pack_repo()
    if not repo:
        return 0, 0, 0
    target = DEFAULT_IMAGE_DIR
    changed = failed = 0
    if (target / ".git").is_dir():
        code, _ = await _git("-C", str(target), "fetch", "--depth", "1", "origin", "main")
        if code != 0:
            return 0, 0, 1
        _, local = await _git("-C", str(target), "rev-parse", "HEAD")
        _, remote = await _git("-C", str(target), "rev-parse", "FETCH_HEAD")
        if force or local.strip() != remote.strip():
            code, _ = await _git("-C", str(target), "reset", "--hard", "FETCH_HEAD")
            changed = 1 if code == 0 else 0
            failed = 0 if code == 0 else 1
    elif not target.exists() or not any(target.iterdir()):
        target.parent.mkdir(parents=True, exist_ok=True)
        code, _ = await _git("clone", "--depth", "1", repo, str(target))
        if code != 0:
            return 0, 0, 1
        changed = 1
    elif force:
        await _git("-C", str(target), "init", "-q")
        await _git("-C", str(target), "remote", "add", "origin", repo)
        code, _ = await _git("-C", str(target), "fetch", "--depth", "1", "origin", "main")
        if code == 0:
            code, _ = await _git("-C", str(target), "reset", "--hard", "FETCH_HEAD")
            changed = 1 if code == 0 else 0
            failed = 0 if code == 0 else 1
    else:
        return 0, await asyncio.to_thread(_count_images, target), 0
    # 题库 / URL 表从克隆拷回 resources 根（位置跟现在一致）
    for name, dest in (("xieyin_levels.json", LEVELS_PATH), ("xieyin_image_urls.json", URLS_PATH)):
        src = target / name
        if src.exists() and (force or not dest.exists()):
            await asyncio.to_thread(shutil.copyfile, src, dest)
    global _IMAGES_LOADED, _LEVELS_LOADED, _URLS_LOADED
    _IMAGES_LOADED = False
    _LEVELS_LOADED = False
    _URLS_LOADED = False
    return changed, await asyncio.to_thread(_count_images, target), failed


@on_core_start(priority=-50)
async def _startup_assets() -> None:
    """启动后台补齐缺失资源（不阻塞 Core 启动；本地齐全时几乎零开销）。"""
    if cfg_bool("xieyin_auto_download"):
        TASKS.schedule(ensure_assets())


# ---------------- 工具 ----------------


def _key(bot_id: str, group_id: str, user_id: str = "") -> str:
    # 私聊没有群维度：按人隔离，否则所有私聊共用一个空群 key，
    # 别人（或自己上一道没答完的）题会把全私聊的出题都挡掉
    if group_id:
        return f"{bot_id}:{group_id}"
    return f"{bot_id}:d:{user_id}"


def has_running(bot_id: str, group_id: str, user_id: str = "") -> bool:
    """本群（私聊则本人）是否有进行中的题（命令层用来决定「猜」这类别名要不要响应）。"""
    running = ROUNDS.get(_key(bot_id, group_id, user_id))
    return running is not None and not running.solved


def _limit_seconds() -> int:
    """每题限时（秒），xyg 默认 100。"""
    return max(20, cfg_int("xieyin_expire"))


def _cooldown_seconds() -> int:
    return 0 if master_exempt() else max(0, cfg_int("xieyin_cooldown"))


def blanks(answer: str) -> str:
    """答案的空白位，原版 ``answer.split('').map(() => '_').join(' ')``。"""
    return " ".join("_" for _ in answer)


def _normalize(text: str) -> str:
    """比较口径：**去所有空白 + 去标点 + 全角转半角**再比。

    玩家常带多余空格（`抢答  答案` 两个空格）、尾随空格、全角标点，
    甚至用全角字母。这些都不该影响判定。
    """
    raw = unicodedata.normalize("NFKC", str(text or ""))
    return "".join(
        char
        for char in raw
        if not char.isspace() and char not in _PUNCT
    ).lower()


_PUNCT = set("，。、；：！？「」『』（）()【】[]{}<>《》,.;:!?\"'`~…—-_·\\/|")


def _remaining(running: Round) -> int:
    return max(0, _limit_seconds() - int(time.monotonic() - running.started_at))


def _answers_of(level: Level) -> List[str]:
    """可接受的答案：谐音后词 + 原词（xyg ``get_answers`` 的等价物）。"""
    answers: List[str] = []
    for item in (level["punned"], level["answer"]):
        if item and item not in answers:
            answers.append(item)
    return answers


# ---------------- 题目图片与文案 ----------------


_BANNERS: Dict[str, bytes] = {}


def _banner(name: str) -> Optional[bytes]:
    """读横幅图（``answer_correct`` / ``answer_reveal``），读不到返回 None。"""
    if name in _BANNERS:
        return _BANNERS[name]

    path = BANNER_DIR / f"{name}.jpg"
    if not path.is_file():
        return None
    data = path.read_bytes()
    _BANNERS[name] = data
    return data


def _resize_width() -> int:
    """题面图的目标宽度（0 = 原图）。"""
    return max(0, min(1200, cfg_int("xieyin_image_width")))


# 原版图包统一是 200×114（宽高比 200:114，图片被裁掉了上下），
# 高清原图是 588:400，直接按宽缩会得到 200×136 —— 尺寸就变了。
# 所以这里用 cover + 居中裁切，保证输出**永远是 200×114**。
TARGET_RATIO = (200, 114)


def _target_height(width: int) -> int:
    return max(1, round(width * TARGET_RATIO[1] / TARGET_RATIO[0]))


def _shrink(raw: bytes, width: int) -> bytes:
    """把图缩到 ``width × _target_height(width)``（默认 200×114），**不裁内容**。

    做法是 contain：等比缩到目标框内，四周用原图边角的颜色补齐。
    早先用 cover 裁切，结果把瓶盖这类贴边的元素裁掉了 —— 题面图不能丢内容。

    清晰度来自**素材**：本地图包是别人粗缩的缩略图，远程缓存是 588×400 原图，
    从原图重采样到同样尺寸、再轻锐化，边缘更实而尺寸一点没变。
    """
    if width <= 0:
        return raw
    from io import BytesIO

    from PIL import Image, ImageFilter

    height = _target_height(width)
    with Image.open(BytesIO(raw)) as image:
        source = image.convert("RGB")
        if source.size == (width, height):
            return raw
        scale = min(width / source.width, height / source.height)
        resized = source.resize(
            (max(1, round(source.width * scale)), max(1, round(source.height * scale))),
            Image.LANCZOS,
        )
        # 用左上角像素当填充色（题面图都是纯色背景）
        background = source.getpixel((0, 0))
        canvas = Image.new("RGB", (width, height), background)
        canvas.paste(resized, ((width - resized.width) // 2, (height - resized.height) // 2))
        canvas = canvas.filter(
            ImageFilter.UnsharpMask(radius=0.8, percent=45, threshold=2)
        )
        buffer = BytesIO()
        canvas.save(buffer, format="PNG", optimize=True)
        return buffer.getvalue()


async def _data_uri(path: Path) -> str:
    """本地图片读成 ``base64://`` 段数据（桥接端会转成图片段，md 模式再内嵌）。

    题面是上下两张双格图，原图 588×400 叠起来太高，所以按配置宽度等比缩小。
    """
    raw = await asyncio.to_thread(path.read_bytes)
    payload = await asyncio.to_thread(_shrink, raw, _resize_width())
    return f"base64://{base64.b64encode(payload).decode()}"


async def _question_messages(
    level: Level,
    error: str = "",
    remaining: int = 0,
    starter_id: str = "",
) -> List[Message]:
    """题面按原版排版：文字与两张图交替，图用**本地图包**（缺了再走远程兜底）。

    不做合成图：图片作为独立消息段发出，桥接端（QQBotfork 的 md 模式）会把它
    上传并内嵌进同一条 Markdown，观感与原版一致。
    """
    images = await image_map()
    # 清晰度优先顺序：已缓存的高清原图（588×400）→ 现下载 → 本地缩略图（200×114）
    pair = cached_remote_pair(level["id"])
    if pair is None:
        pair = await remote_pair(level["id"])
    if pair is None:
        pair = images.get(level["id"])
    if pair is not None and (1 not in pair or 2 not in pair):
        pair = None

    messages: List[Message] = [text_msg("🎯 挑战谐音梗\n\n")]
    if pair is not None:
        messages.append(Message(type="image", data=await _data_uri(pair[1])))
    messages.append(text_msg(f"这是 **{level['pun_word'] or '?'}**\n"))
    if pair is not None:
        messages.append(Message(type="image", data=await _data_uri(pair[2])))
    messages.append(text_msg(f"这是 {blanks(level['answer'])}\n\n"))
    if error:
        # 错误提示也走引用块：和下面两行「提示 / 剩余时间」同一条左侧竖线，
        # 昵称长短不同也不会看起来错位。
        # **段尾必须带换行**：这些 text 段会被桥接端拼成一整条 markdown，
        # 少了 \n 就会变成「…再猜猜看！ > 提示：…」，`>` 落在行中间不生效、直接露出符号。
        messages.append(text_msg(f"> ❌ {error}\n\n"))
        messages.append(
            text_msg((
                    f"> 提示：题面类型为 **{level['category'] or '词语'}**\n"
                    f"> 当前剩余时间：**{remaining} 秒**"
                ),
            )
        )
        messages.append(
            buttons_message(
                [
                    [
                        btn("抢答", "抢答 ", action=2, enter=False),
                        btn("查看答案", "查看答案", owner=starter_id),
                    ],
                    [btn("结束挑战", "结束挑战", owner=starter_id), btn("排行榜", "谐音梗排行榜")],
                ]
            )
        )
        return messages

    messages.append(
        text_msg((
                f"> 提示：题面类型为 **{level['category'] or '词语'}**\n"
                f"> 答题限时：**{_limit_seconds()} 秒**"
            ),
        )
    )
    messages.append(
        buttons_message(
            [
                # 「抢答」是命令按钮但不自动发送：点了只把 `#抢答 ` 填进输入框
                [
                    btn("抢答", "抢答 ", action=2, enter=False),
                    # 「查看答案」与「结束挑战」只给**出题人**点：owner 走 QQ 官方
                    # 按钮限制（permisson=0 + specify_user_ids），客户端直接不让别人点，
                    # 比事后校验可靠；服务端 reveal() 里也留了一道兜底。
                    btn("查看答案", "查看答案", owner=starter_id),
                    btn("排行榜", "谐音梗排行榜"),
                ],
                [
                    btn("本群排行", "本群谐音梗排行"),
                    btn("结束挑战", "结束挑战", owner=starter_id),
                ],
            ]
        )
    )
    return messages


async def _pick_level() -> Optional[Level]:
    """随机选题；有图片 URL 的题优先（Markdown 只能嵌 http 图片）。"""
    pool = await levels()
    if not pool:
        return None

    available = set(await image_map())
    if cfg_bool("xieyin_remote_image"):
        available |= set(await asyncio.to_thread(image_urls))
    if available:
        usable = [level for level in pool if level["id"] in available]
        if usable:
            return random.choice(usable)
    return random.choice(pool)


def _answer_text(level: Level) -> str:
    answers = _answers_of(level)
    body = f"答案是 **{' / '.join(answers)}**"
    if level["punned"] and level["pun_word"]:
        body += f"\n谐音梗：{level['pun_word']} → {level['punned']}"
    return body


async def _announce_timeout(bot: Bot, key: str, running: Round) -> None:
    """到点：同一题还在就公布答案并关闭（不自动开新题）。"""
    await asyncio.sleep(_limit_seconds())

    current = ROUNDS.get(key)
    if current is None or current is not running or current.solved:
        return

    ROUNDS.pop(key, None)
    COOLDOWN.pop(key, None)
    content = "\n".join(
        [
            "## ⏰ 答题时间到",
            "",
            _answer_text(current.level),
            "",
            "> 没人答对，本题作废。发送 `#谐音梗挑战` 再来一局。",
        ]
    )
    await bot.send(
        with_image(
            await asyncio.to_thread(_banner, "answer_reveal"),
            panel(
                content,
                [[btn("再来一局", "谐音梗挑战"), btn("排行榜", "谐音梗排行榜")]],
            ),
        )
    )


# ---------------- 出题 ----------------


async def _start_level(
    bot: Optional[Bot], bot_id: str, group_id: str, starter_id: str = ""
) -> Delivery:
    """抽一道题并登记为本群当前题（覆盖旧题，与 xyg 一致）。"""
    key = _key(bot_id, group_id, starter_id)
    level = await _pick_level()
    if level is None:
        return Delivery(None, tip("题库为空，暂时出不了题。", [[btn("娱乐菜单", "娱乐菜单"), btn("回首页", "首页")]]))

    now = time.monotonic()
    # 先构造题面再登记：构造抛错（坏缓存图/OSError）不会留下锁群的幻影题
    messages = await _question_messages(level, starter_id=starter_id)
    ROUNDS[key] = Round(level=level, started_at=now, bot=bot, starter_id=starter_id)
    COOLDOWN[key] = now
    if bot is not None:
        TASKS.schedule(_announce_timeout(bot, key, ROUNDS[key]))

    return Delivery(None, messages)


async def new_question(
    bot: Optional[Bot],
    bot_id: str,
    group_id: str,
    force: bool = False,
    starter_id: str = "",
) -> Delivery:
    """`#谐音梗挑战`：出题；有旧题直接覆盖。"""
    if not cfg_bool("xieyin_enable"):
        return Delivery(None, tip("谐音梗功能未开启。", [[btn("娱乐菜单", "娱乐菜单"), btn("回首页", "首页")]]))

    key = _key(bot_id, group_id, starter_id)
    if not force:
        now = time.monotonic()
        left = _cooldown_seconds() - (now - COOLDOWN.get(key, 0.0))
        if left > 0:
            return Delivery(
                None,
                tip(
                    f"出题太快了，{int(left) + 1} 秒后再来。",
                    [[btn("查看答案", "查看答案"), btn("排行榜", "谐音梗排行榜")]],
                ),
            )
        running = ROUNDS.get(key)
        if running is not None and not running.solved:
            busy = (
                "⏳ 你还有上一道题没答完，先答完这道吧。"
                if not group_id
                else "⏳ 本群已经有一道题在进行了，先答完这道吧。"
            )
            return Delivery(
                None,
                tip(
                    busy,
                    [
                        [btn("抢答", "抢答 ", action=2, enter=False), btn("查看答案", "查看答案")],
                        [btn("排行榜", "谐音梗排行榜"), btn("回首页", "首页")],
                    ],
                ),
            )
        if key in _PENDING:
            return Delivery(
                None,
                tip(
                    "⏳ 正在出题，稍等一下再发。",
                    [[btn("排行榜", "谐音梗排行榜"), btn("回首页", "首页")]],
                ),
            )
        # **同步占位**：检查完立刻占住（下面要 await 读题库，期间别的请求会看到它）
        _PENDING.add(key)
        COOLDOWN[key] = now

    # try/finally 保证占位一定释放：出题途中任何异常（读图 OSError、
    # PIL 解码损坏缓存图）都不能把本群永久卡在「正在出题」。
    try:
        return await _start_level(bot, bot_id, group_id, starter_id)
    finally:
        _PENDING.discard(key)


# ---------------- 抢答 ----------------


def _no_question() -> List[Message]:
    return panel(
        "当前没有进行中的题目（也可能刚被抢答/正在结算），先发 `#谐音梗挑战`。",
        [[btn("谐音梗挑战", "谐音梗挑战"), btn("排行榜", "谐音梗排行榜")]],
    )


async def guess(
    bot: Optional[Bot],
    user_id: str,
    nickname: str,
    bot_id: str,
    group_id: str,
    text: str,
) -> List[Delivery]:
    """`抢答 <答案>`：答错不结束，答对立刻出下一题。"""
    if not cfg_bool("xieyin_enable"):
        return [Delivery(None, tip("谐音梗功能未开启。", [[btn("娱乐菜单", "娱乐菜单"), btn("回首页", "首页")]]))]

    key = _key(bot_id, group_id, user_id)
    running = ROUNDS.get(key)
    if running is None or running.solved:
        return [Delivery(None, _no_question())]

    # **读到就占锁**（同步，中间没有 await）。
    # 否则两个人同时答对时，双方都会走到结算分支 → 双计分、双抽题。
    # 答错 / 输入太短会在下面把 solved 还原，题目继续。
    running.solved = True

    if _remaining(running) <= 0:
        ROUNDS.pop(key, None)
        COOLDOWN.pop(key, None)
        return [
            Delivery(
                None,
                tip(
                    f"⏰ 答题时间已到！\n{_answer_text(running.level)}",
                    [[btn("再来一局", "谐音梗挑战"), btn("排行榜", "谐音梗排行榜")]],
                ),
            )
        ]

    level = running.level
    answer = _normalize(text)
    accepted = {_normalize(item) for item in _answers_of(level)}
    # 只拦空串；单字提交仅在答案集里确有单字答案（如「鸡」）时放行，
    # 否则仍提示带完整答案，避免一个字一个字地穷举。
    if not answer or (len(answer) < 2 and not any(len(item) < 2 for item in accepted)):
        running.solved = False
        return [
            Delivery(
                None,
                tip(
                    "🏃 请输入：`抢答 你的答案`",
                    [[btn("抢答", "抢答 ", action=2, enter=False), btn("查看答案", "查看答案")]],
                ),
            )
        ]

    correct = answer in accepted
    name = nickname or short_uid(user_id, "选手")

    if not correct:
        # 参与者登记必须在**还锁之前**：否则下面 await 期间别人答对结算，
        # 会漏记这个人的「被抢答」。
        running.participants[user_id] = name
        running.solved = False  # 答错不结束本题，把锁还回去
        await FunXieyinScore.add_stat(user_id, bot_id, group_id, "failed", nickname)
        # 重发题面前再校验：await 期间本题可能已被别人答对 / 揭晓 / 超时作废，
        # 那就不能再把已作废的题面发出去。
        current = ROUNDS.get(key)
        if current is None or current is not running or current.solved:
            return []
        # 回显玩家实际提交的内容（多个空格/全角标点都已经被归一化掉，不会影响判定，
        # 但显示出来能让他自己看出是不是打错字）
        shown = " ".join(str(text).split())[:20]
        # 跟原版一致：重发整张题面（含两张图），再补一句作答错误 + 剩余时间
        return [
            Delivery(
                None,
                await _question_messages(
                    level,
                    error=f"**{name}** 答案不对（你答的是「{shown}」），再猜猜看！",
                    remaining=_remaining(running),
                    starter_id=running.starter_id,
                ),
            )
        ]

    # 抢答成功：锁已在入口占好，这里只负责关题
    ROUNDS.pop(key, None)
    COOLDOWN.pop(key, None)

    elapsed = max(0, int(time.monotonic() - running.started_at))
    row = await FunXieyinScore.add_correct(user_id, bot_id, group_id, nickname)
    robbed_names: List[str] = []
    for other_id, other_name in running.participants.items():
        if other_id == user_id:
            continue
        await FunXieyinScore.add_stat(other_id, bot_id, group_id, "robbed", other_name)
        robbed_names.append(other_name)

    # 只靠「一题一题来」做频率限制，积分本身不设日上限
    point_gain, point_total = await award_points(
        user_id, bot_id, group_id, cfg_int("point_xieyin"), nickname
    )

    # 横幅随插件发布（resources/xieyin_banner），读不到就只发文字
    card = await asyncio.to_thread(_banner, "answer_correct")

    result = panel(
        "\n".join(
            [
                "🎉 **抢答成功！**",
                "",
                _answer_text(level),
                "",
                f"> 泰强啦，仅耗时 **{elapsed} 秒**，请收下我的夸夸！",
                f"> {point_line(point_gain, point_total)}",
                f"> 累计答对 **{row.score}** 题",
                *([f"> 💨 本轮被抢答：{'、'.join(robbed_names)}"] if robbed_names else []),
            ]
        ),
        [
            [btn("下一题", "谐音梗挑战"), btn("大神排行榜", "谐音梗排行榜")],
            [btn("本群排行", "本群谐音梗排行"), btn("回首页", "首页")],
        ],
    )
    # 答对只结算本题，不自动开下一题（由玩家自己点「下一题」）
    head = [] if is_private_context() else at_head(user_id, is_rich(bot_id))
    return [Delivery(card, head + result)]


# ---------------- 查看答案 / 结束 ----------------


async def reveal(
    bot: Optional[Bot],
    bot_id: str,
    group_id: str,
    user_id: str = "",
    group_chat: bool = True,
) -> List[Delivery]:
    """`#查看答案`：公布答案，关闭本题，立刻发下一题。

    群聊里**只有出题人能看答案**（不然一个人出题、别人直接点开，抢答就没意义了）；
    私聊不校验。``starter_id`` 为空（老题 / 重启前的题）也不拦。
    """
    if not cfg_bool("xieyin_enable"):
        return [Delivery(None, tip("谐音梗功能未开启。", [[btn("娱乐菜单", "娱乐菜单"), btn("回首页", "首页")]]))]

    key = _key(bot_id, group_id, user_id)
    running = ROUNDS.get(key)
    if running is None or running.solved:
        return [Delivery(None, _no_question())]

    if group_chat and running.starter_id and user_id and running.starter_id != user_id:
        return [
            Delivery(
                None,
                panel(
                    "⚠️ 这道题不是你出的，**只有出题人能看答案**。\n"
                    "> 猜到了就直接 `#抢答 <答案>`，或者等 100 秒自动揭晓。",
                    [
                        [btn("抢答", "抢答 ", action=2, enter=False), btn("排行榜", "谐音梗排行榜")],
                        [btn("回首页", "首页")],
                    ],
                ),
            )
        ]

    running.solved = True
    ROUNDS.pop(key, None)
    COOLDOWN.pop(key, None)

    result = panel(
        "\n".join(
            [
                "## 📖 答案揭晓",
                "",
                _answer_text(running.level),
                "",
                "> 本轮已结束，想继续就点下面的「再来一题」。",
            ]
        ),
        [
            [btn("再来一题", "谐音梗挑战"), btn("排行榜", "谐音梗排行榜")],
            [btn("本群排行", "本群谐音梗排行"), btn("回首页", "首页")],
        ],
    )
    return [Delivery(await asyncio.to_thread(_banner, "answer_reveal"), result)]


async def end_challenge(
    bot_id: str, group_id: str, user_id: str = "", group_chat: bool = True
) -> List[Message]:
    """`#结束挑战`：关闭当前题。

    群聊里**只有出题人能关**（其他人可以正常抢答，但不能替人结束本题）；
    私聊不校验。``starter_id`` 为空（老数据 / 进程重启前的题）也不拦。
    """
    key = _key(bot_id, group_id, user_id)
    running = ROUNDS.get(key)
    if group_chat and running is not None and running.starter_id and user_id:
        if running.starter_id != user_id:
            return panel(
                f"⚠️ 这道题是 **{short_uid(running.starter_id, '出题人')}** 出的，"
                "只有出题人能结束。你可以直接 `#抢答 <答案>`。",
                [[btn("抢答", "抢答 ", action=2, enter=False), btn("查看答案", "查看答案")]],
            )

    running = ROUNDS.pop(key, None)
    COOLDOWN.pop(key, None)
    if running is None:
        return panel(
            "❌ 当前没有活跃的题目",
            [[btn("来一题", "谐音梗挑战"), btn("排行榜", "谐音梗排行榜")]],
        )
    return panel(
        f"✅ 当前题目已结束\n{_answer_text(running.level)}",
        [[btn("再来一题", "谐音梗挑战"), btn("排行榜", "谐音梗排行榜")]],
    )


# ---------------- 排行榜 / 战绩 ----------------


async def rank_view(
    bot_id: str, user_id: str = "", group_id: str = "", nickname: str = ""
) -> RankDelivery:
    """谐音梗排行（出图）：``group_id`` 为空 = 全服，否则本群。"""
    if group_id:
        rows_db = await FunXieyinScore.top_group(bot_id, group_id, RANK_LIMIT)
        rows = [
            RankRow(row.user_id, row.nickname or short_uid(row.user_id, "选手"), row.score)
            for row in rows_db
        ]
        title = "🏆 本群谐音梗排行"
        subtitle = f"本群 Top {len(rows)}（按答对次数）"
    else:
        rows_raw = await FunXieyinScore.top(bot_id, RANK_LIMIT)
        rows = [
            RankRow(uid, name or short_uid(uid, "选手"), score)
            for uid, name, score, _solved in rows_raw
        ]
        title = "🏆 谐音梗全服排行"
        subtitle = f"全服 Top {len(rows)}（按答对次数）"

    if not rows:
        where = "本群" if group_id else "全服"
        return RankDelivery(
            None,
            panel(
                f"{where}还没有谐音梗战绩，发 `#谐音梗挑战` 来一局吧~",
                nav(
                    [
                        [btn("谐音梗挑战", "谐音梗挑战"), btn("全服排行", "谐音梗排行榜")],
                        [btn("本群排行", "本群谐音梗排行"), btn("回首页", "首页")],
                    ]
                ),
            ),
        )

    image = await rank_card(title, subtitle, rows, bot_id)

    # 名次按**全量**算，图片只是固定前 50
    my_value = 0
    my_rank = 0
    if user_id:
        if group_id:
            my_row = await FunXieyinScore.get_score(user_id, bot_id, group_id)
            my_value = my_row.score if my_row is not None else 0
            my_rank = await FunXieyinScore.rank_group_of(user_id, bot_id, group_id)
        else:
            my_value = (await FunXieyinScore.stats_of(user_id, bot_id))[0]
            my_rank = await FunXieyinScore.rank_of(user_id, bot_id)

    return RankDelivery(
        image,
        panel(
            my_rank_line(my_rank, my_value, "题"),
            nav(
                [
                    [btn("谐音梗挑战", "谐音梗挑战"), btn("我的战绩", "我的战绩")],
                    [btn("全服排行", "谐音梗排行榜"), btn("本群排行", "本群谐音梗排行")],
                    [btn("回首页", "首页")],
                ]
            ),
        ),
    )


async def rank(bot_id: str, group_id: str = "") -> List[Message]:
    """文字版排行（兼容旧调用）。"""
    delivery = await rank_view(bot_id, "", group_id)
    return delivery.messages


async def my_stats(user_id: str, bot_id: str, nickname: str) -> List[Message]:
    """`#我的战绩`：答对 / 抢答成功 / 被抢答 / 答错。"""
    correct, robbed_count, robbed, failed = await FunXieyinScore.stats_of(user_id, bot_id)
    name = nickname or short_uid(user_id, "选手")
    content = "\n".join(
        [
            f"## 📊 {name} 的游玩战绩",
            "",
            f"> ✅ 累计答对：**{correct}** 题",
            f"> 🏆 抢答成功：**{robbed_count}** 次",
            f"> 💨 被抢答：**{robbed}** 次",
            f"> ❌ 答错：**{failed}** 次",
            "",
            "继续加油，冲击排行榜！",
        ]
    )
    return panel(content, [[btn("谐音梗挑战", "谐音梗挑战"), btn("排行榜", "谐音梗排行榜")]])
