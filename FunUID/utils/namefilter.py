"""昵称过滤：违规昵称统一显示成 ``***``。

榜单图、回复文案、数据库快照都走这里，避免有人在昵称里塞违禁词刷屏。

词表复用「今日超能力」那套（内置词 + 自定义词），另加一个 ``name_banwords``
配置，方便单独给昵称加词。
"""

from typing import List

MASK = "***"


def _words() -> List[str]:
    from ..funuid_config import cfg_bool, cfg_list
    from .superpower import BUILTIN_BAN_WORDS

    words: List[str] = []
    if cfg_bool("superpower_builtin"):
        words.extend(BUILTIN_BAN_WORDS)
    words.extend(cfg_list("superpower_banwords"))
    words.extend(cfg_list("name_banwords"))
    return [str(word).strip() for word in words if str(word).strip()]


def is_dirty(name: str) -> bool:
    """昵称是否命中违禁词。"""
    text = str(name or "")
    if not text:
        return False
    lowered = text.lower()
    return any(word.lower() in lowered for word in _words())


def mask_name(name: str) -> str:
    """命中违禁词就换成 ``***``，其余原样返回。"""
    if not name:
        return name
    return MASK if is_dirty(name) else name


__all__ = ["MASK", "is_dirty", "mask_name"]
