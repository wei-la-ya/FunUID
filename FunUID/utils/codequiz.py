"""每日一题（代码输出选择题）——移植自 Yunzai example/daily-question.js。

玩法：JS/Python 模板 + 随机变量池渲染代码 → 沙箱执行得正确输出 →
与干扰项打乱成 A-D 四选项 → 玩家发 #答A~#答D 作答，限时（默认 120s）。
渲染改 PIL 深色卡片 + 等宽字体（见 codequiz_card），不再依赖 puppeteer。
"""

import sys
import json
import time
import random
import shutil
import asyncio
from typing import Dict, List, Tuple, Optional
from pathlib import Path
from dataclasses import dataclass

from gsuid_core.logger import logger

from ..funuid_config import cfg_int, cfg_bool

TPL_DIR = Path(__file__).resolve().parents[1] / "resources" / "codequiz"

# 符号池（模板 vars type="emoji"）：必须同时落在代码等宽字体与正文 MiSans 的
# 字形覆盖内——真 emoji 两套字体都没有，会渲染成一堆方格（.notdef）
EMOJIS = ["★", "☆", "◆", "◇", "○", "●", "△", "▲", "▽", "▼", "←", "→", "↑", "↓", "∞", "≈", "±", "Ω"]
NAMES = ["Lydia", "Alice", "Bob", "Charlie", "Diana", "Eve", "Frank", "Grace", "Henry", "Ivy", "Jack", "Kate", "Leo"]
ANIMALS = ["cat", "dog", "bird", "fish", "fox", "wolf", "bear", "lion", "duck", "frog", "ant", "bee"]
VAR_CHARS = "abcdefghjkmnpqrstuvwxyz"

_TPL_CACHE: Optional[Dict[str, List[Dict]]] = None

# JS 沙箱 wrapper：code 经 stdin JSON 传入，vm 限时 1s，console.log 模拟浏览器格式
_JS_WRAPPER = r"""
const vm = require('vm');
let input = '';
process.stdin.on('data', d => input += d);
process.stdin.on('end', () => {
  const code = JSON.parse(input).code;
  const outputs = [];
  const fmt = (val) => {
    if (val === undefined) return 'undefined';
    if (val === null) return 'null';
    if (typeof val === 'string') return val;
    if (typeof val === 'number') {
      if (Number.isNaN(val)) return 'NaN';
      if (!Number.isFinite(val)) return val > 0 ? 'Infinity' : '-Infinity';
      return String(val);
    }
    if (typeof val === 'boolean' || typeof val === 'bigint') return String(val);
    if (Array.isArray(val)) {
      const items = [];
      for (let i = 0; i < val.length; i++) items.push(i in val ? fmt(val[i]) : '<empty>');
      return items.join(', ');
    }
    try { return String(val); } catch (e) { return '[object Object]'; }
  };
  const ctx = vm.createContext({ console: { log: (...a) => outputs.push(a.map(fmt).join(' ')) } });
  try {
    vm.runInContext(code, ctx, { timeout: 1000 });
    process.stdout.write(outputs.join('\n'));
  } catch (e) {
    process.stdout.write('Error: ' + e.message);
  }
});
"""


@dataclass
class Option:
    tag: str
    text: str


@dataclass
class Question:
    lang: str
    title: str
    code: str
    options: List[Option]
    answer: str
    explanation: str
    mode: str = "exec"
    started_at: float = 0.0
    stem: str = ""


# 运行时**只**沙箱执行 JS(node vm) 与 Python(-I)；其余语言与学科一律预置答案，
# 不在 bot 进程里编译/运行任何外部代码（安全边界，见 generate）
EXEC_LANGS = ("js", "python")
LANGS = (
    "js", "python", "rust", "go", "java", "php", "c", "cpp", "csharp", "sql",
    "chinese", "math", "advmath", "english", "history", "biology", "chemistry", "physics",
)


# (bot_id, user_id) -> 当前题；与原作同粒度（跨群按人）
ROUNDS: Dict[Tuple[str, str], Question] = {}
_ROUNDS_MAX = 500


def _timeout_seconds() -> int:
    return max(10, cfg_int("dailyquiz_timeout") or 120)


def load_templates() -> Dict[str, List[Dict]]:
    global _TPL_CACHE
    if _TPL_CACHE is not None:
        return _TPL_CACHE
    cache: Dict[str, List[Dict]] = {}
    for lang in LANGS:
        merged: List[Dict] = []
        for name in (f"{lang}-templates.json", f"extra-{lang}.json"):
            path = TPL_DIR / name
            if not path.exists():
                continue  # 新增语言/学科只有 extra 文件，缺主文件属正常
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                logger.warning(f"[FunUID] 每日一题模板加载失败 {name}: {exc}")
                raw = []
            if isinstance(raw, list):
                merged.extend(raw)
        cache[lang] = merged
    _TPL_CACHE = cache
    return cache


def _rand_var() -> str:
    return random.choice(VAR_CHARS) + random.choice(VAR_CHARS)


def _gen_var(defn: Dict, existing: Dict) -> object:
    kind = defn.get("type")
    if kind == "var":
        return _rand_var()
    if kind == "int":
        return random.randint(defn.get("min", 1), defn.get("max", 100))
    if kind == "bool":
        return random.choice([True, False])
    if kind == "literal":
        if "value" in defn:
            return defn["value"]
        return random.choice(defn.get("pool") or [""])
    pool = {"emoji": EMOJIS, "name": NAMES, "str": defn.get("pool") or ANIMALS}.get(kind)
    if not pool:
        return ""
    excluded = [existing[k] for k in defn.get("exclude", []) if k in existing]
    filtered = [v for v in pool if v not in excluded]
    return random.choice(filtered or pool)


def _gen_vars(vars_def: Dict) -> Dict:
    vars_: Dict = {}
    for key, defn in (vars_def or {}).items():
        vars_[key] = _gen_var(defn if isinstance(defn, dict) else {}, vars_)
    return vars_


def render_template(tpl: str, vars_: Dict) -> str:
    if not tpl:
        return ""
    import re

    return re.sub(r"\$\{(\w+)\}", lambda m: str(vars_[m.group(1)]) if m.group(1) in vars_ else m.group(0), tpl)


async def _exec_js(code: str) -> str:
    node = shutil.which("node")
    if node is None:
        return "Error"
    proc = await asyncio.create_subprocess_exec(
        node,
        "-e",
        _JS_WRAPPER,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        out, _ = await asyncio.wait_for(proc.communicate(json.dumps({"code": code}).encode()), timeout=8)
    except asyncio.TimeoutError:
        proc.kill()
        return "Error"
    return out.decode("utf-8", "replace")


async def _exec_py(code: str) -> str:
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        "-I",
        "-c",
        code,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=8)
    except asyncio.TimeoutError:
        proc.kill()
        return "Error"
    return out.decode("utf-8", "replace").strip()


def _shuffle(correct: str, wrongs: List[str]) -> Tuple[List[Option], str]:
    # 模板干扰项可能误写正确答案或彼此重复：先剔除，不足再用通用输出补齐，
    # 保证四选项文本互不相同（否则同文选项选哪个都判错，不公平）
    seen = {correct}
    pool: List[str] = []
    for w in wrongs:
        if w not in seen:
            seen.add(w)
            pool.append(w)
    for filler in ("Error", "None", "undefined", "0", "1", "True", "False", "[]", "{}", ""):
        if len(pool) >= 3:
            break
        if filler not in seen:
            seen.add(filler)
            pool.append(filler)
    all_opts = [(correct, True)] + [(w, False) for w in pool[:3]]
    random.shuffle(all_opts)
    options = [Option(tag, text) for tag, (text, _) in zip("ABCD", all_opts)]
    answer = next(tag for tag, (_, ok) in zip("ABCD", all_opts) if ok)
    return options, answer


async def generate(lang: str) -> Optional[Question]:
    tpls = load_templates().get(lang) or []
    if not tpls:
        return None
    tpl = random.choice(tpls)
    vars_ = _gen_vars(tpl.get("vars") or {})
    code = render_template(tpl.get("code", ""), vars_)
    stem = render_template(tpl.get("stem", ""), vars_)
    if tpl.get("mode") == "preset" or lang not in EXEC_LANGS:
        # 预置答案：编译型语言/数据库/学科题不在运行时执行任何代码。
        # 非沙箱语言若模板没给预置答案，直接视为坏模板丢弃，绝不降级去执行。
        if lang not in EXEC_LANGS and tpl.get("answer") is None:
            return None
        result = str(tpl.get("answer", ""))
    else:
        result = await (_exec_js(code) if lang == "js" else _exec_py(code))
        for _ in range(3):
            if result != "Error":
                break
            # 裸 "Error" 是超时/缺 node 的哨兵（不是代码真实输出）：重跑，
            # 避免把哨兵当正确答案发出去（玩家重答时对不上）
            result = await (_exec_js(code) if lang == "js" else _exec_py(code))
    wrongs = [render_template(w, vars_) for w in (tpl.get("wrongs") or [])]
    options, answer = _shuffle(result, wrongs)
    return Question(
        lang=lang,
        title=tpl.get("title") or ("输出什么？" if code else "选什么？"),
        code=code,
        options=options,
        answer=answer,
        explanation=render_template(tpl.get("explanation", ""), vars_),
        mode="preset" if (tpl.get("mode") == "preset" or lang not in EXEC_LANGS) else "exec",
        started_at=time.monotonic(),
        stem=stem,
    )


async def start(bot_id: str, user_id: str) -> Tuple[Optional[bytes], List]:
    """出一题；返回 (卡片图, 消息列表)。消息艾特出题人。"""
    from .msg import btn, tip, panel, at_head
    from .adapter import is_rich, is_private_context
    from .codequiz_card import render_question

    if not cfg_bool("dailyquiz_enable"):
        return None, tip("每日一题未开启。", [[btn("娱乐菜单", "娱乐菜单")]])
    bank = load_templates()
    langs = [lg for lg in LANGS if bank.get(lg)]
    if not shutil.which("node"):
        langs = [lg for lg in langs if lg != "js"]
    if not langs:
        return None, tip("题库加载失败，稍后再试。", [[btn("娱乐菜单", "娱乐菜单")]])
    q = await generate(random.choice(langs))
    if q is None:
        return None, tip("题库加载失败，稍后再试。", [[btn("娱乐菜单", "娱乐菜单")]])
    if len(ROUNDS) > _ROUNDS_MAX:
        for key in [k for k, v in ROUNDS.items() if time.monotonic() - v.started_at > _timeout_seconds()]:
            ROUNDS.pop(key, None)
    ROUNDS[(bot_id, user_id)] = q
    try:
        img = await asyncio.to_thread(render_question, q, _timeout_seconds())
    except Exception as exc:  # noqa: BLE001 - 渲染失败别留下「没看到题却能答」的局
        ROUNDS.pop((bot_id, user_id), None)
        logger.warning(f"[FunUID] 每日一题题卡渲染失败: {exc}")
        return None, tip("题卡渲染失败，稍后再试。", [[btn("再来一题", "再来一题")]])
    # 选项按钮不加 owner：多题并发时桥接按钮权限会被后一条消息覆盖，
    # 先出题的人反而点不了自己的按钮；作答按作答者会话路由，只能答自己的题
    msgs = panel(
        f"发 `#答A` / `#答B` / `#答C` / `#答D` 选择答案（限时 {_timeout_seconds()} 秒）。",
        [
            [btn("A", "答A"), btn("B", "答B"), btn("C", "答C"), btn("D", "答D")],
            [btn("再来一题", "再来一题")],
        ],
    )
    head = [] if is_private_context() else at_head(user_id, is_rich(bot_id))
    return img, head + msgs


async def answer(bot_id: str, user_id: str, letter: str) -> Tuple[Optional[bytes], List]:
    """判答；返回 (结果卡片图, 消息列表)。消息艾特作答人。"""
    from .msg import btn, tip, panel, at_head
    from .adapter import is_rich, is_private_context
    from .codequiz_card import render_result

    q = ROUNDS.get((bot_id, user_id))
    if q is None:
        return None, tip("未找到你的答题记录，发 `#每日一题` 开一题。", [[btn("每日一题", "每日一题")]])
    if time.monotonic() - q.started_at > _timeout_seconds():
        ROUNDS.pop((bot_id, user_id), None)
        return None, tip(
            f"⏰ 答题超时（{_timeout_seconds()} 秒），发 `#每日一题` 重来。",
            [[btn("每日一题", "每日一题")]],
        )
    ROUNDS.pop((bot_id, user_id), None)
    correct = letter.upper() == q.answer
    img = await asyncio.to_thread(render_result, q, letter.upper(), correct)
    head = "✅ 回答正确！" if correct else f"❌ 回答错误！正确答案是 **{q.answer}**"
    msgs = panel(f"{head}\n\n📖 解析见卡片。", [[btn("再来一题", "再来一题")]])
    head = [] if is_private_context() else at_head(user_id, is_rich(bot_id))
    return img, head + msgs
