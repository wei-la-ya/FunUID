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

RES_DIR = Path(__file__).resolve().parents[2] / 'resources'
FOOD_DIR = RES_DIR / 'food'
_INDEX: Optional[Dict] = None
async def _index() -> Dict:
    global _INDEX
    if _INDEX is None:
        path = FOOD_DIR / 'index.json'
        if not path.exists():
            return {'categories': [], 'dishes': []}
        raw = await asyncio.to_thread(path.read_text, encoding='utf-8')
        try:
            parsed = json.loads(raw)
        except ValueError:
            parsed = None
        _INDEX = parsed if isinstance(parsed, dict) else {'categories': [], 'dishes': []}
    return _INDEX
_LINK_RE = re.compile('!?\\[([^\\]]*)\\]\\([^)]*\\)')
_BRACKET_RE = re.compile('[（(][^）)]{6,}[）)]')
_SPACE_RE = re.compile('[ \\t\\u3000]+')
_BROKEN_NUM_RE = re.compile('\\d+\\.\\s*(?=大约|约)')
_STEP_HEAD_NUM_RE = re.compile('^\\d+\\s*[\\.、．]\\s*')
_MERMAID_RE = re.compile('^(graph|flowchart|sequenceDiagram|classDiagram)\\b')
_MERMAID_NODE_RE = re.compile('^[A-Za-z]\\s*[\\[\\(\\{]')
_REF_HEAD_RE = re.compile('^(参考资料|参考[:：]|参考来自|做法参考|一些参考|米饭的做法参考)')
_LABEL_ONLY_RE = re.compile('^.{1,12}[:：]$')
_TIP_EMPTY_HEADS = {'备注说明', '流程图解', '成品', '技术总结', '营养成分', '其他变化', '参考资料', '一些参考图片',
    '参考'}
def _tip_junk(text: str) -> bool:
    s = str(text or '').strip()
    if not s:
        return True
    if _MERMAID_RE.match(s) or '-->' in s or _MERMAID_NODE_RE.match(s):
        return True
    if _REF_HEAD_RE.match(s) or _LABEL_ONLY_RE.match(s) or s in _TIP_EMPTY_HEADS:
        return True
    return False
def _clean(text: str, limit: int=0, keep_brackets: bool=False) -> str:
    raw = _LINK_RE.sub('\\1', str(text or ''))
    if not keep_brackets:
        raw = _BRACKET_RE.sub('', raw)
    raw = _SPACE_RE.sub(' ', raw.replace('\n', ' ').replace('\r', ' '))
    raw = _BROKEN_NUM_RE.sub('', raw)
    raw = raw.strip(' 。；、')
    if limit and len(raw) > limit:
        raw = f'{raw[:limit]}…'
    return raw
def _diff_text(level: object) -> str:
    value = level if isinstance(level, (int, float)) else 1
    stars = max(1, min(5, int(value)))
    return '★' * stars + '☆' * (5 - stars)
async def category_names() -> List[str]:
    data = await _index()
    return [str(item.get('name', '')) for item in data.get('categories', []) if item.get('name')]
async def categories() -> List[Message]:
    data = await _index()
    cats = data.get('categories', [])
    cells = [(None, str(item.get('count', '')), str(item.get('name', '')), '点我抽一道') for item in cats]
    image = await grid_card('菜谱分类', f"共 {len(cats)} 类 · {len(data.get('dishes') or [])} 道菜", cells, note=
        f"每格：菜品数 · 分类名 —— 点分类按钮抽一道，或发 `{cmd_text('吃什么 肉菜')}`")
    buttons = [btn(f"{item['name']}", f"吃什么 {item['name']}") for item in cats]
    row_size = max(1, (len(buttons) + 4) // 5)
    rows = [buttons[index:index + row_size] for index in range(0, len(buttons), row_size)]
    content = f"## 🍽️ 菜谱分类\n\n点下面的分类抽一道，或直接发 `{cmd_text('吃什么')}` 随机。"
    if image is None:
        return panel(content, rows[:5])
    return with_image(image, panel(content, rows[:5]))
async def _dish_detail(entry: Dict) -> Dict:
    dish_id = str(entry.get('id', ''))
    if not dish_id:
        return {}
    path = FOOD_DIR / 'dishes' / f'{dish_id}.json'
    if not path.exists():
        return {}
    raw = await asyncio.to_thread(path.read_text, encoding='utf-8')
    try:
        return json.loads(raw)
    except ValueError:
        return {}
def _ingredients_text(detail: Dict, limit: int=8) -> str:
    items = detail.get('ingredients') or []
    if not isinstance(items, list):
        return ''
    picked = [str(item) for item in items[:limit]]
    return '、'.join(picked)
def _steps_text(detail: Dict, max_items: int=12) -> List[str]:
    steps = detail.get('steps') or []
    if not isinstance(steps, list):
        return []
    total = 0
    for step in steps:
        if not isinstance(step, dict):
            continue
        items = step.get('items') or []
        if isinstance(items, list):
            total += sum((1 for item in items if item))
        else:
            total += 1
    lines: List[str] = []
    index = 0
    for step in steps:
        if not isinstance(step, dict):
            continue
        title = str(step.get('title') or '').strip()
        if title:
            lines.append(f'▍{title}')
        items = step.get('items') or []
        if not isinstance(items, list):
            items = [items]
        for item in items:
            if isinstance(item, dict):
                text = str(item.get('text') or '').strip()
                sub = bool(item.get('sub'))
            else:
                text = str(item).strip()
                sub = False
            if not text:
                continue
            index += 1
            indent = '\u3000\u3000' if sub else ''
            lines.append(f'{index}. {indent}{text}')
            if index >= max_items:
                if total > index:
                    lines.append(f'…（共 {total} 步，其余省略）')
                return lines
    return lines
def _field(entry: Dict, key: str, default: str='?') -> str:
    value = entry.get(key)
    if value is None or value == '':
        return default
    return str(value)
def _meta_line(entry: Dict) -> str:
    return (f"> {_field(entry, 'categoryName', '')}｜难度 {_diff_text(entry.get('difficulty'))}｜"
        f"{_field(entry, 'calories')} 千卡｜{_field(entry, 'time')}")
def _card_payload(entry: Dict, detail: Dict) -> tuple:
    step_texts: List[str] = []
    for line in _steps_text(detail, max_items=60):
        if line.startswith('▍'):
            title = _STEP_HEAD_NUM_RE.sub('', _clean(line.lstrip('▍')))
            step_texts.append(f'▍{title}')
            continue
        step_texts.append(_clean(line.split('. ', 1)[-1]))
    tips = [cleaned for item in detail.get('tips') or [] for cleaned in (_clean(item),) if cleaned and (not _tip_junk(
        cleaned))]
    ingredients = [_clean(part, keep_brackets=True) for part in _ingredients_text(detail, limit=60).split('、') if
        _clean(part, keep_brackets=True)]
    name = str(entry.get('name', '这道菜'))
    return (f'🍽️ {name}', _meta_line(entry).lstrip('> '), ingredients, step_texts, tips)
def _pick_detail_entries(detail: Dict) -> Dict:
    return detail
def _desc_quote(entry: Dict) -> List[str]:
    desc = _clean(entry.get('desc') or '')
    if not desc:
        return []
    return [f'> {desc}', '']
async def random_dish(category: str='') -> List[Message]:
    data = await _index()
    dishes = data.get('dishes') or []
    if not dishes:
        return tip('菜谱库为空，检查 resources/food/index.json。', [[btn('娱乐菜单', '娱乐菜单'), btn('回首页', '首页')]
            ])
    pool = dishes
    if category:
        pool = [item for item in dishes if item.get('categoryName') == category]
        if not pool:
            names = '、'.join((item['name'] for item in data.get('categories', [])))
            return tip(f'没有「{category}」这个分类。可选：{names}', [[btn('吃什么', '吃什么'), btn('回首页', '首页')]])
    entry = random.choice(pool)
    detail = await _dish_detail(entry)
    title, meta, ingredients, steps, tips = _card_payload(entry, detail)
    image = await recipe_card(title, meta, ingredients, steps, tips)
    caption = '\n'.join([f'## {title}', '', *_desc_quote(entry),
        '> 材料、做法、小贴士都在上面那张图里，可以直接存下来。'])
    return with_image(image, panel(caption, [[btn('换一道', '吃什么'), btn('分类', '吃什么 分类')], [btn('看全部菜名',
        '吃什么 全部'), btn('回首页', '首页')]]))
async def all_names() -> List[Message]:
    data = await _index()
    dishes = data.get('dishes') or []
    grouped: Dict[str, List[str]] = {}
    for item in dishes:
        grouped.setdefault(str(item.get('categoryName') or '其他'), []).append(str(item.get('name') or ''))
    sections = []
    for name, items in grouped.items():
        preview = '、'.join(items[:8])
        if len(items) > 8:
            preview = f'{preview} …（共 {len(items)} 道）'
        sections.append((f'{name}（{len(items)}）', ['菜名', ''], [520, 120], ['left', 'right'], [[None, [preview, '']]]
            ))
    image = await section_card('菜名一览', f'共 {len(dishes)} 道 · {len(grouped)} 类', sections)
    content = f'## 📖 菜名一览\n\n发 `{cmd_text("吃什么 <菜名>")}` 可以直接查这道菜的做法（**出图**）。'
    buttons = [[btn('随机一道', '吃什么'), btn('分类', '吃什么 分类')]]
    if image is None:
        return panel(content, buttons)
    return with_image(image, panel(content, buttons))
async def by_name(keyword: str) -> List[Message]:
    data = await _index()
    keyword = keyword.strip()
    matched = [item for item in data.get('dishes') or [] if keyword and keyword in str(item.get('name', ''))]
    if not matched:
        return tip(f'没找到「{keyword}」这道菜，发 `{cmd_text("吃什么 全部")}` 看看菜名。', [[btn('吃什么', '吃什么'), btn('回首页',
            '首页')]])
    entry = matched[0]
    detail = await _dish_detail(entry)
    str(entry.get('name', keyword))
    title, meta, ingredients, step_texts, tips = _card_payload(entry, detail)
    image = await recipe_card(title, meta, ingredients, step_texts, tips)
    caption = '\n'.join([f'## {title}', '', *_desc_quote(entry),
        '> 材料、做法、小贴士都在上面那张图里，可以直接存下来。'])
    return with_image(image, panel(caption, [[btn('换一道', '吃什么'), btn('分类', '吃什么 分类')]]))
