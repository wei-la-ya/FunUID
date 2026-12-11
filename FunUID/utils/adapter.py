"""适配器能力判定：同一套逻辑，按触发来源决定发「富消息」还是「纯文本」。

QQ 官方机器人（``qqgroup`` / ``qqguild`` …）支持 markdown + keyboard 按钮；
OneBot / Telegram / KOOK 之类没有按钮引导，只能发文本。所以：

- 触发时把 ``ev.bot_id`` 记进 contextvar（``botfilter.FunSV`` 的守卫层负责）；
- **本插件消息在 ``utils/msg.py`` 构造出口**按当前适配器决定要不要降级
  （不再 patch 框架 ``Bot.send``，其他插件的消息不受影响）；
- 降级规则：``markdown`` 段 → ``text`` 段；``buttons`` 段 → 一份「命令提示」文本；
  ``text`` 段里为 QQ 桥接端写的 markdown 语法也一并拍平。
  按钮本来就带 ``#命令``，所以纯文本用户照着敲一样能用。
"""

import re
from typing import List, Tuple, Iterator, Optional, Sequence
from contextlib import contextmanager
from contextvars import ContextVar

from gsuid_core.models import Message
from gsuid_core.message_models import Button

# 支持 markdown / 键盘按钮的适配器
RICH_BOT_IDS: Tuple[str, ...] = ("qqgroup", "qqguild", "qqchannel", "qqbot")

# 纯按钮玩法：在无按钮适配器上直接不给玩，免得进去就卡死


def button_only_tip() -> str:
    """纯按钮玩法在无按钮适配器上的提示（命令按 Core 当前生效的前缀拼）。"""
    from .msg import cmd_text

    return (
        "⚠️ 这个玩法要靠点按钮进行，当前适配器没有按钮引导。"
        f"发 {cmd_text('娱乐菜单')} 看全部文字版玩法。"
    )

_CURRENT_BOT_ID: ContextVar[str] = ContextVar("funuid_bot_id", default="")
_CURRENT_PRIVATE: ContextVar[bool] = ContextVar("funuid_private", default=False)
_CURRENT_PM: ContextVar[int] = ContextVar("funuid_pm", default=6)


def set_current_bot_id(bot_id: str) -> None:
    """记录当前事件来自哪个适配器。"""
    _CURRENT_BOT_ID.set(str(bot_id or ""))


def current_bot_id() -> str:
    return _CURRENT_BOT_ID.get()


def set_current_private(flag: bool) -> None:
    """记录本次事件是不是私聊。"""
    _CURRENT_PRIVATE.set(bool(flag))


def set_current_pm(pm: int) -> None:
    """记录本次事件的权限档（0=主人），冷却豁免用。"""
    _CURRENT_PM.set(int(pm))


def current_pm() -> int:
    return _CURRENT_PM.get()


def is_private_context() -> bool:
    """当前会话是否私聊（按钮拼装用）。"""
    return bool(_CURRENT_PRIVATE.get())


def is_rich(bot_id: Optional[str] = None) -> bool:
    """当前（或指定）适配器是否支持 markdown + 按钮。"""
    target = str(bot_id) if bot_id is not None else current_bot_id()
    if not target:
        # 拿不到来源时按富消息处理：宁可多发按钮，也别把 QQ 用户降级成纯文本
        return True
    return target in RICH_BOT_IDS


@contextmanager
def adapter_context(bot_id: str, private: bool, pm: Optional[int] = None) -> Iterator[None]:
    """临时切换适配器上下文：给**别的会话**构造消息时用。

    典型场景：超能力待审推送——评论可能来自 OneBot 群，主人的审核会话却是
    QQ 私聊。消息形态要按**收件方**的适配器决定，不能跟着提交方走。
    """
    token_id = _CURRENT_BOT_ID.set(str(bot_id or ""))
    token_private = _CURRENT_PRIVATE.set(bool(private))
    token_pm = _CURRENT_PM.set(int(pm)) if pm is not None else None
    try:
        yield
    finally:
        _CURRENT_BOT_ID.reset(token_id)
        _CURRENT_PRIVATE.reset(token_private)
        if token_pm is not None:
            _CURRENT_PM.reset(token_pm)


_SEP_ROW = re.compile(r"^\s*\|?\s*:?-{2,}")


def md_to_plain(text: str) -> str:
    """把插件里用到的 markdown 子集拍平成纯文本。

    覆盖：``## 标题``、``**加粗**``、``| 表格 |``、``***`` 分隔线、
    ``> 引用``、``[文字](链接)``。不认识的行原样保留。
    """
    out: List[str] = []
    lines = text.splitlines()
    index = 0
    while index < len(lines):
        line = lines[index]

        # 表格：连续的 | ... | 行
        if line.lstrip().startswith("|"):
            block = []
            while index < len(lines) and lines[index].lstrip().startswith("|"):
                block.append(lines[index])
                index += 1
            header: List[str] = []
            for row in block:
                if _SEP_ROW.match(row):
                    continue
                cells = [c.strip() for c in row.strip().strip("|").split("|")]
                if not header:
                    header = cells
                    continue
                two_col = len(header) == 2
                pairs = []
                for pos, cell in enumerate(cells):
                    cell = re.sub(r"\*\*(.+?)\*\*", r"\1", cell)
                    if not cell:
                        continue
                    key = header[pos] if pos < len(header) else ""
                    if two_col:
                        # 两列表就是「标签 | 值」，直接拼成 标签：值
                        pairs.append(cell)
                    else:
                        pairs.append(f"{key}：{cell}" if key else cell)
                if pairs:
                    out.append("- " + ("：" if two_col else "　").join(pairs))
            out.append("")
            continue

        stripped = line.strip()
        if re.fullmatch(r"\*{3,}|-{3,}|_{3,}", stripped):
            out.append("————————")
        elif stripped.startswith("#"):
            title = stripped.lstrip("#").strip()
            out.append(f"【{title}】" if title else "")
        elif stripped.startswith(">"):
            quote = stripped.lstrip(">").strip()
            if quote:
                out.append(f"· {quote}")
        else:
            out.append(line)
        index += 1

    joined = "\n".join(out)
    # QQ 官方可交互文本标签 / 客户端 mqqapi 链接：降级只留展示文本
    from urllib.parse import unquote

    joined = re.sub(
        r'<qqbot-cmd-input[^>]*?show="([^"]*)"[^>]*?/>',
        lambda m: unquote(m.group(1)),
        joined,
    )
    joined = re.sub(r"<qqbot-at-(user[^>]*|everyone)\s*/>", "", joined)
    joined = re.sub(r"<@!?[0-9A-Za-z]+>", "", joined)
    joined = re.sub(r"\[([^\]]*)\]\(mqqapi://[^)]*\)", r"\1", joined)
    joined = re.sub(r"!\[(.*?)\]\((.*?)\)", r"\1 \2", joined)
    joined = re.sub(r"\[(.*?)\]\((.*?)\)", r"\1（\2）", joined)
    joined = re.sub(r"\*\*(.+?)\*\*", r"\1", joined)
    joined = re.sub(r"(?<!\w)_(.+?)_(?!\w)", r"\1", joined)
    joined = re.sub(r"`([^`]*)`", r"\1", joined)
    joined = re.sub(r"\n{3,}", "\n\n", joined)
    return joined.strip()


# 命令提示只留最基础的一两条：OneBot 单条回复保持短，别刷屏；
# 详细玩法目录由「#娱乐菜单」的 core 帮助图承担（非富适配器不走按钮菜单）。
MAX_HINTS = 2


def _button_fields(button: object) -> Optional[Tuple[str, str, bool]]:
    """从按钮（payload dict 或 Button 对象）取 (标签, data, 是否点了直接发送)。"""
    from .msg import FunButton

    if isinstance(button, dict):
        label = str(button.get("text", "")).strip()
        data = str(button.get("data", "")).strip()
        enter = button.get("enter")
        return label, data, True if enter is None else bool(enter)
    if isinstance(button, FunButton):
        enter = (button.action == 2) if button.enter_override is None else bool(button.enter_override)
        return str(button.text or "").strip(), str(button.data or "").strip(), enter
    if isinstance(button, Button):
        return str(button.text or "").strip(), str(button.data or "").strip(), button.action == 2
    return None


def _buttons_to_text(rows: Sequence[Sequence[object]]) -> str:
    """把按钮行拍平成「标签 → #命令」，只留最基础的一两条（去重）。

    ``enter=False`` 的按钮（抢答/评论这类要补内容的）在提示尾部加 ``…``，
    告诉玩家命令后面还要自己打字。
    """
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
            if not enter:
                data = f"{data}…"
            item = data if label == data else f"{label} → {data}"
            if item in seen:
                continue
            seen.add(item)
            hints.append(item)
            if len(hints) >= MAX_HINTS:
                break
        if len(hints) >= MAX_HINTS:
            break
    if not hints:
        return ""
    return "\n".join(["", "【可用命令】", *[f"- {item}" for item in hints]])


def degrade(messages: object) -> object:
    """把富消息降级成纯文本（只在非富适配器上、由 msg.py 构造出口调用）。

    - ``markdown`` 段 → ``text`` 段（内容拍平）
    - ``buttons`` 段 → 一段「可用命令」文本
    - ``text`` 段 → 剥掉 ``[[NO_BTN]]`` 标记（那是给 QQBotfork 看的），
      并把为 QQ 桥接端写的 markdown 语法（**加粗**、> 引用、表格）拍平
    - ``image`` 段原样保留
    - 剥完/拍完变空的文本段直接丢掉
    """
    if not isinstance(messages, list):
        return messages

    from .msg import NO_BTN_MARK

    # 文案里已写明的命令，降级时不再重复列「可用命令」
    blob_parts: List[str] = []
    for item in messages:
        if not isinstance(item, Message):
            continue
        if item.type == "markdown":
            data = item.data
            blob_parts.append(str(data.get("content", "") if isinstance(data, dict) else data))
        elif item.type == "text" and isinstance(item.data, str):
            blob_parts.append(item.data)
    blob = "\n".join(blob_parts)

    out: List[object] = []
    for item in messages:
        if not isinstance(item, Message):
            out.append(item)
            continue

        if item.type == "markdown":
            data = item.data
            content = data.get("content", "") if isinstance(data, dict) else str(data)
            plain = md_to_plain(str(content).replace(NO_BTN_MARK, ""))
            if plain.strip():
                out.append(Message(type="text", data=plain))
        elif item.type == "buttons":
            rows = item.data if isinstance(item.data, list) else []
            kept = []
            for row in rows:
                row_kept = []
                for button in row:
                    fields = _button_fields(button)
                    if fields is None:
                        continue
                    if fields[1] and fields[1] in blob:
                        continue  # 文案已含该命令，不重复提示
                    row_kept.append(button)
                if row_kept:
                    kept.append(row_kept)
            hint = _buttons_to_text(kept)
            if hint:
                out.append(Message(type="text", data=hint))
        elif item.type == "text" and isinstance(item.data, str):
            cleaned = md_to_plain(item.data.replace(NO_BTN_MARK, ""))
            if cleaned.strip():
                out.append(Message(type="text", data=cleaned))
        else:
            out.append(item)
    return out


__all__ = [
    "button_only_tip",
    "adapter_context",
    "is_private_context",
    "set_current_private",
    "RICH_BOT_IDS",
    "current_bot_id",
    "degrade",
    "is_rich",
    "md_to_plain",
    "set_current_bot_id",
    "set_current_pm",
    "current_pm",
]
