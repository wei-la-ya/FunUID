import asyncio
from typing import Set, Dict, List, Callable, Iterable, Optional

from gsuid_core.logger import logger
from gsuid_core.server import on_core_shutdown

_TASK_GETTERS: Dict[str, Callable[[], Iterable[asyncio.Task]]] = {}

def track_tasks(name: str, getter: Callable[[], Iterable[asyncio.Task]]) -> None:
    _TASK_GETTERS[name] = getter

@on_core_shutdown(priority=5)
async def cancel_background_tasks() -> None:
    tasks: List[asyncio.Task] = []
    for getter in _TASK_GETTERS.values():
        tasks.extend((task for task in getter() if not task.done()))
    if not tasks:
        return
    for task in tasks:
        task.cancel()
    _, pending = await asyncio.wait(tasks, timeout=5)
    if pending:
        logger.warning(f'[FunUID] {len(pending)} 个后台任务未在 5s 内退出，交给事件循环收尾')

class TaskGroup:

    def __init__(self, name: str) -> None:
        self.name = name
        self.tasks: Set[asyncio.Task] = set()
        track_tasks(name, lambda: self.tasks)

    def schedule(self, coro) -> asyncio.Task:
        task = asyncio.create_task(coro)
        self.tasks.add(task)
        task.add_done_callback(self._retire)
        return task

    def cancel(self, task: Optional[asyncio.Task]) -> None:
        if task is not None and (not task.done()):
            task.cancel()

    def clear(self) -> None:
        self.tasks.clear()

    def _retire(self, task: asyncio.Task) -> None:
        self.tasks.discard(task)
        if not task.cancelled():
            exc = task.exception()
            if exc is not None:
                logger.warning(f'[FunUID] {self.name} 后台任务异常: {exc!r}')
