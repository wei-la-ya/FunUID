"""适配器能力判定：同一套逻辑，按触发来源决定发「富消息」还是「纯文本」。

QQ 官方机器人（``qqgroup`` / ``qqguild`` …）支持 markdown + keyboard 按钮；
OneBot / Telegram / KOOK 之类没有按钮引导，只能发文本。所以：

- 触发时把 ``ev.bot_id`` 记进 contextvar；
- 发送时按当前适配器决定要不要降级；
- 降级规则：``markdown`` 段 → ``text`` 段；``buttons`` 段 → 一份「命令提示」文本。
  按钮本来就带 ``#命令``，所以纯文本用户照着敲一样能用。
"""

from contextvars import ContextVar
from typing import List, Optional, Sequence

from gsuid_core.models import Message

# 支持 markdown / 键盘按钮的适配器
RICH_BOT_IDS: tuple[str, ...] = ("qqgroup", "qqguild", "qqchannel", "qqbot")

_CURRENT_BOT_ID: ContextVar[str] = ContextVar("funuid_bot_id", default="")


def set_current_bot_id(bot_id: str) -> None:
    """记录当前事件来自哪个适配器。"""
    _CURRENT_BOT_ID.set(str(bot_id or ""))


def current_bot_id() -> str:
    return _CURRENT_BOT_ID.get()


def is_rich(bot_id: Optional[str] = None) -> bool:
    """当前（或指定）适配器是否支持 markdown + 按钮。"""
    target = str(bot_id) if bot_id is not None else current_bot_id()
    if not target:
        # 拿不到来源时按富消息处理：宁可多发按钮，也别把 QQ 用户降级成纯文本
        return True
    return target in RICH_BOT_IDS


def _buttons_to_text(rows: Sequence[Sequence[dict]]) -> str:
    """把按钮行拍平成「标签 → #命令」，让纯文本用户能照敲。"""
    hints: List[str] = []
    for row in rows:
        for button in row:
            if not isinstance(button, dict):
                continue
            label = str(button.get("text", "")).strip()
            data = str(button.get("data", "")).strip()
            if not label or not data:
                continue
            if label == data:
                hints.append(data)
            else:
                hints.append(f"{label} → {data}")
    if not hints:
        return ""
    return "\n".join(["", "**【可用命令】**", *[f"- {item}" for item in hints]])


def degrade(messages: object) -> object:
    """把富消息降级成纯文本（只在非富适配器上调用）。

    - ``markdown`` 段 → ``text`` 段（内容原样保留）
    - ``buttons`` 段 → 一段「可用命令」文本
    - ``image`` 段原样保留
    """
    if not isinstance(messages, list):
        return messages

    out: List[object] = []
    for item in messages:
        if not isinstance(item, Message):
            out.append(item)
            continue

        if item.type == "markdown":
            data = item.data
            content = data.get("content", "") if isinstance(data, dict) else str(data)
            out.append(Message(type="text", data=str(content)))
        elif item.type == "buttons":
            rows = item.data if isinstance(item.data, list) else []
            hint = _buttons_to_text(rows)
            if hint:
                out.append(Message(type="text", data=hint))
        else:
            out.append(item)
    return out


__all__ = [
    "RICH_BOT_IDS",
    "current_bot_id",
    "degrade",
    "is_rich",
    "set_current_bot_id",
]
