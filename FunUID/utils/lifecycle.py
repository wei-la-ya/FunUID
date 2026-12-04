"""后台任务生命周期：Core 停机 / 插件热重载时集中取消本插件的后台任务。

框架 ``reload_plugin`` 只清理注册表（定时 job / 生命周期 hook / 路由 /
admin 模型等），**不会取消插件自建的 asyncio 任务**；不做集中收尾的话，
热重载后旧模块的定时器仍会 fire（孤儿对局发出过期公告）。

各模块用 ``track_tasks`` 登记自己的任务集合（传 getter，收尾时读当前值），
``@on_core_shutdown`` 统一带超时取消。热重载时框架同样会先执行旧模块的
shutdown hook，所以重载与停机走同一条收尾路径。
"""

import asyncio
from typing import Dict, List, Callable, Iterable

from gsuid_core.logger import logger
from gsuid_core.server import on_core_shutdown

_TASK_GETTERS: Dict[str, Callable[[], Iterable[asyncio.Task]]] = {}


def track_tasks(name: str, getter: Callable[[], Iterable[asyncio.Task]]) -> None:
    """登记一组后台任务（名字只用于日志定位）。"""
    _TASK_GETTERS[name] = getter


@on_core_shutdown(priority=5)
async def cancel_background_tasks() -> None:
    tasks: List[asyncio.Task] = []
    for getter in _TASK_GETTERS.values():
        tasks.extend(task for task in getter() if not task.done())
    if not tasks:
        return
    for task in tasks:
        task.cancel()
    _, pending = await asyncio.wait(tasks, timeout=5)
    if pending:
        logger.warning(f"[FunUID] {len(pending)} 个后台任务未在 5s 内退出，交给事件循环收尾")
