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
