"""后台任务生命周期：Core 停机 / 插件热重载时集中取消本插件的后台任务。

框架 ``reload_plugin`` 只清理注册表（定时 job / 生命周期 hook / 路由 /
admin 模型等），**不会取消插件自建的 asyncio 任务**；不做集中收尾的话，
热重载后旧模块的定时器仍会 fire（孤儿对局发出过期公告）。

各模块用 ``track_tasks`` 登记自己的任务集合（传 getter，收尾时读当前值），
``@on_core_shutdown`` 统一带超时取消。热重载时框架同样会先执行旧模块的
shutdown hook，所以重载与停机走同一条收尾路径。
"""

import asyncio
from typing import Set, Dict, List, Callable, Iterable, Optional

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


class TaskGroup:
    """一组后台任务：登记到 lifecycle（停机 / 热重载集中取消），并统一收尾告警。

    各玩法原本各写一套 ``TASKS`` + ``track_tasks`` + ``_retire`` + ``_schedule``，
    这里收成一处：``TASKS = TaskGroup("名字")``，起任务用 ``TASKS.schedule(coro)``。
    """

    def __init__(self, name: str) -> None:
        self.name = name
        self.tasks: Set[asyncio.Task] = set()
        track_tasks(name, lambda: self.tasks)

    def schedule(self, coro) -> asyncio.Task:
        """起一个后台任务并登记；返回任务对象，要取消由调用方自己 ``cancel``。"""
        task = asyncio.create_task(coro)
        self.tasks.add(task)
        task.add_done_callback(self._retire)
        return task

    def cancel(self, task: Optional[asyncio.Task]) -> None:
        """取消一个已登记的任务（None / 已完成都安全）。"""
        if task is not None and not task.done():
            task.cancel()

    def clear(self) -> None:
        """测试用：清空登记（不取消任务）。"""
        self.tasks.clear()

    def _retire(self, task: asyncio.Task) -> None:
        self.tasks.discard(task)
        if not task.cancelled():
            exc = task.exception()
            if exc is not None:
                logger.warning(f"[FunUID] {self.name} 后台任务异常: {exc!r}")
