import asyncio
import random
import re
import secrets
import unicodedata
from dataclasses import dataclass
from typing import Dict, List, Literal, Optional, Tuple

import msgspec

from gsuid_core.bot import Bot
from gsuid_core.models import Message

from .msg import btn, panel, cmd_text, at_panel_head
from .adapter import adapter_context
from .lifecycle import TaskGroup
from .playstat import track
from .resource.RESOURCE_PATH import TURTLE_SOUP_PATH

SoupAnswer = Literal['是', '否', '无关']
class SoupFact(msgspec.Struct):
    terms: List[str]
    answer: SoupAnswer
class SoupPuzzle(msgspec.Struct):
    id: str
    title: str
    surface: str
    sample_question: str
    hint: str
    solution: str
    solution_terms: List[str]
    facts: List[SoupFact]
class SoupBank(msgspec.Struct):
    soups: List[SoupPuzzle]
@dataclass
class SoupRound:
    key: Tuple[str, str]
    bot: Bot
    bot_id: str
    private: bool
    starter_id: str
    puzzle: SoupPuzzle
    token: str = ''
    asked: int = 0
    task: Optional[asyncio.Task] = None

ROUNDS: Dict[Tuple[str, str], SoupRound] = {}
TASKS = TaskGroup('海龟汤')
_BANK: Optional[SoupBank] = None
_IDLE_SECONDS = 900
_NEGATION = ('不是', '并非', '没有', '没', '不曾', '未', '不会', '不需要', '不能')
def _bank() -> SoupBank:
    global _BANK
    if _BANK is None:
        _BANK = msgspec.json.decode(TURTLE_SOUP_PATH.read_bytes(), type=SoupBank)
    return _BANK
def _normalize(text: str) -> str:
    normalized = unicodedata.normalize('NFKC', str(text or '')).casefold()
    return re.sub(r'[\W_]+', '', normalized)
def _negative_form(question: str) -> str:
    cleaned = question
    for phrase in ('是不是', '是否', '有没有', '会不会'):
        cleaned = cleaned.replace(phrase, '')
    return cleaned
def _was_negated(question: str, term: str, index: int) -> bool:
    cleaned = _negative_form(question)
    term_index = cleaned.find(term)
    if term_index < 0:
        term_index = index
    before = cleaned[max(0, term_index - 8):term_index]
    after = cleaned[term_index + len(term):term_index + len(term) + 6]
    return any(marker in before or marker in after for marker in _NEGATION)
def _fact_answer(puzzle: SoupPuzzle, question: str) -> Optional[SoupAnswer]:
    normalized = _normalize(question)
    matches: List[Tuple[int, SoupAnswer, str, int]] = []
    for fact in puzzle.facts:
        for raw_term in fact.terms:
            term = _normalize(raw_term)
            index = normalized.find(term)
            if term and index >= 0:
                matches.append((len(term), fact.answer, term, index))
    if not matches:
        return None
    longest = max(row[0] for row in matches)
    answers = {answer for size, answer, _term, _index in matches if size == longest}
    if len(answers) != 1:
        return None
    answer = next(iter(answers))
    if answer in ('是', '否'):
        matched = next(row for row in matches if row[0] == longest)
        if _was_negated(normalized, matched[2], matched[3]):
            return '否' if answer == '是' else '是'
    return answer
def _key(bot_id: str, user_id: str, group_id: str) -> Tuple[str, str]:
    return (str(bot_id), f'g:{group_id}' if group_id else f'u:{user_id}')
def _controls(round_: SoupRound) -> List[List]:
    return [[btn('💬 提问', '问汤 ', enter=False), btn('🎯 猜汤底', '猜汤底 ', enter=False)], [
        btn('试问示例', f'问汤 {round_.puzzle.sample_question}', enter=False)], [
        btn('💡 提示', '海龟汤提示'), btn('🏁 揭晓汤底', f'揭晓海龟汤 {round_.token}', owner=round_.starter_id)]]
def _round_panel(round_: SoupRound, content: str) -> List[Message]:
    return panel(content, _controls(round_))
def _stop_timer(round_: SoupRound) -> None:
    TASKS.cancel(round_.task)
    round_.task = None
async def _expire(round_: SoupRound) -> None:
    await asyncio.sleep(_IDLE_SECONDS)
    if ROUNDS.get(round_.key) is not round_:
        return
    ROUNDS.pop(round_.key, None)
    round_.task = None
    with adapter_context(round_.bot_id, round_.private):
        await round_.bot.send(panel(f'## ⏰ {round_.puzzle.title} 已结束\n\n> 长时间没有新问题，这局自动结案。\n\n{round_.puzzle.solution}',
            [[btn('再来一题', '海龟汤'), btn('小游戏菜单', '小游戏菜单')]]))
def _touch(round_: SoupRound) -> None:
    _stop_timer(round_)
    round_.task = TASKS.schedule(_expire(round_))
def _current(bot_id: str, user_id: str, group_id: str) -> Optional[SoupRound]:
    return ROUNDS.get(_key(bot_id, user_id, group_id))
def _not_started() -> List[Message]:
    return panel(f"当前没有进行中的海龟汤，发 `{cmd_text('海龟汤')}` 开局。", [[btn('开始海龟汤', '海龟汤'),
        btn('小游戏菜单', '小游戏菜单')]])
async def start(bot: Bot, bot_id: str, user_id: str, group_id: str, private: bool) -> List[Message]:
    key = _key(bot_id, user_id, group_id)
    existing = ROUNDS.get(key)
    if existing is not None:
        _touch(existing)
        return _round_panel(existing, f'## 🐢 {existing.puzzle.title}\n\n{existing.puzzle.surface}\n\n> 这局还在进行，已经问了 **{existing.asked}** 个问题。')
    puzzle = random.choice(_bank().soups)
    round_ = SoupRound(key=key, bot=bot, bot_id=bot_id, private=private, starter_id=user_id, puzzle=puzzle,
        token=secrets.token_hex(4))
    ROUNDS[key] = round_
    _touch(round_)
    await track('海龟汤', bot_id)
    question_example = cmd_text(f'问汤 {puzzle.sample_question}')
    content = '\n'.join([f'## 🐢 {puzzle.title}', '', puzzle.surface, '',
        f'> 可以问 `{question_example}`，按题库线索回答「是 / 否 / 无关」。',
        '> 也可以直接猜汤底；本局 15 分钟没有新问题会自动结案。'])
    return _round_panel(round_, content)
async def ask(bot_id: str, user_id: str, group_id: str, question: str) -> List[Message]:
    round_ = _current(bot_id, user_id, group_id)
    if round_ is None:
        return _not_started()
    text = str(question or '').strip()
    if not text:
        question_example = cmd_text(f'问汤 {round_.puzzle.sample_question}')
        return _round_panel(round_, f'请输入问题，例如 `{question_example}`。')
    round_.asked += 1
    _touch(round_)
    answer = _fact_answer(round_.puzzle, text)
    if answer is None:
        reply = '这个角度暂时没对上题库线索，我先不乱答。换个说法，试试问人物、地点、物品或原因。'
    else:
        reply = answer
    return _round_panel(round_, f'## 🐢 {round_.puzzle.title}\n\n**{reply}**\n\n> 已提问 {round_.asked} 次。')
async def guess(bot_id: str, user_id: str, group_id: str, answer: str) -> List[Message]:
    round_ = _current(bot_id, user_id, group_id)
    if round_ is None:
        return _not_started()
    text = _normalize(answer)
    if not text:
        return _round_panel(round_, f"请输入你的猜测，例如 `{cmd_text('猜汤底 酒保用枪吓停了他的打嗝')}`。")
    if any(_normalize(term) in text for term in round_.puzzle.solution_terms):
        _stop_timer(round_)
        ROUNDS.pop(round_.key, None)
        at, at_msgs = at_panel_head(user_id, not round_.private)
        return at_msgs + panel(f'{at}## 🎉 猜中了！· {round_.puzzle.title}\n\n{round_.puzzle.solution}', [[
            btn('再来一题', '海龟汤'), btn('小游戏菜单', '小游戏菜单')]])
    _touch(round_)
    return _round_panel(round_, '## 🐢 还差一点\n\n这个猜测没有命中汤底，继续提问或再猜一次。')
async def hint(bot_id: str, user_id: str, group_id: str) -> List[Message]:
    round_ = _current(bot_id, user_id, group_id)
    if round_ is None:
        return _not_started()
    _touch(round_)
    return _round_panel(round_, f'## 💡 提示\n\n{round_.puzzle.hint}')
async def reveal(bot_id: str, user_id: str, group_id: str, token: str='') -> List[Message]:
    round_ = _current(bot_id, user_id, group_id)
    if round_ is None:
        return _not_started()
    if round_.starter_id != user_id:
        return _round_panel(round_, '只有开局的人可以揭晓汤底。')
    if token and token != round_.token:
        return _round_panel(round_, '这条揭晓按钮已经过期，请使用当前汤题里的按钮。')
    _stop_timer(round_)
    ROUNDS.pop(round_.key, None)
    return panel(f'## 📖 汤底揭晓 · {round_.puzzle.title}\n\n{round_.puzzle.solution}', [[btn('再来一题', '海龟汤'),
        btn('小游戏菜单', '小游戏菜单')]])
