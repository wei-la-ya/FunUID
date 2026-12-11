"""FunUID 井字棋：系统先手 ⚫、玩家后手 ⚪，九宫格棋盘（参考图那种三行三格）。

- 九格都是可交互文本（点了等于发 ``#井字棋N``），空格显示白色方格 ⬜；
- 格子编号按阅读顺序 1~9（左上 → 右下），``#井字棋6`` 就是第二排第三个；
- **每人一局**：群聊、私聊都一样，各自跟系统下，互不干扰；
- **一分钟没落子就取消这一局**（每次真落子重新计时）；
- 纯娱乐：不产也不耗积分。
"""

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

SYS = "⚫"
USR = "⚪"
EMPTY = ""

# 系统「会犯错」的概率：这一手不走最优解，改成随机落子。
# 0 = 完美不输（玩家最多平局），1 = 纯随机乱下。
# 0.10 时「会堵会赢」的玩家通过率约 8%，0.25 时约 21%，0 时永远赢不了。
_BLUNDER = 0.10

# 多久没落子就取消这一局（秒）；每次真落子重新计时。
_IDLE_TIMEOUT = 60.0

# 同时保留的棋局上限，超了丢最旧的一盘（没人接着下的旧局不该一直占内存）。
_GAMES_MAX = 500

# 三连线：横 / 竖 / 斜
_LINES = (
    (0, 1, 2),
    (3, 4, 5),
    (6, 7, 8),
    (0, 3, 6),
    (1, 4, 7),
    (2, 5, 8),
    (0, 4, 8),
    (2, 4, 6),
)

# 空格的样子：白色方格。它和 ⚫ / ⚪ 同为 emoji，宽度一致；
# 不用参考图那种白圆是因为玩家棋子就是 ⚪，两者会撞脸。
EMPTY_MARK = "⬜"

_FULLWIDTH = str.maketrans("０１２３４５６７８９", "0123456789")
_FULLWIDTH_DIGITS = "０１２３４５６７８９"


@dataclass
class Game:
    """一局棋：棋盘 + 超时定时器。``key`` 是 (bot_id, user_id)，每人独立一局。"""

    key: Tuple[str, str]
    board: List[str]
    bot: Optional[Bot] = None
    task: Optional[asyncio.Task] = None
    group_chat: bool = True


GAMES: Dict[Tuple[str, str], Game] = {}
# 按局冷却：秒数走配置 tictactoe_cooldown（0 = 不冷却），主人不受限
_COOLDOWN = RoundCooldown("tictactoe_cooldown")
TASKS = TaskGroup("井字棋")

# 局面分缓存：(棋盘, 轮到谁, 已走步数) -> 分值
_CACHE: Dict[Tuple[Tuple[str, ...], str, int], int] = {}
_CACHE_MAX = 50000


def _cancel(game: Game) -> None:
    """撤掉这一局挂着的超时定时器。"""
    TASKS.cancel(game.task)
    game.task = None


def _arm(game: Game) -> None:
    """给这一局挂上「一分钟没落子就取消」的定时器（每次真落子都重挂）。"""
    _cancel(game)
    game.task = TASKS.schedule(_expire(game))


def _finish(game: Game) -> None:
    """这一局结束（分出胜负 / 下满）：撤定时器、记冷却起点，并从表里摘掉。"""
    _cancel(game)
    _COOLDOWN.mark(game.key)
    if GAMES.get(game.key) is game:
        GAMES.pop(game.key, None)


async def _expire(game: Game) -> None:
    """超时取消：只杀自己这一局的**当前**定时器。

    重开、终局、落子重挂之后，旧定时器必须 no-op——取消只是先手，
    真撞上「已经睡醒」的那一次，靠下面两个身份判断挡住。
    """
    await asyncio.sleep(_IDLE_TIMEOUT)
    if GAMES.get(game.key) is not game or game.task is not asyncio.current_task():
        return
    game.task = None
    GAMES.pop(game.key, None)
    _COOLDOWN.mark(game.key)
    if game.bot is not None:
        at, at_msgs = at_panel_head(game.key[1], game.group_chat)
        await game.bot.send(
            at_msgs
            + tip(f"{at}⏰ 一分钟没落子，这一局井字棋已取消。", [[btn("再来一局", "井字棋")]])
        )


def winner(board: List[str]) -> Optional[str]:
    """连成三子的一方（⚫ / ⚪）；没连成返回 None。"""
    for first, second, third in _LINES:
        if board[first] and board[first] == board[second] == board[third]:
            return board[first]
    return None


def _full(board: List[str]) -> bool:
    return all(board)


def _minimax(board: List[str], turn: str, depth: int) -> int:
    """轮到 ``turn`` 时的局面分：系统赢越早越高，玩家赢越早越低。

    同一局面（棋盘 + 轮到谁 + 已走步数）算一次就缓存：空盘首次要搜完整棵
    对局树（约 0.7 秒），不缓存的话每次开局都会卡一下事件循环。
    """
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
    """系统落子：多数时候走最优解，偶尔（``_BLUNDER``）随机乱下。

    :return: 落点下标 0~8；棋盘已满返回 -1
    """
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
    top = max(score for score, _ in scored)
    # 同样最优的落点里随机挑一个，免得每局开局都一样
    return random.choice([index for score, index in scored if score == top])


# 格子之间的间隔：一个全角空格 + 竖线 + 一个全角空格（全角空格不会被 markdown 压掉）
_CELL_GAP = "　|　"
# 行与行之间：先空一行（段落间距），再垫一行只含全角空格的空行（实打实多一行高度）。
# markdown 会把连续空行压成一次段落间距，想把行距撑高只能靠这种「有内容的空行」。
_ROW_GAP = "\n\n　\n"
# 每行前面加 "# "：整行走标题语法，棋子和方格（可交互文本）都在标题里。
# 只在富适配器上加；纯文本适配器加了会被拍平成【…】。
_ROW_HEAD = "# "


def _cell(board: List[str], index: int, rich: bool, live: bool) -> str:
    """一格的显示。

    **已落子的格子就是普通文本 emoji**（不可点，点了也没意义）；
    只有空格做成可交互文本（点了等于发 ``#井字棋N``），终局后整盘都退回普通文字。
    """
    mark = board[index]
    if rich:
        if mark:
            return mark
        return inline(EMPTY_MARK, f"井字棋{index + 1}") if live else EMPTY_MARK
    # 没有可交互文本的适配器（OneBot 等）：空格显示全角编号（与 emoji 同宽），照着发命令
    return mark or _FULLWIDTH_DIGITS[index + 1]


def board_text(board: List[str], live: bool = True) -> str:
    """棋盘正文：参考图那种九宫格——三行、每行三格，格子之间只用 ``|`` 分隔。

    不画横线，也不给格子加下划线：多一种字符就多一种宽度，竖线对不齐。
    富适配器上每行前面加 ``# ``，整行按标题语法渲染。
    """
    rich = is_rich()
    rows = []
    for row in range(3):
        cells = [_cell(board, row * 3 + col, rich, live) for col in range(3)]
        line = _CELL_GAP.join(cells)
        rows.append(f"{_ROW_HEAD}{line}" if rich else line)
    return _ROW_GAP.join(rows)


def _hint() -> str:
    """下一步怎么落子。"""
    if is_rich():
        return "点格子落子"
    return f"发 {cmd_text('井字棋')} 加格子里的数字落子"


def _cooldown_tip(left: float, user_id: str = "", group_chat: bool = True) -> List[Message]:
    """按局冷却中的提示。"""
    at, at_msgs = at_panel_head(user_id, group_chat)
    return at_msgs + tip(
        f"{at}⏳ 井字棋冷却中，还要等 {int(left) + 1} 秒。",
        [[btn("娱乐菜单", "娱乐菜单")]],
    )


def _view(
    board: List[str],
    note: str = "",
    again: bool = False,
    user_id: str = "",
    group_chat: bool = True,
) -> List[Message]:
    """棋盘面板：标题 + 棋盘 + 一句结果/下一步；终局带「再来一局」。

    终局后格子不再可点（``live=False``），整盘退回普通文字。
    """
    at, at_msgs = at_panel_head(user_id, group_chat)
    content = f"{at}## 井字棋（你 {USR} · 系统 {SYS}）\n\n{board_text(board, live=not again)}"
    if note:
        content += f"\n\n{note}"
    rows = [[btn("再来一局", "井字棋")]] if again else []
    return at_msgs + panel(content, rows)


def parse_cell(text: str) -> int:
    """把 ``6`` / ``６`` / `` 6 `` 解析成 1~9；不是 1~9 返回 0。"""
    arg = str(text or "").strip().translate(_FULLWIDTH)
    if len(arg) == 1 and arg in "123456789":
        return int(arg)
    return 0


def _start(key: Tuple[str, str], bot: Bot, group_chat: bool = True) -> Game:
    """开一局新棋：系统先手，开局就落第一子；同一个人重开就顶掉旧局。"""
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


async def play(
    bot: Bot, bot_id: str, user_id: str, text: str, group_chat: bool = True
) -> List[Message]:
    """开局（无参数）或落子（1~9）。

    落子后系统立刻应一手并重发棋盘；分出胜负或下满就结束这一盘。
    """
    key = (bot_id, user_id)
    arg = str(text or "").strip()

    if not arg:
        left = _COOLDOWN.left(key)
        if left > 0:
            return _cooldown_tip(left, user_id, group_chat)
        return _view(_start(key, bot, group_chat).board, _hint(), user_id=user_id, group_chat=group_chat)

    cell = parse_cell(arg)
    if not cell:
        # 不能给「开局」：点一下就把整盘丢了；enter=False 只把命令填进输入框
        at, at_msgs = at_panel_head(user_id, group_chat)
        return at_msgs + tip(f"{at}格子编号是 1~9。", [[btn("落子", "井字棋 ", enter=False)]])

    game = GAMES.get(key)
    if game is None:
        # 没开局直接落子：先替玩家开一局（系统先落第一子）再落这一手
        left = _COOLDOWN.left(key)
        if left > 0:
            return _cooldown_tip(left, user_id, group_chat)
        game = _start(key, bot, group_chat)

    index = cell - 1
    if game.board[index]:
        # 没真落子，超时照常走
        return _view(game.board, "这一格已经下过了。", user_id=user_id, group_chat=group_chat)

    board = game.board
    board[index] = USR
    if winner(board) == USR:
        _finish(game)
        return _view(board, "你赢了！", again=True, user_id=user_id, group_chat=group_chat)
    if _full(board):
        _finish(game)
        return _view(board, "平局。", again=True, user_id=user_id, group_chat=group_chat)

    move = system_move(board)
    if move >= 0:
        board[move] = SYS
    if winner(board) == SYS:
        _finish(game)
        return _view(board, "系统赢了。", again=True, user_id=user_id, group_chat=group_chat)
    if _full(board):
        _finish(game)
        return _view(board, "平局。", again=True, user_id=user_id, group_chat=group_chat)

    _arm(game)
    return _view(board, _hint(), user_id=user_id, group_chat=group_chat)
