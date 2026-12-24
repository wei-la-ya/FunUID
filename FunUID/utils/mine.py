import time
import random
import asyncio
from typing import Set, Dict, List, Tuple, Optional
from dataclasses import field, dataclass

from gsuid_core.bot import Bot
from gsuid_core.models import Message
from gsuid_core.message_models import Button

from . import gamestore as gs
from .msg import btn, tip, panel, at_head, cmd_text, with_image, at_panel_head
from .points import pay_points, point_line, award_points
from .recall import MsgId, recall
from .adapter import is_rich
from .cooldown import RoundCooldown
from .playstat import track
from .lifecycle import TaskGroup
from .mine_card import COLS, FLAG, OPEN, HIDDEN, board_image
from .rank_card import RankDelivery, record_rank_view
from ..funuid_config import cfg_int, cfg_bool
from .database.models import FunMineRecord

_GAMES_MAX = 500
_FULLWIDTH = str.maketrans('０１２３４５６７８９', '0123456789')
_FULLWIDTH_LETTERS = str.maketrans('ＡＢＣＤＥＦＧＨＩＪＫＬＭＮＯＰ', 'ABCDEFGHIJKLMNOP')

@dataclass
class Game:
    key: Tuple[str, str]
    size: int
    board: List[int]
    mines: Set[int] = field(default_factory=set)
    numbers: Dict[int, int] = field(default_factory=dict)
    placed: bool = False
    bot: Optional[Bot] = None
    task: Optional[asyncio.Task] = None
    last: int = -1
    group_chat: bool = True
    started_at: float = 0.0
    nickname: str = ''
    group_id: str = ''
GAMES: Dict[Tuple[str, str], Game] = {}
_COOLDOWN = RoundCooldown('mine_cooldown')
LAST_IDS: Dict[Tuple[str, str], List[MsgId]] = {}
TASKS = TaskGroup('扫雷')
def _size() -> int:
    return max(5, min(16, cfg_int('mine_size') or 9))
def _mine_count(size: int) -> int:
    return max(1, min(cfg_int('mine_count') or 10, size * size - 9))
def _timeout() -> float:
    return float(max(0, cfg_int('mine_timeout')))
def coord_name(row: int, col: int, size: int) -> str:
    return f'{COLS[col]}{row + 1}'
def parse_coord(text: str, size: int) -> Optional[Tuple[int, int]]:
    arg = str(text or '').strip().translate(_FULLWIDTH).translate(_FULLWIDTH_LETTERS)
    arg = arg.replace(' ', '').upper()
    cols = COLS[:size]
    if len(arg) < 2 or arg[0] not in cols or (not arg[1:].isdigit()):
        return None
    row = int(arg[1:])
    if not 1 <= row <= size:
        return None
    return (row - 1, cols.index(arg[0]))
def _neighbors(index: int, size: int) -> List[int]:
    row, col = divmod(index, size)
    out: List[int] = []
    for d_row in (-1, 0, 1):
        for d_col in (-1, 0, 1):
            if d_row == 0 and d_col == 0:
                continue
            r, c = (row + d_row, col + d_col)
            if 0 <= r < size and 0 <= c < size:
                out.append(r * size + c)
    return out
def _place_mines(game: Game, first: int) -> None:
    size = game.size
    total = size * size
    excluded = {first} | set(_neighbors(first, size))
    pool = [index for index in range(total) if index not in excluded]
    count = max(1, min(_mine_count(size), len(pool))) if pool else 0
    game.mines = set(random.sample(pool, count)) if count > 0 else set()
    game.numbers = {index: sum((1 for nb in _neighbors(index, size) if nb in game.mines)) for index in range(total) if
        index not in game.mines}
    game.placed = True
    game.started_at = time.monotonic()
def _flood(game: Game, index: int) -> None:
    stack = [index]
    while stack:
        current = stack.pop()
        if game.board[current] != HIDDEN or current in game.mines:
            continue
        game.board[current] = OPEN
        if game.numbers.get(current, 0) == 0:
            for nb in _neighbors(current, game.size):
                if game.board[nb] == HIDDEN:
                    stack.append(nb)
def _is_win(game: Game) -> bool:
    return all((game.board[index] == OPEN for index in range(game.size * game.size) if index not in game.mines))
def _cancel(game: Game) -> None:
    gs.cancel(TASKS, game)
def _arm(game: Game) -> None:
    gs.arm(TASKS, game, _expire(game))
def _finish(game: Game) -> None:
    gs.finish(TASKS, _COOLDOWN, GAMES, game)
    TASKS.schedule(track('扫雷', game.key[0]))
async def _expire(game: Game) -> None:
    await gs.expire(GAMES, _COOLDOWN, game, _timeout(), '⏰ 太久没操作，这一局扫雷已取消。', '扫雷')
def _start(key: Tuple[str, str], bot: Bot, group_chat: bool, size: int, nickname: str, group_id: str) -> Game:
    old = GAMES.get(key)
    if old is not None:
        _cancel(old)
    game = Game(key=key, size=size, board=[HIDDEN] * (size * size), bot=bot, group_chat=group_chat, nickname=nickname,
        group_id=group_id)
    return gs.register(GAMES, _cancel, _arm, game, _GAMES_MAX)
def _cooldown_tip(left: float, user_id: str='', group_chat: bool=True) -> List[Message]:
    return gs.cooldown_tip('扫雷', left, user_id, group_chat)
def _open_button() -> Button:
    return btn('翻开', '扫雷 ', enter=False)
def _flag_button() -> Button:
    return btn('标旗', '标旗 ', enter=False)
async def _recall(bot: Optional[Bot], key: Tuple[str, str]) -> None:
    await recall(bot, LAST_IDS.pop(key, []), '扫雷')
async def _send_board(game: Game, note: str, again: bool=False, reveal: bool=False) -> None:
    bot = game.bot
    if bot is None:
        return
    image = await board_image(game.size, game.board, game.mines, game.numbers, game.last, reveal)
    await _recall(bot, game.key)
    if again:
        rows = [[btn('再来一局', '扫雷'), btn('扫雷排行', '扫雷排行'), btn('娱乐菜单', '娱乐菜单')]]
    else:
        rows = [[_open_button(), _flag_button(), btn('重开', '扫雷')]]
    head = at_head(game.key[1], is_rich()) if game.group_chat else []
    messages: List[Message] = with_image(image, head + panel(f'## 💣 扫雷 {game.size}×{game.size}\n\n{note}', rows))
    gs.remember_ids(LAST_IDS, game.key, await bot.send(messages, wait_recall=True), _GAMES_MAX)
async def _settle_win(game: Game, prefix: str='') -> None:
    duration_ms = max(1, int((time.monotonic() - game.started_at) * 1000))
    user_id, bot_id = (game.key[1], game.key[0])
    _finish(game)
    await FunMineRecord.add_record(user_id, bot_id, game.group_id, game.nickname, duration_ms, int(time.time()))
    base = cfg_int('point_mine')
    bonus = max(0, min(12, (120000 - duration_ms) // 10000))
    point_gain, point_total = await award_points(user_id, bot_id, game.group_id, base + bonus, game.nickname)
    best = await FunMineRecord.best_of(user_id, bot_id)
    played = await FunMineRecord.count_of(user_id, bot_id)
    best_ms = best.duration_ms if best is not None else duration_ms
    lines = [f'> 本次用时：**{duration_ms / 1000:.2f} 秒**', f'> {point_line(point_gain, point_total)}',
        f'> 个人最佳：**{best_ms / 1000:.2f} 秒**', f'> 通关次数：{played} 次']
    await _send_board(game, prefix + '🎉 通关！所有非雷格都翻开了。\n\n' + '\n'.join(lines), again=True)
async def _hint(bot: Bot, bot_id: str, user_id: str, group_chat: bool, group_id: str='') -> None:
    key = (bot_id, user_id)
    at, at_msgs = at_panel_head(user_id, group_chat)
    price = max(0, cfg_int('point_hint_mine'))
    if price <= 0:
        await bot.send(at_msgs + tip(f'{at}扫雷提示未开启。', [[_open_button(), _flag_button()]]))
        return
    game = GAMES.get(key)
    if game is None:
        await bot.send(at_msgs + tip(f"{at}先发 `{cmd_text('扫雷')}` 开一局再用提示。", [[btn('开始扫雷', '扫雷')]]))
        return
    total = game.size * game.size
    if game.placed:
        pool = [i for i in range(total) if game.board[i] == HIDDEN and i not in game.mines]
    else:
        pool = [i for i in range(total) if game.board[i] == HIDDEN]
    if not pool:
        await bot.send(at_msgs + tip(f'{at}没有可提示的格子了。', [[_open_button()]]))
        return
    index = random.choice(pool)
    ok, remain, err = await pay_points(user_id, bot_id, group_id, price, '扫雷提示')
    if not ok:
        await bot.send(at_msgs + tip(f'{at}{err}', [[btn('我的积分', '我的积分'), btn('签到', '签到')]]))
        return
    game.bot = bot
    if not game.placed:
        _place_mines(game, index)
    game.last = index
    _flood(game, index)
    row, col = divmod(index, game.size)
    prefix = f'💡 提示翻开 **{coord_name(row, col, game.size)}**（积分 -{price}，余 {remain}）\n'
    if _is_win(game):
        await _settle_win(game, prefix)
        return
    _arm(game)
    opened = sum((1 for state in game.board if state == OPEN))
    safe = game.size * game.size - len(game.mines)
    await _send_board(game, f'{prefix}翻开 {opened}/{safe}，继续发 `{cmd_text("扫雷")}` 加坐标')
async def play(bot: Bot, bot_id: str, user_id: str, text: str, group_chat: bool=True, nickname: str='', group_id: str=''
    ) -> None:
    key = (bot_id, user_id)
    arg = str(text or '').strip()
    at, at_msgs = at_panel_head(user_id, group_chat)
    if not cfg_bool('mine_enable'):
        await bot.send(at_msgs + tip(f'{at}扫雷未开启。', [[btn('娱乐菜单', '娱乐菜单')]]))
        return
    if not arg:
        left = _COOLDOWN.left(key)
        if left > 0:
            await bot.send(_cooldown_tip(left, user_id, group_chat))
            return
        game = _start(key, bot, group_chat, _size(), nickname, group_id)
        await _send_board(game, f"首翻安全，发 `{cmd_text('扫雷 E5')}` 翻开，`{cmd_text('标旗 E5')}` 标旗")
        return
    if arg == '提示':
        await _hint(bot, bot_id, user_id, group_chat, group_id)
        return
    game = GAMES.get(key)
    size = game.size if game is not None else _size()
    spot = parse_coord(arg, size)
    if spot is None:
        await bot.send(at_msgs + tip(f"{at}坐标是 A1 ~ {COLS[size - 1]}{size}，例如 `{cmd_text('扫雷 E5')}`。", [[
            _open_button(), _flag_button()]]))
        return
    if game is None:
        left = _COOLDOWN.left(key)
        if left > 0:
            await bot.send(_cooldown_tip(left, user_id, group_chat))
            return
        game = _start(key, bot, group_chat, size, nickname, group_id)
    game.bot = bot
    row, col = spot
    index = row * size + col
    state = game.board[index]
    if state == OPEN:
        await bot.send(at_msgs + tip(f'{at}{coord_name(row, col, size)} 已经翻开了。', [[_open_button(), _flag_button()]
            ]))
        return
    if state == FLAG:
        name = coord_name(row, col, size)
        await bot.send(at_msgs + tip(f"{at}{name} 已标旗，发 `{cmd_text('标旗')} {name}` 取消后再翻。", [[_flag_button(
            ), _open_button()]]))
        return
    if not game.placed:
        _place_mines(game, index)
    game.last = index
    if index in game.mines:
        game.board[index] = OPEN
        _finish(game)
        await _send_board(game, f'💥 踩雷了！{coord_name(row, col, size)} 是雷，这一局结束。', again=True, reveal=True)
        return
    _flood(game, index)
    if _is_win(game):
        await _settle_win(game)
        return
    _arm(game)
    opened = sum((1 for state in game.board if state == OPEN))
    safe = size * size - len(game.mines)
    await _send_board(game, f"翻开 {coord_name(row, col, size)}（{opened}/{safe}），继续发 `{cmd_text('扫雷')}` 加坐标")
async def flag(bot: Bot, bot_id: str, user_id: str, text: str, group_chat: bool=True) -> None:
    key = (bot_id, user_id)
    arg = str(text or '').strip()
    at, at_msgs = at_panel_head(user_id, group_chat)
    if not cfg_bool('mine_enable'):
        await bot.send(at_msgs + tip(f'{at}扫雷未开启。', [[btn('娱乐菜单', '娱乐菜单')]]))
        return
    game = GAMES.get(key)
    if game is None:
        await bot.send(at_msgs + tip(f"{at}没有进行中的扫雷，发 `{cmd_text('扫雷')}` 开局。", [[btn('开局', '扫雷')]]))
        return
    size = game.size
    spot = parse_coord(arg, size)
    if spot is None:
        await bot.send(at_msgs + tip(f"{at}坐标是 A1 ~ {COLS[size - 1]}{size}，例如 `{cmd_text('标旗 E5')}`。", [[
            _flag_button(), _open_button()]]))
        return
    row, col = spot
    index = row * size + col
    state = game.board[index]
    if state == OPEN:
        await bot.send(at_msgs + tip(f'{at}{coord_name(row, col, size)} 已翻开，不能标旗。', [[_flag_button(),
            _open_button()]]))
        return
    game.bot = bot
    name = coord_name(row, col, size)
    if state == FLAG:
        game.board[index] = HIDDEN
        note = f'取消标旗 {name}'
    else:
        game.board[index] = FLAG
        note = f'标旗 {name}'
    game.last = index
    _arm(game)
    await _send_board(game, note)
async def rank_view(bot_id: str, user_id: str='', group_id: str='') -> RankDelivery:
    return await record_rank_view(FunMineRecord, bot_id, user_id, group_id, 'duration_ms', (
        '💣 本群扫雷排行', '💣 扫雷全服排行'), '按最快用时', 'ms', '玩家',
        f"还没有人通关过扫雷，发 `{cmd_text('扫雷')}` 抢个第一。", [[btn('扫雷开局', '扫雷'), btn('全服排行',
        '扫雷排行')], [btn('本群排行', '本群扫雷排行'), btn('回首页', '首页')]])
