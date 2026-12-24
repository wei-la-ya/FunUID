import sys
import json
import time
import random
import shutil
import asyncio
from typing import Dict, List, Tuple, Optional
from dataclasses import dataclass

from gsuid_core.logger import logger

from .playstat import track
from ..funuid_config import cfg_int, cfg_bool
from .resource.RESOURCE_PATH import PLUGIN_ROOT

TPL_DIR = PLUGIN_ROOT / 'resources' / 'codequiz'
EMOJIS = ['★', '☆', '◆', '◇', '○', '●', '△', '▲', '▽', '▼', '←', '→', '↑', '↓', '∞', '≈', '±', 'Ω']
NAMES = ['Lydia', 'Alice', 'Bob', 'Charlie', 'Diana', 'Eve', 'Frank', 'Grace', 'Henry', 'Ivy', 'Jack', 'Kate', 'Leo']
ANIMALS = ['cat', 'dog', 'bird', 'fish', 'fox', 'wolf', 'bear', 'lion', 'duck', 'frog', 'ant', 'bee']
VAR_CHARS = 'abcdefghjkmnpqrstuvwxyz'
_TPL_CACHE: Optional[Dict[str, List[Dict]]] = None
_JS_WRAPPER = ("\nconst vm = require('vm');\nlet input = '';\nprocess.stdin.on('data', d => input += d);\nproc"
    "ess.stdin.on('end', () => {\n  const code = JSON.parse(input).code;\n  const outputs = [];\n  "
    "const fmt = (val) => {\n    if (val === undefined) return 'undefined';\n    if (val === null) "
    "return 'null';\n    if (typeof val === 'string') return val;\n    if (typeof val === 'number')"
    " {\n      if (Number.isNaN(val)) return 'NaN';\n      if (!Number.isFinite(val)) return val > "
    "0 ? 'Infinity' : '-Infinity';\n      return String(val);\n    }\n    if (typeof val === 'boole"
    "an' || typeof val === 'bigint') return String(val);\n    if (Array.isArray(val)) {\n      cons"
    't items = [];\n      for (let i = 0; i < val.length; i++) items.push(i in val ? fmt(val[i]) : '
    "'<empty>');\n      return items.join(', ');\n    }\n    try { return String(val); } catch (e) "
    "{ return '[object Object]'; }\n  };\n  const ctx = vm.createContext({ console: { log: (...a) ="
    "> outputs.push(a.map(fmt).join(' ')) } });\n  try {\n    vm.runInContext(code, ctx, { timeout:"
    " 1000 });\n    process.stdout.write(outputs.join('\\n'));\n  } catch (e) {\n    process.stdout"
    ".write('Error: ' + e.message);\n  }\n});\n")

@dataclass
class Option:
    tag: str
    text: str
    image: Optional[bytes] = None

@dataclass
class Question:
    lang: str
    title: str
    code: str
    options: List[Option]
    answer: str
    explanation: str
    mode: str = 'exec'
    started_at: float = 0.0
    stem: str = ''
    stem_image: Optional[bytes] = None
    formula: bool = False
    level: str = ''
    rid: int = 0
EXEC_LANGS: Tuple[str, ...] = ()
LANGS = ('js', 'python', 'rust', 'go', 'java', 'php', 'c', 'cpp', 'csharp', 'sql', 'latex', 'chinese', 'math',
    'advmath', 'english', 'history', 'biology', 'chemistry', 'physics')
FORMULA_LANGS = ('math', 'advmath', 'physics', 'chemistry')
FORMULA_LABEL = {'math': '数学', 'advmath': '高数', 'physics': '物理', 'chemistry': '化学'}
ROUNDS: Dict[Tuple[str, str], Question] = {}
_ROUNDS_MAX = 500
def _timeout_seconds() -> int:
    return max(10, cfg_int('dailyquiz_timeout') or 120)
def load_templates() -> Dict[str, List[Dict]]:
    global _TPL_CACHE
    if _TPL_CACHE is not None:
        return _TPL_CACHE
    cache: Dict[str, List[Dict]] = {}
    for lang in LANGS:
        merged: List[Dict] = []
        for name in (f'{lang}-templates.json', f'extra-{lang}.json'):
            path = TPL_DIR / name
            if not path.exists():
                continue
            try:
                raw = json.loads(path.read_text(encoding='utf-8'))
            except (OSError, ValueError) as exc:
                logger.warning(f'[FunUID] 每日一题模板加载失败 {name}: {exc}')
                raw = []
            if isinstance(raw, list):
                merged.extend(raw)
        cache[lang] = merged
    _TPL_CACHE = cache
    return cache
def _rand_var() -> str:
    return random.choice(VAR_CHARS) + random.choice(VAR_CHARS)
def _gen_var(defn: Dict, existing: Dict) -> object:
    kind = defn.get('type')
    if kind == 'var':
        return _rand_var()
    if kind == 'int':
        return random.randint(defn.get('min', 1), defn.get('max', 100))
    if kind == 'bool':
        return random.choice([True, False])
    if kind == 'literal':
        if 'value' in defn:
            return defn['value']
        return random.choice(defn.get('pool') or [''])
    pool = {'emoji': EMOJIS, 'name': NAMES, 'str': defn.get('pool') or ANIMALS}.get(kind)
    if not pool:
        return ''
    excluded = [existing[k] for k in defn.get('exclude', []) if k in existing]
    filtered = [v for v in pool if v not in excluded]
    return random.choice(filtered or pool)
def _gen_vars(vars_def: Dict) -> Dict:
    vars_: Dict = {}
    for key, defn in (vars_def or {}).items():
        vars_[key] = _gen_var(defn if isinstance(defn, dict) else {}, vars_)
    return vars_
def render_template(tpl: str, vars_: Dict) -> str:
    if not tpl:
        return ''
    import re
    return re.sub('\\$\\{(\\w+)\\}', lambda m: str(vars_[m.group(1)]) if m.group(1) in vars_ else m.group(0), tpl)
async def _exec_js(code: str) -> str:
    node = shutil.which('node')
    if node is None:
        return 'Error'
    proc = await asyncio.create_subprocess_exec(node, '-e', _JS_WRAPPER, stdin=asyncio.subprocess.PIPE, stdout=asyncio
        .subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(json.dumps({'code': code}).encode()), timeout=8)
    except asyncio.TimeoutError:
        proc.kill()
        return 'Error'
    return out.decode('utf-8', 'replace')
async def _exec_py(code: str) -> str:
    proc = await asyncio.create_subprocess_exec(sys.executable, '-I', '-c', code, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=8)
    except asyncio.TimeoutError:
        proc.kill()
        return 'Error'
    return out.decode('utf-8', 'replace').strip()
def _shuffle(correct: str, wrongs: List[str]) -> Tuple[List[Option], str]:
    seen = {correct}
    pool: List[str] = []
    for w in wrongs:
        if w not in seen:
            seen.add(w)
            pool.append(w)
    for filler in ('Error', 'None', 'undefined', '0', '1', 'True', 'False', '[]', '{}', ''):
        if len(pool) >= 3:
            break
        if filler not in seen:
            seen.add(filler)
            pool.append(filler)
    all_opts = [(correct, True)] + [(w, False) for w in pool[:3]]
    random.shuffle(all_opts)
    options = [Option(tag, text) for tag, (text, _) in zip('ABCD', all_opts)]
    answer = next((tag for tag, (_, ok) in zip('ABCD', all_opts) if ok))
    return (options, answer)
_LATEX_MANIFEST: Optional[Dict[str, str]] = None
_LATEX_IMG_CACHE: Dict[str, bytes] = {}
def latex_manifest() -> Dict[str, str]:
    global _LATEX_MANIFEST
    if _LATEX_MANIFEST is None:
        path = TPL_DIR / 'latex_img' / 'manifest.json'
        try:
            _LATEX_MANIFEST = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            _LATEX_MANIFEST = {}
    return _LATEX_MANIFEST
def latex_image(img_id: str) -> Optional[bytes]:
    if img_id in _LATEX_IMG_CACHE:
        return _LATEX_IMG_CACHE[img_id]
    path = TPL_DIR / 'latex_img' / f'{img_id}.png'
    try:
        data = path.read_bytes()
    except OSError:
        return None
    _LATEX_IMG_CACHE[img_id] = data
    return data
def _generate_latex(tpl: Dict) -> Optional[Question]:
    kind = tpl.get('kind', 'know')
    man = latex_manifest()
    if kind in ('r2s', 's2r'):
        img_id = tpl.get('img', '')
        tex = man.get(img_id)
        png = latex_image(img_id)
        wrong_ids = [w for w in tpl.get('wrong_imgs') or [] if w in man and w != img_id]
        if tex is None or png is None or len(wrong_ids) < 3:
            return None
        if kind == 'r2s':
            pairs = [(tex, None, True)] + [(man[w], None, False) for w in wrong_ids[:3]]
            random.shuffle(pairs)
            options = [Option(t, txt, im) for t, (txt, im, _ok) in zip('ABCD', pairs)]
            answer = next((t for t, (_txt, _im, ok) in zip('ABCD', pairs) if ok))
            return Question(lang='latex', title='哪段源码排出这张图？', code='', options=options, answer=answer,
                explanation=tpl.get('explanation', ''), mode='preset', started_at=time.monotonic(), stem_image=png)
        pairs = [(img_id, True)] + [(w, False) for w in wrong_ids[:3]]
        random.shuffle(pairs)
        options = []
        for tag, (wid, _ok) in zip('ABCD', pairs):
            im = latex_image(wid)
            if im is None:
                return None
            options.append(Option(tag, man[wid], im))
        answer = next((t for t, (_w, ok) in zip('ABCD', pairs) if ok))
        return Question(lang='latex', title='这段源码渲染成？', code=tex, options=options, answer=answer, explanation=
            tpl.get('explanation', ''), mode='preset', started_at=time.monotonic())
    if tpl.get('answer') is None:
        return None
    options, answer = _shuffle(str(tpl['answer']), [str(w) for w in tpl.get('wrongs') or []])
    return Question(lang='latex', title=tpl.get('title') or '选什么？', code='', options=options, answer=answer,
        explanation=tpl.get('explanation', ''), mode='preset', started_at=time.monotonic(), stem=tpl.get('stem', ''))
def _generate(lang: str) -> Optional[Question]:
    tpls = load_templates().get(lang) or []
    if not tpls:
        return None
    tpl = random.choice(tpls)
    if lang == 'latex':
        return _generate_latex(tpl)
    if tpl.get('answer') is None:
        return None
    vars_ = _gen_vars(tpl.get('vars') or {})
    code = render_template(tpl.get('code', ''), vars_)
    stem = render_template(tpl.get('stem', ''), vars_)
    result = str(tpl['answer'])
    wrongs = [render_template(w, vars_) for w in tpl.get('wrongs') or []]
    options, answer = _shuffle(result, wrongs)
    return Question(lang=lang, title=tpl.get('title') or ('输出什么？' if code else '选什么？'), code=code, options=
        options, answer=answer, explanation=render_template(tpl.get('explanation', ''), vars_), mode='preset',
        started_at=time.monotonic(), stem=stem)
async def generate(lang: str) -> Optional[Question]:
    return await asyncio.to_thread(_generate, lang)
_FORMULA_CACHE: Optional[Dict[str, List[Dict]]] = None
def load_formula_templates() -> Dict[str, List[Dict]]:
    global _FORMULA_CACHE
    if _FORMULA_CACHE is not None:
        return _FORMULA_CACHE
    cache: Dict[str, List[Dict]] = {}
    for lang in FORMULA_LANGS:
        path = TPL_DIR / f'formula-{lang}.json'
        merged: List[Dict] = []
        if path.exists():
            try:
                raw = json.loads(path.read_text(encoding='utf-8'))
            except (OSError, ValueError) as exc:
                logger.warning(f'[FunUID] 公式题题库加载失败 {path.name}: {exc}')
                raw = []
            if isinstance(raw, list):
                merged = raw
        cache[lang] = merged
    _FORMULA_CACHE = cache
    return cache
def _formula_easy_rate() -> float:
    return min(100, max(0, cfg_int('dailyquiz_formula_easy_rate'))) / 100
def _pick_formula_tpl(tpls: List[Dict], easy_rate: float) -> Dict:
    easy = [t for t in tpls if t.get('level') == 'easy']
    hard = [t for t in tpls if t.get('level') != 'easy']
    pool = tpls
    if easy and hard:
        pool = easy if random.random() < easy_rate else hard
    return random.choice(pool)
def _generate_formula(lang: str, easy_rate: Optional[float]=None) -> Optional[Question]:
    tpls = load_formula_templates().get(lang) or []
    if not tpls:
        return None
    tpl = _pick_formula_tpl(tpls, _formula_easy_rate() if easy_rate is None else easy_rate)
    if tpl.get('answer') is None:
        return None
    options, answer = _shuffle(str(tpl['answer']), [str(w) for w in tpl.get('wrongs') or []])
    return Question(lang=lang, title=tpl.get('title') or '选出正确的答案', code='', options=options, answer=answer,
        explanation=tpl.get('explanation', ''), mode='preset', started_at=time.monotonic(),
        stem=tpl.get('stem', ''), formula=True, level=str(tpl.get('level') or ''))
async def generate_formula() -> Optional[Question]:
    bank = await asyncio.to_thread(load_formula_templates)
    langs = [lg for lg in FORMULA_LANGS if bank.get(lg)]
    if not langs:
        return None
    return await asyncio.to_thread(_generate_formula, random.choice(langs))
def _formula_lines(q: Question, user_ans: str='', correct: bool=False) -> List[str]:
    lines: List[str] = []
    for opt in q.options:
        line = f'**{opt.tag}.** {opt.text}'
        if user_ans:
            if opt.tag == q.answer:
                line += ' ✅'
            elif opt.tag == user_ans and (not correct):
                line += ' ❌'
        lines.append(line)
    return lines
async def start(bot_id: str, user_id: str) -> Tuple[Optional[bytes], List]:
    from .msg import btn, tip, panel, at_head, cmd_text, at_panel_head
    from .adapter import is_rich, is_private_context
    from .codequiz_card import render_question
    at, at_msgs = at_panel_head(user_id, not is_private_context())
    if not cfg_bool('dailyquiz_enable'):
        return (None, at_msgs + tip(f'{at}每日一题未开启。', [[btn('娱乐菜单', '娱乐菜单')]]))
    bank = await asyncio.to_thread(load_templates)
    langs = [lg for lg in LANGS if bank.get(lg)]
    if not langs:
        return (None, at_msgs + tip(f'{at}题库加载失败，稍后再试。', [[btn('娱乐菜单', '娱乐菜单')]]))
    q = await generate(random.choice(langs))
    if q is None:
        return (None, at_msgs + tip(f'{at}题库加载失败，稍后再试。', [[btn('娱乐菜单', '娱乐菜单')]]))
    if len(ROUNDS) > _ROUNDS_MAX:
        for key in [k for k, v in ROUNDS.items() if time.monotonic() - v.started_at > _timeout_seconds()]:
            ROUNDS.pop(key, None)
    q.rid = random.SystemRandom().randrange(10**8, 10**9)
    ROUNDS[bot_id, user_id] = q
    try:
        img = await asyncio.to_thread(render_question, q, _timeout_seconds())
    except Exception as exc:
        ROUNDS.pop((bot_id, user_id), None)
        logger.warning(f'[FunUID] 每日一题题卡渲染失败: {exc}')
        return (None, at_msgs + tip(f'{at}题卡渲染失败，稍后再试。', [[btn('再来一题', '再来一题')]]))
    msgs = panel(f"发 `{cmd_text('答A')}` / `{cmd_text('答B')}` / `{cmd_text('答C')}` / `{cmd_text('答D')}"
        f"` 选择答案（限时 {_timeout_seconds()} 秒）。", [[btn('A', f'答A {q.rid}'), btn('B', f'答B {q.rid}'), btn(
        'C', f'答C {q.rid}'), btn('D', f'答D {q.rid}')], [btn('再来一题', '再来一题')]])
    head = [] if is_private_context() else at_head(user_id, is_rich(bot_id))
    await track('每日一题', bot_id)
    return (img, head + msgs)
async def start_formula(bot_id: str, user_id: str) -> Tuple[Optional[bytes], List]:
    from .msg import btn, tip, panel, cmd_text, at_panel_head
    from .adapter import is_rich, is_private_context
    at, at_msgs = at_panel_head(user_id, not is_private_context())
    if not cfg_bool('dailyquiz_enable'):
        return (None, at_msgs + tip(f'{at}每日一题未开启。', [[btn('娱乐菜单', '娱乐菜单')]]))
    if not is_rich(bot_id):
        msg = f"{at}公式题用 QQ 的 LaTeX 渲染公式，当前适配器不支持；发 `{cmd_text('每日一题')}` 可做图片题卡。"
        return (None, at_msgs + tip(msg, [[btn('每日一题', '每日一题')]]))
    q = await generate_formula()
    if q is None:
        return (None, at_msgs + tip(f'{at}公式题题库加载失败，稍后再试。', [[btn('娱乐菜单', '娱乐菜单')]]))
    if len(ROUNDS) > _ROUNDS_MAX:
        for key in [k for k, v in ROUNDS.items() if time.monotonic() - v.started_at > _timeout_seconds()]:
            ROUNDS.pop(key, None)
    q.rid = random.SystemRandom().randrange(10**8, 10**9)
    ROUNDS[bot_id, user_id] = q
    hint = (f"发 `{cmd_text('答A')}` / `{cmd_text('答B')}` / `{cmd_text('答C')}` / `{cmd_text('答D')}`"
        f" 选择答案（限时 {_timeout_seconds()} 秒）。")
    label = f'📐 每日一题 · {FORMULA_LABEL.get(q.lang, q.lang)}'
    title = f'**{label}**' if at else f'## {label}'
    options_text = '\n\n'.join(_formula_lines(q))
    content = '\n'.join([title, '', q.stem, '', options_text, '', hint])
    rows = [[btn('A', f'答A {q.rid}'), btn('B', f'答B {q.rid}'), btn('C', f'答C {q.rid}'), btn('D', f'答D {q.rid}')],
        [btn('换一道', '每日一题公式'), btn('普通题', '每日一题')]]
    msgs = panel(f'{at}{content}', rows)
    await track('每日一题公式', bot_id)
    return (None, at_msgs + msgs)
async def answer(bot_id: str, user_id: str, letter: str, rid: Optional[int]=None) -> Tuple[Optional[bytes], List]:
    from .msg import btn, tip, panel, at_head, cmd_text, at_panel_head
    from .adapter import is_rich, is_private_context
    from .codequiz_card import render_result
    at, at_msgs = at_panel_head(user_id, not is_private_context())
    q = ROUNDS.get((bot_id, user_id))
    if q is None:
        msg = f"{at}未找到你的答题记录，发 `{cmd_text('每日一题')}` 或 `{cmd_text('每日一题公式')}` 开一题。"
        return (None, at_msgs + tip(msg, [[btn('每日一题', '每日一题'), btn('每日一题公式', '每日一题公式')]]))
    if rid is not None and q.rid != rid:
        msg = f'{at}这张题卡已经翻篇啦，请回答最新的一题。'
        return (None, at_msgs + tip(msg, [[btn('每日一题', '每日一题'), btn('每日一题公式', '每日一题公式')]]))
    if time.monotonic() - q.started_at > _timeout_seconds():
        ROUNDS.pop((bot_id, user_id), None)
        if q.formula:
            msg = f"{at}⏰ 答题超时（{_timeout_seconds()} 秒），发 `{cmd_text('每日一题公式')}` 重来。"
            return (None, at_msgs + tip(msg, [[btn('每日一题公式', '每日一题公式')]]))
        return (None, at_msgs + tip(f"{at}⏰ 答题超时（{_timeout_seconds()} 秒），发 `{cmd_text('每日一题')}` 重来。", [
            [btn('每日一题', '每日一题')]]))
    ROUNDS.pop((bot_id, user_id), None)
    correct = letter.upper() == q.answer
    if q.formula:
        verdict = '✅ 回答正确！' if correct else '❌ 回答错误！'
        lines = [f'**{verdict}**' if at else f'## {verdict}', '']
        if not correct:
            lines += [f'> 正确答案：**{q.answer}**', '']
        lines += ['\n\n'.join(_formula_lines(q, letter.upper(), correct))]
        if q.explanation.strip():
            lines += ['', f'> 解析：{q.explanation}']
        msgs = panel(f'{at}' + '\n'.join(lines), [[btn('再出一道', '每日一题公式'), btn('普通题', '每日一题')], [
            btn('娱乐菜单', '娱乐菜单')]])
        return (None, at_msgs + msgs)
    img = await asyncio.to_thread(render_result, q, letter.upper(), correct)
    head = '✅ 回答正确！' if correct else f'❌ 回答错误！正确答案是 **{q.answer}**'
    msgs = panel(f'{head}\n\n📖 解析见卡片。', [[btn('再来一题', '再来一题')]])
    head = [] if is_private_context() else at_head(user_id, is_rich(bot_id))
    return (img, head + msgs)
