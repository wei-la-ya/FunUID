import re
from typing import Dict, List, Tuple, Literal, Callable, Optional, Sequence
from dataclasses import dataclass

import msgspec

from gsuid_core.models import Message
from gsuid_core.message_models import Button

from .adapter import is_private_context, is_rich, md_to_plain, current_bot_id


@dataclass
class ActionResult:
    messages: List[Message]
    succeeded: bool = False
NO_BTN_MARK = '[[NO_BTN]]'
_AT_ONLY_RE = re.compile('<qqbot-at-user id="[^"]*" />')
def _small_button() -> bool:
    from ..funuid_config import cfg_bool
    return cfg_bool('small_button')
def _no_btn_enabled() -> bool:
    from ..funuid_config import cfg_bool
    return cfg_bool('no_global_button')
def _with_no_btn(content: str) -> str:
    if not content or NO_BTN_MARK in content or (not _no_btn_enabled()) or (not is_rich(current_bot_id())):
        return content
    return f'{content}{NO_BTN_MARK}'
def _split_md_buttons() -> bool:
    try:
        from gsuid_core import bot as core_bot
        return bool(getattr(core_bot, 'is_split_button', False))
    except Exception:
        return False
def _md_seg(content: str) -> Message:
    data = content if _split_md_buttons() else {'content': content}
    return Message(type='markdown', data=data)
def _finish(messages: List[Message]) -> List[Message]:
    if is_rich(current_bot_id()):
        from .adapter import can_buttons, degrade_buttons, is_qqbot_uid
        if not can_buttons(current_bot_id()):
            degraded = degrade_buttons(messages)
            if isinstance(degraded, list):
                messages = [item for item in degraded if isinstance(item, Message)]
        if is_qqbot_uid():
            out: List[Message] = []
            for item in messages:
                if item.type == 'text' and isinstance(item.data, str):
                    out.append(_md_seg(item.data.replace(NO_BTN_MARK, '')))
                elif item.type == 'markdown' and isinstance(item.data, dict):
                    content = str(item.data.get('content', '')).replace(NO_BTN_MARK, '')
                    out.append(_md_seg(content))
                else:
                    out.append(item)
            return out
        return messages
    from .adapter import degrade
    result = degrade(messages)
    return result if isinstance(result, list) else messages
def _image_msg(image: bytes) -> Message:
    import base64
    return Message(type='image', data=f'base64://{base64.b64encode(image).decode()}')
def no_btn_segments() -> List[Message]:
    if not _no_btn_enabled() or not is_rich(current_bot_id()):
        return []
    return [Message(type='text', data=NO_BTN_MARK)]
def text_msg(data: str) -> Message:
    if not is_rich(current_bot_id()):
        return Message(type='text', data=md_to_plain(data))
    return Message(type='text', data=_with_no_btn(data))
_PLUGIN_NAME = 'FunUID'
_DEFAULT_PREFIX = '#'
_HARDCODED_PREFIXES = '#/'
def cmd_prefix() -> str:
    try:
        from gsuid_core.sv import get_plugin_available_prefix
        return get_plugin_available_prefix(_PLUGIN_NAME)
    except Exception:
        return _DEFAULT_PREFIX
def command_start() -> str:
    try:
        from gsuid_core.handler import command_start as starts
    except Exception:
        return ''
    for start in starts or []:
        if start:
            return str(start)
    return ''
def cmd_text(command: str) -> str:
    body = str(command or '').lstrip(_HARDCODED_PREFIXES)
    return f'{command_start()}{cmd_prefix()}{body}'
def strip_prefix(text: str) -> str:
    body = str(text or '').strip()
    start = command_start()
    if start and body.startswith(start):
        body = body[len(start):]
    prefix = cmd_prefix()
    if prefix and body.startswith(prefix):
        body = body[len(prefix):]
    return body.lstrip(_HARDCODED_PREFIXES)

class FunButton(Button):
    enter_override: Optional[bool] = None
def _payload_rows(rows: Sequence[Sequence[Button]]) -> List[List[Dict[str, object]]]:
    from gsuid_core.segment import process_buttons
    return [[_button_payload(button) for button in row] for row in process_buttons([list(row) for row in rows if row])]
def md_message(content: str, buttons: Optional[Sequence[Sequence[Button]]]=None) -> List[Message]:
    msg: List[Message] = [_md_seg(_with_no_btn(content))]
    if buttons:
        payload_rows = _payload_rows(buttons)
        if payload_rows:
            msg.append(Message(type='buttons', data=payload_rows))
    return _finish(msg)
def btn(text: str, data: str, action: Literal[-1, 0, 1, 2]=2, owner: str='', enter: Optional[bool]=None) -> Button:
    is_command = action in (1, 2)
    button = FunButton(text=text, data=str(data).lstrip(_HARDCODED_PREFIXES) if is_command else data, pressed_text=text,
        action=action, prefix=f'{command_start()}{cmd_prefix()}' if is_command else '')
    if enter is not None:
        button.enter_override = enter
    if owner and not is_private_context():
        button.permisson = 0
        button.specify_user_ids = [owner]
    return button
def _button_payload(button: Button) -> Dict[str, object]:
    payload: Dict[str, object] = dict(msgspec.to_builtins(button))
    override = payload.pop('enter_override', None)
    payload['enter'] = button.action == 2 if override is None else bool(override)
    if is_private_context():
        payload.pop('permission', None)
        payload.pop('permisson', None)
        payload.pop('specify_user_ids', None)
        payload.pop('specify_role_ids', None)
    else:
        payload['permission'] = int(button.permisson)
    if _small_button():
        payload['small'] = True
        payload['smallbtn'] = True
    return payload
def buttons_message(rows: Sequence[Sequence[Button]]) -> Message:
    message = Message(type='buttons', data=_payload_rows(nav(rows)))
    finished = _finish([message])
    return finished[0] if finished else Message(type='text', data='')
def panel(content: str, rows: Sequence[Sequence[Button]]) -> List[Message]:
    payload_rows = _payload_rows(nav(rows))
    messages: List[Message] = [_md_seg(_with_no_btn(content))]
    if payload_rows:
        messages.append(Message(type='buttons', data=payload_rows))
    return _finish(messages)
FEEDBACK_TEXT = '使用反馈'
FEEDBACK_URL = 'https://pd.qq.com/s/ebsqfd5e5?b=9'
_FEEDBACK_CACHE_LINE = ''
_FEEDBACK_CACHE_FN_BOOL: Optional[Callable[[str], bool]] = None
_FEEDBACK_CACHE_FN_STR: Optional[Callable[[str], str]] = None
def _build_feedback_line() -> str:
    from ..funuid_config import cfg_str, cfg_bool
    if not cfg_bool('feedback_enable'):
        return ''
    url = cfg_str('feedback_url').strip()
    if not url:
        return ''
    text = cfg_str('feedback_text').strip() or FEEDBACK_TEXT
    return f'[{text}]({url})'
def refresh_feedback_cache() -> str:
    global _FEEDBACK_CACHE_LINE, _FEEDBACK_CACHE_FN_BOOL, _FEEDBACK_CACHE_FN_STR
    from ..funuid_config import cfg_str, cfg_bool
    _FEEDBACK_CACHE_FN_BOOL = cfg_bool
    _FEEDBACK_CACHE_FN_STR = cfg_str
    _FEEDBACK_CACHE_LINE = _build_feedback_line()
    return _FEEDBACK_CACHE_LINE
def feedback_line() -> str:
    from ..funuid_config import cfg_str, cfg_bool
    if cfg_bool is _FEEDBACK_CACHE_FN_BOOL and cfg_str is _FEEDBACK_CACHE_FN_STR:
        return _FEEDBACK_CACHE_LINE
    return refresh_feedback_cache()
def with_feedback(content: str) -> str:
    line = feedback_line()
    if not line or line in content:
        return content
    return f'{content}\n{line}'
def tip(content: str, rows: Sequence[Sequence[Button]]=()) -> List[Message]:
    return panel(with_feedback(content), rows)
def with_image(image: Optional[bytes], messages: Sequence[Message]) -> List[Message]:
    pending = list(messages)
    if image is None:
        return _finish(pending)
    out: List[Message] = []
    while pending and _is_at_head(pending[0]):
        out.append(_nl_tail(_as_text(pending.pop(0))))
    out.append(_image_msg(image))
    for msg in pending:
        item = _as_text(msg)
        if item.type == 'text' and isinstance(item.data, str):
            if out and out[-1].type == 'image' and (not item.data.startswith('\n')):
                item = Message(type='text', data='\n' + item.data)
            item = _nl_tail(item)
        out.append(item)
    return _finish(out)
def with_image_bottom(image: Optional[bytes], messages: Sequence[Message]) -> List[Message]:
    """文字在上、图片在下、按钮等附件跟在最后的消息链；艾特仍在最前。"""
    pending = list(messages)
    if image is None:
        return _finish(pending)
    heads: List[Message] = []
    texts: List[str] = []
    others: List[Message] = []
    for msg in pending:
        item = _as_text(msg)
        if not texts and not others and _is_at_head(item):
            if item.type == 'at':
                heads.append(item)
            else:
                txt = str(item.data).replace(NO_BTN_MARK, '').strip()
                if txt:
                    texts.append(txt)
        elif item.type == 'text' and isinstance(item.data, str):
            clean = item.data.replace(NO_BTN_MARK, '').strip()
            if clean:
                texts.append(clean)
        else:
            others.append(item)
    out: List[Message] = list(heads)
    if texts:
        body = '\n'.join(texts)
        out.append(Message(type='text', data=_with_no_btn(f'{body}\n')))
    out.append(_image_msg(image))
    out.extend(others)
    return _finish(out)
def text_image_panel(image: Optional[bytes], content: str, rows: Sequence[Sequence[Button]]=(), user_id: str='',
    group_chat: bool=False) -> List[Message]:
    """正文在上、图片在下、按钮在最后的图文面板，群聊艾特开头且不进私聊。"""
    head = at_head(user_id, is_rich()) if group_chat and user_id else []
    payload: List[Message] = [_md_seg(_with_no_btn(content))]
    payload_rows = _payload_rows(nav(rows))
    if payload_rows:
        payload.append(Message(type='buttons', data=payload_rows))
    return with_image_bottom(image, head + payload)
def _nl_tail(msg: Message) -> Message:
    if msg.type == 'text' and isinstance(msg.data, str) and (not msg.data.endswith('\n')):
        return Message(type='text', data=msg.data + '\n')
    return msg
def _as_text(msg: Message) -> Message:
    if msg.type == 'markdown' and isinstance(msg.data, dict):
        return Message(type='text', data=str(msg.data.get('content', '')))
    if msg.type == 'markdown' and isinstance(msg.data, str):
        return Message(type='text', data=msg.data)
    return msg
def _is_at_head(msg: Message) -> bool:
    if msg.type == 'at':
        return True
    if msg.type not in ('markdown', 'text'):
        return False
    data = msg.data
    text = data.get('content', '') if isinstance(data, dict) else data
    return bool(_AT_ONLY_RE.fullmatch(str(text).strip()))
GROUP_NAV_PREFIX = '本群'
def nav(rows: Sequence[Sequence[Button]]) -> List[List[Button]]:
    from .adapter import is_private_context
    if not is_private_context():
        return [list(row) for row in rows if row]
    out: List[List[Button]] = []
    for row in rows:
        kept = [item for item in row if not str(item.text).startswith(GROUP_NAV_PREFIX)]
        if kept:
            out.append(kept)
    return out
def append_text(msgs: List[Message], tail: str) -> List[Message]:
    if not tail or not msgs:
        return msgs
    if not is_rich(current_bot_id()):
        tail = md_to_plain(tail)
        if not tail:
            return msgs
    for index, msg in enumerate(msgs):
        if msg.type == 'markdown' and isinstance(msg.data, dict):
            if not isinstance(msg.data.get('content'), str):
                continue
            msgs[index] = Message(type='markdown', data={**msg.data, 'content': f"{msg.data['content']}{tail}"})
            return msgs
        if msg.type == 'markdown' and isinstance(msg.data, str):
            msgs[index] = _md_seg(f'{msg.data}{tail}')
            return msgs
        if msg.type == 'text' and isinstance(msg.data, str):
            msgs[index] = Message(type='text', data=f'{msg.data}{tail}')
            return msgs
    return msgs
def hr() -> str:
    return '***'
def inline(label: str, command: str) -> str:
    from urllib.parse import quote
    return f'<qqbot-cmd-input text="{quote(cmd_text(command))}" show="{quote(label)}" reference="false" />'
def _md_command(command: str) -> str:
    import unicodedata
    from urllib.parse import quote
    out = []
    for ch in command:
        if ord(ch) < 128 or ch.isspace() or unicodedata.category(ch) in ('Cc', 'Cf', 'Cs'):
            out.append(quote(ch, safe=''))
        else:
            out.append(ch)
    return ''.join(out)
def inline_md(label: str, command: str) -> str:
    encoded = _md_command(cmd_text(command))
    return f'[{label}](mqqapi://aio/inlinecmd?command={encoded}&enter=true&reply=false)'
def at_tag(user_id: str) -> str:
    return f'<qqbot-at-user id="{user_id}" />'
def at_head(user_id: str, rich: bool) -> List[Message]:
    if rich:
        return [Message(type='text', data=at_tag(user_id))]
    return [Message(type='at', data=user_id)]
def at_panel_head(user_id: str, group: bool) -> Tuple[str, List[Message]]:
    if not group or not user_id:
        return ('', [])
    if is_rich():
        return (at_tag(user_id) + '\n', [])
    return ('', [Message(type='at', data=user_id)])
