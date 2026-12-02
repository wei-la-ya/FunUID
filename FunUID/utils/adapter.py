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

# 纯按钮玩法：在无按钮适配器上直接不给玩，免得进去就卡死
BUTTON_ONLY_TIP = (
    "⚠️ 这个玩法要靠点按钮进行，当前适配器（OneBot 等）没有按钮引导，"
    "请到 QQ 群里玩。"
)

_CURRENT_BOT_ID: ContextVar[str] = ContextVar("funuid_bot_id", default="")
_CURRENT_PRIVATE: ContextVar[bool] = ContextVar("funuid_private", default=False)


def set_current_bot_id(bot_id: str) -> None:
    """记录当前事件来自哪个适配器。"""
    _CURRENT_BOT_ID.set(str(bot_id or ""))


def current_bot_id() -> str:
    return _CURRENT_BOT_ID.get()


def set_current_private(flag: bool) -> None:
    """记录本次事件是不是私聊。"""
    _CURRENT_PRIVATE.set(bool(flag))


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


_SEP_ROW = __import__("re").compile(r"^\s*\|?\s*:?-{2,}")


def _md_to_plain(text: str) -> str:
    """把插件里用到的 markdown 子集拍平成纯文本。

    覆盖：``## 标题``、``**加粗**``、``| 表格 |``、``***`` 分隔线、
    ``> 引用``、``[文字](链接)``。不认识的行原样保留。
    """
    import re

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
    joined = re.sub(r"!\[(.*?)\]\((.*?)\)", r"\1 \2", joined)
    joined = re.sub(r"\[(.*?)\]\((.*?)\)", r"\1（\2）", joined)
    joined = re.sub(r"\*\*(.+?)\*\*", r"\1", joined)
    joined = re.sub(r"(?<!\w)_(.+?)_(?!\w)", r"\1", joined)
    joined = re.sub(r"`([^`]*)`", r"\1", joined)
    joined = re.sub(r"\n{3,}", "\n\n", joined)
    return joined.strip()


MAX_HINTS = 2


def _buttons_to_text(rows: Sequence[Sequence[dict]]) -> str:
    """把按钮行拍平成「标签 → #命令」，只留最基础的一两条。"""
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
            if len(hints) >= MAX_HINTS:
                break
        if len(hints) >= MAX_HINTS:
            break
    if not hints:
        return ""
    return "\n".join(["", "【可用命令】", *[f"- {item}" for item in hints]])


def degrade(messages: object) -> object:
    """把富消息降级成纯文本（只在非富适配器上调用）。

    - ``markdown`` 段 → ``text`` 段（内容原样保留）
    - ``buttons`` 段 → 一段「可用命令」文本
    - ``image`` 段原样保留
    - 所有文本剥掉 ``[[NO_BTN]]`` 标记：那是给 QQBotfork 看的，
      OneBot 用户不该看到字面标记；剥完变空的文本段直接丢掉。
    """
    if not isinstance(messages, list):
        return messages

    from .msg import NO_BTN_MARK

    out: List[object] = []
    for item in messages:
        if not isinstance(item, Message):
            out.append(item)
            continue

        if item.type == "markdown":
            data = item.data
            content = data.get("content", "") if isinstance(data, dict) else str(data)
            plain = _md_to_plain(str(content).replace(NO_BTN_MARK, ""))
            if plain.strip():
                out.append(Message(type="text", data=plain))
        elif item.type == "buttons":
            rows = item.data if isinstance(item.data, list) else []
            hint = _buttons_to_text(rows)
            if hint:
                out.append(Message(type="text", data=hint))
        elif item.type == "text" and isinstance(item.data, str):
            cleaned = item.data.replace(NO_BTN_MARK, "")
            if cleaned.strip():
                out.append(Message(type="text", data=cleaned))
        else:
            out.append(item)
    return out


__all__ = [
    "BUTTON_ONLY_TIP",
    "is_private_context",
    "set_current_private",
    "RICH_BOT_IDS",
    "current_bot_id",
    "degrade",
    "is_rich",
    "set_current_bot_id",
]
