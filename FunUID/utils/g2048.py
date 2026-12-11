"""FunUID 2048：4×4 网格，每人一局，滑动合并凑出 2048。

- 棋盘出图（PIL，见 ``g2048_card``），命令 ``#2048 上/下/左/右``（或 wasd）移动；
- 每手重发一张图并**撤回上一张**，聊天里只留最新一盘；
- **每人一局**（key=(bot_id, user_id)，群聊私聊都一样）；
- 达成 2048 = 胜利结算，四方向都动不了 = 游戏结束；两者都写成绩、发积分、记按局冷却；
- 闲置 ``g2048_timeout`` 秒没移动自动取消（照 gomoku ``_expire``，旧定时器身份判断防误杀）；
- 非富适配器（OneBot 等）靠方向按钮玩，无按钮适配器在命令入口直接回 button_only_tip()。
"""

import time
import random
import asyncio
from typing import Dict, List, Tuple, Optional
from dataclasses import dataclass

from gsuid_core.bot import Bot
from gsuid_core.models import Message
from gsuid_core.message_models import Button

from .msg import btn, nav, tip, panel, at_head, cmd_text, with_image, at_panel_head
from .points import point_line, award_points
from .recall import MsgId, recall
from .adapter import is_rich
from .cooldown import RoundCooldown
from .lifecycle import TaskGroup
from .rank_card import RANK_LIMIT, RankRow, RankDelivery, rank_card, my_rank_line
from .g2048_card import board_image
from .event_fields import short_uid
from ..funuid_config import cfg_int, cfg_bool
from .database.models import Fun2048Record

SIZE = 4
TOTAL = SIZE * SIZE
WIN_TILE = 2048

# 同时保留的棋局上限，超了丢最旧的一盘。
_GAMES_MAX = 500

# 方向词 → 内部方向（上/下/左/右、wasd、英文都认）。
_DIR_MAP = {
    "上": "up",
    "下": "down",
    "左": "left",
    "右": "right",
    "w": "up",
    "s": "down",
    "a": "left",
    "d": "right",
    "up": "up",
    "down": "down",
    "left": "left",
    "right": "right",
}
_DIRECTIONS = ("up", "down", "left", "right")


@dataclass
class Game:
    """一局 2048：棋盘 + 分数 + 超时定时器。``key`` 是 (bot_id, user_id)，每人独立一局。"""

    key: Tuple[str, str]
    board: List[int]
    score: int = 0
    bot: Optional[Bot] = None
    task: Optional[asyncio.Task] = None
    group_chat: bool = True
    group_id: str = ""
    nickname: str = ""
    won: bool = False


GAMES: Dict[Tuple[str, str], Game] = {}
# 按局冷却：秒数走配置 g2048_cooldown（0 = 不冷却），主人不受限
_COOLDOWN = RoundCooldown("g2048_cooldown")
# 每个人上一张棋盘图的消息 id：重开 / 终局后再开新局时，靠它把旧图撤掉。
LAST_IDS: Dict[Tuple[str, str], List[MsgId]] = {}
TASKS = TaskGroup("2048")


# ---------------- 规则 ----------------


def parse_dir(text: str) -> Optional[str]:
    """把 ``上`` / ``w`` / ``UP`` 解析成内部方向；解析不出来返回 None。"""
    return _DIR_MAP.get(str(text or "").strip().lower())


def _merge_line(line: List[int]) -> Tuple[List[int], int]:
    """把一行向 index 0 压缩 + 合并（同值相撞翻倍，每块每手只合并一次）。

    :return: (补齐到 SIZE 的新行, 本行合并产生的分数)
    """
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
    return out, gained


def slide(board: List[int], direction: str) -> Tuple[List[int], int, bool]:
    """整盘向 ``direction`` 滑动合并。

    :return: (新盘, 本手合并得分, 是否发生了变化)
    """
    new = [0] * TOTAL
    gained = 0
    horizontal = direction in ("left", "right")
    reverse = direction in ("right", "down")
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
    return new, gained, new != board


def has_moves(board: List[int]) -> bool:
    """还有没有得动：有空位，或相邻（横/竖）有同值可合并。"""
    if any(value == 0 for value in board):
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
    """在随机空位生成一个新方块（90% 2 / 10% 4）；无空位返回 None。"""
    empty = [index for index, value in enumerate(board) if value == 0]
    if not empty:
        return None
    index = random.choice(empty)
    board[index] = 4 if random.random() < 0.1 else 2
    return index


def new_board() -> List[int]:
    """空盘随机生成 2 个方块。"""
    board = [0] * TOTAL
    spawn(board)
    spawn(board)
    return board


# ---------------- 对局状态 ----------------


def _timeout_seconds() -> float:
    return max(0.0, float(cfg_int("g2048_timeout") or 300))


def _cancel(game: Game) -> None:
    TASKS.cancel(game.task)
    game.task = None


def _arm(game: Game) -> None:
    """挂上「闲置超时取消」的定时器（每次真移动都重挂）。"""
    _cancel(game)
    game.task = TASKS.schedule(_expire(game, _timeout_seconds()))


async def _expire(game: Game, seconds: float) -> None:
    """超时取消：只杀自己这一局的**当前**定时器（旧定时器身份判断防误杀）。"""
    await asyncio.sleep(seconds)
    if GAMES.get(game.key) is not game or game.task is not asyncio.current_task():
        return
    game.task = None
    GAMES.pop(game.key, None)
    _COOLDOWN.mark(game.key)
    if game.bot is not None:
        at, at_msgs = at_panel_head(game.key[1], game.group_chat)
        await game.bot.send(
            at_msgs + tip(f"{at}⏰ 太久没移动，这一局 2048 已取消。", [[btn("再来一局", "2048")]])
        )


def _start(
    key: Tuple[str, str],
    bot: Bot,
    group_chat: bool = True,
    group_id: str = "",
    nickname: str = "",
) -> Game:
    """开一局新棋；同一个人重开就顶掉旧局。"""
    old = GAMES.get(key)
    if old is not None:
        _cancel(old)
    game = Game(
        key=key,
        board=new_board(),
        bot=bot,
        group_chat=group_chat,
        group_id=group_id,
        nickname=nickname,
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
        f"{at}⏳ 2048 冷却中，还要等 {int(left) + 1} 秒。",
        [[btn("娱乐菜单", "娱乐菜单")]],
    )


def _dir_rows() -> List[List[Button]]:
    """一行四个方向按钮（命令按钮，点了直接发 ``#2048 上`` 等）。"""
    return [
        [
            btn("上", "2048 上"),
            btn("下", "2048 下"),
            btn("左", "2048 左"),
            btn("右", "2048 右"),
        ]
    ]


async def _recall(bot: Optional[Bot], key: Tuple[str, str]) -> None:
    """撤回这个人上一张棋盘图；失败只告警。"""
    await recall(bot, LAST_IDS.pop(key, []), "2048")


async def _send_board(game: Game, note: str, again: bool = False) -> None:
    """撤回旧图、发新图，并记住这次的消息 id 供下次撤回。"""
    bot = game.bot
    if bot is None:
        return
    image = await board_image(game.board, game.score)
    await _recall(bot, game.key)
    if again:
        rows = [
            [btn("再来一局", "2048"), btn("2048排行", "2048排行")],
            [btn("娱乐菜单", "娱乐菜单")],
        ]
    else:
        rows = _dir_rows() + [[btn("重开", "2048")]]
    head = at_head(game.key[1], is_rich()) if game.group_chat else []
    messages: List[Message] = with_image(image, head + panel(f"## 2048\n\n{note}", rows))
    ids = await bot.send(messages, wait_recall=True)
    if ids:
        LAST_IDS[game.key] = list(ids)
        while len(LAST_IDS) > _GAMES_MAX:
            LAST_IDS.pop(next(iter(LAST_IDS)))


async def _settle(game: Game, win: bool) -> None:
    """结束这一局：写成绩、发积分、记冷却、撤定时器、摘掉，并发结算面板。"""
    _cancel(game)
    _COOLDOWN.mark(game.key)
    if GAMES.get(game.key) is game:
        GAMES.pop(game.key, None)

    user_id, bot_id = game.key[1], game.key[0]
    await Fun2048Record.add_record(
        user_id, bot_id, game.group_id, game.nickname, game.score, int(time.time())
    )
    top_tile = max(game.board)
    base = max(1, (top_tile // 256) * cfg_int("point_g2048"))
    gain, total = await award_points(user_id, bot_id, game.group_id, base, game.nickname)

    title = "🎉 达成 2048，你赢了！" if win else "💀 无路可走，游戏结束"
    note = (
        f"{title}\n\n"
        f"> 本局得分：**{game.score}**　最高方块：**{top_tile}**\n"
        f"> {point_line(gain, total)}"
    )
    await _send_board(game, note, again=True)


async def play(
    bot: Bot,
    bot_id: str,
    user_id: str,
    text: str,
    group_chat: bool = True,
    group_id: str = "",
    nickname: str = "",
) -> None:
    """开局（无参数）或移动（方向）。消息由这里自己发（要拿消息 id 撤回旧图）。"""
    key = (bot_id, user_id)
    arg = str(text or "").strip()
    at, at_msgs = at_panel_head(user_id, group_chat)

    if not cfg_bool("g2048_enable"):
        await bot.send(at_msgs + tip(f"{at}2048 未开启。", [[btn("娱乐菜单", "娱乐菜单")]]))
        return

    if not arg:
        left = _COOLDOWN.left(key)
        if left > 0:
            await bot.send(_cooldown_tip(left, user_id, group_chat))
            return
        game = _start(key, bot, group_chat, group_id, nickname)
        await _send_board(
            game, f"滑动方块凑出 **2048**！发 `{cmd_text('2048 上/下/左/右')}`（或 wasd），也可以点下面的方向按钮。"
        )
        return

    direction = parse_dir(arg)
    if direction is None:
        # 提示类绝不给「重开」：点一下就把整盘丢了，只给方向按钮
        await bot.send(at_msgs + tip(f"{at}方向只有 上 / 下 / 左 / 右（或 wasd）。", _dir_rows()))
        return

    game = GAMES.get(key)
    if game is None:
        # 没开局直接移动：先替他开一局再走这一手
        left = _COOLDOWN.left(key)
        if left > 0:
            await bot.send(_cooldown_tip(left, user_id, group_chat))
            return
        game = _start(key, bot, group_chat, group_id, nickname)

    board, gained, changed = slide(game.board, direction)
    if not changed:
        await bot.send(at_msgs + tip(f"{at}这个方向动不了。", _dir_rows()))
        return

    game.board = board
    game.score += gained
    spawn(game.board)

    won_now = (not game.won) and max(game.board) >= WIN_TILE
    stuck = not has_moves(game.board)
    if won_now or stuck:
        if won_now:
            game.won = True
        await _settle(game, win=won_now)
        return

    _arm(game)
    note = f"> 当前得分：**{game.score}**"
    if gained:
        note += f"（本手 +{gained}）"
    await _send_board(game, note)


# ---------------- 排行 ----------------


async def rank_view(bot_id: str, user_id: str = "", group_id: str = "") -> RankDelivery:
    """2048 排行（出图）：``group_id`` 为空 = 全服，否则本群。每人取最高分。"""
    if group_id:
        rows_db = await Fun2048Record.top_group(bot_id, group_id, RANK_LIMIT)
        title = "🏆 本群 2048 排行"
        subtitle = f"本群 Top {len(rows_db)}（按最高分）"
    else:
        rows_db = await Fun2048Record.top(bot_id, RANK_LIMIT)
        title = "🏆 2048 全服排行"
        subtitle = f"全服 Top {len(rows_db)}（按最高分）"

    rows = [
        RankRow(row.user_id, row.nickname or short_uid(row.user_id, "选手"), row.score)
        for row in rows_db
    ]

    if not rows:
        where = "本群" if group_id else "全服"
        return RankDelivery(
            None,
            panel(
                f"{where}还没有人玩过 2048，发 `{cmd_text('2048')}` 抢个第一。",
                nav(
                    [
                        [btn("开始游戏", "2048"), btn("全服排行", "2048排行")],
                        [btn("本群排行", "本群2048排行"), btn("娱乐菜单", "娱乐菜单")],
                    ]
                ),
            ),
        )

    image = await rank_card(title, subtitle, rows, bot_id, "分")
    my_value = 0
    my_rank = 0
    if user_id:
        if group_id:
            group_best = await Fun2048Record.group_best_of(user_id, bot_id, group_id)
            my_value = group_best.score if group_best is not None else 0
            my_rank = await Fun2048Record.rank_group_of(user_id, bot_id, group_id)
        else:
            best = await Fun2048Record.best_of(user_id, bot_id)
            my_value = best.score if best is not None else 0
            my_rank = await Fun2048Record.rank_of(user_id, bot_id)

    return RankDelivery(
        image,
        panel(
            my_rank_line(my_rank, my_value, "分"),
            nav(
                [
                    [btn("开始游戏", "2048"), btn("全服排行", "2048排行")],
                    [btn("本群排行", "本群2048排行"), btn("娱乐菜单", "娱乐菜单")],
                ]
            ),
        ),
    )
