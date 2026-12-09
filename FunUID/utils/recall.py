"""撤回 bot 已发出的消息：各玩法共用。

撤回一律排在结算之后、单独任务里跑（见各玩法的 ``_recall_later``）：
失败（平台不支持 / 没权限 / 网络）只告警，**不能影响结算**。
"""

from typing import List, Union, Optional

from gsuid_core.bot import Bot
from gsuid_core.logger import logger

# 消息 id：QQ 官方返回 str，OneBot 等返回 int，统一用具体联合类型而非 Any
MsgId = Union[str, int]


async def recall(bot: Optional[Bot], ids: List[MsgId], name: str = "") -> None:
    """撤回这些消息 id；``bot`` 为空或 ``ids`` 为空时静默跳过。

    :param name: 玩法名，只用于日志定位（如「舒尔特」「守岸人」）
    """
    if bot is None or not ids:
        return
    try:
        await bot.unsend(list(ids))
    except Exception as exc:  # noqa: BLE001 - 撤回失败不影响结算
        logger.warning(f"[FunUID] {name}撤回失败: {exc}")
