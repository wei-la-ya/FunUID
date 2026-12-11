"""FunUID 24点（群聊限时抢答，结构照 ``utils/xieyin.py``）。

**规则**

- `#24点`：出 4 个 1~13 的数（**保证可解**），同群共享一题、所有人可抢答；
  再发一次直接换题（旧局作废、旧定时器撤掉）
- `#24点答 (1+2+3)*4`：抢答。第一个答对的人得分并结束本轮；答错不结束本题
- 限时（``point24_expire``，默认 100 秒）到点由后台任务公布答案并结束本轮
- `#24点排行` / `#本群24点排行`：按答对题数出图
- 私聊按人各一局（没有群维度），不艾特、不写昵称

**安全（两处都不 eval 外部代码）**

- 出题求解器：``Fraction`` 精确枚举「任取两数合并」的全部走法，只用标准库；
  值多重集做记忆化，无解的手牌也能很快判完
- 算式校验：``ast.parse(mode="eval")`` + **节点白名单**（数字常量 / + - * / /
  一元负号 / 括号），变量名、函数调用、属性、下标、幂等一律拒绝；
  再校验「用到的数恰好是题目那 4 个数各一次」且结果 == 24（容差 1e-6）
"""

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
from ..utils.rank_card import (
    RANK_LIMIT,
    RankRow,
    RankDelivery,
    rank_card,
    my_rank_line,
)
from ..utils.event_fields import short_uid
from ..utils.database.models import Fun24Score

TARGET = 24
HAND_SIZE = 4
NUM_MIN = 1
NUM_MAX = 13
# 随机手牌绝大多数可解，重抽这么多次还不出可解题就直接给兜底题
_DRAW_RETRY = 64
_FALLBACK_NUMS = (3, 3, 8, 8)

# 算式长度 / 节点数上限：挡住「几万层括号」这类把解析器拖死的输入
MAX_EXPR_LEN = 200
MAX_NODES = 100
TOLERANCE = 1e-6

# 全服榜的「我的答对数」要按名次回查一次榜，给个上限别把整张表拉出来
_VALUE_LOOKUP_MAX = 500


# ---------------- 求解器（纯标准库，精确分数） ----------------

# 一个中间状态：(值, 算式串, 优先级)。优先级用来决定要不要补括号，
# 3 = 数字本身，2 = * /，1 = + -
Item = Tuple[Fraction, str, int]
_PREC_ATOM = 3
_PREC = {"+": 1, "-": 1, "*": 2, "/": 2}


def _wrap(text: str, prec: int, op: str, right: bool) -> str:
    """子算式要不要括号：优先级更低要括；同级且在 - / 右边也要括。"""
    op_prec = _PREC[op]
    if prec < op_prec or (right and prec == op_prec and op in ("-", "/")):
        return f"({text})"
    return text


def _combine(left: Item, right: Item) -> List[Item]:
    """两个中间状态合并成一个（+ - * / 各一次，除数为 0 的走法丢掉）。"""
    a, ea, pa = left
    b, eb, pb = right
    out: List[Item] = []
    for op in ("+", "-", "*", "/"):
        if op == "+":
            value = a + b
        elif op == "-":
            value = a - b
        elif op == "*":
            value = a * b
        else:
            if b == 0:
                continue
            value = a / b
        text = f"{_wrap(ea, pa, op, False)}{op}{_wrap(eb, pb, op, True)}"
        out.append((value, text, _PREC[op]))
    return out


def _search(items: Tuple[Item, ...], seen: Set[Tuple[Fraction, ...]]) -> Optional[str]:
    """任取两数合并、递归到只剩一个数；命中 24 就把算式串带回来。

    ``seen`` 按**值的多重集**记忆化：不同走法走到同一组数时结果必然一样，
    失败过的组合不必再算（4 个数的全枚举因此从几万降到几百个状态）。
    """
    if len(items) == 1:
        value, text, _prec = items[0]
        return text if value == TARGET else None

    signature = tuple(sorted(value for value, _text, _prec in items))
    if signature in seen:
        return None
    seen.add(signature)

    for i in range(len(items)):
        for j in range(len(items)):
            if i == j:
                continue
            rest = tuple(item for k, item in enumerate(items) if k != i and k != j)
            for merged in _combine(items[i], items[j]):
                found = _search(rest + (merged,), seen)
                if found is not None:
                    return found
    return None


def solve(nums: Sequence[int]) -> Optional[str]:
    """给出一个「nums 各用一次算出 24」的算式串；无解返回 None。"""
    if not nums:
        return None
    items = tuple((Fraction(n), str(n), _PREC_ATOM) for n in nums)
    return _search(items, set())


def solvable(nums: Sequence[int]) -> bool:
    """这 4 个数能不能算出 24（出题时用来筛掉无解手牌）。"""
    return solve(nums) is not None


def draw_hand() -> Tuple[List[int], str]:
    """随机出一手**保证可解**的牌，顺带把参考算式带回来（公布答案用）。"""
    for _ in range(_DRAW_RETRY):
        nums = [random.randint(NUM_MIN, NUM_MAX) for _ in range(HAND_SIZE)]
        solution = solve(nums)
        if solution is not None:
            return nums, solution
    return list(_FALLBACK_NUMS), solve(_FALLBACK_NUMS) or ""


def random_nums() -> List[int]:
    """随机 4 个 1~13 的数（可解）。"""
    return draw_hand()[0]


# ---------------- 算式校验（ast 白名单，绝不 eval） ----------------

# 玩家常打全角/数学符号：NFKC 先转半角，再把 × ÷ − 这类映射成 ASCII 运算符
_SYMBOLS = str.maketrans({
    "×": "*", "÷": "/", "−": "-", "–": "-", "—": "-", "﹣": "-",
    "＊": "*", "／": "/", "＋": "+", "－": "-", "·": "*",
})
_BINOPS = {ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.Div: "/"}


class _Unsafe(Exception):
    """算式里出现白名单之外的节点（变量 / 调用 / 幂 / 属性 …）。"""


def normalize_expr(text: str) -> str:
    """全角转半角 + 数学符号归一 + 去所有空白。"""
    raw = unicodedata.normalize("NFKC", str(text or "")).translate(_SYMBOLS)
    return "".join(char for char in raw if not char.isspace())


def _eval_node(node: ast.AST, used: List[float]) -> float:
    """白名单求值：只认数字常量、+ - * /、一元负号（括号不产生节点）。

    用到的数字按出现顺序记进 ``used``，交给调用方做多重集比对。
    """
    if isinstance(node, ast.Constant):
        # bool 是 int 的子类，True/False 必须单独挡掉；字符串/复数/Ellipsis 同理
        if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
            raise _Unsafe("算式里只能有数字")
        used.append(float(node.value))
        return float(node.value)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        return -_eval_node(node.operand, used)
    if isinstance(node, ast.BinOp):
        op = _BINOPS.get(type(node.op))
        if op is None:
            raise _Unsafe("只能用 + - * / 和括号")
        left = _eval_node(node.left, used)
        right = _eval_node(node.right, used)
        if op == "+":
            return left + right
        if op == "-":
            return left - right
        if op == "*":
            return left * right
        if right == 0:
            raise ZeroDivisionError("除数为 0")
        return left / right
    raise _Unsafe("只能用数字、+ - * / 和括号")


def _shown(value: float) -> str:
    """把计算结果写成人看得懂的数（整数不带小数点）。"""
    if not math.isfinite(value):
        return "无穷"
    if abs(value - round(value)) < 1e-9:
        return str(int(round(value)))
    return f"{value:.2f}"


def judge(expr: str, nums: Sequence[int]) -> Tuple[bool, str]:
    """校验一条抢答算式：返回 ``(是否答对, 不对的原因)``。

    三道闸：节点白名单 → 用数恰好是题目那 N 个数各一次 → 结果 == 24。
    """
    text = normalize_expr(expr)
    if not text:
        return False, "算式是空的"
    if len(text) > MAX_EXPR_LEN:
        return False, "算式太长了"
    try:
        with warnings.catch_warnings():
            # 去空白后可能拼出 `4if1` 这种怪 token，解析器会发 SyntaxWarning；
            # 这里只关心「能不能解析」，不把警告刷进日志
            warnings.simplefilter("ignore", SyntaxWarning)
            tree = ast.parse(text, mode="eval")
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return False, "算式看不懂，只能用数字和 + - * / ( )"
    if sum(1 for _ in ast.walk(tree)) > MAX_NODES:
        return False, "算式太复杂了"

    used: List[float] = []
    try:
        value = _eval_node(tree.body, used)
    except _Unsafe as exc:
        return False, str(exc)
    except ZeroDivisionError:
        return False, "除数不能是 0"
    except (OverflowError, ValueError, RecursionError):
        return False, "算式算不出来"

    want = sorted(float(n) for n in nums)
    if len(used) != len(want) or sorted(used) != want:
        return False, f"要把 {' '.join(str(n) for n in nums)} 这 {len(nums)} 个数各用一次"
    if not math.isfinite(value) or abs(value - TARGET) > TOLERANCE:
        return False, f"结果是 {_shown(value)}，不是 24"
    return True, ""


def is_correct(expr: str, nums: Sequence[int]) -> bool:
    """只要一个布尔结果时用这个（``judge`` 的薄封装）。"""
    return judge(expr, nums)[0]


# ---------------- 局内状态 ----------------


@dataclass
class Round:
    """进行中的一局：同群共享一题，私聊按人各一局。"""

    nums: List[int]
    answer: str
    started_at: float
    bot_id: str
    group_id: str
    group_chat: bool = True
    bot: Optional[Bot] = None
    # 出题人：超时公布答案时艾特他
    starter_id: str = ""
    # 结算锁：读到就占（同步），防止两个人同时答对被双计分
    solved: bool = False
    timer: Optional[asyncio.Task] = None


# 局 key -> 进行中的一局
ROUNDS: Dict[str, Round] = {}
# 局 key -> 上次出题时间（monotonic）
COOLDOWN: Dict[str, float] = {}
# 后台任务（超时公布）必须持有引用，否则可能被 GC
TASKS = TaskGroup("24点")
# 正在出题的局：冷却可配成 0，所以不能只靠 COOLDOWN 挡连点
_PENDING: Set[str] = set()


def _key(bot_id: str, group_id: str, user_id: str = "") -> str:
    """群聊一局制（同群共享）；私聊没有群维度，按人隔离。"""
    if group_id:
        return f"{bot_id}:{group_id}"
    return f"{bot_id}:d:{user_id}"


def has_running(bot_id: str, group_id: str, user_id: str = "") -> bool:
    """本群（私聊则本人）是否有进行中的题。"""
    running = ROUNDS.get(_key(bot_id, group_id, user_id))
    return running is not None and not running.solved


def _limit_seconds() -> int:
    return max(10, cfg_int("point24_expire") or 100)


def _cooldown_seconds() -> int:
    return 0 if master_exempt() else max(0, cfg_int("point24_cooldown"))


def _remaining(running: Round) -> int:
    return max(0, _limit_seconds() - int(time.monotonic() - running.started_at))


def _nums_text(nums: Sequence[int]) -> str:
    return "  ".join(str(n) for n in nums)


def _at_head(user_id: str, group_chat: bool) -> Tuple[str, List[Message]]:
    """开头艾特：群聊才艾特触发人，私聊不艾特不写昵称。

    ``group_chat`` 由命令入口传 ``not is_private(ev)``；这里再按适配器上下文兜一道，
    免得调用方漏传时给私聊也加上艾特。
    """
    return at_panel_head(user_id, group_chat and not is_private_context())


def _finish(key: str, running: Round) -> None:
    """结束本轮：摘局 + 清出题计时 + 撤超时任务。"""
    running.solved = True
    if ROUNDS.get(key) is running:
        ROUNDS.pop(key, None)
    COOLDOWN.pop(key, None)
    TASKS.cancel(running.timer)


# ---------------- 面板 ----------------


def _question_panel(nums: Sequence[int], at: str = "") -> List[Message]:
    """出题面板：四个数醒目展示 + 玩法一句话 + 限时（不出图）。"""
    content = "\n".join(
        [
            "## 🧮 24点",
            "",
            f"**{_nums_text(nums)}**",
            "",
            f"> 发 `{cmd_text('24点答 算式')}` 抢答，用加减乘除把 4 个数各用一次算出 24",
            f"> 答题限时：**{_limit_seconds()} 秒**",
        ]
    )
    return panel(
        f"{at}{content}",
        [
            # 「抢答」点了只把 `#24点答 ` 填进输入框，算式要玩家自己打
            [btn("抢答", "24点答 ", enter=False), btn("换一题", "24点")],
            [btn("24点排行", "24点排行"), btn("娱乐菜单", "娱乐菜单")],
        ],
    )


def _answer_lines(running: Round) -> List[str]:
    return [
        f"> 四个数：**{_nums_text(running.nums)}**",
        f"> 答案：`{running.answer}` = 24",
    ]


def _timeout_panel(running: Round, at: str = "") -> List[Message]:
    content = "\n".join(
        [
            "## ⏰ 答题时间到",
            "",
            *_answer_lines(running),
            "",
            f"> 没人答对，本题作废。发 `{cmd_text('24点')}` 再来一局。",
        ]
    )
    return panel(
        f"{at}{content}",
        [[btn("再来一题", "24点"), btn("24点排行", "24点排行")]],
    )


async def _announce_timeout(bot: Bot, key: str, running: Round) -> None:
    """到点：同一题还在就公布答案并关闭（不自动开新题）。"""
    await asyncio.sleep(_limit_seconds())

    # 身份判断：换题/结算后 key 指向别的局，旧定时器必须 no-op
    current = ROUNDS.get(key)
    if current is None or current is not running or current.solved:
        return

    running.solved = True
    ROUNDS.pop(key, None)
    COOLDOWN.pop(key, None)
    # 收件方是本群（或本人私聊）：按它自己的适配器决定消息形态
    with adapter_context(running.bot_id, not running.group_chat):
        at, at_msgs = _at_head(running.starter_id, running.group_chat)
        await bot.send(at_msgs + _timeout_panel(running, at))


# ---------------- 出题 ----------------


async def _start_round(
    bot: Optional[Bot],
    bot_id: str,
    group_id: str,
    user_id: str,
    group_chat: bool,
    key: str,
    at: str,
    at_msgs: List[Message],
) -> List[Message]:
    """抽一手可解的牌并登记为本群当前题（有旧题直接换掉）。"""
    previous = ROUNDS.get(key)
    # 求解器是纯 CPU，丢线程里跑，别卡事件循环
    nums, solution = await asyncio.to_thread(draw_hand)
    if previous is not None and sorted(nums) == sorted(previous.nums):
        nums, solution = await asyncio.to_thread(draw_hand)

    running = Round(
        nums=nums,
        answer=solution,
        started_at=time.monotonic(),
        bot_id=bot_id,
        group_id=group_id,
        group_chat=group_chat,
        bot=bot,
        starter_id=user_id,
    )
    if previous is not None:
        previous.solved = True
        TASKS.cancel(previous.timer)
    ROUNDS[key] = running
    COOLDOWN[key] = time.monotonic()
    if bot is not None:
        running.timer = TASKS.schedule(_announce_timeout(bot, key, running))
    return at_msgs + _question_panel(nums, at)


async def new_round(
    bot: Optional[Bot],
    bot_id: str,
    group_id: str,
    user_id: str = "",
    group_chat: bool = True,
) -> List[Message]:
    """`#24点`：出题；本群已有题就直接换一题（旧局作废）。"""
    at, at_msgs = _at_head(user_id, group_chat)
    if not cfg_bool("point24_enable"):
        return at_msgs + tip(
            f"{at}24点功能未开启。",
            [[btn("娱乐菜单", "娱乐菜单"), btn("回首页", "首页")]],
        )

    key = _key(bot_id, group_id, user_id)
    now = time.monotonic()
    left = _cooldown_seconds() - (now - COOLDOWN.get(key, 0.0))
    if left > 0:
        return at_msgs + tip(
            f"{at}出题太快了，{int(left) + 1} 秒后再来。",
            [[btn("抢答", "24点答 ", enter=False), btn("24点排行", "24点排行")]],
        )
    if key in _PENDING:
        return at_msgs + tip(
            f"{at}⏳ 正在出题，稍等一下再发。",
            [[btn("24点排行", "24点排行")]],
        )
    # **同步占位**：检查完立刻占住（下面要 await 抽题，期间别的请求会看到它）
    _PENDING.add(key)
    COOLDOWN[key] = now
    # try/finally 保证占位一定释放：抽题途中任何异常都不能把本群永久卡在「正在出题」
    try:
        return await _start_round(bot, bot_id, group_id, user_id, group_chat, key, at, at_msgs)
    finally:
        _PENDING.discard(key)


# ---------------- 抢答 ----------------


async def answer(
    bot: Optional[Bot],
    user_id: str,
    nickname: str,
    bot_id: str,
    group_id: str,
    expr: str,
    group_chat: bool = True,
) -> List[Message]:
    """`#24点答 算式`：答对结算本题，答错不结束（记一次答错）。"""
    at, at_msgs = _at_head(user_id, group_chat)
    if not cfg_bool("point24_enable"):
        return at_msgs + tip(
            f"{at}24点功能未开启。",
            [[btn("娱乐菜单", "娱乐菜单"), btn("回首页", "首页")]],
        )

    key = _key(bot_id, group_id, user_id)
    running = ROUNDS.get(key)
    if running is None or running.solved:
        return at_msgs + tip(
            f"{at}当前没有进行中的题目，先发 `{cmd_text('24点')}` 出一题。",
            [[btn("24点", "24点"), btn("24点排行", "24点排行")]],
        )

    # **读到就占锁**（同步，中间没有 await）：两个人同时答对时只结算一次。
    # 答错 / 空算式会在下面把锁还回去，题目继续。
    running.solved = True

    if _remaining(running) <= 0:
        _finish(key, running)
        return at_msgs + _timeout_panel(running, at)

    text = normalize_expr(expr)
    if not text:
        running.solved = False
        return at_msgs + tip(
            f"{at}用法：`{cmd_text('24点答 (1+2+3)*4')}`，把 4 个数各用一次算出 24。",
            [[btn("抢答", "24点答 ", enter=False)]],
        )

    correct, reason = judge(text, running.nums)
    if not correct:
        running.solved = False  # 答错不结束本题，把锁还回去
        await Fun24Score.add_failed(user_id, bot_id, group_id, nickname)
        # 重发提示前再校验：await 期间本题可能已被别人答对 / 超时作废
        current = ROUNDS.get(key)
        if current is None or current is not running or current.solved:
            return []
        return at_msgs + tip(
            f"{at}❌ 不对哦：{reason}\n"
            f"> 四个数：**{_nums_text(running.nums)}**　剩余 **{_remaining(running)} 秒**",
            [[btn("抢答", "24点答 ", enter=False)]],
        )

    # 抢答成功：锁已在入口占好，这里只负责关题 + 结算
    _finish(key, running)
    elapsed = max(0, int(time.monotonic() - running.started_at))
    row = await Fun24Score.add_correct(user_id, bot_id, group_id, nickname)
    point_gain, point_total = await award_points(
        user_id, bot_id, group_id, cfg_int("point_point24"), nickname
    )

    content = "\n".join(
        [
            "## 🎉 答对了！",
            "",
            f"> 算式：`{text}` = 24",
            f"> 用时 **{elapsed} 秒**",
            f"> {point_line(point_gain, point_total)}",
            f"> 累计答对 **{row.score}** 题",
        ]
    )
    return at_msgs + panel(
        f"{at}{content}",
        [
            [btn("再来一题", "24点"), btn("24点排行", "24点排行")],
            [btn("娱乐菜单", "娱乐菜单")],
        ],
    )


# ---------------- 排行榜 ----------------


async def _global_score(user_id: str, bot_id: str, my_rank: int) -> int:
    """全服答对数（跨群汇总）：表里没有 total_of，按名次回查一次榜（有界）。"""
    if my_rank <= 0:
        return 0
    rows = await Fun24Score.top(bot_id, min(my_rank, _VALUE_LOOKUP_MAX))
    return next((score for uid, _name, score in rows if uid == user_id), 0)


async def rank_view(
    bot_id: str, user_id: str = "", group_id: str = ""
) -> RankDelivery:
    """24点排行（出图）：``group_id`` 为空 = 全服，否则本群。"""
    if group_id:
        rows_db = await Fun24Score.top_group(bot_id, group_id, RANK_LIMIT)
        rows = [
            RankRow(row.user_id, row.nickname or short_uid(row.user_id, "选手"), row.score)
            for row in rows_db
        ]
        title = "🏆 本群24点排行"
        subtitle = f"本群 Top {len(rows)}（按答对题数）"
    else:
        rows_raw = await Fun24Score.top(bot_id, RANK_LIMIT)
        rows = [
            RankRow(uid, name or short_uid(uid, "选手"), score)
            for uid, name, score in rows_raw
        ]
        title = "🏆 24点全服排行"
        subtitle = f"全服 Top {len(rows)}（按答对题数）"

    if not rows:
        where = "本群" if group_id else "全服"
        return RankDelivery(
            None,
            panel(
                f"{where}还没有24点战绩，发 `{cmd_text('24点')}` 来一局吧~",
                nav(
                    [
                        [btn("24点", "24点"), btn("全服排行", "24点排行")],
                        [btn("本群排行", "本群24点排行"), btn("回首页", "首页")],
                    ]
                ),
            ),
        )

    image = await rank_card(title, subtitle, rows, bot_id, "题")

    # 名次按**全量**算，图片只是固定前 50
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

    return RankDelivery(
        image,
        panel(
            my_rank_line(my_rank, my_value, "题"),
            nav(
                [
                    [btn("再来一题", "24点"), btn("全服排行", "24点排行")],
                    [btn("本群排行", "本群24点排行"), btn("回首页", "首页")],
                ]
            ),
        ),
    )
