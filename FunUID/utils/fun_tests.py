import secrets
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import msgspec

from gsuid_core.models import Message

from .msg import btn, panel, cmd_text, at_panel_head
from .adapter import is_private_context
from .playstat import track
from .resource.RESOURCE_PATH import FUN_TESTS_PATH

class TestOption(msgspec.Struct):
    text: str
    type: str
class TestQuestion(msgspec.Struct):
    text: str
    options: List[TestOption]
class TestResult(msgspec.Struct):
    title: str
    detail: str
class FunTest(msgspec.Struct):
    id: str
    name: str
    description: str
    questions: List[TestQuestion]
    results: Dict[str, TestResult]
class TestBank(msgspec.Struct):
    tests: List[FunTest]
@dataclass
class TestSession:
    test_id: str
    token: str = field(default_factory=lambda: secrets.token_hex(4))
    index: int = 0
    scores: Dict[str, int] = field(default_factory=dict)
    choices: List[str] = field(default_factory=list)
    started_at: float = field(default_factory=time.monotonic)

SESSIONS: Dict[Tuple[str, str], TestSession] = {}
_BANK: Optional[TestBank] = None
_SESSION_TIMEOUT = 1800
def _bank() -> TestBank:
    global _BANK
    if _BANK is None:
        _BANK = msgspec.json.decode(FUN_TESTS_PATH.read_bytes(), type=TestBank)
    return _BANK
def _test(test_id: str) -> Optional[FunTest]:
    name = test_id.strip()
    return next((item for item in _bank().tests if item.id == name or item.name == name), None)
def _session_key(bot_id: str, user_id: str) -> Tuple[str, str]:
    return (str(bot_id), str(user_id))
def test_menu() -> List[Message]:
    rows = [[btn(item.name, f'开始趣味测试 {item.id}') for item in _bank().tests]]
    descriptions = '\n'.join((f'> **{item.name}** · {item.description}' for item in _bank().tests))
    content = '\n'.join(['## 🧭 趣味测试', '', '每题点一个选项，做完会得到一张结果卡。', '', descriptions])
    return panel(content, rows + [[btn('小游戏菜单', '小游戏菜单')]])
def _question_panel(session: TestSession, quiz: FunTest) -> List[Message]:
    question = quiz.questions[session.index]
    rows: List[List] = []
    letters = 'ABCD'
    for index in range(0, len(question.options), 2):
        row = [btn(f'{letters[pos]}. {question.options[pos].text}', f'趣味测试答 {session.token} {letters[pos]}')
            for pos in range(index, min(index + 2, len(question.options)))]
        rows.append(row)
    rows.append([btn('退出测试', '退出趣味测试'), btn('小游戏菜单', '小游戏菜单')])
    content = '\n'.join([f'## 🧭 {quiz.name}', '', f'第 **{session.index + 1} / {len(quiz.questions)}** 题', '', question.text])
    return panel(content, rows)
def list_tests() -> List[Message]:
    return test_menu()
async def start_test(bot_id: str, user_id: str, test_id: str) -> List[Message]:
    quiz = _test(test_id.strip())
    if quiz is None:
        return test_menu()
    scores = {key: 0 for key in quiz.results}
    session = TestSession(test_id=quiz.id, scores=scores)
    SESSIONS[_session_key(bot_id, user_id)] = session
    await track('趣味测试', bot_id)
    return _question_panel(session, quiz)
async def answer(bot_id: str, user_id: str, raw_answer: str) -> List[Message]:
    key = _session_key(bot_id, user_id)
    session = SESSIONS.get(key)
    if session is None:
        return panel(f"你还没有开始测试，发 `{cmd_text('趣味测试')}` 选一项。", [[btn('趣味测试', '趣味测试')]])
    if time.monotonic() - session.started_at > _SESSION_TIMEOUT:
        SESSIONS.pop(key, None)
        return panel('这份测试已经过期，重新选一项开始吧。', [[btn('趣味测试', '趣味测试')]])
    quiz = _test(session.test_id)
    if quiz is None:
        SESSIONS.pop(key, None)
        return test_menu()
    parts = raw_answer.strip().upper().split()
    if len(parts) == 1:
        letter = parts[0]
    elif len(parts) == 2:
        token, letter = parts
        if token.lower() != session.token:
            return _question_panel(session, quiz)
    else:
        letter = ''
    option_index = ord(letter) - ord('A') if len(letter) == 1 and 'A' <= letter <= 'D' else -1
    question = quiz.questions[session.index]
    if option_index < 0 or option_index >= len(question.options):
        return _question_panel(session, quiz)
    choice = question.options[option_index]
    session.scores[choice.type] += 1
    session.choices.append(choice.type)
    session.index += 1
    if session.index < len(quiz.questions):
        return _question_panel(session, quiz)
    SESSIONS.pop(key, None)
    high_score = max(session.scores.values())
    winners = [kind for kind, score in session.scores.items() if score == high_score]
    winner = next(kind for kind in reversed(session.choices) if kind in winners)
    result = quiz.results[winner]
    content = '\n'.join([f'## 🎉 {quiz.name} · {result.title}', '', result.detail,
        '', f'> 你的选择里有 **{high_score}** 次指向这个类型。', '> 这是娱乐测试结果，适合转发给朋友对答案。'])
    at, at_msgs = at_panel_head(user_id, not is_private_context())
    return at_msgs + panel(f'{at}{content}', [[btn('再测一次', f'开始趣味测试 {quiz.id}'), btn('换个测试', '趣味测试')],
        [btn('小游戏菜单', '小游戏菜单')]])
def quit_test(bot_id: str, user_id: str) -> List[Message]:
    SESSIONS.pop(_session_key(bot_id, user_id), None)
    return panel('已退出这份测试。', [[btn('再测一个', '趣味测试'), btn('小游戏菜单', '小游戏菜单')]])
