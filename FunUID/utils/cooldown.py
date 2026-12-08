"""通用命令冷却：按「谁 + 哪个 bot + 哪个命令」计时，秒数来自配置。

配置项 ``command_cooldowns`` 是纯文本，每行 ``命令=秒``：

```
敲=10
抛竿=3
签到=0
```

- 没列出的命令视为 0（无冷却）；
- 只影响列出来的命令，各玩法自带的冷却（抛竿/敲击/连敲…）不受影响；
- 计时在内存里，重启即清空，跟「同一按钮连点被拦」的语义一致。
"""

import time
from typing import Dict, List, Tuple, Optional

_SEEN: Dict[Tuple[str, str, str], float] = {}
_CLEAN_SIZE = 5000

_CACHE: Dict[str, int] = {}
_CACHE_RAW: Optional[str] = None


def _parse(raw: str) -> Dict[str, int]:
    table: Dict[str, int] = {}
    for line in str(raw or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        for sep in ("=", ":", "："):
            if sep in line:
                name, _, value = line.partition(sep)
                break
        else:
            continue
        name = name.strip()
        raw_value = value.strip()
        # 不写 try/except：只接受纯数字（允许 12.5 这种），其余整行跳过
        if not raw_value:
            continue
        if not (raw_value.isdigit() or (raw_value.replace(".", "", 1).isdigit() and raw_value.count(".") == 1)):
            continue
        seconds = int(float(raw_value))
        if name:
            table[name] = max(0, seconds)
    return table


def table() -> Dict[str, int]:
    """当前生效的「命令 → 冷却秒数」。配置变了会自动重算。"""
    global _CACHE, _CACHE_RAW
    from ..funuid_config import cfg_str

    raw = cfg_str("command_cooldowns")
    if raw != _CACHE_RAW:
        _CACHE = _parse(raw)
        _CACHE_RAW = raw
    return _CACHE


def master_exempt() -> bool:
    """主人（pm=0）不受任何冷却限制（通用命令冷却与各玩法冷却都查这里）。"""
    from .adapter import current_pm

    return current_pm() == 0


def seconds_of(command: str) -> int:
    if not command:
        return 0
    return table().get(str(command).strip(), 0)


def remaining(user_id: str, bot_id: str, command: str) -> float:
    """距离下次可用还剩多少秒（0 表示现在就能用）。"""
    limit = seconds_of(command)
    if limit <= 0:
        return 0.0
    last = _SEEN.get((str(bot_id), str(user_id), str(command)))
    if last is None:
        return 0.0
    left = limit - (time.monotonic() - last)
    return left if left > 0 else 0.0


def mark(user_id: str, bot_id: str, command: str) -> None:
    if seconds_of(command) <= 0:
        return
    if len(_SEEN) > _CLEAN_SIZE:
        cutoff = time.monotonic() - max(table().values() or [0]) - 1
        for key, stamp in list(_SEEN.items()):
            if stamp < cutoff:
                _SEEN.pop(key, None)
    _SEEN[(str(bot_id), str(user_id), str(command))] = time.monotonic()


def clear() -> None:
    """测试用：清空计时。"""
    _SEEN.clear()


def commands() -> List[str]:
    return sorted(table())


class RoundCooldown:
    """按局冷却：一局结束记一次时间戳，冷却期内不能开新局。

    - 秒数走插件配置（``config_key``），0 = 不冷却；
    - 主人（pm=0）不受限，和通用命令冷却、各玩法自带冷却一个口径。

    井字棋 / 五子棋 / 猜拳共用这一份，别再各写一套 ``LAST_END`` + ``cooldown_left``。
    """

    def __init__(self, config_key: str, max_entries: int = 500) -> None:
        self.config_key = config_key
        self._max = max_entries
        self._last: Dict[Tuple[str, str], float] = {}

    def mark(self, key: Tuple[str, str]) -> None:
        """一局结束（胜 / 负 / 平 / 超时取消）时记一次。"""
        self._last[key] = time.monotonic()
        if len(self._last) > self._max:
            self._last.clear()

    def left(self, key: Tuple[str, str]) -> float:
        """距能开新局还剩几秒（0 表示现在就能开）。"""
        if master_exempt():
            return 0.0
        last = self._last.get(key)
        if last is None:
            return 0.0
        from ..funuid_config import cfg_int

        left = max(0, cfg_int(self.config_key)) - (time.monotonic() - last)
        return left if left > 0 else 0.0

    def clear(self) -> None:
        """测试用：清空计时。"""
        self._last.clear()
