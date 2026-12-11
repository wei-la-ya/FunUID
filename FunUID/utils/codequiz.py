"""每日一题（代码输出 / 学科知识选择题）——移植自 Yunzai example/daily-question.js 并扩容。

玩法：从 10 语言 + 8 学科题库随机抽一题 → 预置正确答案与干扰项打乱成 A-D →
玩家发 #答A~#答D 作答，限时（默认 120s）。
**运行时零执行**：所有题目（含 js/python）均为离线烘焙的 preset 答案，
出题路径不编译、不运行任何外部代码；_exec_js/_exec_py 仅作离线核对工具。
渲染 PIL 卡片 + 等宽字体（见 codequiz_card），不依赖 puppeteer。
"""

import sys
import json
import time
import random
import shutil
import asyncio
from typing import Dict, List, Tuple, Optional
from dataclasses import dataclass

from gsuid_core.logger import logger

from ..funuid_config import cfg_int, cfg_bool
from .resource.RESOURCE_PATH import PLUGIN_ROOT

TPL_DIR = PLUGIN_ROOT / "resources" / "codequiz"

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
    image: Optional[bytes] = None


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
    stem_image: Optional[bytes] = None


# 运行时**零执行**：所有语言/学科均为预置答案（离线烘焙核对）。
# _exec_js/_exec_py 仅作为离线 authored/核对工具保留，不在出题路径调用。
EXEC_LANGS: Tuple[str, ...] = ()
LANGS = (
    "js", "python", "rust", "go", "java", "php", "c", "cpp", "csharp", "sql", "latex",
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
    """仅离线 authoring/核对用：真实 node 跑一遍拿输出。运行时不可达（EXEC_LANGS 为空）。"""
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
    """仅离线 authoring/核对用：真实解释器跑一遍拿输出。运行时不可达（EXEC_LANGS 为空）。"""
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


_LATEX_MANIFEST: Optional[Dict[str, str]] = None
_LATEX_IMG_CACHE: Dict[str, bytes] = {}


def latex_manifest() -> Dict[str, str]:
    """id → LaTeX 源码（离线渲染时写入的清单）。"""
    global _LATEX_MANIFEST
    if _LATEX_MANIFEST is None:
        path = TPL_DIR / "latex_img" / "manifest.json"
        try:
            _LATEX_MANIFEST = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _LATEX_MANIFEST = {}
    return _LATEX_MANIFEST


def latex_image(img_id: str) -> Optional[bytes]:
    """读离线渲染好的公式 PNG（bundling，运行时不渲染）。"""
    if img_id in _LATEX_IMG_CACHE:
        return _LATEX_IMG_CACHE[img_id]
    path = TPL_DIR / "latex_img" / f"{img_id}.png"
    try:
        data = path.read_bytes()
    except OSError:
        return None
    _LATEX_IMG_CACHE[img_id] = data
    return data


def _generate_latex(tpl: Dict) -> Optional[Question]:
    """LaTeX 三种考法：看图选源码 / 看源码选图 / 命令知识。"""
    kind = tpl.get("kind", "know")
    man = latex_manifest()
    if kind in ("r2s", "s2r"):
        img_id = tpl.get("img", "")
        tex = man.get(img_id)
        png = latex_image(img_id)
        wrong_ids = [w for w in (tpl.get("wrong_imgs") or []) if w in man and w != img_id]
        if tex is None or png is None or len(wrong_ids) < 3:
            return None
        if kind == "r2s":
            # 题面=渲染图，选项=源码文本
            pairs = [(tex, None, True)] + [(man[w], None, False) for w in wrong_ids[:3]]
            random.shuffle(pairs)
            options = [Option(t, txt, im) for t, (txt, im, _ok) in zip("ABCD", pairs)]
            answer = next(t for t, (_txt, _im, ok) in zip("ABCD", pairs) if ok)
            return Question(
                lang="latex", title="哪段源码排出这张图？", code="", options=options,
                answer=answer, explanation=tpl.get("explanation", ""), mode="preset",
                started_at=time.monotonic(), stem_image=png,
            )
        # s2r：题面=源码，选项=渲染图
        pairs = [(img_id, True)] + [(w, False) for w in wrong_ids[:3]]
        random.shuffle(pairs)
        options = []
        for tag, (wid, _ok) in zip("ABCD", pairs):
            im = latex_image(wid)
            if im is None:
                return None
            options.append(Option(tag, man[wid], im))
        answer = next(t for t, (_w, ok) in zip("ABCD", pairs) if ok)
        return Question(
            lang="latex", title="这段源码渲染成？", code=tex, options=options,
            answer=answer, explanation=tpl.get("explanation", ""), mode="preset",
            started_at=time.monotonic(),
        )
    # know：文字题干 + 命令选项
    if tpl.get("answer") is None:
        return None
    options, answer = _shuffle(str(tpl["answer"]), [str(w) for w in (tpl.get("wrongs") or [])])
    return Question(
        lang="latex", title=tpl.get("title") or "选什么？", code="", options=options,
        answer=answer, explanation=tpl.get("explanation", ""), mode="preset",
        started_at=time.monotonic(), stem=tpl.get("stem", ""),
    )


def _generate(lang: str) -> Optional[Question]:
    """出一题（同步，供工作线程调用）。**全部预置答案**：运行时不执行/编译任何代码。

    题库在离线 authored 时已用真实解释器/编译器逐题核对并烘焙成 preset；
    缺预置答案的模板视为坏模板直接丢弃，绝不降级去运行。
    """
    tpls = load_templates().get(lang) or []
    if not tpls:
        return None
    tpl = random.choice(tpls)
    if lang == "latex":
        return _generate_latex(tpl)
    if tpl.get("answer") is None:
        return None
    vars_ = _gen_vars(tpl.get("vars") or {})
    code = render_template(tpl.get("code", ""), vars_)
    stem = render_template(tpl.get("stem", ""), vars_)
    result = str(tpl["answer"])
    wrongs = [render_template(w, vars_) for w in (tpl.get("wrongs") or [])]
    options, answer = _shuffle(result, wrongs)
    return Question(
        lang=lang,
        title=tpl.get("title") or ("输出什么？" if code else "选什么？"),
        code=code,
        options=options,
        answer=answer,
        explanation=render_template(tpl.get("explanation", ""), vars_),
        mode="preset",
        started_at=time.monotonic(),
        stem=stem,
    )


async def generate(lang: str) -> Optional[Question]:
    """出一题：读题库 / 渲染 / latex 读取都是同步重活，整体放工作线程不卡循环。"""
    return await asyncio.to_thread(_generate, lang)


async def start(bot_id: str, user_id: str) -> Tuple[Optional[bytes], List]:
    """出一题；返回 (卡片图, 消息列表)。消息艾特出题人。"""
    from .msg import btn, tip, panel, at_head, cmd_text, at_panel_head
    from .adapter import is_rich, is_private_context
    from .codequiz_card import render_question

    at, at_msgs = at_panel_head(user_id, not is_private_context())
    if not cfg_bool("dailyquiz_enable"):
        return None, at_msgs + tip(f"{at}每日一题未开启。", [[btn("娱乐菜单", "娱乐菜单")]])
    bank = await asyncio.to_thread(load_templates)
    langs = [lg for lg in LANGS if bank.get(lg)]
    if not langs:
        return None, at_msgs + tip(f"{at}题库加载失败，稍后再试。", [[btn("娱乐菜单", "娱乐菜单")]])
    q = await generate(random.choice(langs))
    if q is None:
        return None, at_msgs + tip(f"{at}题库加载失败，稍后再试。", [[btn("娱乐菜单", "娱乐菜单")]])
    if len(ROUNDS) > _ROUNDS_MAX:
        for key in [k for k, v in ROUNDS.items() if time.monotonic() - v.started_at > _timeout_seconds()]:
            ROUNDS.pop(key, None)
    ROUNDS[(bot_id, user_id)] = q
    try:
        img = await asyncio.to_thread(render_question, q, _timeout_seconds())
    except Exception as exc:  # noqa: BLE001 - 渲染失败别留下「没看到题却能答」的局
        ROUNDS.pop((bot_id, user_id), None)
        logger.warning(f"[FunUID] 每日一题题卡渲染失败: {exc}")
        return None, at_msgs + tip(f"{at}题卡渲染失败，稍后再试。", [[btn("再来一题", "再来一题")]])
    # 选项按钮不加 owner：多题并发时桥接按钮权限会被后一条消息覆盖，
    # 先出题的人反而点不了自己的按钮；作答按作答者会话路由，只能答自己的题
    msgs = panel(
        f"发 `{cmd_text('答A')}` / `{cmd_text('答B')}` / `{cmd_text('答C')}` / `{cmd_text('答D')}`"
        f" 选择答案（限时 {_timeout_seconds()} 秒）。",
        [
            [btn("A", "答A"), btn("B", "答B"), btn("C", "答C"), btn("D", "答D")],
            [btn("再来一题", "再来一题")],
        ],
    )
    head = [] if is_private_context() else at_head(user_id, is_rich(bot_id))
    return img, head + msgs


async def answer(bot_id: str, user_id: str, letter: str) -> Tuple[Optional[bytes], List]:
    """判答；返回 (结果卡片图, 消息列表)。消息艾特作答人。"""
    from .msg import btn, tip, panel, at_head, cmd_text, at_panel_head
    from .adapter import is_rich, is_private_context
    from .codequiz_card import render_result

    at, at_msgs = at_panel_head(user_id, not is_private_context())
    q = ROUNDS.get((bot_id, user_id))
    if q is None:
        return None, at_msgs + tip(
            f"{at}未找到你的答题记录，发 `{cmd_text('每日一题')}` 开一题。",
            [[btn("每日一题", "每日一题")]],
        )
    if time.monotonic() - q.started_at > _timeout_seconds():
        ROUNDS.pop((bot_id, user_id), None)
        return None, at_msgs + tip(
            f"{at}⏰ 答题超时（{_timeout_seconds()} 秒），发 `{cmd_text('每日一题')}` 重来。",
            [[btn("每日一题", "每日一题")]],
        )
    ROUNDS.pop((bot_id, user_id), None)
    correct = letter.upper() == q.answer
    img = await asyncio.to_thread(render_result, q, letter.upper(), correct)
    head = "✅ 回答正确！" if correct else f"❌ 回答错误！正确答案是 **{q.answer}**"
    msgs = panel(f"{head}\n\n📖 解析见卡片。", [[btn("再来一题", "再来一题")]])
    head = [] if is_private_context() else at_head(user_id, is_rich(bot_id))
    return img, head + msgs
