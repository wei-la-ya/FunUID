"""今天吃什么（移植自 shiomon/chi-plugin 的题库）。

题库：370 道菜 / 10 个分类，随插件附带在 ``resources/food``：

- ``index.json``       分类 + 每道菜的摘要（名字/分类/难度/热量/时间/简介）
- ``dishes/<分类>/<菜>.json``  详细菜谱（材料 / 步骤 / 小贴士）

原插件的成菜图有 80+ MB，这里只移植文字，图片不随插件走。
"""

import re
import json
import random
import asyncio
from typing import Dict, List, Optional
from pathlib import Path

from gsuid_core.models import Message

from ..utils.msg import btn, tip, panel, cmd_text, with_image
from ..utils.list_card import grid_card, section_card
from ..utils.recipe_card import recipe_card

RES_DIR = Path(__file__).resolve().parents[2] / "resources"
FOOD_DIR = RES_DIR / "food"
_INDEX: Optional[Dict] = None


async def _index() -> Dict:
    global _INDEX
    if _INDEX is None:
        path = FOOD_DIR / "index.json"
        if not path.exists():
            return {"categories": [], "dishes": []}
        raw = await asyncio.to_thread(path.read_text, encoding="utf-8")
        try:
            parsed = json.loads(raw)
        except ValueError:
            parsed = None
        _INDEX = parsed if isinstance(parsed, dict) else {"categories": [], "dishes": []}
    return _INDEX


_LINK_RE = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_BRACKET_RE = re.compile(r"[（(][^）)]{6,}[）)]")
_SPACE_RE = re.compile(r"[ \t\u3000]+")
# 题库里有「预计需要 1.大约 5 小时」这种被改坏的句子，把那个孤零零的编号去掉
_BROKEN_NUM_RE = re.compile(r"\d+\.\s*(?=大约|约)")
# 步骤组标题自带「1. 」编号，卡片会再编号一次，先剥掉避免「1. 1. 食材准备」
_STEP_HEAD_NUM_RE = re.compile(r"^\d+\s*[\.、．]\s*")
# 贴士里混的 mermaid 流程图源码 / 参考区标题 / 空 section 标题
_MERMAID_RE = re.compile(r"^(graph|flowchart|sequenceDiagram|classDiagram)\b")
_MERMAID_NODE_RE = re.compile(r"^[A-Za-z]\s*[\[\(\{]")
_REF_HEAD_RE = re.compile(r"^(参考资料|参考[:：]|参考来自|做法参考|一些参考|米饭的做法参考)")
_LABEL_ONLY_RE = re.compile(r"^.{1,12}[:：]$")
_TIP_EMPTY_HEADS = {
    "备注说明", "流程图解", "成品", "技术总结", "营养成分", "其他变化",
    "参考资料", "一些参考图片", "参考",
}


def _tip_junk(text: str) -> bool:
    """题库贴士混进的 mermaid 源码 / 参考区标题 / 空 heading，不该印进卡片。"""
    s = str(text or "").strip()
    if not s:
        return True
    if _MERMAID_RE.match(s) or "-->" in s or _MERMAID_NODE_RE.match(s):
        return True
    if _REF_HEAD_RE.match(s) or _LABEL_ONLY_RE.match(s) or s in _TIP_EMPTY_HEADS:
        return True
    return False


def _clean(text: str, limit: int = 0, keep_brackets: bool = False) -> str:
    """把题库里的 markdown 杂质清掉，让它在图里正常显示。

    题库是社区维护的，正文里混着这些东西：
    - ``[如何选择牛排](https://zhuanlan.zhihu.com/p/xxx)`` 这种外链
    - ``（有条件的推荐铸铁平底锅）`` 这种长括号注释
    - ``预计需要 1.大约 5 小时`` 这种被改坏的数字
    - 全角空格缩进、多余换行

    不清洗的话，图里会直接印出方括号和网址（第一版就是这样）。

    ``keep_brackets=True`` 用于**材料列表**：括号里常是关键说明
    （如「五花肉（肥瘦相间最好）」），删掉会让人买错食材；
    步骤 / 简介 / 贴士仍按默认清洗。
    """
    raw = _LINK_RE.sub(r"\1", str(text or ""))
    if not keep_brackets:
        raw = _BRACKET_RE.sub("", raw)
    raw = _SPACE_RE.sub(" ", raw.replace("\n", " ").replace("\r", " "))
    raw = _BROKEN_NUM_RE.sub("", raw)
    raw = raw.strip(" 。；、")
    if limit and len(raw) > limit:
        raw = f"{raw[:limit]}…"
    return raw


def _diff_text(level: object) -> str:
    value = level if isinstance(level, (int, float)) else 1
    stars = max(1, min(5, int(value)))
    return "★" * stars + "☆" * (5 - stars)


async def category_names() -> List[str]:
    """全部分类名（命令层用来判断「这是分类还是菜名」）。"""
    data = await _index()
    return [str(item.get("name", "")) for item in data.get("categories", []) if item.get("name")]


async def categories() -> List[Message]:
    """列出分类（**出图**）：一格一个分类，格子角标是菜品数量。"""
    data = await _index()
    cats = data.get("categories", [])
    cells = [
        (None, str(item.get("count", "")), str(item.get("name", "")), "点我抽一道")
        for item in cats
    ]
    image = await grid_card(
        "菜谱分类",
        f"共 {len(cats)} 类 · {len(data.get('dishes') or [])} 道菜",
        cells,
        note=f"每格：菜品数 · 分类名 —— 点分类按钮抽一道，或发 `{cmd_text('吃什么 肉菜')}`",
    )

    buttons = [
        btn(f"{item['name']}", f"吃什么 {item['name']}") for item in cats
    ]
    row_size = max(1, (len(buttons) + 4) // 5)
    rows = [
        buttons[index : index + row_size]
        for index in range(0, len(buttons), row_size)
    ]
    content = f"## 🍽️ 菜谱分类\n\n点下面的分类抽一道，或直接发 `{cmd_text('吃什么')}` 随机。"
    if image is None:
        return panel(content, rows[:5])
    return with_image(image, panel(content, rows[:5]))


async def _dish_detail(entry: Dict) -> Dict:
    """读单道菜的详细 json（读不到就返回空 dict）。"""
    dish_id = str(entry.get("id", ""))
    if not dish_id:
        return {}
    path = FOOD_DIR / "dishes" / f"{dish_id}.json"
    if not path.exists():
        return {}
    raw = await asyncio.to_thread(path.read_text, encoding="utf-8")
    try:
        return json.loads(raw)
    except ValueError:
        return {}


def _ingredients_text(detail: Dict, limit: int = 8) -> str:
    items = detail.get("ingredients") or []
    if not isinstance(items, list):
        return ""
    picked = [str(item) for item in items[:limit]]
    return "、".join(picked)


def _steps_text(detail: Dict, max_items: int = 12) -> List[str]:
    """把 steps 里的**所有**条目按顺序铺开。

    题库结构是 ``steps = [{title, items: [{text, sub}]}, ...]``，
    很多菜只有一个大步骤、里面塞十几条 —— 只取 ``items[0]`` 就变成"做法只有一步"。
    """
    steps = detail.get("steps") or []
    if not isinstance(steps, list):
        return []

    total = 0
    for step in steps:
        if not isinstance(step, dict):
            continue
        items = step.get("items") or []
        if isinstance(items, list):
            total += sum(1 for item in items if item)
        else:
            total += 1

    lines: List[str] = []
    index = 0
    for step in steps:
        if not isinstance(step, dict):
            continue
        title = str(step.get("title") or "").strip()
        if title:
            lines.append(f"▍{title}")
        items = step.get("items") or []
        if not isinstance(items, list):
            items = [items]
        for item in items:
            if isinstance(item, dict):
                text = str(item.get("text") or "").strip()
                sub = bool(item.get("sub"))
            else:
                text = str(item).strip()
                sub = False
            if not text:
                continue
            index += 1
            indent = "　　" if sub else ""
            lines.append(f"{index}. {indent}{text}")
            if index >= max_items:
                if total > index:
                    lines.append(f"…（共 {total} 步，其余省略）")
                return lines
    return lines


def _field(entry: Dict, key: str, default: str = "?") -> str:
    """取字段并兜底：题库里有 ``"time": null`` 这种空值，直接 str 会印出 ``None``。"""
    value = entry.get(key)
    if value is None or value == "":
        return default
    return str(value)


def _meta_line(entry: Dict) -> str:
    """``分类｜难度★★★｜299 千卡｜40 分钟``。"""
    return (
        f"> {_field(entry, 'categoryName', '')}｜难度 {_diff_text(entry.get('difficulty'))}"
        f"｜{_field(entry, 'calories')} 千卡｜{_field(entry, 'time')}"
    )


def _card_payload(entry: Dict, detail: Dict) -> tuple:
    """把菜谱整理成 ``recipe_card`` 要的五段：标题 / 元信息 / 材料 / 步骤 / 贴士。

    ``#吃什么``（随机）和 ``#吃什么 红烧肉``（按名查）都走这里，保证两处排版一致。
    """
    step_texts: List[str] = []
    # 步骤**一条不漏**：菜谱的价值就在这些细节上，截断等于教人做废
    for line in _steps_text(detail, max_items=60):
        if line.startswith("▍"):
            # 组标题作不编号的小节头；剥掉自带编号，避免和卡片编号叠成「1. 1.」
            title = _STEP_HEAD_NUM_RE.sub("", _clean(line.lstrip("▍")))
            step_texts.append(f"▍{title}")
            continue
        step_texts.append(_clean(line.split(". ", 1)[-1]))

    tips = [
        cleaned
        for item in (detail.get("tips") or [])
        for cleaned in (_clean(item),)
        if cleaned and not _tip_junk(cleaned)
    ]
    # 材料也全列：少写一样就会有人漏买；括号里的说明（肥瘦相间最好）必须保留
    ingredients = [
        _clean(part, keep_brackets=True)
        for part in _ingredients_text(detail, limit=60).split("、")
        if _clean(part, keep_brackets=True)
    ]
    name = str(entry.get("name", "这道菜"))
    return (
        f"🍽️ {name}",
        _meta_line(entry).lstrip("> "),
        ingredients,
        step_texts,
        tips,
    )


def _pick_detail_entries(detail: Dict) -> Dict:
    return detail


def _desc_quote(entry: Dict) -> List[str]:
    """简介用**引用块**放在正文（图里不重复，正文里完整给出）。"""
    desc = _clean(entry.get("desc") or "")
    if not desc:
        return []
    return [f"> {desc}", ""]


async def random_dish(category: str = "") -> List[Message]:
    """随机一道菜；``category`` 是中文分类名（空=全部分类）。**出图**。"""
    data = await _index()
    dishes = data.get("dishes") or []
    if not dishes:
        return tip(
            "菜谱库为空，检查 resources/food/index.json。",
            [[btn("娱乐菜单", "娱乐菜单"), btn("回首页", "首页")]],
        )

    pool = dishes
    if category:
        pool = [item for item in dishes if item.get("categoryName") == category]
        if not pool:
            names = "、".join(item["name"] for item in data.get("categories", []))
            return tip(f"没有「{category}」这个分类。可选：{names}", [[btn("吃什么", "吃什么"), btn("回首页", "首页")]])

    entry = random.choice(pool)
    detail = await _dish_detail(entry)
    title, meta, ingredients, steps, tips = _card_payload(entry, detail)

    image = await recipe_card(title, meta, ingredients, steps, tips)

    # 正文：简介走引用块（完整、不截断），其余内容都在图里，不再重复
    caption = "\n".join(
        [
            f"## {title}",
            "",
            *_desc_quote(entry),
            "> 材料、做法、小贴士都在上面那张图里，可以直接存下来。",
        ]
    )
    return with_image(
        image,
        panel(
            caption,
            [
                [btn("换一道", "吃什么"), btn("分类", "吃什么 分类")],
                [btn("看全部菜名", "吃什么 全部"), btn("回首页", "首页")],
            ],
        ),
    )


async def all_names() -> List[Message]:
    """菜名一览（**出图**）：按分类分段，每段一行摘要；菜太多，靠 `吃什么 <菜名>` 查具体。"""
    data = await _index()
    dishes = data.get("dishes") or []
    grouped: Dict[str, List[str]] = {}
    for item in dishes:
        grouped.setdefault(str(item.get("categoryName") or "其他"), []).append(
            str(item.get("name") or "")
        )

    sections = []
    for name, items in grouped.items():
        preview = "、".join(items[:8])
        if len(items) > 8:
            preview = f"{preview} …（共 {len(items)} 道）"
        sections.append(
            (
                f"{name}（{len(items)}）",
                ["菜名", ""],
                [520, 120],
                ["left", "right"],
                [[None, [preview, ""]]],
            )
        )

    image = await section_card(
        "菜名一览", f"共 {len(dishes)} 道 · {len(grouped)} 类", sections
    )
    content = (
        "## 📖 菜名一览\n\n"
        "发 `吃什么 <菜名>` 可以直接查这道菜的做法（**出图**）。"
    )
    buttons = [[btn("随机一道", "吃什么"), btn("分类", "吃什么 分类")]]
    if image is None:
        return panel(content, buttons)
    return with_image(image, panel(content, buttons))


async def by_name(keyword: str) -> List[Message]:
    """按菜名查做法（模糊匹配）。"""
    data = await _index()
    keyword = keyword.strip()
    matched = [item for item in data.get("dishes") or [] if keyword and keyword in str(item.get("name", ""))]
    if not matched:
        return tip(
            f"没找到「{keyword}」这道菜，发 `吃什么 全部` 看看菜名。",
            [[btn("吃什么", "吃什么"), btn("回首页", "首页")]],
        )

    entry = matched[0]
    detail = await _dish_detail(entry)
    str(entry.get("name", keyword))

    # 做法正文化成图片：步骤铺开、材料/小贴士一起排版
    title, meta, ingredients, step_texts, tips = _card_payload(entry, detail)
    image = await recipe_card(title, meta, ingredients, step_texts, tips)

    caption = "\n".join(
        [
            f"## {title}",
            "",
            *_desc_quote(entry),
            "> 材料、做法、小贴士都在上面那张图里，可以直接存下来。",
        ]
    )
    return with_image(
        image,
        panel(
            caption,
            [[btn("换一道", "吃什么"), btn("分类", "吃什么 分类")]],
        ),
    )
