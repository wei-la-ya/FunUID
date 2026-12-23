import re
from typing import List, Tuple, Iterator, Optional, Sequence
from contextlib import contextmanager
from contextvars import ContextVar

from gsuid_core.models import Message
from gsuid_core.message_models import Button

RICH_BOT_IDS: Tuple[str, ...] = ('qqgroup', 'qqguild', 'qqchannel', 'qqbot')
def button_only_tip() -> str:
    from .msg import cmd_text
    return f"⚠️ 这个玩法要靠点按钮进行，当前适配器没有按钮引导（或按钮环境未开启）。发 {cmd_text('娱乐菜单')} 看玩法目录。"
_CURRENT_BOT_ID: ContextVar[str] = ContextVar('funuid_bot_id', default='')
_CURRENT_WS_BOT_ID: ContextVar[str] = ContextVar('funuid_ws_bot_id', default='')
_CURRENT_PRIVATE: ContextVar[bool] = ContextVar('funuid_private', default=False)
_CURRENT_PM: ContextVar[int] = ContextVar('funuid_pm', default=6)
def set_current_bot_id(bot_id: str) -> None:
    _CURRENT_BOT_ID.set(str(bot_id or ''))
def current_bot_id() -> str:
    return _CURRENT_BOT_ID.get()
def current_ws_bot_id() -> str:
    return _CURRENT_WS_BOT_ID.get()
def set_current_private(flag: bool) -> None:
    _CURRENT_PRIVATE.set(bool(flag))
def set_current_pm(pm: int) -> None:
    _CURRENT_PM.set(int(pm))
def current_pm() -> int:
    return _CURRENT_PM.get()
def is_private_context() -> bool:
    return bool(_CURRENT_PRIVATE.get())
def is_rich(bot_id: Optional[str]=None) -> bool:
    target = str(bot_id) if bot_id is not None else current_bot_id()
    if not target:
        return True
    if target == 'onebot' or current_ws_bot_id() in ('OneBot', 'onebot'):
        return False
    try:
        from ..funuid_config import cfg_list
        configured = cfg_list('rich_bot_ids')
    except Exception:
        configured = []
    return target in (configured or RICH_BOT_IDS)
def is_qqbot_uid() -> bool:
    return current_ws_bot_id() == 'QQBotUID'
def can_buttons(bot_id: Optional[str]=None) -> bool:
    if not is_rich(bot_id):
        return False
    target = str(bot_id) if bot_id is not None else current_bot_id()
    try:
        from ..funuid_config import cfg_list
        no_btn = cfg_list('no_button_bot_ids')
    except Exception:
        no_btn = []
    if target in no_btn:
        return False
    if is_qqbot_uid():
        try:
            from gsuid_core.utils.plugins_config.gs_config import bm_config
            selected = bm_config.get_config('SendButtonsPlatform').data
        except Exception:
            return False
        return isinstance(selected, list) and target in selected
    return True
@contextmanager
def adapter_context(bot_id: str, private: bool, pm: Optional[int]=None, ws_bot_id: Optional[str]=None) -> Iterator[None]:
    token_id = _CURRENT_BOT_ID.set(str(bot_id or ''))
    token_ws = _CURRENT_WS_BOT_ID.set(str(ws_bot_id)) if ws_bot_id is not None else None
    token_private = _CURRENT_PRIVATE.set(bool(private))
    token_pm = _CURRENT_PM.set(int(pm)) if pm is not None else None
    try:
        yield
    finally:
        _CURRENT_BOT_ID.reset(token_id)
        if token_ws is not None:
            _CURRENT_WS_BOT_ID.reset(token_ws)
        _CURRENT_PRIVATE.reset(token_private)
        if token_pm is not None:
            _CURRENT_PM.reset(token_pm)
_SEP_ROW = re.compile('^\\s*\\|?\\s*:?-{2,}')
def md_to_plain(text: str) -> str:
    out: List[str] = []
    lines = text.splitlines()
    index = 0
    while index < len(lines):
        line = lines[index]
        if line.lstrip().startswith('|'):
            block = []
            while index < len(lines) and lines[index].lstrip().startswith('|'):
                block.append(lines[index])
                index += 1
            header: List[str] = []
            for row in block:
                if _SEP_ROW.match(row):
                    continue
                cells = [c.strip() for c in row.strip().strip('|').split('|')]
                if not header:
                    header = cells
                    continue
                two_col = len(header) == 2
                pairs = []
                for pos, cell in enumerate(cells):
                    cell = re.sub('\\*\\*(.+?)\\*\\*', '\\1', cell)
                    if not cell:
                        continue
                    key = header[pos] if pos < len(header) else ''
                    if two_col:
                        pairs.append(cell)
                    else:
                        pairs.append(f'{key}：{cell}' if key else cell)
                if pairs:
                    out.append('- ' + ('：' if two_col else '\u3000').join(pairs))
            out.append('')
            continue
        stripped = line.strip()
        if re.fullmatch('\\*{3,}|-{3,}|_{3,}', stripped):
            out.append('————————')
        elif stripped.startswith('#'):
            title = stripped.lstrip('#').strip()
            out.append(f'【{title}】' if title else '')
        elif stripped.startswith('>'):
            quote = stripped.lstrip('>').strip()
            if quote:
                out.append(f'· {quote}')
        else:
            out.append(line)
        index += 1
    joined = '\n'.join(out)
    from urllib.parse import unquote
    joined = re.sub('<qqbot-cmd-input[^>]*?show="([^"]*)"[^>]*?/>', lambda m: unquote(m.group(1)), joined)
    joined = re.sub('<qqbot-at-(user[^>]*|everyone)\\s*/>', '', joined)
    joined = re.sub('<@!?[0-9A-Za-z]+>', '', joined)
    joined = re.sub('\\[([^\\]]*)\\]\\(mqqapi://[^)]*\\)', '\\1', joined)
    joined = re.sub('!\\[(.*?)\\]\\((.*?)\\)', '\\1 \\2', joined)
    joined = re.sub('\\[(.*?)\\]\\((.*?)\\)', '\\1（\\2）', joined)
    joined = re.sub('\\*\\*(.+?)\\*\\*', '\\1', joined)
    joined = re.sub('(?<!\\w)_(.+?)_(?!\\w)', '\\1', joined)
    joined = re.sub('`([^`]*)`', '\\1', joined)
    joined = re.sub('\\n{3,}', '\n\n', joined)
    return joined.strip()
MAX_HINTS = 2
def _button_fields(button: object) -> Optional[Tuple[str, str, bool]]:
    from .msg import FunButton
    if isinstance(button, dict):
        label = str(button.get('text', '')).strip()
        data = str(button.get('data', '')).strip()
        enter = button.get('enter')
        return (label, data, True if enter is None else bool(enter))
    if isinstance(button, FunButton):
        enter = button.action == 2 if button.enter_override is None else bool(button.enter_override)
        return (str(button.text or '').strip(), str(button.data or '').strip(), enter)
    if isinstance(button, Button):
        return (str(button.text or '').strip(), str(button.data or '').strip(), button.action == 2)
    return None
def _buttons_to_text(rows: Sequence[Sequence[object]]) -> str:
    hints: List[str] = []
    seen: set = set()
    for row in rows:
        for button in row:
            fields = _button_fields(button)
            if fields is None:
                continue
            label, data, enter = fields
            if not label or not data:
                continue
            if not enter and not data.startswith(('http://', 'https://')):
                item = f'{label} → {data} …' if label != data else f'{data} …'
            else:
                item = data if label == data else f'{label} → {data}'
            if item in seen:
                continue
            seen.add(item)
            hints.append(item)
            if len(hints) >= MAX_HINTS:
                break
        if len(hints) >= MAX_HINTS:
            break
    if not hints:
        return ''
    return '\n'.join(['', '【可用命令】', *[f'- {item}' for item in hints]])
def degrade(messages: object) -> object:
    if not isinstance(messages, list):
        return messages
    from .msg import NO_BTN_MARK
    blob_parts: List[str] = []
    for item in messages:
        if not isinstance(item, Message):
            continue
        if item.type == 'markdown':
            data = item.data
            blob_parts.append(str(data.get('content', '') if isinstance(data, dict) else data))
        elif item.type == 'text' and isinstance(item.data, str):
            blob_parts.append(item.data)
    blob = '\n'.join(blob_parts)
    out: List[object] = []
    for item in messages:
        if not isinstance(item, Message):
            out.append(item)
            continue
        if item.type == 'markdown':
            data = item.data
            content = data.get('content', '') if isinstance(data, dict) else str(data)
            plain = md_to_plain(str(content).replace(NO_BTN_MARK, ''))
            if plain.strip():
                out.append(Message(type='text', data=plain))
        elif item.type == 'buttons':
            rows = item.data if isinstance(item.data, list) else []
            kept = []
            for row in rows:
                row_kept = []
                for button in row:
                    fields = _button_fields(button)
                    if fields is None:
                        continue
                    if fields[1] and fields[1] in blob:
                        continue
                    row_kept.append(button)
                if row_kept:
                    kept.append(row_kept)
            hint = _buttons_to_text(kept)
            if hint:
                out.append(Message(type='text', data=hint))
        elif item.type == 'text' and isinstance(item.data, str):
            cleaned = md_to_plain(item.data.replace(NO_BTN_MARK, ''))
            if cleaned.strip():
                out.append(Message(type='text', data=cleaned))
        else:
            out.append(item)
    return out
def degrade_buttons(messages: object) -> object:
    if not isinstance(messages, list):
        return messages
    out: List[object] = []
    for item in messages:
        if isinstance(item, Message) and item.type == 'buttons':
            rows = item.data if isinstance(item.data, list) else []
            kept = [[b for b in row if _button_fields(b) is not None] for row in rows]
            hint = _buttons_to_text([row for row in kept if row])
            if hint.strip():
                out.append(Message(type='text', data='\n\n' + hint.strip()))
        else:
            out.append(item)
    return out
__all__ = ['button_only_tip', 'adapter_context', 'is_private_context', 'set_current_private', 'RICH_BOT_IDS',
    'current_bot_id', 'current_ws_bot_id', 'is_qqbot_uid', 'can_buttons', 'degrade_buttons', 'degrade', 'is_rich',
    'md_to_plain', 'set_current_bot_id', 'set_current_pm', 'current_pm']
