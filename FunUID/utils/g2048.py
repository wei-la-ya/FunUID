import time
import random
import asyncio
from typing import Dict, List, Tuple, Optional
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
from .rank_card import RankDelivery, record_rank_view
from .g2048_card import board_image
from ..funuid_config import cfg_int, cfg_bool
from .database.models import Fun2048Record

SIZE = 4
TOTAL = SIZE * SIZE
WIN_TILE = 2048
_GAMES_MAX = 500
_DIR_MAP = {'上': 'up', '下': 'down', '左': 'left', '右': 'right', 'w': 'up', 's': 'down', 'a': 'left', 'd': 'right',
    'up': 'up', 'down': 'down', 'left': 'left', 'right': 'right'}
_DIRECTIONS = ('up', 'down', 'left', 'right')

@dataclass
class Game:
    key: Tuple[str, str]
    board: List[int]
    score: int = 0
    bot: Optional[Bot] = None
    task: Optional[asyncio.Task] = None
    group_chat: bool = True
    group_id: str = ''
    nickname: str = ''
    won: bool = False
    history: List[Tuple[List[int], int]] = field(default_factory=list)
GAMES: Dict[Tuple[str, str], Game] = {}
_COOLDOWN = RoundCooldown('g2048_cooldown')
LAST_IDS: Dict[Tuple[str, str], List[MsgId]] = {}
TASKS = TaskGroup('2048')
def parse_dir(text: str) -> Optional[str]:
    return _DIR_MAP.get(str(text or '').strip().lower())
def _merge_line(line: List[int]) -> Tuple[List[int], int]:
    tiles = [value for value in line if value]
    out: List[int] = []
    gained = 0
    index = 0
    while index < len(tiles):
        if index + 1 < len(tiles) and tiles[index] == tiles[index + 1]:
            merged = tiles[index] * 2
            out.append(merged)
            gained += merged
            index += 2
        else:
            out.append(tiles[index])
            index += 1
    out += [0] * (SIZE - len(out))
    return (out, gained)
def slide(board: List[int], direction: str) -> Tuple[List[int], int, bool]:
    new = [0] * TOTAL
    gained = 0
    horizontal = direction in ('left', 'right')
    reverse = direction in ('right', 'down')
    for line_index in range(SIZE):
        if horizontal:
            line = [board[line_index * SIZE + step] for step in range(SIZE)]
        else:
            line = [board[step * SIZE + line_index] for step in range(SIZE)]
        if reverse:
            line = line[::-1]
        merged, gain = _merge_line(line)
        gained += gain
        if reverse:
            merged = merged[::-1]
        for step in range(SIZE):
            if horizontal:
                new[line_index * SIZE + step] = merged[step]
            else:
                new[step * SIZE + line_index] = merged[step]
    return (new, gained, new != board)
def has_moves(board: List[int]) -> bool:
    if any((value == 0 for value in board)):
        return True
    for row in range(SIZE):
        for col in range(SIZE):
            value = board[row * SIZE + col]
            if col + 1 < SIZE and board[row * SIZE + col + 1] == value:
                return True
            if row + 1 < SIZE and board[(row + 1) * SIZE + col] == value:
                return True
    return False
def spawn(board: List[int]) -> Optional[int]:
    empty = [index for index, value in enumerate(board) if value == 0]
    if not empty:
        return None
    index = random.choice(empty)
    board[index] = 4 if random.random() < 0.1 else 2
    return index
def new_board() -> List[int]:
    board = [0] * TOTAL
    spawn(board)
    spawn(board)
    return board
def _timeout_seconds() -> float:
    return max(0.0, float(cfg_int('g2048_timeout') or 300))
def _cancel(game: Game) -> None:
    gs.cancel(TASKS, game)
def _arm(game: Game) -> None:
    gs.arm(TASKS, game, _expire(game, _timeout_seconds()))
def _finish(game: Game) -> None:
    gs.finish(TASKS, _COOLDOWN, GAMES, game)
    TASKS.schedule(track('2048', game.key[0]))
async def _expire(game: Game, seconds: float) -> None:
    await gs.expire(GAMES, _COOLDOWN, game, seconds, '⏰ 太久没移动，这一局 2048 已取消。', '2048')
def _start(key: Tuple[str, str], bot: Bot, group_chat: bool=True, group_id: str='', nickname: str='') -> Game:
    old = GAMES.get(key)
    if old is not None:
        _cancel(old)
    game = Game(key=key, board=new_board(), bot=bot, group_chat=group_chat, group_id=group_id, nickname=nickname)
    return gs.register(GAMES, _cancel, _arm, game, _GAMES_MAX)
def _cooldown_tip(left: float, user_id: str='', group_chat: bool=True) -> List[Message]:
    return gs.cooldown_tip('2048', left, user_id, group_chat)
def _dir_rows() -> List[List[Button]]:
    return [[btn('上', '2048 上'), btn('下', '2048 下'), btn('左', '2048 左'), btn('右', '2048 右')]]
async def _recall(bot: Optional[Bot], key: Tuple[str, str]) -> None:
    await recall(bot, LAST_IDS.pop(key, []), '2048')
async def _send_board(game: Game, note: str, again: bool=False) -> None:
    bot = game.bot
    if bot is None:
        return
    image = await board_image(game.board, game.score)
    await _recall(bot, game.key)
    if again:
        rows = [[btn('再来一局', '2048'), btn('2048排行', '2048排行')], [btn('娱乐菜单', '娱乐菜单')]]
    else:
        rows = _dir_rows() + [[btn('重开', '2048')]]
    head = at_head(game.key[1], is_rich()) if game.group_chat else []
    messages: List[Message] = with_image(image, head + panel(f'## 2048\n\n{note}', rows))
    gs.remember_ids(LAST_IDS, game.key, await bot.send(messages, wait_recall=is_rich(game.key[0])), _GAMES_MAX)
async def _settle(game: Game, win: bool) -> None:
    _finish(game)
    user_id, bot_id = (game.key[1], game.key[0])
    await Fun2048Record.add_record(user_id, bot_id, game.group_id, game.nickname, game.score, int(time.time()))
    top_tile = max(game.board)
    base = max(1, top_tile // 256 * cfg_int('point_g2048'))
    gain, total = await award_points(user_id, bot_id, game.group_id, base, game.nickname)
    title = '🎉 达成 2048，你赢了！' if win else '💀 无路可走，游戏结束'
    note = f'{title}\n\n> 本局得分：**{game.score}**\u3000最高方块：**{top_tile}**\n> {point_line(gain, total)}'
    await _send_board(game, note, again=True)
async def _undo(bot: Bot, bot_id: str, user_id: str, key: Tuple[str, str], at: str, at_msgs: List[Message]) -> None:
    price = max(0, cfg_int('point_undo_g2048'))
    if price <= 0:
        await bot.send(at_msgs + tip(f'{at}2048 撤销未开启。', _dir_rows()))
        return
    game = GAMES.get(key)
    if game is None:
        await bot.send(at_msgs + tip(f'{at}没有进行中的 2048，发 `{cmd_text("2048")}` 开一局。', [[btn('开始游戏',
            '2048')]]))
        return
    if not game.history:
        await bot.send(at_msgs + tip(f'{at}还没有可以撤销的步骤。', _dir_rows()))
        return
    ok, remain, err = await pay_points(user_id, bot_id, game.group_id, price, '撤销一步')
    if not ok:
        await bot.send(at_msgs + tip(f'{at}{err}', [[btn('我的积分', '我的积分'), btn('签到', '签到')]]))
        return
    game.bot = bot
    game.board, game.score = game.history.pop()
    game.won = False
    _arm(game)
    await _send_board(game, f'↩️ 已撤销上一步（积分 -{price}，余 {remain}）')
async def play(bot: Bot, bot_id: str, user_id: str, text: str, group_chat: bool=True, group_id: str='', nickname: str=''
    ) -> None:
    key = (bot_id, user_id)
    arg = str(text or '').strip()
    at, at_msgs = at_panel_head(user_id, group_chat)
    if not cfg_bool('g2048_enable'):
        await bot.send(at_msgs + tip(f'{at}2048 未开启。', [[btn('娱乐菜单', '娱乐菜单')]]))
        return
    if not arg:
        left = _COOLDOWN.left(key)
        if left > 0:
            await bot.send(_cooldown_tip(left, user_id, group_chat))
            return
        game = _start(key, bot, group_chat, group_id, nickname)
        await _send_board(game, f"滑动方块凑出 **2048**！发 `{cmd_text('2048 上/下/左/右')}"
            f"`（或 wasd），也可以点下面的方向按钮。")
        return
    if arg in ('撤销', 'undo'):
        await _undo(bot, bot_id, user_id, key, at, at_msgs)
        return
    direction = parse_dir(arg)
    if direction is None:
        await bot.send(at_msgs + tip(f'{at}方向只有 上 / 下 / 左 / 右（或 wasd）。', _dir_rows()))
        return
    game = GAMES.get(key)
    if game is None:
        left = _COOLDOWN.left(key)
        if left > 0:
            await bot.send(_cooldown_tip(left, user_id, group_chat))
            return
        game = _start(key, bot, group_chat, group_id, nickname)
    game.bot = bot
    board, gained, changed = slide(game.board, direction)
    if not changed:
        await bot.send(at_msgs + tip(f'{at}这个方向动不了。', _dir_rows()))
        return
    game.history.append((list(game.board), game.score))
    if len(game.history) > 50:
        game.history.pop(0)
    game.board = board
    game.score += gained
    spawn(game.board)
    won_now = not game.won and max(game.board) >= WIN_TILE
    stuck = not has_moves(game.board)
    if won_now or stuck:
        if won_now:
            game.won = True
        await _settle(game, win=won_now)
        return
    _arm(game)
    note = f'> 当前得分：**{game.score}**'
    if gained:
        note += f'（本手 +{gained}）'
    await _send_board(game, note)
async def rank_view(bot_id: str, user_id: str='', group_id: str='') -> RankDelivery:
    return await record_rank_view(Fun2048Record, bot_id, user_id, group_id, 'score', ('🏆 本群 2048 排行',
        '🏆 2048 全服排行'), '按最高分', '分', '选手', f"还没有人玩过 2048，发 `{cmd_text('2048')}` 抢个第一。", [[btn(
        '开始游戏', '2048'), btn('全服排行', '2048排行')], [btn('本群排行', '本群2048排行'), btn('娱乐菜单',
        '娱乐菜单')]])
