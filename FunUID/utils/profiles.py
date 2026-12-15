from typing import Dict, Tuple

from gsuid_core.models import Event

from ..utils.event_fields import gid, sender_name, sender_avatar
from ..utils.database.models import FunUserProfile

_SEEN: Dict[str, Tuple[str, str]] = {}

async def remember(ev: Event) -> None:
    user_id = str(ev.user_id or '')
    bot_id = str(ev.bot_id or '')
    if not user_id or not bot_id:
        return
    url = sender_avatar(ev)
    name = sender_name(ev)
    if not url and (not name):
        return
    key = f'{bot_id}:{user_id}'
    if _SEEN.get(key) == (url, name):
        return
    await FunUserProfile.touch(user_id, bot_id, gid(ev), name, url)
    _SEEN[key] = (url, name)
    if len(_SEEN) > 5000:
        _SEEN.clear()

async def profile_map(bot_id: str, user_ids: list[str]) -> Dict[str, Tuple[str, str]]:
    return await FunUserProfile.profile_map(bot_id, user_ids)
