import asyncio
from typing import List, Union, Optional

from gsuid_core.bot import Bot
from gsuid_core.logger import logger

MsgId = Union[str, int]
async def recall(bot: Optional[Bot], ids: List[MsgId], name: str='') -> None:
    clean = [item for item in ids if item is not None and str(item).strip() not in ('', 'None', 'undefined', 'null')]
    if bot is None or not clean:
        return
    try:
        await bot.unsend(list(clean))
    except Exception as exc:
        logger.warning(f'[FunUID] {name}撤回失败: {exc}')


def drop_round(round_, rounds: dict, user_index: dict, key_of) -> None:
    round_.done = True
    rounds.pop(round_.sid, None)
    key = key_of(round_.bot_id, round_.group_id, round_.user_id)
    if user_index.get(key) == round_.sid:
        user_index.pop(key, None)
    current = asyncio.current_task()
    for task in round_.tasks:
        if task is not current and (not task.done()):
            task.cancel()


async def recall_round(round_, name: str, match) -> None:
    bot = round_.bot
    if bot is None:
        return
    ids: List[MsgId] = list(round_.message_ids)
    if not ids:
        logger.debug(f'[FunUID] {name}结算撤回跳过：适配器未返回消息 id')
        return
    round_.message_ids.clear()
    await recall(bot, ids, name)
