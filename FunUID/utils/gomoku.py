import random
import asyncio
from typing import Set, Dict, List, Tuple, Optional
from dataclasses import dataclass

from PIL import Image, ImageDraw

from gsuid_core.bot import Bot
from gsuid_core.models import Message
from gsuid_core.message_models import Button
from gsuid_core.utils.fonts.fonts import core_font
from gsuid_core.utils.image.convert import convert_img

from .msg import btn, tip, panel, at_head, cmd_text, with_image, at_panel_head
from .recall import MsgId, recall
from .adapter import is_rich
from .cooldown import RoundCooldown
from .lifecycle import TaskGroup
from .rank_card import INK, MUTED, CARD_BG, CARD_EDGE, _paper_bg

SIZE = 15
TOTAL = SIZE * SIZE
EMPTY, BLACK, WHITE = (0, 1, 2)
COLS = 'ABCDEFGHIJKLMNO'
_BLUNDER = 0.1
_DEFENSE = 1.1
_FIVE = 100000
_IDLE_TIMEOUT = 180.0
_GAMES_MAX = 500
_DIRS = ((0, 1), (1, 0), (1, 1), (1, -1))
_FULLWIDTH = str.maketrans('０１２３４５６７８９', '0123456789')
_FULLWIDTH_LETTERS = str.maketrans('ＡＢＣＤＥＦＧＨＩＪＫＬＭＮＯ', 'ABCDEFGHIJKLMNO')
_SHAPES = {1: (0, 2, 10), 2: (0, 20, 120), 3: (0, 150, 1200), 4: (0, 1500, 10000)}

@dataclass
class Game:
    key: Tuple[str, str]
    board: List[int]
    bot: Optional[Bot] = None
    task: Optional[asyncio.Task] = None
    last: int = -1
    group_chat: bool = True
GAMES: Dict[Tuple[str, str], Game] = {}
_COOLDOWN = RoundCooldown('gomoku_cooldown')
LAST_IDS: Dict[Tuple[str, str], List[MsgId]] = {}
TASKS = TaskGroup('五子棋')

def _idx(row: int, col: int) -> int:
    return row * SIZE + col

def _rc(index: int) -> Tuple[int, int]:
    return divmod(index, SIZE)

def coord_name(row: int, col: int) -> str:
    return f'{COLS[col]}{row + 1}'

def parse_coord(text: str) -> Optional[Tuple[int, int]]:
    arg = str(text or '').strip().translate(_FULLWIDTH).translate(_FULLWIDTH_LETTERS)
    arg = arg.replace(' ', '').upper()
    if len(arg) < 2 or arg[0] not in COLS or (not arg[1:].isdigit()):
        return None
    row = int(arg[1:])
    if not 1 <= row <= SIZE:
        return None
    return (row - 1, COLS.index(arg[0]))

def _full(board: List[int]) -> bool:
    return all(board)

def wins_at(board: List[int], index: int) -> bool:
    stone = board[index]
    if not stone:
        return False
    row, col = _rc(index)
    for d_row, d_col in _DIRS:
        count = 1
        for sign in (1, -1):
            r, c = (row + d_row * sign, col + d_col * sign)
            while 0 <= r < SIZE and 0 <= c < SIZE and (board[_idx(r, c)] == stone):
                count += 1
                r += d_row * sign
                c += d_col * sign
        if count >= 5:
            return True
    return False

def _shape(board: List[int], row: int, col: int, d_row: int, d_col: int, stone: int) -> int:
    count = 1
    open_ends = 0
    for sign in (1, -1):
        r, c = (row + d_row * sign, col + d_col * sign)
        while 0 <= r < SIZE and 0 <= c < SIZE and (board[_idx(r, c)] == stone):
            count += 1
            r += d_row * sign
            c += d_col * sign
        if 0 <= r < SIZE and 0 <= c < SIZE and (board[_idx(r, c)] == EMPTY):
            open_ends += 1
    if count >= 5:
        return _FIVE
    return _SHAPES.get(count, (0, 0, 0))[open_ends]

def score_at(board: List[int], index: int, stone: int) -> int:
    row, col = _rc(index)
    return sum((_shape(board, row, col, d_row, d_col, stone) for d_row, d_col in _DIRS))

def candidates(board: List[int]) -> List[int]:
    stones = [index for index in range(TOTAL) if board[index]]
    if not stones:
        return [_idx(SIZE // 2, SIZE // 2)]
    spots: Set[int] = set()
    for index in stones:
        row, col = _rc(index)
        for d_row in range(-2, 3):
            for d_col in range(-2, 3):
                r, c = (row + d_row, col + d_col)
                if 0 <= r < SIZE and 0 <= c < SIZE and (not board[_idx(r, c)]):
                    spots.add(_idx(r, c))
    return sorted(spots)

def system_move(board: List[int]) -> int:
    spots = candidates(board)
    if not spots:
        return -1
    if random.random() < _BLUNDER:
        return random.choice(spots)
    attack = {index: score_at(board, index, WHITE) for index in spots}
    finish = [index for index in spots if attack[index] >= _FIVE]
    if finish:
        return random.choice(finish)
    defense = {index: score_at(board, index, BLACK) for index in spots}
    block = [index for index in spots if defense[index] >= _FIVE]
    if block:
        return random.choice(block)
    total = {index: attack[index] + defense[index] * _DEFENSE for index in spots}
    top = max(total.values())
    return random.choice([index for index in spots if total[index] == top])
PAD = 30
LABEL = 42
CELL = 56
GRID = (SIZE - 1) * CELL
OX = PAD + LABEL
OY = PAD + LABEL
W = OX + GRID + PAD
H = OY + GRID + PAD
RADIUS = 18
STARS = ((3, 3), (3, 11), (11, 3), (11, 11), (7, 7))
BLACK_FILL = (32, 34, 38)
WHITE_FILL = (252, 252, 250)
LAST_MARK = (226, 98, 74)

def _stone(draw: ImageDraw.ImageDraw, cx: int, cy: int, stone: int) -> None:
    radius = CELL // 2 - 5
    box = [cx - radius, cy - radius, cx + radius, cy + radius]
    if stone == BLACK:
        draw.ellipse(box, fill=BLACK_FILL)
    else:
        draw.ellipse(box, fill=WHITE_FILL, outline=INK, width=2)

def _render_board(board: List[int], last: int=-1) -> Image.Image:
    canvas = _paper_bg((W, H))
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle([8, 8, W - 8, H - 8], radius=RADIUS, fill=CARD_BG, outline=CARD_EDGE)
    for step in range(SIZE):
        pos = step * CELL
        draw.line([(OX + pos, OY), (OX + pos, OY + GRID)], fill=INK, width=2)
        draw.line([(OX, OY + pos), (OX + GRID, OY + pos)], fill=INK, width=2)
    for row, col in STARS:
        cx, cy = (OX + col * CELL, OY + row * CELL)
        draw.ellipse([cx - 5, cy - 5, cx + 5, cy + 5], fill=INK)
    font = core_font(20)
    for step in range(SIZE):
        draw.text((OX + step * CELL, PAD + LABEL // 2), COLS[step], font=font, fill=MUTED, anchor='mm')
        draw.text((PAD + LABEL // 2, OY + step * CELL), str(step + 1), font=font, fill=MUTED, anchor='mm')
    for index, stone in enumerate(board):
        if not stone:
            continue
        row, col = _rc(index)
        _stone(draw, OX + col * CELL, OY + row * CELL, stone)
    if 0 <= last < TOTAL and board[last]:
        row, col = _rc(last)
        cx, cy = (OX + col * CELL, OY + row * CELL)
        draw.ellipse([cx - 6, cy - 6, cx + 6, cy + 6], fill=LAST_MARK)
    return canvas

async def board_image(board: List[int], last: int=-1) -> bytes:
    canvas = await asyncio.to_thread(_render_board, board, last)
    return await convert_img(canvas)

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
        await game.bot.send(at_msgs + tip(f'{at}⏰ 三分钟没落子，这一局五子棋已取消。', [[btn('再来一局', '五子棋')]]))

def _start(key: Tuple[str, str], bot: Bot, group_chat: bool=True) -> Game:
    old = GAMES.get(key)
    if old is not None:
        _cancel(old)
    game = Game(key=key, board=[EMPTY] * TOTAL, bot=bot, group_chat=group_chat)
    GAMES[key] = game
    while len(GAMES) > _GAMES_MAX:
        stale = GAMES.pop(next(iter(GAMES)))
        _cancel(stale)
    _arm(game)
    return game

def _cooldown_tip(left: float, user_id: str='', group_chat: bool=True) -> List[Message]:
    at, at_msgs = at_panel_head(user_id, group_chat)
    return at_msgs + tip(f'{at}⏳ 五子棋冷却中，还要等 {int(left) + 1} 秒。', [[btn('娱乐菜单', '娱乐菜单')]])

def _move_button() -> Button:
    return btn('落子', '五子棋 ', enter=False)

async def _recall(bot: Optional[Bot], key: Tuple[str, str]) -> None:
    await recall(bot, LAST_IDS.pop(key, []), '五子棋')

async def _send_board(game: Game, note: str, again: bool=False) -> None:
    bot = game.bot
    if bot is None:
        return
    image = await board_image(game.board, game.last)
    await _recall(bot, game.key)
    if again:
        rows = [[btn('再来一局', '五子棋')]]
    else:
        rows = [[_move_button()]]
    head = at_head(game.key[1], is_rich()) if game.group_chat else []
    messages: List[Message] = with_image(image, head + panel(f'## 五子棋（你 ⚫ · 系统 ⚪）\n\n{note}', rows))
    ids = await bot.send(messages, wait_recall=True)
    if ids:
        LAST_IDS[game.key] = list(ids)
        while len(LAST_IDS) > _GAMES_MAX:
            LAST_IDS.pop(next(iter(LAST_IDS)))

async def play(bot: Bot, bot_id: str, user_id: str, text: str, group_chat: bool=True) -> None:
    key = (bot_id, user_id)
    arg = str(text or '').strip()
    at, at_msgs = at_panel_head(user_id, group_chat)
    if not arg:
        left = _COOLDOWN.left(key)
        if left > 0:
            await bot.send(_cooldown_tip(left, user_id, group_chat))
            return
        await _send_board(_start(key, bot, group_chat), f"你执黑先手，发 `{cmd_text('五子棋 H8')}` 落子")
        return
    spot = parse_coord(arg)
    if spot is None:
        await bot.send(at_msgs + tip(f"{at}坐标是 A1 ~ O15，例如 `{cmd_text('五子棋 H8')}`。", [[_move_button()]]))
        return
    game = GAMES.get(key)
    if game is None:
        left = _COOLDOWN.left(key)
        if left > 0:
            await bot.send(_cooldown_tip(left, user_id, group_chat))
            return
        game = _start(key, bot, group_chat)
    row, col = spot
    index = _idx(row, col)
    if game.board[index]:
        await bot.send(at_msgs + tip(f'{at}{coord_name(row, col)} 已经有棋子了。', [[_move_button()]]))
        return
    board = game.board
    board[index] = BLACK
    game.last = index
    if wins_at(board, index):
        _finish(game)
        await _send_board(game, '你连成五子，赢了！', again=True)
        return
    if _full(board):
        _finish(game)
        await _send_board(game, '棋盘下满，平局。', again=True)
        return
    move = system_move(board)
    board[move] = WHITE
    game.last = move
    if wins_at(board, move):
        _finish(game)
        await _send_board(game, '系统连成五子，你输了。', again=True)
        return
    if _full(board):
        _finish(game)
        await _send_board(game, '棋盘下满，平局。', again=True)
        return
    _arm(game)
    await _send_board(game, f'系统落 {coord_name(*_rc(move))}，轮到你')
