import random
import asyncio
from typing import Dict, List, Tuple, Optional
from dataclasses import dataclass

from gsuid_core.bot import Bot
from gsuid_core.models import Message

from .msg import btn, tip, panel, inline, cmd_text, at_panel_head
from .adapter import is_rich
from .cooldown import RoundCooldown
from .lifecycle import TaskGroup

SYS = '⚫'
USR = '⚪'
EMPTY = ''
_BLUNDER = 0.1
_IDLE_TIMEOUT = 60.0
_GAMES_MAX = 500
_LINES = ((0, 1, 2), (3, 4, 5), (6, 7, 8), (0, 3, 6), (1, 4, 7), (2, 5, 8), (0, 4, 8), (2, 4, 6))
EMPTY_MARK = '⬜'
_FULLWIDTH = str.maketrans('０１２３４５６７８９', '0123456789')
_FULLWIDTH_DIGITS = '０１２３４５６７８９'

@dataclass
class Game:
    key: Tuple[str, str]
    board: List[str]
    bot: Optional[Bot] = None
    task: Optional[asyncio.Task] = None
    group_chat: bool = True
GAMES: Dict[Tuple[str, str], Game] = {}
_COOLDOWN = RoundCooldown('tictactoe_cooldown')
TASKS = TaskGroup('井字棋')
_CACHE: Dict[Tuple[Tuple[str, ...], str, int], int] = {}
_CACHE_MAX = 50000

def _cancel(game: Game) -> None:
    TASKS.cancel(game.task)
    game.task = None

def _arm(game: Game) -> None:
    _cancel(game)
    game.task = TASKS.schedule(_expire(game))

def _finish(game: Game) -> None:
    _cancel(game)
    _COOLDOWN.mark(game.key)
    if GAMES.get(game.key) is game:
        GAMES.pop(game.key, None)

async def _expire(game: Game) -> None:
    await asyncio.sleep(_IDLE_TIMEOUT)
    if GAMES.get(game.key) is not game or game.task is not asyncio.current_task():
        return
    game.task = None
    GAMES.pop(game.key, None)
    _COOLDOWN.mark(game.key)
    if game.bot is not None:
        at, at_msgs = at_panel_head(game.key[1], game.group_chat)
        await game.bot.send(at_msgs + tip(f'{at}⏰ 一分钟没落子，这一局井字棋已取消。', [[btn('再来一局', '井字棋')]]))

def winner(board: List[str]) -> Optional[str]:
    for first, second, third in _LINES:
        if board[first] and board[first] == board[second] == board[third]:
            return board[first]
    return None

def _full(board: List[str]) -> bool:
    return all(board)

def _minimax(board: List[str], turn: str, depth: int) -> int:
    win = winner(board)
    if win == SYS:
        return 10 - depth
    if win == USR:
        return depth - 10
    if _full(board):
        return 0
    key = (tuple(board), turn, depth)
    cached = _CACHE.get(key)
    if cached is not None:
        return cached
    best: Optional[int] = None
    for index in range(9):
        if board[index]:
            continue
        board[index] = turn
        value = _minimax(board, USR if turn == SYS else SYS, depth + 1)
        board[index] = EMPTY
        if best is None:
            best = value
        elif turn == SYS:
            best = max(best, value)
        else:
            best = min(best, value)
    result = best if best is not None else 0
    if len(_CACHE) >= _CACHE_MAX:
        _CACHE.clear()
    _CACHE[key] = result
    return result

def system_move(board: List[str]) -> int:
    empty = [index for index in range(9) if not board[index]]
    if not empty:
        return -1
    if random.random() < _BLUNDER:
        return random.choice(empty)
    scored: List[Tuple[int, int]] = []
    for index in empty:
        board[index] = SYS
        scored.append((_minimax(board, USR, 1), index))
        board[index] = EMPTY
    top = max((score for score, _ in scored))
    return random.choice([index for score, index in scored if score == top])
_CELL_GAP = '\u3000|\u3000'
_ROW_GAP = '\n\n\u3000\n'
_ROW_HEAD = '# '

def _cell(board: List[str], index: int, rich: bool, live: bool) -> str:
    mark = board[index]
    if rich:
        if mark:
            return mark
        return inline(EMPTY_MARK, f'井字棋{index + 1}') if live else EMPTY_MARK
    return mark or _FULLWIDTH_DIGITS[index + 1]

def board_text(board: List[str], live: bool=True) -> str:
    rich = is_rich()
    rows = []
    for row in range(3):
        cells = [_cell(board, row * 3 + col, rich, live) for col in range(3)]
        line = _CELL_GAP.join(cells)
        rows.append(f'{_ROW_HEAD}{line}' if rich else line)
    return _ROW_GAP.join(rows)

def _hint() -> str:
    if is_rich():
        return '点格子落子'
    return f"发 {cmd_text('井字棋')} 加格子里的数字落子"

def _cooldown_tip(left: float, user_id: str='', group_chat: bool=True) -> List[Message]:
    at, at_msgs = at_panel_head(user_id, group_chat)
    return at_msgs + tip(f'{at}⏳ 井字棋冷却中，还要等 {int(left) + 1} 秒。', [[btn('娱乐菜单', '娱乐菜单')]])

def _view(board: List[str], note: str='', again: bool=False, user_id: str='', group_chat: bool=True) -> List[Message]:
    at, at_msgs = at_panel_head(user_id, group_chat)
    content = f'{at}## 井字棋（你 {USR} · 系统 {SYS}）\n\n{board_text(board, live=not again)}'
    if note:
        content += f'\n\n{note}'
    rows = [[btn('再来一局', '井字棋')]] if again else []
    return at_msgs + panel(content, rows)

def parse_cell(text: str) -> int:
    arg = str(text or '').strip().translate(_FULLWIDTH)
    if len(arg) == 1 and arg in '123456789':
        return int(arg)
    return 0

def _start(key: Tuple[str, str], bot: Bot, group_chat: bool=True) -> Game:
    old = GAMES.get(key)
    if old is not None:
        _cancel(old)
    board = [EMPTY] * 9
    board[system_move(board)] = SYS
    game = Game(key=key, board=board, bot=bot, group_chat=group_chat)
    GAMES[key] = game
    while len(GAMES) > _GAMES_MAX:
        stale = GAMES.pop(next(iter(GAMES)))
        _cancel(stale)
    _arm(game)
    return game

async def play(bot: Bot, bot_id: str, user_id: str, text: str, group_chat: bool=True) -> List[Message]:
    key = (bot_id, user_id)
    arg = str(text or '').strip()
    if not arg:
        left = _COOLDOWN.left(key)
        if left > 0:
            return _cooldown_tip(left, user_id, group_chat)
        return _view(_start(key, bot, group_chat).board, _hint(), user_id=user_id, group_chat=group_chat)
    cell = parse_cell(arg)
    if not cell:
        at, at_msgs = at_panel_head(user_id, group_chat)
        return at_msgs + tip(f'{at}格子编号是 1~9。', [[btn('落子', '井字棋 ', enter=False)]])
    game = GAMES.get(key)
    if game is None:
        left = _COOLDOWN.left(key)
        if left > 0:
            return _cooldown_tip(left, user_id, group_chat)
        game = _start(key, bot, group_chat)
    index = cell - 1
    if game.board[index]:
        return _view(game.board, '这一格已经下过了。', user_id=user_id, group_chat=group_chat)
    board = game.board
    board[index] = USR
    if winner(board) == USR:
        _finish(game)
        return _view(board, '你赢了！', again=True, user_id=user_id, group_chat=group_chat)
    if _full(board):
        _finish(game)
        return _view(board, '平局。', again=True, user_id=user_id, group_chat=group_chat)
    move = system_move(board)
    if move >= 0:
        board[move] = SYS
    if winner(board) == SYS:
        _finish(game)
        return _view(board, '系统赢了。', again=True, user_id=user_id, group_chat=group_chat)
    if _full(board):
        _finish(game)
        return _view(board, '平局。', again=True, user_id=user_id, group_chat=group_chat)
    _arm(game)
    return _view(board, _hint(), user_id=user_id, group_chat=group_chat)
