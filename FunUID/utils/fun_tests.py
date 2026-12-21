import random
import secrets
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import msgspec

from gsuid_core.models import Message

from .adapter import is_private_context
from .msg import at_panel_head, btn, cmd_text, panel
from .playstat import track
from .resource.RESOURCE_PATH import FUN_TESTS_PATH, PSYTEST_TESTS_PATH


class TestOption(msgspec.Struct):
    text: str
    type: str = ''
    points: int = 0
    next: str = ''
    keys: Optional[List[str]] = None


class TestQuestion(msgspec.Struct):
    id: str
    text: str
    options: List[TestOption]


class TestResult(msgspec.Struct):
    title: str
    detail: str
    min_score: Optional[int] = None
    max_score: Optional[int] = None
    required_keys: Optional[List[str]] = None


class FunTest(msgspec.Struct):
    id: str
    name: str
    category: str
    description: str
    mode: str
    start: str
    questions: List[TestQuestion]
    results: Dict[str, TestResult]


class SimpleOption(msgspec.Struct):
    text: str
    type: str


class SimpleQuestion(msgspec.Struct):
    text: str
    options: List[SimpleOption]


class SimpleResult(msgspec.Struct):
    title: str
    detail: str


class SimpleFunTest(msgspec.Struct):
    id: str
    name: str
    category: str
    description: str
    questions: List[SimpleQuestion]
    results: Dict[str, SimpleResult]


class SimpleTestBank(msgspec.Struct):
    tests: List[SimpleFunTest]


@dataclass
class TestSession:
    test_id: str
    token: str = field(default_factory=lambda: secrets.token_hex(4))
    current_id: str = ''
    index: int = 0
    score: int = 0
    scores: Dict[str, int] = field(default_factory=dict)
    choices: List[str] = field(default_factory=list)
    keys: List[str] = field(default_factory=list)
    started_at: float = field(default_factory=time.monotonic)


SESSIONS: Dict[Tuple[str, str], TestSession] = {}
_BANK: Optional[List[FunTest]] = None
_SESSION_TIMEOUT = 1800
_CATEGORY_NAMES = {
    'personality': '人格探索',
    'adventure': '情境冒险',
    'social': '社交趣味',
}
_CATEGORY_ALIASES = {
    '人格': 'personality',
    '人格探索': 'personality',
    '性格': 'personality',
    'personality': 'personality',
    '情境': 'adventure',
    '冒险': 'adventure',
    '情境冒险': 'adventure',
    'adventure': 'adventure',
    '社交': 'social',
    '社交趣味': 'social',
    'social': 'social',
}
_PSYTEST_IDS = {
    '快速MBTI测试': ('rapid_mbti', 'personality'),
    '内外在特质': ('inner_outer_traits', 'personality'),
    '末日到来你能活几天': ('apocalypse_survival', 'adventure'),
}


def _convert_psytest(path: Path) -> FunTest:
    raw = msgspec.json.decode(path.read_bytes())
    name = path.parent.name
    test_id, category = _PSYTEST_IDS[name]
    raw_questions = raw['questions']
    intro = raw_questions['start']['question']
    first_question = raw_questions['start']['answer'][0]['to']
    questions: List[TestQuestion] = []
    routes_to_result = False
    for question_id, source_question in raw_questions.items():
        if question_id == 'start':
            continue
        options: List[TestOption] = []
        for source_option in source_question['answer']:
            target = source_option['to']
            routes_to_result = routes_to_result or target.startswith('A')
            options.append(TestOption(
                text=source_option['detail'],
                points=source_option['point'],
                next=target,
                keys=source_option['key'],
            ))
        questions.append(TestQuestion(
            id=question_id,
            text=source_question['question'],
            options=options,
        ))
    results: Dict[str, TestResult] = {}
    for result_id, source_result in raw['results'].items():
        results[result_id] = TestResult(
            title=source_result['title'],
            detail=source_result['detail'],
            min_score=source_result['point_down'],
            max_score=source_result['point_up'],
            required_keys=source_result['need_key'],
        )
    mode = 'route' if routes_to_result else 'points'
    return FunTest(
        id=test_id,
        name=name,
        category=category,
        description=intro,
        mode=mode,
        start=first_question,
        questions=questions,
        results=results,
    )


def _bank() -> List[FunTest]:
    global _BANK
    if _BANK is None:
        source = msgspec.json.decode(FUN_TESTS_PATH.read_bytes(), type=SimpleTestBank)
        tests: List[FunTest] = []
        for item in source.tests:
            questions = [
                TestQuestion(
                    id=str(index + 1),
                    text=question.text,
                    options=[TestOption(text=option.text, type=option.type) for option in question.options],
                )
                for index, question in enumerate(item.questions)
            ]
            results = {
                result_id: TestResult(title=result.title, detail=result.detail)
                for result_id, result in item.results.items()
            }
            tests.append(FunTest(
                id=item.id,
                name=item.name,
                category=item.category,
                description=item.description,
                mode='type',
                start='1',
                questions=questions,
                results=results,
            ))
        for path in sorted(PSYTEST_TESTS_PATH.glob('*/data.json')):
            tests.append(_convert_psytest(path))
        _BANK = tests
    return _BANK


def _test(test_id: str) -> Optional[FunTest]:
    name = test_id.strip()
    return next((item for item in _bank() if item.id == name or item.name == name), None)


def _session_key(bot_id: str, user_id: str) -> Tuple[str, str]:
    return (str(bot_id), str(user_id))


def _category(category: str) -> str:
    raw = str(category or '').strip()
    return _CATEGORY_ALIASES.get(raw, raw)


def test_menu(category: str = '') -> List[Message]:
    selected = _category(category)
    tests = [item for item in _bank() if not selected or item.category == selected]
    if selected:
        title = _CATEGORY_NAMES.get(selected, '趣味测试')
        rows = [
            [btn(item.name, f'趣味测试开始 {item.id}') for item in tests[index:index + 2]]
            for index in range(0, len(tests), 2)
        ]
        rows.extend([
            [btn('🎲 本类随机', f'趣味测试随机 {selected}'), btn('换个分类', '趣味测试')],
            [btn('小游戏菜单', '小游戏菜单')],
        ])
        descriptions = '\n'.join(
            f'> **{item.name}** · {item.description.replace(chr(10), " ")[:100]}'
            for item in tests
        )
        content = '\n'.join([f'## 🧭 {title}', '', '点一个测试开始，或让机器人随机挑一份。', '', descriptions])
        return panel(content, rows)
    rows = [
        [btn('人格探索', '趣味测试分类 personality'), btn('情境冒险', '趣味测试分类 adventure')],
        [btn('社交趣味', '趣味测试分类 social'), btn('🎲 随机来一个', '趣味测试随机')],
        [btn('小游戏菜单', '小游戏菜单')],
    ]
    count = len(tests)
    content = '\n'.join([
        '## 🧭 趣味测试',
        '',
        f'共 **{count}** 份轻松测试。每题点选一个答案，按你的选择继续展开，最后生成可转发的结果。',
        '',
        '> 每人单独一局，群里可以一起玩、对答案。结果仅供娱乐。',
    ])
    return panel(content, rows)


def list_tests(category: str = '') -> List[Message]:
    return test_menu(category)


def _question(test: FunTest, question_id: str) -> Optional[TestQuestion]:
    return next((question for question in test.questions if question.id == question_id), None)


def _question_panel(session: TestSession, quiz: FunTest, note: str = '') -> List[Message]:
    question = _question(quiz, session.current_id)
    if question is None:
        return test_menu(quiz.category)
    rows: List[List] = []
    letters = 'ABCDEFGH'
    for index in range(0, len(question.options), 2):
        rows.append([
            btn(f'{letters[pos]}. {question.options[pos].text}', f'趣味测试答 {session.token} {letters[pos]}')
            for pos in range(index, min(index + 2, len(question.options)))
        ])
    rows.append([btn('退出测试', '退出趣味测试'), btn('小游戏菜单', '小游戏菜单')])
    step = session.index + 1
    progress = f'第 **{step} / {len(quiz.questions)}** 题' if quiz.mode != 'route' else f'第 **{step}** 题'
    content_parts = [f'## 🧭 {quiz.name}', '']
    if session.index == 0 and quiz.description:
        intro = quiz.description.replace('\n', ' ')
        content_parts.extend([f'> {intro}', ''])
    content_parts.extend([progress, '', question.text])
    content = '\n'.join(content_parts)
    if note:
        content = f'{note}\n\n{content}'
    return panel(content, rows)


async def start_test(bot_id: str, user_id: str, test_id: str) -> List[Message]:
    quiz = _test(test_id.strip())
    if quiz is None:
        return test_menu()
    key = _session_key(bot_id, user_id)
    existing = SESSIONS.get(key)
    if existing is not None and time.monotonic() - existing.started_at <= _SESSION_TIMEOUT:
        current = _test(existing.test_id)
        if current is not None:
            return _question_panel(existing, current, '你已经有一份测试在进行，先答完或退出再开新的一局。')
    scores = {result_id: 0 for result_id in quiz.results} if quiz.mode == 'type' else {}
    session = TestSession(test_id=quiz.id, current_id=quiz.start, scores=scores)
    SESSIONS[key] = session
    await track('趣味测试', bot_id)
    return _question_panel(session, quiz)


async def random_test(bot_id: str, user_id: str, category: str = '') -> List[Message]:
    selected = _category(category)
    choices = [item for item in _bank() if not selected or item.category == selected]
    if not choices:
        return test_menu()
    return await start_test(bot_id, user_id, random.choice(choices).id)


def _result_for_score(quiz: FunTest, session: TestSession) -> Optional[Tuple[str, TestResult]]:
    matching: List[Tuple[str, TestResult]] = []
    for result_id, result in quiz.results.items():
        if result.min_score is None or result.max_score is None:
            continue
        required = set(result.required_keys or [])
        if result.min_score <= session.score <= result.max_score and required.issubset(session.keys):
            matching.append((result_id, result))
    if matching:
        return matching[0]
    available = [
        (result_id, result)
        for result_id, result in quiz.results.items()
        if result.min_score is not None and result.max_score is not None
        and set(result.required_keys or []).issubset(session.keys)
    ]
    if not available:
        available = list(quiz.results.items())
    if not available:
        return None
    return min(available, key=lambda row: min(abs(session.score - row[1].min_score), abs(session.score - row[1].max_score)))


def _result_panel(key: Tuple[str, str], quiz: FunTest, result_id: str) -> List[Message]:
    SESSIONS.pop(key, None)
    result = quiz.results[result_id]
    content = '\n'.join([
        f'## 🎉 {quiz.name} · {result.title}',
        '',
        result.detail,
        '',
        '> 这是娱乐测试结果，适合转发给朋友对答案。',
    ])
    at, at_msgs = at_panel_head(key[1], not is_private_context())
    return at_msgs + panel(f'{at}{content}', [
        [btn('🎲 再测一个', '趣味测试随机'), btn('换个分类', '趣味测试')],
        [btn('小游戏菜单', '小游戏菜单')],
    ])


async def answer(bot_id: str, user_id: str, raw_answer: str) -> List[Message]:
    key = _session_key(bot_id, user_id)
    session = SESSIONS.get(key)
    if session is None:
        return panel(f'你还没有开始测试，发 `{cmd_text("趣味测试")}` 选一项。', [[btn('趣味测试', '趣味测试')]])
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
    elif len(parts) == 2 and parts[0].lower() == session.token:
        letter = parts[1]
    else:
        return _question_panel(session, quiz)
    option_index = ord(letter) - ord('A') if len(letter) == 1 and 'A' <= letter <= 'H' else -1
    question = _question(quiz, session.current_id)
    if question is None or option_index < 0 or option_index >= len(question.options):
        return _question_panel(session, quiz)
    choice = question.options[option_index]
    session.index += 1
    session.score += choice.points
    session.choices.append(choice.type)
    session.keys.extend(choice.keys or [])
    if quiz.mode == 'type':
        session.scores[choice.type] += 1
        if session.index < len(quiz.questions):
            session.current_id = quiz.questions[session.index].id
            return _question_panel(session, quiz)
        high_score = max(session.scores.values())
        winners = [kind for kind, score in session.scores.items() if score == high_score]
        winner = next(kind for kind in reversed(session.choices) if kind in winners)
        return _result_panel(key, quiz, winner)
    target = choice.next
    if target.startswith('A'):
        result_id = target[1:]
        if result_id in quiz.results:
            return _result_panel(key, quiz, result_id)
        return test_menu(quiz.category)
    if target == 'end':
        selected = _result_for_score(quiz, session)
        if selected is not None:
            return _result_panel(key, quiz, selected[0])
        return test_menu(quiz.category)
    if target:
        session.current_id = target
    elif session.index < len(quiz.questions):
        session.current_id = quiz.questions[session.index].id
    else:
        selected = _result_for_score(quiz, session)
        if selected is not None:
            return _result_panel(key, quiz, selected[0])
        return test_menu(quiz.category)
    return _question_panel(session, quiz)


def quit_test(bot_id: str, user_id: str) -> List[Message]:
    SESSIONS.pop(_session_key(bot_id, user_id), None)
    return panel('已退出这份测试。', [[btn('🎲 再测一个', '趣味测试随机'), btn('回测试菜单', '趣味测试')]])
