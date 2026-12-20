import asyncio
import base64
import json
import random
from datetime import date
from pathlib import Path
from typing import Dict, List, Optional

import msgspec

from gsuid_core.models import Message

from .msg import btn, panel
from .playstat import track
from .resource.RESOURCE_PATH import DORO_IMAGE_PATH, DORO_STATE_PATH


class DoroEnding(msgspec.Struct):
    id: int
    name: str
    english_name: str
    pic: str


class DoroBank(msgspec.Struct):
    datas: List[DoroEnding]


class DoroState(msgspec.Struct):
    date: str
    users: Dict[str, int]


_ENDINGS: Optional[List[DoroEnding]] = None
_STATE_LOCK = asyncio.Lock()


def _read_bank() -> List[DoroEnding]:
    data_path = DORO_IMAGE_PATH / 'doroendings.json'
    if not data_path.is_file():
        return []
    return msgspec.json.decode(data_path.read_bytes(), type=DoroBank).datas


async def _endings() -> List[DoroEnding]:
    global _ENDINGS
    if _ENDINGS is None:
        if not (DORO_IMAGE_PATH / 'doroendings.json').is_file():
            from .xieyin import ensure_assets

            await ensure_assets()
        _ENDINGS = await asyncio.to_thread(_read_bank)
    return _ENDINGS


def _write_state(state: DoroState) -> None:
    DORO_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    temp_path = DORO_STATE_PATH.with_suffix('.tmp')
    temp_path.write_bytes(msgspec.json.encode(state))
    temp_path.replace(DORO_STATE_PATH)


async def _daily_ending(bot_id: str, user_id: str, endings: List[DoroEnding]) -> DoroEnding:
    today = date.today().isoformat()
    user_key = f'{bot_id}:{user_id}'
    async with _STATE_LOCK:
        if DORO_STATE_PATH.is_file():
            state = msgspec.json.decode(
                await asyncio.to_thread(DORO_STATE_PATH.read_bytes),
                type=DoroState,
            )
            users = state.users if state.date == today else {}
        else:
            users = {}
        by_id = {ending.id: ending for ending in endings}
        existing_id = users.get(user_key)
        if existing_id in by_id:
            return by_id[existing_id]
        ending = random.choice(endings)
        users[user_key] = ending.id
        await asyncio.to_thread(_write_state, DoroState(date=today, users=users))
        return ending


async def today_doro(bot_id: str, user_id: str) -> List[Message]:
    endings = await _endings()
    if not endings:
        return panel(
            'Doro 结局图片还没有下载。',
            [[btn('同步Doro资源', '同步Doro资源'), btn('小游戏菜单', '小游戏菜单')]],
        )
    ending = await _daily_ending(bot_id, user_id, endings)
    image_path = DORO_IMAGE_PATH / 'DoroEndingPic' / ending.pic
    if not ending.pic or Path(ending.pic).name != ending.pic or not image_path.is_file():
        from .xieyin import ensure_assets

        await ensure_assets(force=True)
        global _ENDINGS
        _ENDINGS = None
        endings = await _endings()
        ending = next((item for item in endings if item.id == ending.id), ending)
        image_path = DORO_IMAGE_PATH / 'DoroEndingPic' / ending.pic
    if not image_path.is_file():
        return panel(
            f'## 🐣 今日 Doro 结局\n\n**{ending.name}**\n\n图片暂时不可用，请稍后同步资源。',
            [[btn('同步Doro资源', '同步Doro资源')]],
        )
    image = await asyncio.to_thread(image_path.read_bytes)
    encoded = base64.b64encode(image).decode('ascii')
    await track('Doro结局', bot_id)
    return [
        Message(type='markdown', data={'content': f'## 🐣 今日 Doro 结局\n\n**{ending.name}**'}),
        Message(type='image', data=f'base64://{encoded}'),
    ]


async def sync_doro() -> List[Message]:
    from .xieyin import ensure_assets

    changed, images, failed = await ensure_assets(force=True)
    global _ENDINGS
    _ENDINGS = None
    endings = await _endings()
    doro_images = sum(1 for path in DORO_IMAGE_PATH.joinpath('DoroEndingPic').glob('*') if path.is_file())
    content = '\n'.join([
        '## 🖼️ Doro 结局资源同步',
        '',
        f'> 更新状态 **{changed}** 次',
        f'> 谐音梗图片 **{images}** 张，Doro 结局 **{len(endings)}** 条、图片 **{doro_images}** 张',
        f'> 同步失败 **{failed}** 次',
    ])
    return panel(content, [[btn('今日Doro结局', '今日Doro结局'), btn('娱乐菜单', '娱乐菜单')]])
