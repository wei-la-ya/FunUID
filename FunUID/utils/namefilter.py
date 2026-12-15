import re
import unicodedata
from typing import List

MASK = '***'
DEFAULT_NAME_BAN_WORDS: List[str] = ['傻逼', '傻子', '脑残', '智障', '弱智', '废物', '垃圾人', '狗东西', '狗屎', '滚蛋',
    '你妈', '他妈', '尼玛', '妈的', '贱人', '婊子', '畜生', '去死', '死全家', '全家死', 'rnmsl', 'nmsl', 'cnm', 'tmd',
    '加微信', '加qq', '加群', '私聊我', '私我', '免费领', '免费送', '一手货源', '代练', '代打', '刷钻', '刷单',
    '兼职日结', '日赚', '抖音号', '公众号', '扫码进', '点击链接', '网址', '出售账号', '收号', '买号', '卖号', '外挂',
    '辅助脚本', '破解版']
_CACHE: List[str] = []
_CACHE_KEY: tuple = ()
_INVISIBLE_RE = re.compile('[\\s\\u200b\\u200c\\u200d\\u2060\\u2061\\u2062\\u2063\\u2064\\ufeff\\u00ad\\u180e]+')

def _normalize(text: str) -> str:
    folded = unicodedata.normalize('NFKC', str(text or '')).lower()
    return _INVISIBLE_RE.sub('', folded)

def _words() -> List[str]:
    global _CACHE, _CACHE_KEY
    from .superpower import BUILTIN_BAN_WORDS
    from ..funuid_config import cfg_bool, cfg_list
    key = (cfg_bool('name_filter_builtin'), cfg_bool('superpower_builtin'), tuple(cfg_list('superpower_banwords')),
        tuple(cfg_list('name_banwords')))
    if key == _CACHE_KEY and _CACHE:
        return _CACHE
    words: List[str] = []
    if cfg_bool('name_filter_builtin'):
        words.extend(DEFAULT_NAME_BAN_WORDS)
    if cfg_bool('superpower_builtin'):
        words.extend(BUILTIN_BAN_WORDS)
    words.extend(cfg_list('superpower_banwords'))
    words.extend(cfg_list('name_banwords'))
    normalized = [_normalize(word) for word in words]
    _CACHE = [word for word in normalized if word]
    _CACHE_KEY = key
    return _CACHE

def is_dirty(name: str) -> bool:
    text = str(name or '')
    if not text:
        return False
    lowered = _normalize(text)
    if not lowered:
        return False
    return any((word in lowered for word in _words()))

def mask_name(name: str) -> str:
    if not name:
        return name
    return MASK if is_dirty(name) else name
__all__ = ['MASK', 'is_dirty', 'mask_name']
