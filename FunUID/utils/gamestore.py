import asyncio
from typing import List

from gsuid_core.models import Message

from .msg import btn, tip


def cancel(tasks, game) -> None:
    tasks.cancel(game.task)
    game.task = None
def arm(tasks, game, coro) -> None:
    cancel(tasks, game)
    game.task = tasks.schedule(coro)
def finish(tasks, cooldown, games, game) -> None:
    cancel(tasks, game)
    cooldown.mark(game.key)
    if games.get(game.key) is game:
        games.pop(game.key, None)
async def expire(games, cooldown, game, timeout: float, text: str, again: str) -> None:
    if timeout <= 0:
        return
    await asyncio.sleep(timeout)
    if games.get(game.key) is not game or game.task is not asyncio.current_task():
        return
    game.task = None
    games.pop(game.key, None)
    cooldown.mark(game.key)
    if game.bot is not None:
        await game.bot.send(tip(text, [[btn('再来一局', again)]]), at_sender=game.group_chat)
def register(games, cancel_fn, arm_fn, game, max_size: int):
    games[game.key] = game
    while len(games) > max_size:
        cancel_fn(games.pop(next(iter(games))))
    arm_fn(game)
    return game
def cooldown_tip(name: str, left: float) -> List[Message]:
    return tip(f'⏳ {name}冷却中，还要等 {int(left) + 1} 秒。', [[btn('娱乐菜单', '娱乐菜单')]])
def remember_ids(last_ids, key, ids, max_size: int) -> None:
    if ids:
        last_ids[key] = list(ids)
        while len(last_ids) > max_size:
            last_ids.pop(next(iter(last_ids)))
