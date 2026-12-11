"""FunUID 扫雷：N×N 棋盘，首翻安全，坐标翻开 / 标旗，每人一局。

- 棋盘出图（PIL），坐标轴 A–… / 1–N，命令 ``#扫雷 E5`` 翻开、``#标旗 E5`` 标旗；
- 每手重发一张图并**撤回上一张**，聊天里只留最新一盘；
- **每人一局**；``mine_timeout`` 秒没操作自动取消这一局；
- **首翻安全**：第一次翻开才布雷，排除首翻格及其邻域（保证首翻必是 0 并触发泛洪）；
- 翻开踩雷 = 输（揭示全部雷）；翻到 0 泛洪展开相邻空白；翻到数字显示周围雷数；
- 所有非雷格翻开 = 通关：记用时（首翻到通关）、写 ``FunMineRecord``、发积分（越快越多）；
- 按局冷却 ``mine_cooldown``；纯娱乐失败不给分。
"""

import time
import random
import asyncio
from typing import Set, Dict, List, Tuple, Optional
from dataclasses import field, dataclass

from gsuid_core.bot import Bot
from gsuid_core.models import Message
from gsuid_core.message_models import Button

from .msg import btn, nav, tip, panel, at_head, cmd_text, with_image, at_panel_head
from .points import point_line, award_points
from .recall import MsgId, recall
from .adapter import is_rich
from .cooldown import RoundCooldown
from .lifecycle import TaskGroup
from .mine_card import COLS, FLAG, OPEN, HIDDEN, board_image
from .rank_card import RANK_LIMIT, RankRow, RankDelivery, rank_card, my_rank_line
from .event_fields import short_uid
from ..funuid_config import cfg_int, cfg_bool
from .database.models import FunMineRecord

# 同时保留的棋局上限，超了丢最旧的一盘。
_GAMES_MAX = 500

_FULLWIDTH = str.maketrans("０１２３４５６７８９", "0123456789")
_FULLWIDTH_LETTERS = str.maketrans("ＡＢＣＤＥＦＧＨＩＪＫＬＭＮＯＰ", "ABCDEFGHIJKLMNOP")


@dataclass
class Game:
    """一局扫雷。``key`` 是 (bot_id, user_id)，每人独立一局。

    ``board`` 每格状态（HIDDEN/OPEN/FLAG）；``mines`` 雷集合；``numbers`` 数字缓存；
    ``placed`` 是否已布雷（首翻才布）；``started_at`` 首翻时刻（monotonic，计时用）。
    """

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
    nickname: str = ""
    group_id: str = ""


GAMES: Dict[Tuple[str, str], Game] = {}
# 按局冷却：秒数走配置 mine_cooldown（0 = 不冷却），主人不受限
_COOLDOWN = RoundCooldown("mine_cooldown")
# 每个人上一张棋盘图的消息 id：重开 / 终局后再开新局时，靠它把旧图撤掉。
LAST_IDS: Dict[Tuple[str, str], List[MsgId]] = {}
TASKS = TaskGroup("扫雷")


# ---------------- 配置 ----------------


def _size() -> int:
    """棋盘边长 N（默认 9，限制 2~16）。"""
    return max(2, min(16, cfg_int("mine_size") or 9))


def _mine_count(size: int) -> int:
    """雷数（默认 10，限制 1 ~ N*N-9）。"""
    return max(1, min(cfg_int("mine_count") or 10, size * size - 9))


def _timeout() -> float:
    """闲置取消秒数（默认 300）。"""
    return float(cfg_int("mine_timeout") or 300)


# ---------------- 坐标 ----------------


def coord_name(row: int, col: int, size: int) -> str:
    """(行, 列) → ``E5`` 这种坐标名（列字母按 N 动态）。"""
    return f"{COLS[col]}{row + 1}"


def parse_coord(text: str, size: int) -> Optional[Tuple[int, int]]:
    """把 ``E5`` / ``e5`` / ``Ｅ５`` / ``E 5`` 解析成 (行, 列)；解析不出来返回 None。"""
    arg = str(text or "").strip().translate(_FULLWIDTH).translate(_FULLWIDTH_LETTERS)
    arg = arg.replace(" ", "").upper()
    cols = COLS[:size]
    if len(arg) < 2 or arg[0] not in cols or not arg[1:].isdigit():
        return None
    row = int(arg[1:])
    if not 1 <= row <= size:
        return None
    return row - 1, cols.index(arg[0])


def _neighbors(index: int, size: int) -> List[int]:
    """八邻域下标（越界的不算）。"""
    row, col = divmod(index, size)
    out: List[int] = []
    for d_row in (-1, 0, 1):
        for d_col in (-1, 0, 1):
            if d_row == 0 and d_col == 0:
                continue
            r, c = row + d_row, col + d_col
            if 0 <= r < size and 0 <= c < size:
                out.append(r * size + c)
    return out


# ---------------- 规则 ----------------


def _place_mines(game: Game, first: int) -> None:
    """首翻才布雷：排除首翻格及其邻域，保证首翻必是 0；随后缓存每格数字。"""
    size = game.size
    total = size * size
    excluded = {first} | set(_neighbors(first, size))
    pool = [index for index in range(total) if index not in excluded]
    count = min(_mine_count(size), len(pool))
    game.mines = set(random.sample(pool, count)) if count > 0 else set()
    game.numbers = {
        index: sum(1 for nb in _neighbors(index, size) if nb in game.mines)
        for index in range(total)
        if index not in game.mines
    }
    game.placed = True
    game.started_at = time.monotonic()


def _flood(game: Game, index: int) -> None:
    """标准泛洪：翻开 index，是 0 就继续展开相邻空白（标旗格不自动翻）。"""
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
    """所有非雷格都翻开 = 通关。"""
    return all(
        game.board[index] == OPEN
        for index in range(game.size * game.size)
        if index not in game.mines
    )


# ---------------- 对局状态 ----------------


def _cancel(game: Game) -> None:
    TASKS.cancel(game.task)
    game.task = None


def _arm(game: Game) -> None:
    """挂上「闲置超时就取消」的定时器（每次真操作都重挂）。"""
    _cancel(game)
    game.task = TASKS.schedule(_expire(game))


def _finish(game: Game) -> None:
    """这一局结束（踩雷 / 通关）：撤定时器、记冷却起点，并从表里摘掉。"""
    _cancel(game)
    _COOLDOWN.mark(game.key)
    if GAMES.get(game.key) is game:
        GAMES.pop(game.key, None)


async def _expire(game: Game) -> None:
    """超时取消：只杀自己这一局的**当前**定时器。"""
    await asyncio.sleep(_timeout())
    if GAMES.get(game.key) is not game or game.task is not asyncio.current_task():
        return
    game.task = None
    GAMES.pop(game.key, None)
    _COOLDOWN.mark(game.key)
    if game.bot is not None:
        at, at_msgs = at_panel_head(game.key[1], game.group_chat)
        await game.bot.send(
            at_msgs + tip(f"{at}⏰ 太久没操作，这一局扫雷已取消。", [[btn("再来一局", "扫雷")]])
        )


def _start(
    key: Tuple[str, str],
    bot: Bot,
    group_chat: bool,
    size: int,
    nickname: str,
    group_id: str,
) -> Game:
    """开一局新扫雷（全未翻，先不布雷）；同一个人重开就顶掉旧局。"""
    old = GAMES.get(key)
    if old is not None:
        _cancel(old)
    game = Game(
        key=key,
        size=size,
        board=[HIDDEN] * (size * size),
        bot=bot,
        group_chat=group_chat,
        nickname=nickname,
        group_id=group_id,
    )
    GAMES[key] = game
    while len(GAMES) > _GAMES_MAX:
        stale = GAMES.pop(next(iter(GAMES)))
        _cancel(stale)
    _arm(game)
    return game


def _cooldown_tip(left: float, user_id: str = "", group_chat: bool = True) -> List[Message]:
    """按局冷却中的提示。"""
    at, at_msgs = at_panel_head(user_id, group_chat)
    return at_msgs + tip(
        f"{at}⏳ 扫雷冷却中，还要等 {int(left) + 1} 秒。",
        [[btn("娱乐菜单", "娱乐菜单")]],
    )


def _open_button() -> Button:
    """翻开按钮：``enter=False``，点了只把 ``#扫雷 `` 填进输入框，坐标自己补。

    提示类消息（坐标写错 / 已翻 / 已标旗）也用它：**不能给「重开」**，
    玩家点一下就把整盘丢了。
    """
    return btn("翻开", "扫雷 ", enter=False)


def _flag_button() -> Button:
    """标旗按钮：``enter=False``，点了只把 ``#标旗 `` 填进输入框。"""
    return btn("标旗", "标旗 ", enter=False)


async def _recall(bot: Optional[Bot], key: Tuple[str, str]) -> None:
    """撤回这个人上一张棋盘图；失败只告警。"""
    await recall(bot, LAST_IDS.pop(key, []), "扫雷")


async def _send_board(game: Game, note: str, again: bool = False, reveal: bool = False) -> None:
    """撤回旧图、发新图，并记住这次的消息 id 供下次撤回。"""
    bot = game.bot
    if bot is None:
        return
    image = await board_image(game.size, game.board, game.mines, game.numbers, game.last, reveal)
    await _recall(bot, game.key)
    if again:
        rows = [[btn("再来一局", "扫雷"), btn("扫雷排行", "扫雷排行"), btn("娱乐菜单", "娱乐菜单")]]
    else:
        rows = [[_open_button(), _flag_button(), btn("重开", "扫雷")]]
    head = at_head(game.key[1], is_rich()) if game.group_chat else []
    messages: List[Message] = with_image(
        image, head + panel(f"## 💣 扫雷 {game.size}×{game.size}\n\n{note}", rows)
    )
    ids = await bot.send(messages, wait_recall=True)
    if ids:
        LAST_IDS[game.key] = list(ids)
        while len(LAST_IDS) > _GAMES_MAX:
            LAST_IDS.pop(next(iter(LAST_IDS)))


async def _settle_win(game: Game) -> None:
    """通关结算：记用时、落库、发积分（越快越多），再发终局图。"""
    duration_ms = max(1, int((time.monotonic() - game.started_at) * 1000))
    user_id, bot_id = game.key[1], game.key[0]
    _finish(game)

    await FunMineRecord.add_record(
        user_id, bot_id, game.group_id, game.nickname, duration_ms, int(time.time())
    )
    # 速度奖励：120 秒内每快 10 秒 +1，最多 +12；超过 120 秒只给基准（最低 point_mine）
    base = cfg_int("point_mine")
    bonus = max(0, min(12, (120_000 - duration_ms) // 10_000))
    point_gain, point_total = await award_points(
        user_id, bot_id, game.group_id, base + bonus, game.nickname
    )
    best = await FunMineRecord.best_of(user_id, bot_id)
    played = await FunMineRecord.count_of(user_id, bot_id)
    best_ms = best.duration_ms if best is not None else duration_ms
    lines = [
        f"> 本次用时：**{duration_ms / 1000:.2f} 秒**",
        f"> {point_line(point_gain, point_total)}",
        f"> 个人最佳：**{best_ms / 1000:.2f} 秒**",
        f"> 通关次数：{played} 次",
    ]
    await _send_board(game, "🎉 通关！所有非雷格都翻开了。\n\n" + "\n".join(lines), again=True)


# ---------------- 命令入口 ----------------


async def play(
    bot: Bot,
    bot_id: str,
    user_id: str,
    text: str,
    group_chat: bool = True,
    nickname: str = "",
    group_id: str = "",
) -> None:
    """开局（无参数）或翻开（坐标）。消息由这里自己发（要拿消息 id 撤回旧图）。"""
    key = (bot_id, user_id)
    arg = str(text or "").strip()
    at, at_msgs = at_panel_head(user_id, group_chat)

    if not cfg_bool("mine_enable"):
        await bot.send(at_msgs + tip(f"{at}扫雷未开启。", [[btn("娱乐菜单", "娱乐菜单")]]))
        return

    if not arg:
        left = _COOLDOWN.left(key)
        if left > 0:
            await bot.send(_cooldown_tip(left, user_id, group_chat))
            return
        game = _start(key, bot, group_chat, _size(), nickname, group_id)
        await _send_board(game, f"首翻安全，发 `{cmd_text('扫雷 E5')}` 翻开，`{cmd_text('标旗 E5')}` 标旗")
        return

    game = GAMES.get(key)
    size = game.size if game is not None else _size()
    spot = parse_coord(arg, size)
    if spot is None:
        await bot.send(
            at_msgs
            + tip(
                f"{at}坐标是 A1 ~ {COLS[size - 1]}{size}，例如 `{cmd_text('扫雷 E5')}`。",
                [[_open_button(), _flag_button()]],
            )
        )
        return

    if game is None:
        # 没开局直接翻开：先替他开一局再翻这一格
        left = _COOLDOWN.left(key)
        if left > 0:
            await bot.send(_cooldown_tip(left, user_id, group_chat))
            return
        game = _start(key, bot, group_chat, size, nickname, group_id)

    row, col = spot
    index = row * size + col
    state = game.board[index]
    if state == OPEN:
        await bot.send(
            at_msgs + tip(f"{at}{coord_name(row, col, size)} 已经翻开了。", [[_open_button(), _flag_button()]])
        )
        return
    if state == FLAG:
        name = coord_name(row, col, size)
        await bot.send(
            at_msgs
            + tip(f"{at}{name} 已标旗，发 `{cmd_text('标旗')} {name}` 取消后再翻。", [[_flag_button(), _open_button()]])
        )
        return

    # HIDDEN → 翻开
    if not game.placed:
        _place_mines(game, index)
    game.last = index
    if index in game.mines:
        game.board[index] = OPEN
        _finish(game)
        await _send_board(
            game, f"💥 踩雷了！{coord_name(row, col, size)} 是雷，这一局结束。", again=True, reveal=True
        )
        return

    _flood(game, index)
    if _is_win(game):
        await _settle_win(game)
        return

    _arm(game)
    opened = sum(1 for state in game.board if state == OPEN)
    safe = size * size - len(game.mines)
    await _send_board(game, f"翻开 {coord_name(row, col, size)}（{opened}/{safe}），继续发 `{cmd_text('扫雷')}` 加坐标")


async def flag(
    bot: Bot, bot_id: str, user_id: str, text: str, group_chat: bool = True
) -> None:
    """标旗 / 取消标旗（坐标）。没有进行中的局就提示先开局。"""
    key = (bot_id, user_id)
    arg = str(text or "").strip()
    at, at_msgs = at_panel_head(user_id, group_chat)

    if not cfg_bool("mine_enable"):
        await bot.send(at_msgs + tip(f"{at}扫雷未开启。", [[btn("娱乐菜单", "娱乐菜单")]]))
        return

    game = GAMES.get(key)
    if game is None:
        await bot.send(at_msgs + tip(f"{at}没有进行中的扫雷，发 `{cmd_text('扫雷')}` 开局。", [[btn("开局", "扫雷")]]))
        return

    size = game.size
    spot = parse_coord(arg, size)
    if spot is None:
        await bot.send(
            at_msgs
            + tip(
                f"{at}坐标是 A1 ~ {COLS[size - 1]}{size}，例如 `{cmd_text('标旗 E5')}`。",
                [[_flag_button(), _open_button()]],
            )
        )
        return

    row, col = spot
    index = row * size + col
    state = game.board[index]
    if state == OPEN:
        await bot.send(
            at_msgs + tip(f"{at}{coord_name(row, col, size)} 已翻开，不能标旗。", [[_flag_button(), _open_button()]])
        )
        return

    name = coord_name(row, col, size)
    if state == FLAG:
        game.board[index] = HIDDEN
        note = f"取消标旗 {name}"
    else:
        game.board[index] = FLAG
        note = f"标旗 {name}"
    game.last = index
    _arm(game)
    await _send_board(game, note)


async def rank_view(bot_id: str, user_id: str = "", group_id: str = "") -> RankDelivery:
    """扫雷排行（出图）：``group_id`` 为空 = 全服，否则本群；按最快用时（ms）。"""
    if group_id:
        rows_db = await FunMineRecord.top_group(bot_id, group_id, RANK_LIMIT)
        title = "💣 本群扫雷排行"
        subtitle = f"本群 Top {len(rows_db)}（按最快用时）"
    else:
        rows_db = await FunMineRecord.top(bot_id, RANK_LIMIT)
        title = "💣 扫雷全服排行"
        subtitle = f"全服 Top {len(rows_db)}（按最快用时）"

    rows = [
        RankRow(row.user_id, row.nickname or short_uid(row.user_id, "玩家"), row.duration_ms)
        for row in rows_db
    ]
    nav_rows = [
        [btn("扫雷开局", "扫雷"), btn("全服排行", "扫雷排行")],
        [btn("本群排行", "本群扫雷排行"), btn("回首页", "首页")],
    ]

    if not rows:
        where = "本群" if group_id else "全服"
        return RankDelivery(
            None,
            panel(f"{where}还没有人通关过扫雷，发 `{cmd_text('扫雷')}` 抢个第一。", nav(nav_rows)),
        )

    image = await rank_card(title, subtitle, rows, bot_id, "ms")
    my_value = 0
    my_rank = 0
    if user_id:
        if group_id:
            group_best = await FunMineRecord.group_best_of(user_id, bot_id, group_id)
            my_value = group_best.duration_ms if group_best is not None else 0
            my_rank = await FunMineRecord.rank_group_of(user_id, bot_id, group_id)
        else:
            best = await FunMineRecord.best_of(user_id, bot_id)
            my_value = best.duration_ms if best is not None else 0
            my_rank = await FunMineRecord.rank_of(user_id, bot_id)

    return RankDelivery(image, panel(my_rank_line(my_rank, my_value, "ms"), nav(nav_rows)))
