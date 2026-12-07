"""FunUID 五子棋：15×15 标准盘，用户执黑先手、系统执白后手。

- 棋盘出图（PIL），坐标轴 A–O / 1–15，命令 ``#五子棋 H8`` 落子；
- 每手重发一张图并**撤回上一张**，聊天里只留最新一盘；
- **每人一局**；3 分钟没落子取消这一局；
- 系统是本地算法（棋型打分 + 邻域候选 + 少量失误），不接外部 AI；
- 纯娱乐：不产也不耗积分。
"""

import time
import random
import asyncio
from typing import Any, Set, Dict, List, Tuple, Optional
from dataclasses import dataclass

from PIL import ImageDraw

from gsuid_core.bot import Bot
from gsuid_core.logger import logger
from gsuid_core.models import Message
from gsuid_core.message_models import Button
from gsuid_core.utils.fonts.fonts import core_font
from gsuid_core.utils.image.convert import convert_img

from .msg import btn, tip, panel, with_image
from .lifecycle import track_tasks
from .rank_card import INK, MUTED, CARD_BG, CARD_EDGE, _paper_bg
from ..funuid_config import cfg_int

SIZE = 15
TOTAL = SIZE * SIZE
EMPTY, BLACK, WHITE = 0, 1, 2
COLS = "ABCDEFGHIJKLMNO"

# 系统「会犯错」的概率：这一手不走打分最高的点，改成在候选里随机落。
_BLUNDER = 0.10
# 防守权重：略高于进攻，优先堵对方的活四/冲四，但自己成五永远优先。
_DEFENSE = 1.1
# 连成五子的分值（远高于其它棋型，保证「能赢就赢 / 该堵就堵」）
_FIVE = 100000

# 多久没落子就取消这一局（秒）；每次真落子重新计时。棋盘大，比井字棋给得久。
_IDLE_TIMEOUT = 180.0

# 同时保留的棋局上限，超了丢最旧的一盘。
_GAMES_MAX = 500

_DIRS = ((0, 1), (1, 0), (1, 1), (1, -1))
_FULLWIDTH = str.maketrans("０１２３４５６７８９", "0123456789")
_FULLWIDTH_LETTERS = str.maketrans(
    "ＡＢＣＤＥＦＧＨＩＪＫＬＭＮＯ", "ABCDEFGHIJKLMNO"
)

# 棋型分：_SHAPES[连子数][空端数 0/1/2]
_SHAPES = {
    1: (0, 2, 10),
    2: (0, 20, 120),
    3: (0, 150, 1200),
    4: (0, 1500, 10000),
}


@dataclass
class Game:
    """一局棋：棋盘 + 超时定时器。``key`` 是 (bot_id, user_id)，每人独立一局。"""

    key: Tuple[str, str]
    board: List[int]
    bot: Optional[Bot] = None
    task: Optional[asyncio.Task] = None
    last: int = -1


GAMES: Dict[Tuple[str, str], Game] = {}
# 每个人上一局结束的时刻（monotonic）：按局冷却用
LAST_END: Dict[Tuple[str, str], float] = {}
# 每个人上一张棋盘图的消息 id：重开 / 终局后再开新局时，靠它把旧图撤掉。
# 单独放一张表（而不是挂在 Game 上），是因为终局后 Game 已经从 GAMES 里摘掉了。
LAST_IDS: Dict[Tuple[str, str], List[Any]] = {}
TASKS: Set[asyncio.Task] = set()
track_tasks("gomoku", lambda: TASKS)


# ---------------- 坐标 ----------------


def _idx(row: int, col: int) -> int:
    return row * SIZE + col


def _rc(index: int) -> Tuple[int, int]:
    return divmod(index, SIZE)


def coord_name(row: int, col: int) -> str:
    """(行, 列) → ``H8`` 这种坐标名。"""
    return f"{COLS[col]}{row + 1}"


def parse_coord(text: str) -> Optional[Tuple[int, int]]:
    """把 ``H8`` / ``h8`` / ``Ｈ８`` / ``H 8`` 解析成 (行, 列)；解析不出来返回 None。"""
    arg = str(text or "").strip().translate(_FULLWIDTH).translate(_FULLWIDTH_LETTERS)
    arg = arg.replace(" ", "").upper()
    if len(arg) < 2 or arg[0] not in COLS or not arg[1:].isdigit():
        return None
    row = int(arg[1:])
    if not 1 <= row <= SIZE:
        return None
    return row - 1, COLS.index(arg[0])


# ---------------- 规则 ----------------


def _full(board: List[int]) -> bool:
    return all(board)


def wins_at(board: List[int], index: int) -> bool:
    """``index`` 这一子是否连成了五子（只查穿过它的四个方向）。"""
    stone = board[index]
    if not stone:
        return False
    row, col = _rc(index)
    for d_row, d_col in _DIRS:
        count = 1
        for sign in (1, -1):
            r, c = row + d_row * sign, col + d_col * sign
            while 0 <= r < SIZE and 0 <= c < SIZE and board[_idx(r, c)] == stone:
                count += 1
                r += d_row * sign
                c += d_col * sign
        if count >= 5:
            return True
    return False


# ---------------- 系统落子（本地算法） ----------------


def _shape(board: List[int], row: int, col: int, d_row: int, d_col: int, stone: int) -> int:
    """在 (row, col) 落下 ``stone`` 后，这条线上的连子数与空端数对应的棋型分。"""
    count = 1
    open_ends = 0
    for sign in (1, -1):
        r, c = row + d_row * sign, col + d_col * sign
        while 0 <= r < SIZE and 0 <= c < SIZE and board[_idx(r, c)] == stone:
            count += 1
            r += d_row * sign
            c += d_col * sign
        if 0 <= r < SIZE and 0 <= c < SIZE and board[_idx(r, c)] == EMPTY:
            open_ends += 1
    if count >= 5:
        return _FIVE
    return _SHAPES.get(count, (0, 0, 0))[open_ends]


def score_at(board: List[int], index: int, stone: int) -> int:
    """在 ``index`` 落下 ``stone`` 的棋型总分（四个方向相加）。"""
    row, col = _rc(index)
    return sum(_shape(board, row, col, d_row, d_col, stone) for d_row, d_col in _DIRS)


def candidates(board: List[int]) -> List[int]:
    """候选落点：已有棋子周围 2 格内的空位；空盘给天元。"""
    stones = [index for index in range(TOTAL) if board[index]]
    if not stones:
        return [_idx(SIZE // 2, SIZE // 2)]
    spots: Set[int] = set()
    for index in stones:
        row, col = _rc(index)
        for d_row in range(-2, 3):
            for d_col in range(-2, 3):
                r, c = row + d_row, col + d_col
                if 0 <= r < SIZE and 0 <= c < SIZE and not board[_idx(r, c)]:
                    spots.add(_idx(r, c))
    return sorted(spots)


def system_move(board: List[int]) -> int:
    """系统落子：能连五就连五，对方要连五就堵，其余按「进攻 + 防守」打分选最高。

    :return: 落点下标；棋盘已满返回 -1
    """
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


# ---------------- 棋盘出图 ----------------

PAD = 30
LABEL = 42
CELL = 56
GRID = (SIZE - 1) * CELL
OX = PAD + LABEL
OY = PAD + LABEL
W = OX + GRID + PAD
H = OY + GRID + PAD
RADIUS = 18

# 星位（0 起）：四星 + 天元
STARS = ((3, 3), (3, 11), (11, 3), (11, 11), (7, 7))
BLACK_FILL = (32, 34, 38)
WHITE_FILL = (252, 252, 250)
LAST_MARK = (226, 98, 74)


def _stone(draw: ImageDraw.ImageDraw, cx: int, cy: int, stone: int) -> None:
    """画一颗棋子：黑子实心，白子描边。"""
    radius = CELL // 2 - 5
    box = [cx - radius, cy - radius, cx + radius, cy + radius]
    if stone == BLACK:
        draw.ellipse(box, fill=BLACK_FILL)
    else:
        draw.ellipse(box, fill=WHITE_FILL, outline=INK, width=2)


async def board_image(board: List[int], last: int = -1) -> bytes:
    """棋盘图：网格 + 星位 + 坐标轴 + 棋子，最后一手点一个红点。"""
    canvas = _paper_bg((W, H))
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle(
        [8, 8, W - 8, H - 8], radius=RADIUS, fill=CARD_BG, outline=CARD_EDGE
    )

    for step in range(SIZE):
        pos = step * CELL
        draw.line([(OX + pos, OY), (OX + pos, OY + GRID)], fill=INK, width=2)
        draw.line([(OX, OY + pos), (OX + GRID, OY + pos)], fill=INK, width=2)

    for row, col in STARS:
        cx, cy = OX + col * CELL, OY + row * CELL
        draw.ellipse([cx - 5, cy - 5, cx + 5, cy + 5], fill=INK)

    font = core_font(20)
    for step in range(SIZE):
        draw.text(
            (OX + step * CELL, PAD + LABEL // 2),
            COLS[step],
            font=font,
            fill=MUTED,
            anchor="mm",
        )
        draw.text(
            (PAD + LABEL // 2, OY + step * CELL),
            str(step + 1),
            font=font,
            fill=MUTED,
            anchor="mm",
        )

    for index, stone in enumerate(board):
        if not stone:
            continue
        row, col = _rc(index)
        _stone(draw, OX + col * CELL, OY + row * CELL, stone)

    if 0 <= last < TOTAL and board[last]:
        row, col = _rc(last)
        cx, cy = OX + col * CELL, OY + row * CELL
        draw.ellipse([cx - 6, cy - 6, cx + 6, cy + 6], fill=LAST_MARK)

    return await convert_img(canvas)


# ---------------- 对局状态 ----------------


def _retire(task: asyncio.Task) -> None:
    TASKS.discard(task)
    if not task.cancelled():
        exc = task.exception()
        if exc is not None:
            logger.warning(f"[FunUID] 五子棋后台任务异常: {exc!r}")


def _cancel(game: Game) -> None:
    if game.task is not None and not game.task.done():
        game.task.cancel()
    game.task = None


def _arm(game: Game) -> None:
    """挂上「3 分钟没落子就取消」的定时器（每次真落子都重挂）。"""
    _cancel(game)
    task = asyncio.create_task(_expire(game))
    game.task = task
    TASKS.add(task)
    task.add_done_callback(_retire)


def cooldown_left(key: Tuple[str, str]) -> float:
    """距下一次能开新局还剩几秒（0 表示现在就能开）。

    每局冷却秒数走配置 ``gomoku_cooldown``；一局结束（胜 / 负 / 平 / 超时取消）时开始计时。
    """
    last = LAST_END.get(key)
    if last is None:
        return 0.0
    left = max(0, cfg_int("gomoku_cooldown")) - (time.monotonic() - last)
    return left if left > 0 else 0.0


def _finish(game: Game) -> None:
    """这一局结束（分出胜负 / 下满）：撤定时器、记冷却起点，并从表里摘掉。"""
    _cancel(game)
    LAST_END[game.key] = time.monotonic()
    if len(LAST_END) > _GAMES_MAX:
        LAST_END.clear()
    if GAMES.get(game.key) is game:
        GAMES.pop(game.key, None)


async def _expire(game: Game) -> None:
    """超时取消：只杀自己这一局的**当前**定时器。"""
    await asyncio.sleep(_IDLE_TIMEOUT)
    if GAMES.get(game.key) is not game or game.task is not asyncio.current_task():
        return
    game.task = None
    GAMES.pop(game.key, None)
    LAST_END[game.key] = time.monotonic()
    if game.bot is not None:
        await game.bot.send(
            tip("⏰ 三分钟没落子，这一局五子棋已取消。", [[btn("再来一局", "五子棋")]])
        )


def _start(key: Tuple[str, str], bot: Bot) -> Game:
    """开一局新棋；同一个人重开就顶掉旧局。"""
    old = GAMES.get(key)
    if old is not None:
        _cancel(old)
    game = Game(key=key, board=[EMPTY] * TOTAL, bot=bot)
    GAMES[key] = game
    while len(GAMES) > _GAMES_MAX:
        stale = GAMES.pop(next(iter(GAMES)))
        _cancel(stale)
    _arm(game)
    return game


def _cooldown_tip(left: float) -> List[Message]:
    """按局冷却中的提示。"""
    return tip(
        f"⏳ 五子棋冷却中，还要等 {int(left) + 1} 秒。",
        [[btn("娱乐菜单", "娱乐菜单")]],
    )


def _move_button() -> Button:
    """落子按钮：``enter=False``，点了只把 ``#五子棋 `` 填进输入框，坐标自己补。

    提示类消息（坐标写错 / 格子已有子）也用它：**不能给「重开」**，
    玩家点一下就把整盘丢了。
    """
    return btn("落子", "五子棋 ", enter=False)


async def _recall(bot: Optional[Bot], key: Tuple[str, str]) -> None:
    """撤回这个人上一张棋盘图；平台不支持撤回时只告警。"""
    ids = LAST_IDS.pop(key, [])
    if bot is None or not ids:
        return
    try:
        await bot.unsend(ids)
    except Exception as exc:  # noqa: BLE001 - 撤回失败不影响对局
        logger.warning(f"[FunUID] 五子棋撤回失败: {exc}")


async def _send_board(game: Game, note: str, again: bool = False) -> None:
    """撤回旧图、发新图，并记住这次的消息 id 供下次撤回。"""
    bot = game.bot
    if bot is None:
        return
    image = await board_image(game.board, game.last)
    await _recall(bot, game.key)
    if again:
        rows = [[btn("再来一局", "五子棋")]]
    else:
        rows = [[_move_button()]]
    messages: List[Message] = with_image(
        image, panel(f"## 五子棋（你 ⚫ · 系统 ⚪）\n\n{note}", rows)
    )
    ids = await bot.send(messages, wait_recall=True)
    if ids:
        LAST_IDS[game.key] = list(ids)
        while len(LAST_IDS) > _GAMES_MAX:
            LAST_IDS.pop(next(iter(LAST_IDS)))


async def play(bot: Bot, bot_id: str, user_id: str, text: str) -> None:
    """开局（无参数）或落子（坐标）。消息由这里自己发（要拿消息 id 撤回旧图）。"""
    key = (bot_id, user_id)
    arg = str(text or "").strip()

    if not arg:
        left = cooldown_left(key)
        if left > 0:
            await bot.send(_cooldown_tip(left))
            return
        await _send_board(_start(key, bot), "你执黑先手，发 `#五子棋 H8` 落子")
        return

    spot = parse_coord(arg)
    if spot is None:
        await bot.send(tip("坐标是 A1 ~ O15，例如 `#五子棋 H8`。", [[_move_button()]]))
        return

    game = GAMES.get(key)
    if game is None:
        # 没开局直接落子：先替他开一局再落这一手
        left = cooldown_left(key)
        if left > 0:
            await bot.send(_cooldown_tip(left))
            return
        game = _start(key, bot)

    row, col = spot
    index = _idx(row, col)
    if game.board[index]:
        await bot.send(tip(f"{coord_name(row, col)} 已经有棋子了。", [[_move_button()]]))
        return

    board = game.board
    board[index] = BLACK
    game.last = index
    if wins_at(board, index):
        _finish(game)
        await _send_board(game, "你连成五子，赢了！", again=True)
        return
    if _full(board):
        _finish(game)
        await _send_board(game, "棋盘下满，平局。", again=True)
        return

    move = system_move(board)
    board[move] = WHITE
    game.last = move
    if wins_at(board, move):
        _finish(game)
        await _send_board(game, "系统连成五子，你输了。", again=True)
        return
    if _full(board):
        _finish(game)
        await _send_board(game, "棋盘下满，平局。", again=True)
        return

    _arm(game)
    await _send_board(game, f"系统落 {coord_name(*_rc(move))}，轮到你")
