"""纯文本帮助：给 OneBot 这类没有按钮引导的适配器用。

QQ Bot 走娱乐菜单按钮，点一下就发命令；OneBot 只能看到一串文字，
所以这里按 help.json 生成**带说明、带主人标记**的分段文本。
"""

import json
from pathlib import Path
from typing import Dict, List

HELP_PATH = Path(__file__).parent.parent / "funuid_help" / "help.json"

# 单条消息的软上限，超过就拆
CHUNK_LIMIT = 1600


def _load() -> Dict[str, dict]:
    return json.loads(HELP_PATH.read_text(encoding="utf-8"))


def build_lines() -> List[str]:
    """整份帮助按「章节 → 命令」拍平成文本行。"""
    data = _load()
    lines: List[str] = [
        "【FunUID 娱乐菜单】",
        "命令前缀 # 或 / 都可以，例如 #抛竿 或 /抛竿。",
        "标 〔主人〕 的命令只有主人能用，其余任何人都能触发。",
        "",
    ]
    for section, body in data.items():
        entries = body.get("data") or []
        if not entries:
            continue
        lines.append(f"■ {section}")
        desc = str(body.get("desc") or "").strip()
        if desc:
            lines.append(f"  {desc}")
        for item in entries:
            name = str(item.get("name") or "").strip()
            eg = str(item.get("eg") or "").strip()
            if not eg:
                continue
            tag = "〔主人〕" if item.get("need_admin") else ""
            label = name if name and name != eg else ""
            body = f"{eg} · {label}" if label else eg
            lines.append(f"  {body}{tag}")
        lines.append("")
    return lines


def chunked(limit: int = CHUNK_LIMIT) -> List[str]:
    """按长度切分成多条消息。"""
    chunks: List[str] = []
    current: List[str] = []
    size = 0
    for line in build_lines():
        extra = len(line) + 1
        if size + extra > limit and current:
            chunks.append("\n".join(current))
            current = []
            size = 0
        current.append(line)
        size += extra
    if current:
        chunks.append("\n".join(current))
    return chunks


def master_command_list() -> List[str]:
    """只列主人能用的命令（给主人自查）。"""
    data = _load()
    return [
        str(item.get("eg"))
        for body in data.values()
        for item in body.get("data") or []
        if item.get("need_admin") and item.get("eg")
    ]
