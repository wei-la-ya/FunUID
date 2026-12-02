"""三角洲每日密码（移植自 xiaotian2333 的单文件插件）。

数据源：``http://sjz-mrmm.api.xt-url.com/``，返回

.. code-block:: json

    {"UpdatedData": "更新于 ...", "passwords": {"零号大坝": "1234", ...}}

结果缓存 6 小时，避免每次命令都打接口。
"""

import time
from typing import Dict, List, Tuple

import aiohttp

from gsuid_core.logger import logger
from gsuid_core.models import Message

from ..utils.msg import tip, btn, panel, text_msg

API = "http://sjz-mrmm.api.xt-url.com/"
CACHE_TTL = 6 * 60 * 60
_CACHE: Dict[str, Tuple[float, Dict]] = {}


async def _fetch() -> Dict:
    hit = _CACHE.get("data")
    if hit and time.time() - hit[0] < CACHE_TTL:
        return hit[1]

    try:
        timeout = aiohttp.ClientTimeout(total=15)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(API, headers={"User-Agent": "FunUID/1.0"}) as resp:
                if resp.status != 200:
                    raise ValueError(f"接口返回 HTTP {resp.status}")
                data = await resp.json(content_type=None)
        if not isinstance(data, dict):
            raise ValueError("接口返回的不是 JSON 对象")
    except Exception as exc:  # noqa: BLE001 - 第三方接口挂掉不能崩命令
        logger.warning(f"[FunUID] 每日密码拉取失败: {exc}")
        # 有旧缓存就回落过期缓存，否则返回空（调用方出友好提示）
        return hit[1] if hit else {}

    _CACHE["data"] = (time.time(), data)
    return data


async def daily_password() -> List[Message]:
    """拉取每日密码并拼成面板。"""
    data = await _fetch()
    passwords = data.get("passwords") or {}
    if not passwords:
        return tip("今天还没更新密码，稍后再试。", [[btn("每日密码", "每日密码"), btn("回首页", "首页")]])

    lines = ["## 🔐 三角洲每日密码", ""]
    updated = data.get("UpdatedData")
    if updated:
        lines.extend([f"> 更新：{updated}", ""])
    for key, value in passwords.items():
        lines.append(f"- **{key}**：`{value}`")
    lines.extend(["", "> 数据来自 sjz-mrmm.api.xt-url.com"])

    return panel(
        "\n".join(lines),
        [[btn("刷新", "每日密码"), btn("再来一次", "每日密码")]],
    )
