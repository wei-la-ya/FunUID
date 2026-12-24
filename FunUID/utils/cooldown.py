import time
from typing import Dict, List, Tuple, Optional

_SEEN: Dict[Tuple[str, str, str], float] = {}
_CLEAN_SIZE = 5000
_CACHE: Dict[str, float] = {}
_CACHE_RAW: Optional[str] = None
def _parse(raw: str) -> Dict[str, float]:
    table: Dict[str, float] = {}
    for line in str(raw or '').splitlines():
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        for sep in ('=', '：', ':', '＝'):
            if sep in line:
                name, _, value = line.partition(sep)
                break
        else:
            continue
        name = name.strip()
        raw_value = value.strip()
        if not raw_value or not all(ch in '0123456789.' for ch in raw_value):
            continue
        try:
            seconds = float(raw_value)
        except (ValueError, OverflowError):
            continue
        if name and seconds == seconds and seconds >= 0 and seconds != float('inf'):
            table[name] = seconds
    return table
def table() -> Dict[str, float]:
    global _CACHE, _CACHE_RAW
    from ..funuid_config import cfg_str
    raw = cfg_str('command_cooldowns')
    if raw != _CACHE_RAW:
        _CACHE = _parse(raw)
        _CACHE_RAW = raw
    return _CACHE
def master_exempt() -> bool:
    from .adapter import current_pm
    return current_pm() == 0
def seconds_of(command: str) -> float:
    if not command:
        return 0
    return table().get(str(command).strip(), 0)
def remaining(user_id: str, bot_id: str, command: str) -> float:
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
    _SEEN[str(bot_id), str(user_id), str(command)] = time.monotonic()
def clear() -> None:
    _SEEN.clear()
def commands() -> List[str]:
    return sorted(table())
class RoundCooldown:
    def __init__(self, config_key: str, max_entries: int=500) -> None:
        self.config_key = config_key
        self._max = max_entries
        self._last: Dict[Tuple[str, str], float] = {}
    def mark(self, key: Tuple[str, str]) -> None:
        self._last[key] = time.monotonic()
        if len(self._last) > self._max:
            self._last.clear()
    def left(self, key: Tuple[str, str]) -> float:
        if master_exempt():
            return 0.0
        last = self._last.get(key)
        if last is None:
            return 0.0
        from ..funuid_config import cfg_int
        left = max(0, cfg_int(self.config_key)) - (time.monotonic() - last)
        return left if left > 0 else 0.0
    def clear(self) -> None:
        self._last.clear()
