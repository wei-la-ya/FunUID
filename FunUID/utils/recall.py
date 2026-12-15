import asyncio
from typing import List, Union, Optional

from gsuid_core.bot import Bot
from gsuid_core.logger import logger

MsgId = Union[str, int]
async def recall(bot: Optional[Bot], ids: List[MsgId], name: str='') -> None:
    if bot is None or not ids:
        return
    try:
        await bot.unsend(list(ids))
    except Exception as exc:
        logger.warning(f'[FunUID] {name}撤回失败: {exc}')


def drop_round(round_, rounds: dict, user_index: dict, key_of) -> None:
    round_.done = True
    rounds.pop(round_.sid, None)
    key = key_of(round_.bot_id, round_.user_id)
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
    if not ids and round_.sent_wall > 0:
        try:
            from gsuid_core.message_history.cache import CoreMessageCache
            rows = await CoreMessageCache.select_recent(bot.session_id, 12)
            ids = [row.msg_id for row in rows if row.role != 'user' and row.msg_id
                and (row.timestamp >= round_.sent_wall - 0.5) and match(row)]
        except Exception as exc:
            logger.debug(f'[FunUID] {name}撤回兜底查询失败: {exc}')
    if not ids:
        logger.warning(f'[FunUID] {name}结算撤回跳过：适配器未返回消息 id 且出站历史无记录')
        return
    round_.message_ids.clear()
    await recall(bot, ids, name)
