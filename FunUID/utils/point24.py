import ast
import math
import time
import random
import asyncio
import warnings
import unicodedata
from typing import Set, Dict, List, Tuple, Optional, Sequence
from fractions import Fraction
from dataclasses import dataclass

from gsuid_core.bot import Bot
from gsuid_core.models import Message

from ..utils.msg import btn, nav, tip, panel, cmd_text, at_panel_head
from ..utils.points import point_line, award_points
from ..funuid_config import cfg_int, cfg_bool
from ..utils.adapter import adapter_context, is_private_context
from ..utils.cooldown import master_exempt
from ..utils.lifecycle import TaskGroup
from ..utils.rank_card import RANK_LIMIT, RankRow, RankDelivery, rank_card, my_rank_line
from ..utils.event_fields import short_uid
from ..utils.database.models import Fun24Score

TARGET = 24
HAND_SIZE = 4
NUM_MIN = 1
NUM_MAX = 13
_DRAW_RETRY = 64
_FALLBACK_NUMS = (3, 3, 8, 8)
MAX_EXPR_LEN = 200
MAX_NODES = 100
TOLERANCE = 1e-06
_VALUE_LOOKUP_MAX = 500
Item = Tuple[Fraction, str, int]
_PREC_ATOM = 3
_PREC = {'+': 1, '-': 1, '*': 2, '/': 2}

def _wrap(text: str, prec: int, op: str, right: bool) -> str:
    op_prec = _PREC[op]
    if prec < op_prec or (right and prec == op_prec and (op in ('-', '/'))):
        return f'({text})'
    return text

def _combine(left: Item, right: Item) -> List[Item]:
    a, ea, pa = left
    b, eb, pb = right
    out: List[Item] = []
    for op in ('+', '-', '*', '/'):
        if op == '+':
            value = a + b
        elif op == '-':
            value = a - b
        elif op == '*':
            value = a * b
        else:
            if b == 0:
                continue
            value = a / b
        text = f'{_wrap(ea, pa, op, False)}{op}{_wrap(eb, pb, op, True)}'
        out.append((value, text, _PREC[op]))
    return out

def _search(items: Tuple[Item, ...], seen: Set[Tuple[Fraction, ...]]) -> Optional[str]:
    if len(items) == 1:
        value, text, _prec = items[0]
        return text if value == TARGET else None
    signature = tuple(sorted((value for value, _text, _prec in items)))
    if signature in seen:
        return None
    seen.add(signature)
    for i in range(len(items)):
        for j in range(len(items)):
            if i == j:
                continue
            rest = tuple((item for k, item in enumerate(items) if k != i and k != j))
            for merged in _combine(items[i], items[j]):
                found = _search(rest + (merged,), seen)
                if found is not None:
                    return found
    return None

def solve(nums: Sequence[int]) -> Optional[str]:
    if not nums:
        return None
    items = tuple(((Fraction(n), str(n), _PREC_ATOM) for n in nums))
    return _search(items, set())

def solvable(nums: Sequence[int]) -> bool:
    return solve(nums) is not None

def draw_hand() -> Tuple[List[int], str]:
    for _ in range(_DRAW_RETRY):
        nums = [random.randint(NUM_MIN, NUM_MAX) for _ in range(HAND_SIZE)]
        solution = solve(nums)
        if solution is not None:
            return (nums, solution)
    return (list(_FALLBACK_NUMS), solve(_FALLBACK_NUMS) or '')

def random_nums() -> List[int]:
    return draw_hand()[0]
_SYMBOLS = str.maketrans({'×': '*', '÷': '/', '−': '-', '–': '-', '—': '-', '﹣': '-', '＊': '*', '／': '/', '＋': '+',
    '－': '-', '·': '*'})
_BINOPS = {ast.Add: '+', ast.Sub: '-', ast.Mult: '*', ast.Div: '/'}

class _Unsafe(Exception):
    pass

def normalize_expr(text: str) -> str:
    raw = unicodedata.normalize('NFKC', str(text or '')).translate(_SYMBOLS)
    return ''.join((char for char in raw if not char.isspace()))

def _eval_node(node: ast.AST, used: List[float]) -> float:
    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
            raise _Unsafe('算式里只能有数字')
        used.append(float(node.value))
        return float(node.value)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        return -_eval_node(node.operand, used)
    if isinstance(node, ast.BinOp):
        op = _BINOPS.get(type(node.op))
        if op is None:
            raise _Unsafe('只能用 + - * / 和括号')
        left = _eval_node(node.left, used)
        right = _eval_node(node.right, used)
        if op == '+':
            return left + right
        if op == '-':
            return left - right
        if op == '*':
            return left * right
        if right == 0:
            raise ZeroDivisionError('除数为 0')
        return left / right
    raise _Unsafe('只能用数字、+ - * / 和括号')

def _shown(value: float) -> str:
    if not math.isfinite(value):
        return '无穷'
    if abs(value - round(value)) < 1e-09:
        return str(int(round(value)))
    return f'{value:.2f}'

def judge(expr: str, nums: Sequence[int]) -> Tuple[bool, str]:
    text = normalize_expr(expr)
    if not text:
        return (False, '算式是空的')
    if len(text) > MAX_EXPR_LEN:
        return (False, '算式太长了')
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', SyntaxWarning)
            tree = ast.parse(text, mode='eval')
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return (False, '算式看不懂，只能用数字和 + - * / ( )')
    if sum((1 for _ in ast.walk(tree))) > MAX_NODES:
        return (False, '算式太复杂了')
    used: List[float] = []
    try:
        value = _eval_node(tree.body, used)
    except _Unsafe as exc:
        return (False, str(exc))
    except ZeroDivisionError:
        return (False, '除数不能是 0')
    except (OverflowError, ValueError, RecursionError):
        return (False, '算式算不出来')
    want = sorted((float(n) for n in nums))
    if len(used) != len(want) or sorted(used) != want:
        return (False, f"要把 {' '.join((str(n) for n in nums))} 这 {len(nums)} 个数各用一次")
    if not math.isfinite(value) or abs(value - TARGET) > TOLERANCE:
        return (False, f'结果是 {_shown(value)}，不是 24')
    return (True, '')

def is_correct(expr: str, nums: Sequence[int]) -> bool:
    return judge(expr, nums)[0]

@dataclass
class Round:
    nums: List[int]
    answer: str
    started_at: float
    bot_id: str
    group_id: str
    group_chat: bool = True
    bot: Optional[Bot] = None
    starter_id: str = ''
    solved: bool = False
    timer: Optional[asyncio.Task] = None
ROUNDS: Dict[str, Round] = {}
COOLDOWN: Dict[str, float] = {}
TASKS = TaskGroup('24点')
_PENDING: Set[str] = set()

def _key(bot_id: str, group_id: str, user_id: str='') -> str:
    if group_id:
        return f'{bot_id}:{group_id}'
    return f'{bot_id}:d:{user_id}'

def has_running(bot_id: str, group_id: str, user_id: str='') -> bool:
    running = ROUNDS.get(_key(bot_id, group_id, user_id))
    return running is not None and (not running.solved)

def _limit_seconds() -> int:
    return max(10, cfg_int('point24_expire') or 100)

def _cooldown_seconds() -> int:
    return 0 if master_exempt() else max(0, cfg_int('point24_cooldown'))

def _remaining(running: Round) -> int:
    return max(0, _limit_seconds() - int(time.monotonic() - running.started_at))

def _nums_text(nums: Sequence[int]) -> str:
    return '  '.join((str(n) for n in nums))

def _at_head(user_id: str, group_chat: bool) -> Tuple[str, List[Message]]:
    return at_panel_head(user_id, group_chat and (not is_private_context()))

def _finish(key: str, running: Round) -> None:
    running.solved = True
    if ROUNDS.get(key) is running:
        ROUNDS.pop(key, None)
    COOLDOWN.pop(key, None)
    TASKS.cancel(running.timer)

def _question_panel(nums: Sequence[int], at: str='') -> List[Message]:
    content = '\n'.join(['## 🧮 24点', '', f'**{_nums_text(nums)}**', '',
        f"> 发 `{cmd_text('24点答 算式')}` 抢答，用加减乘除把 4 个数各用一次算出 24",
        f'> 答题限时：**{_limit_seconds()} 秒**'])
    return panel(f'{at}{content}', [[btn('抢答', '24点答 ', enter=False), btn('换一题', '24点')], [btn('24点排行',
        '24点排行'), btn('娱乐菜单', '娱乐菜单')]])

def _answer_lines(running: Round) -> List[str]:
    return [f'> 四个数：**{_nums_text(running.nums)}**', f'> 答案：`{running.answer}` = 24']

def _timeout_panel(running: Round, at: str='') -> List[Message]:
    content = '\n'.join(['## ⏰ 答题时间到', '', *_answer_lines(running), '',
        f"> 没人答对，本题作废。发 `{cmd_text('24点')}` 再来一局。"])
    return panel(f'{at}{content}', [[btn('再来一题', '24点'), btn('24点排行', '24点排行')]])

async def _announce_timeout(bot: Bot, key: str, running: Round) -> None:
    await asyncio.sleep(_limit_seconds())
    current = ROUNDS.get(key)
    if current is None or current is not running or current.solved:
        return
    running.solved = True
    ROUNDS.pop(key, None)
    COOLDOWN.pop(key, None)
    with adapter_context(running.bot_id, not running.group_chat):
        at, at_msgs = _at_head(running.starter_id, running.group_chat)
        await bot.send(at_msgs + _timeout_panel(running, at))

async def _start_round(bot: Optional[Bot], bot_id: str, group_id: str, user_id: str, group_chat: bool, key: str,
    at: str, at_msgs: List[Message]) -> List[Message]:
    previous = ROUNDS.get(key)
    nums, solution = await asyncio.to_thread(draw_hand)
    if previous is not None and sorted(nums) == sorted(previous.nums):
        nums, solution = await asyncio.to_thread(draw_hand)
    running = Round(nums=nums, answer=solution, started_at=time.monotonic(), bot_id=bot_id, group_id=group_id,
        group_chat=group_chat, bot=bot, starter_id=user_id)
    if previous is not None:
        previous.solved = True
        TASKS.cancel(previous.timer)
    ROUNDS[key] = running
    COOLDOWN[key] = time.monotonic()
    if bot is not None:
        running.timer = TASKS.schedule(_announce_timeout(bot, key, running))
    return at_msgs + _question_panel(nums, at)

async def new_round(bot: Optional[Bot], bot_id: str, group_id: str, user_id: str='', group_chat: bool=True) -> List[
    Message]:
    at, at_msgs = _at_head(user_id, group_chat)
    if not cfg_bool('point24_enable'):
        return at_msgs + tip(f'{at}24点功能未开启。', [[btn('娱乐菜单', '娱乐菜单'), btn('回首页', '首页')]])
    key = _key(bot_id, group_id, user_id)
    now = time.monotonic()
    left = _cooldown_seconds() - (now - COOLDOWN.get(key, 0.0))
    if left > 0:
        return at_msgs + tip(f'{at}出题太快了，{int(left) + 1} 秒后再来。', [[btn('抢答', '24点答 ', enter=False), btn(
            '24点排行', '24点排行')]])
    if key in _PENDING:
        return at_msgs + tip(f'{at}⏳ 正在出题，稍等一下再发。', [[btn('24点排行', '24点排行')]])
    _PENDING.add(key)
    COOLDOWN[key] = now
    try:
        return await _start_round(bot, bot_id, group_id, user_id, group_chat, key, at, at_msgs)
    finally:
        _PENDING.discard(key)

async def answer(bot: Optional[Bot], user_id: str, nickname: str, bot_id: str, group_id: str, expr: str,
    group_chat: bool=True) -> List[Message]:
    at, at_msgs = _at_head(user_id, group_chat)
    if not cfg_bool('point24_enable'):
        return at_msgs + tip(f'{at}24点功能未开启。', [[btn('娱乐菜单', '娱乐菜单'), btn('回首页', '首页')]])
    key = _key(bot_id, group_id, user_id)
    running = ROUNDS.get(key)
    if running is None or running.solved:
        return at_msgs + tip(f"{at}当前没有进行中的题目，先发 `{cmd_text('24点')}` 出一题。", [[btn('24点', '24点'),
            btn('24点排行', '24点排行')]])
    running.solved = True
    if _remaining(running) <= 0:
        _finish(key, running)
        return at_msgs + _timeout_panel(running, at)
    text = normalize_expr(expr)
    if not text:
        running.solved = False
        return at_msgs + tip(f"{at}用法：`{cmd_text('24点答 (1+2+3)*4')}`，把 4 个数各用一次算出 24。", [[btn('抢答',
            '24点答 ', enter=False)]])
    correct, reason = judge(text, running.nums)
    if not correct:
        running.solved = False
        await Fun24Score.add_failed(user_id, bot_id, group_id, nickname)
        current = ROUNDS.get(key)
        if current is None or current is not running or current.solved:
            return []
        return at_msgs + tip(f'{at}❌ 不对哦：{reason}\n> 四个数：**{_nums_text(running.nums)}**\u3000剩余 **'
            f'{_remaining(running)} 秒**', [[btn('抢答', '24点答 ', enter=False)]])
    _finish(key, running)
    elapsed = max(0, int(time.monotonic() - running.started_at))
    row = await Fun24Score.add_correct(user_id, bot_id, group_id, nickname)
    point_gain, point_total = await award_points(user_id, bot_id, group_id, cfg_int('point_point24'), nickname)
    content = '\n'.join(['## 🎉 答对了！', '', f'> 算式：`{text}` = 24', f'> 用时 **{elapsed} 秒**',
        f'> {point_line(point_gain, point_total)}', f'> 累计答对 **{row.score}** 题'])
    return at_msgs + panel(f'{at}{content}', [[btn('再来一题', '24点'), btn('24点排行', '24点排行')], [btn('娱乐菜单',
        '娱乐菜单')]])

async def _global_score(user_id: str, bot_id: str, my_rank: int) -> int:
    if my_rank <= 0:
        return 0
    rows = await Fun24Score.top(bot_id, min(my_rank, _VALUE_LOOKUP_MAX))
    return next((score for uid, _name, score in rows if uid == user_id), 0)

async def rank_view(bot_id: str, user_id: str='', group_id: str='') -> RankDelivery:
    if group_id:
        rows_db = await Fun24Score.top_group(bot_id, group_id, RANK_LIMIT)
        rows = [RankRow(row.user_id, row.nickname or short_uid(row.user_id, '选手'), row.score) for row in rows_db]
        title = '🏆 本群24点排行'
        subtitle = f'本群 Top {len(rows)}（按答对题数）'
    else:
        rows_raw = await Fun24Score.top(bot_id, RANK_LIMIT)
        rows = [RankRow(uid, name or short_uid(uid, '选手'), score) for uid, name, score in rows_raw]
        title = '🏆 24点全服排行'
        subtitle = f'全服 Top {len(rows)}（按答对题数）'
    if not rows:
        where = '本群' if group_id else '全服'
        return RankDelivery(None, panel(f"{where}还没有24点战绩，发 `{cmd_text('24点')}` 来一局吧~", nav([[btn('24点',
            '24点'), btn('全服排行', '24点排行')], [btn('本群排行', '本群24点排行'), btn('回首页', '首页')]])))
    image = await rank_card(title, subtitle, rows, bot_id, '题')
    my_value = 0
    my_rank = 0
    if user_id:
        if group_id:
            mine = await Fun24Score.get_score(user_id, bot_id, group_id)
            my_value = mine.score if mine is not None else 0
            my_rank = await Fun24Score.rank_group_of(user_id, bot_id, group_id)
        else:
            my_rank = await Fun24Score.rank_of(user_id, bot_id)
            my_value = await _global_score(user_id, bot_id, my_rank)
    return RankDelivery(image, panel(my_rank_line(my_rank, my_value, '题'), nav([[btn('再来一题', '24点'), btn(
        '全服排行', '24点排行')], [btn('本群排行', '本群24点排行'), btn('回首页', '首页')]])))
