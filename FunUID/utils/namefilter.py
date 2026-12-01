"""昵称过滤：违规昵称统一显示成 ``***``。

榜单图、回复文案、数据库快照都走这里，避免有人在昵称里塞违禁词刷屏。

词表复用「今日超能力」那套（内置词 + 自定义词），另加一个 ``name_banwords``
配置，方便单独给昵称加词。
"""

from typing import List

MASK = "***"

# 昵称默认屏蔽词：辱骂 / 引流广告 / 违规交易
# 只放长度 ≥2 的词，避免「操作」「方便」这类正常词被误伤
DEFAULT_NAME_BAN_WORDS: List[str] = [
    # 辱骂
    "傻逼", "傻子", "脑残", "智障", "弱智", "废物", "垃圾人", "狗东西",
    "狗屎", "滚蛋", "你妈", "他妈", "尼玛", "妈的", "贱人", "婊子",
    "畜生", "去死", "死全家", "全家死", "rnmsl", "nmsl", "cnm", "tmd",
    # 引流 / 广告
    "加微信", "加qq", "加群", "私聊我", "私我", "免费领", "免费送",
    "一手货源", "代练", "代打", "刷钻", "刷单", "兼职日结", "日赚",
    "抖音号", "公众号", "扫码进", "点击链接", "网址",
    # 违规交易
    "出售账号", "收号", "买号", "卖号", "外挂", "辅助脚本", "破解版",
]


_CACHE: List[str] = []
_CACHE_KEY: tuple = ()


def _words() -> List[str]:
    """词表带缓存：配置没变就不重复解析（出榜单时会被调用几十次）。"""
    global _CACHE, _CACHE_KEY
    from ..funuid_config import cfg_bool, cfg_list
    from .superpower import BUILTIN_BAN_WORDS

    key = (
        cfg_bool("name_filter_builtin"),
        cfg_bool("superpower_builtin"),
        tuple(cfg_list("superpower_banwords")),
        tuple(cfg_list("name_banwords")),
    )
    if key == _CACHE_KEY and _CACHE:
        return _CACHE

    words: List[str] = []
    # 昵称默认词：开关默认开，老配置里存的是空列表也能生效
    if cfg_bool("name_filter_builtin"):
        words.extend(DEFAULT_NAME_BAN_WORDS)
    if cfg_bool("superpower_builtin"):
        words.extend(BUILTIN_BAN_WORDS)
    words.extend(cfg_list("superpower_banwords"))
    words.extend(cfg_list("name_banwords"))
    _CACHE = [str(word).strip() for word in words if str(word).strip()]
    _CACHE_KEY = key
    return _CACHE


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
