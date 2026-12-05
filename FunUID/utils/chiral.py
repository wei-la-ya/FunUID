"""手性碳猜谜（玩法移植自 koishi-plugin-chiral-carbon-verifier，MIT）。

只抄答题玩法：API 给一张铺在网格（A1…E3）上的分子结构图 + 含手性碳的格子代号，
玩家发区域代号作答（简单模式答对任一即过，困难模式需答全），限次数 + 限时。
**不做**入群验证 / 踢人 / 绕过 / 群管理等原插件的验证侧功能。

手性碳 = 连四个不同基团的碳；图上 hint 开启时会标 * 辅助识别。
"""

import os
import re
import json
import time
import base64
import random
import asyncio
import hashlib
from typing import Set, Dict, List, Tuple, Optional
from dataclasses import dataclass

import httpx

from gsuid_core.bot import Bot
from gsuid_core.logger import logger
from gsuid_core.models import Message

from .msg import btn, tip, panel, with_image
from .points import award_points
from .lifecycle import track_tasks
from ..funuid_config import cfg_int, cfg_str, cfg_bool
from .resource.RESOURCE_PATH import MAIN_PATH

DEFAULT_API = "https://carbon.crystelf.top"
API_PATH = "/captcha/chiralCarbon/getChiralCarbonCaptcha"

# 本地题库：API 是单随机端点（上游开源实现从 24058 个 PubChem 分子随机抽），
# 无法枚举"全部"；这里把拉到的题按图哈希去重落盘，本地优先、离线可玩。
BANK_DIR = MAIN_PATH / "chiral_bank"
INDEX_PATH = BANK_DIR / "index.json"
_BANK_INDEX: Optional[List[Dict]] = None

_SPLIT = re.compile(r"[,，\s]+")


@dataclass
class Round:
    """一局手性碳：答案格子 + 图 + 已用次数。"""

    regions: Set[str]
    image: bytes
    bot: Optional[Bot] = None
    attempts: int = 0
    started_at: float = 0.0
    done: bool = False


# (bot_id, group_id, user_id) -> 对局；与原作 guild_user 会话同粒度
ROUNDS: Dict[Tuple[str, str, str], Round] = {}
_ROUNDS_MAX = 500
TASKS: Set[asyncio.Task] = set()
track_tasks("chiral", lambda: TASKS)


def _key(bot_id: str, group_id: str, user_id: str) -> Tuple[str, str, str]:
    return (bot_id, group_id, user_id)


def _retire(task: asyncio.Task) -> None:
    TASKS.discard(task)
    if not task.cancelled():
        exc = task.exception()
        if exc is not None:
            logger.warning(f"[FunUID] 手性碳后台任务异常: {exc!r}")


def _schedule(coro) -> None:
    task = asyncio.create_task(coro)
    TASKS.add(task)
    task.add_done_callback(_retire)


def _timeout_seconds() -> int:
    return max(10, cfg_int("chiral_timeout") or 120)


def _max_attempts() -> int:
    return max(1, cfg_int("chiral_attempts") or 3)


async def _fetch_api() -> Optional[Tuple[bytes, List[str]]]:
    """向手性碳 API 要一题：(图字节, 答案格子列表)；失败返回 None。"""
    url = (cfg_str("chiral_api_url").strip() or DEFAULT_API).rstrip("/")
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                f"{url}{API_PATH}",
                json={"answer": True, "hint": cfg_bool("chiral_hint")},
            )
        if resp.status_code != 200:
            logger.warning(f"[FunUID] 手性碳 API HTTP {resp.status_code}")
            return None
        body = resp.json()
    except (httpx.HTTPError, ValueError) as exc:
        logger.warning(f"[FunUID] 手性碳 API 请求失败: {exc}")
        return None
    if not isinstance(body, dict):
        return None
    inner = body.get("data")
    if isinstance(inner, dict) and isinstance(inner.get("data"), dict):
        inner = inner["data"]
    if not isinstance(inner, dict):
        return None
    b64 = inner.get("base64")
    regions = inner.get("regions")
    if not isinstance(b64, str) or not isinstance(regions, list):
        return None
    if b64.startswith("data:"):
        b64 = b64.split(",", 1)[1]
    try:
        image = base64.b64decode(b64)
    except ValueError:
        return None
    answer = [str(r).strip().upper() for r in regions if str(r).strip()]
    if not image or not answer:
        return None
    return image, answer


def _load_index() -> List[Dict]:
    global _BANK_INDEX
    if _BANK_INDEX is not None:
        return _BANK_INDEX
    _BANK_INDEX = []
    if INDEX_PATH.exists():
        try:
            raw = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = None
        if isinstance(raw, list):
            _BANK_INDEX = [
                e for e in raw
                if isinstance(e, dict) and isinstance(e.get("file"), str)
                and isinstance(e.get("regions"), list) and e["regions"]
            ]
    return _BANK_INDEX


def _save_index() -> None:
    BANK_DIR.mkdir(parents=True, exist_ok=True)
    tmp = INDEX_PATH.with_name(f".{INDEX_PATH.name}.tmp")
    tmp.write_text(json.dumps(_BANK_INDEX or [], ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, INDEX_PATH)


def bank_size() -> int:
    return len(_load_index())


def _bank_pick() -> Optional[Tuple[bytes, List[str]]]:
    """本地题库随机取一题；文件缺失的条目跳过。"""
    index = _load_index()
    if not index:
        return None
    for entry in random.sample(index, min(len(index), 8)):
        path = BANK_DIR / str(entry["file"])
        try:
            image = path.read_bytes()
        except OSError:
            continue
        if image:
            return image, [str(r) for r in entry["regions"]]
    return None


def _bank_add(image: bytes, regions: List[str]) -> bool:
    """按图哈希去重入库；新题返回 True。"""
    sha = hashlib.sha256(image).hexdigest()[:16]
    index = _load_index()
    if any(e.get("file") == f"{sha}.png" for e in index):
        return False
    BANK_DIR.mkdir(parents=True, exist_ok=True)
    (BANK_DIR / f"{sha}.png").write_bytes(image)
    index.append({"file": f"{sha}.png", "regions": regions})
    _save_index()
    return True


async def fetch_question() -> Optional[Tuple[bytes, List[str]]]:
    """本地题库优先（离线可玩）；库空才走 API 并顺手入库。"""
    local = _bank_pick()
    if local is not None:
        return local
    question = await _fetch_api()
    if question is not None:
        _bank_add(*question)
    return question


async def sync_bank(count: int) -> Tuple[int, int, int]:
    """主人同步：直连 API 拉 count 题去重入库，返回 (新增, 重复, 失败)。"""
    new = dup = fail = 0
    sem = asyncio.Semaphore(4)

    async def one() -> str:
        async with sem:
            q = await _fetch_api()
        if q is None:
            return "fail"
        return "new" if _bank_add(*q) else "dup"

    results = await asyncio.gather(*(one() for _ in range(max(1, count))))
    for r in results:
        if r == "new":
            new += 1
        elif r == "dup":
            dup += 1
        else:
            fail += 1
    return new, dup, fail


def normalize(text: str) -> List[str]:
    """区域代号归一：大写、中文逗号/空白都当分隔符。"""
    return [part for part in _SPLIT.split(str(text or "").strip().upper()) if part]


def judge(user: List[str], correct: Set[str], hard: bool) -> bool:
    """简单模式答对任一即过；困难模式需答全（允许多答）。"""
    picked = set(user)
    if not picked:
        return False
    return correct.issubset(picked) if hard else bool(correct & picked)


def _prompt(region_count: int) -> str:
    mode = "全部含有手性碳的区域" if cfg_bool("chiral_hard") else "其中任意一块包含手性碳的区域"
    lines = [
        "## 🧪 手性碳猜谜",
        "",
        "> 上图中有一块或多块区域含有手性碳原子（连四个不同基团的碳）。",
        f"> 在 **{_timeout_seconds()} 秒**内找出{mode}，",
        "> 发 `#手性碳答 区域代号` 作答，多个用逗号隔开（如 `#手性碳答 B3,D3`）。",
    ]
    if cfg_bool("chiral_hint"):
        lines.append(f"> 提示：本图共有 **{region_count}** 块手性碳区域（图上 * 标记辅助识别）。")
    return "\n".join(lines)


async def start(bot: Bot, bot_id: str, group_id: str, user_id: str) -> List[Message]:
    """出一题；已有对局直接覆盖（与原作一致）。"""
    if not cfg_bool("chiral_enable"):
        return tip("手性碳猜谜未开启。", [[btn("娱乐菜单", "娱乐菜单")]])
    question = await fetch_question()
    if question is None:
        return tip(
            "手性碳题库接口暂时不可用，稍后再试。",
            [[btn("手性碳", "手性碳"), btn("娱乐菜单", "娱乐菜单")]],
        )
    image, answer = question
    key = _key(bot_id, group_id, user_id)
    if len(ROUNDS) > _ROUNDS_MAX:
        for old_key in [k for k, r in ROUNDS.items() if r.done]:
            ROUNDS.pop(old_key, None)
    ROUNDS[key] = Round(regions=set(answer), image=image, bot=bot, started_at=time.monotonic())
    _schedule(_expire(key))
    return with_image(image, panel(_prompt(len(answer)), [[btn("娱乐菜单", "娱乐菜单")]]))


async def _expire(key: Tuple[str, str, str]) -> None:
    await asyncio.sleep(_timeout_seconds())
    round_ = ROUNDS.get(key)
    if round_ is None or round_.done:
        return
    round_.done = True
    ROUNDS.pop(key, None)
    if round_.bot is not None:
        await round_.bot.send(
            tip(
                f"⏰ {_timeout_seconds()} 秒到，本局手性碳作废。答案是 **{'、'.join(sorted(round_.regions))}**。",
                [[btn("再来一局", "手性碳"), btn("娱乐菜单", "娱乐菜单")]],
            )
        )


async def answer(bot: Bot, bot_id: str, group_id: str, user_id: str, text: str) -> List[Message]:
    """判定一次作答：对→发积分结算；错→扣次数；次数用完→结算失败。"""
    key = _key(bot_id, group_id, user_id)
    round_ = ROUNDS.get(key)
    if round_ is None or round_.done:
        return tip("没有进行中的手性碳对局，发 `#手性碳` 开一局。", [[btn("手性碳", "手性碳")]])
    picked = normalize(text)
    if not picked:
        return tip("用法：`#手性碳答 B3` 或 `#手性碳答 B3,D3`。", [[btn("手性碳", "手性碳")]])
    round_.attempts += 1
    hard = cfg_bool("chiral_hard")
    if judge(picked, round_.regions, hard):
        round_.done = True
        ROUNDS.pop(key, None)
        gain, total = await award_points(user_id, bot_id, group_id, max(0, cfg_int("chiral_reward")))
        elapsed = int(time.monotonic() - round_.started_at)
        return panel(
            "\n".join(
                [
                    "## 🧪 答对了！",
                    "",
                    f"> 手性碳区域：**{'、'.join(sorted(round_.regions))}**",
                    f"> 用时 **{elapsed} 秒**，第 **{round_.attempts}** 次作答",
                    f"> 积分 **+{gain}**（当前 {total}）",
                ]
            ),
            [[btn("再来一局", "手性碳"), btn("积分榜", "积分榜")], [btn("娱乐菜单", "娱乐菜单")]],
        )
    remaining = _max_attempts() - round_.attempts
    if remaining <= 0:
        round_.done = True
        ROUNDS.pop(key, None)
        return panel(
            "\n".join(
                [
                    "## 🧪 次数用完了",
                    "",
                    f"> 正确答案：**{'、'.join(sorted(round_.regions))}**",
                    "> 手性碳是连四个不同基团的碳，看图上 * 标记或数每个碳的四个基团。",
                ]
            ),
            [[btn("再来一局", "手性碳"), btn("娱乐菜单", "娱乐菜单")]],
        )
    return tip(
        f"❌ 不对哦，还剩 **{remaining}** 次机会。",
        [[btn("手性碳", "手性碳"), btn("娱乐菜单", "娱乐菜单")]],
    )
