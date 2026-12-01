"""今天吃什么（移植自 shiomon/chi-plugin 的题库）。

题库：370 道菜 / 10 个分类，随插件附带在 ``resources/food``：

- ``index.json``       分类 + 每道菜的摘要（名字/分类/难度/热量/时间/简介）
- ``dishes/<分类>/<菜>.json``  详细菜谱（材料 / 步骤 / 小贴士）

原插件的成菜图有 80+ MB，这里只移植文字，图片不随插件走。
"""

import json
import random
import asyncio
from typing import Dict, List, Optional
from pathlib import Path

from gsuid_core.models import Message

from ..utils.msg import tip, btn, panel, text_msg, with_image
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
        _INDEX = json.loads(raw)
    return _INDEX


def _diff_text(level: object) -> str:
    stars = max(1, min(5, int(level or 1)))
    return "★" * stars + "☆" * (5 - stars)


async def categories() -> List[Message]:
    """列出分类。"""
    data = await _index()
    category_buttons = [
        btn(f"{item['name']}（{item['count']}）", f"吃什么 {item['name']}")
        for item in data.get("categories", [])
    ]
    # 分类按钮最多五行，超出则把多个分类并入同一行。
    row_size = max(1, (len(category_buttons) + 4) // 5)
    rows = [
        category_buttons[index : index + row_size]
        for index in range(0, len(category_buttons), row_size)
    ]
    content = "\n".join(
        [
            "## 🍽️ 菜谱分类",
            "",
            "点下面的分类抽一道，或直接发 `#吃什么` 随机。",
        ]
    )
    return panel(content, rows[:5] + rows[5:] if rows else [])


async def _dish_detail(entry: Dict) -> Dict:
    """读单道菜的详细 json（读不到就返回空 dict）。"""
    dish_id = str(entry.get("id", ""))
    if not dish_id:
        return {}
    path = FOOD_DIR / "dishes" / f"{dish_id}.json"
    if not path.exists():
        return {}
    raw = await asyncio.to_thread(path.read_text, encoding="utf-8")
    return json.loads(raw)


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


async def random_dish(category: str = "") -> List[Message]:
    """随机一道菜；``category`` 是中文分类名（空=全部分类）。"""
    data = await _index()
    dishes = data.get("dishes") or []
    if not dishes:
        return tip("菜谱库为空，检查 resources/food/index.json。", [[btn("娱乐菜单", "娱乐菜单"), btn("回首页", "首页")]])

    pool = dishes
    if category:
        pool = [item for item in dishes if item.get("categoryName") == category]
        if not pool:
            names = "、".join(item["name"] for item in data.get("categories", []))
            return tip(f"没有「{category}」这个分类。可选：{names}", [[btn("吃什么", "吃什么"), btn("回首页", "首页")]])

    entry = random.choice(pool)
    detail = await _dish_detail(entry)

    lines = [
        f"## 🍽️ {entry.get('name', '这道菜')}",
        "",
        _meta_line(entry),
        "",
        str(entry.get("desc") or "")[:180],
    ]

    ingredients = _ingredients_text(detail)
    if ingredients:
        lines.extend(["", f"**材料**：{ingredients}"])

    steps = _steps_text(detail)
    if steps:
        lines.extend(["", "**做法**", *steps])

    lines.extend(["", "> 菜谱来自 chi-plugin 题库（370 道）。"])

    return panel(
        "\n".join(lines),
        [
            [btn("换一道", "吃什么"), btn("分类", "吃什么 分类")],
            [btn("按分类抽", "吃什么 肉菜"), btn("看全部菜名", "吃什么 全部")],
        ],
    )


async def all_names() -> List[Message]:
    """列出全部菜名（按分类分组，太多所以只给前 200 个）。"""
    data = await _index()
    dishes = data.get("dishes") or []
    grouped: Dict[str, List[str]] = {}
    for item in dishes[:200]:
        grouped.setdefault(str(item.get("categoryName") or "其他"), []).append(str(item.get("name") or ""))

    lines = ["## 📖 菜名一览（前 200 道）", ""]
    for name, items in grouped.items():
        lines.append(f"**{name}**：{'、'.join(items)}")
        lines.append("")
    lines.append("发 `吃什么 <菜名>` 可以直接查这道菜的做法。")
    return panel("\n".join(lines), [[btn("随机一道", "吃什么")]])


async def by_name(keyword: str) -> List[Message]:
    """按菜名查做法（模糊匹配）。"""
    data = await _index()
    keyword = keyword.strip()
    matched = [item for item in data.get("dishes") or [] if keyword and keyword in str(item.get("name", ""))]
    if not matched:
        return tip(f"没找到「{keyword}」这道菜，发 `吃什么 全部` 看看菜名。", [[btn("吃什么", "吃什么"), btn("回首页", "首页")]])

    entry = matched[0]
    detail = await _dish_detail(entry)
    name = str(entry.get("name", keyword))

    # 做法正文化成图片：步骤铺开、材料/小贴士一起排版
    step_texts: List[str] = []
    for line in _steps_text(detail, max_items=16):
        if line.startswith("▍"):
            step_texts.append(line.lstrip("▍").strip())
            continue
        step_texts.append(line.split(". ", 1)[-1])
    tips = [
        str(item)
        for item in (detail.get("tips") or [])
        if str(item).strip() not in ("参考", "参考:")
    ][:2]
    ingredients = [
        part.strip()
        for part in _ingredients_text(detail, limit=12).split("、")
        if part.strip()
    ]

    image = await recipe_card(
        f"🍽️ {name}", _meta_line(entry).lstrip("> "), ingredients, step_texts, tips
    )

    lines = [
        f"## 🍽️ {name}",
        "",
        _meta_line(entry),
        "",
        str(entry.get("desc") or "")[:200],
    ]
    return with_image(
        image,
        panel(
            "\n".join(lines),
            [[btn("换一道", "吃什么"), btn("分类", "吃什么 分类")]],
        ),
    )
