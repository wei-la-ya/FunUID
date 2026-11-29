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

from ..utils.msg import btn, panel, text_msg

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


def _steps_text(detail: Dict, limit: int = 5) -> List[str]:
    steps = detail.get("steps") or []
    if not isinstance(steps, list):
        return []
    lines: List[str] = []
    for index, step in enumerate(steps[:limit], start=1):
        if not isinstance(step, dict):
            continue
        title = str(step.get("title") or f"步骤 {index}")
        items = step.get("items") or []
        first = ""
        if isinstance(items, list) and items:
            first_item = items[0]
            if isinstance(first_item, dict):
                first = str(first_item.get("text") or "")
            else:
                first = str(first_item)
        lines.append(f"{index}. **{title}**" + (f"：{first}" if first else ""))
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
        return [text_msg("菜谱库为空，检查 resources/food/index.json。")]

    pool = dishes
    if category:
        pool = [item for item in dishes if item.get("categoryName") == category]
        if not pool:
            names = "、".join(item["name"] for item in data.get("categories", []))
            return [text_msg(f"没有「{category}」这个分类。可选：{names}")]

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
        return [text_msg(f"没找到「{keyword}」这道菜，发 `吃什么 全部` 看看菜名。")]

    entry = matched[0]
    detail = await _dish_detail(entry)
    lines = [
        f"## 🍽️ {entry.get('name', keyword)}",
        "",
        _meta_line(entry),
        "",
        str(entry.get("desc") or "")[:200],
    ]
    ingredients = _ingredients_text(detail, limit=12)
    if ingredients:
        lines.extend(["", f"**材料**：{ingredients}"])
    steps = _steps_text(detail, limit=8)
    if steps:
        lines.extend(["", "**做法**", *steps])
    return panel("\n".join(lines), [[btn("换一道", "吃什么"), btn("分类", "吃什么 分类")]])
