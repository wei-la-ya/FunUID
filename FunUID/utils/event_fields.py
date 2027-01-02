from typing import Final

from gsuid_core.models import Event

from .namefilter import mask_name

# 与 Core 的展示名口径保持一致：群名片优先，其次平台昵称，最后兼容通用 name 字段。
_NAME_KEYS: Final[tuple[str, ...]] = ('card', 'nickname', 'name')
_GROUP_NAME_KEYS: Final[tuple[str, ...]] = ('group_name', 'group')
def group_name(ev: Event) -> str:
    sender = ev.sender
    if not isinstance(sender, dict):
        return ''
    for key in _GROUP_NAME_KEYS:
        value = sender.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ''
def sender_name(ev: Event) -> str:
    sender = ev.sender
    if not isinstance(sender, dict):
        return ''
    for key in _NAME_KEYS:
        if key not in sender:
            continue
        value = sender[key]
        if not isinstance(value, str):
            continue
        name = value.strip()
        if name:
            return mask_name(name)
    return ''
def gid(ev: Event) -> str:
    if is_private(ev):
        return ''
    return str(ev.group_id) if ev.group_id else ''
def is_private(ev: Event) -> bool:
    return str(ev.user_type or '') == 'direct'
def short_uid(user_id: str, prefix: str='用户') -> str:
    uid = str(user_id) if user_id is not None else ''
    return f'{prefix}{uid[-4:]}' if uid else prefix
def sender_avatar(ev: Event) -> str:
    sender = ev.sender
    if not isinstance(sender, dict):
        return ''
    if 'avatar' not in sender:
        return ''
    value = sender['avatar']
    if not isinstance(value, str):
        return ''
    url = value.strip()
    if url.startswith(('http://', 'https://')):
        return url
    return ''
