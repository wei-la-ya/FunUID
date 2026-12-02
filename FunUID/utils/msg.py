"""FunUID 消息渲染：统一 Markdown + 原生按钮的发送形态。

关键点（实测自 GsCore 的 MdAtTool 插件）：
  必须构造 ``Message(type="markdown", data={"content": ...})``。
  不能直接用 ``MessageSegment.markdown(字符串)`` —— 它的 data 是字符串，
  QQ 官方 API 要求 ``{"content": str}`` 对象，否则发送失败。
"""

from dataclasses import dataclass
from typing import Dict, List, Literal, Optional, Sequence

import msgspec

from gsuid_core.models import Message
from gsuid_core.message_models import Button


@dataclass
class ActionResult:
    """消息结果与是否完成业务动作，供后置奖励按状态决策。"""

    messages: List[Message]
    succeeded: bool = False


# QQBotfork（>= dd69927c80）支持按条关闭全局按钮：
# 在 text / markdown 正文里放这个标记，适配器发送前会剥掉它并跳过全局按钮。
NO_BTN_MARK = "[[NO_BTN]]"


def _small_button() -> bool:
    """是否给按钮传 ``small``（小按钮）。"""
    from ..funuid_config import cfg_bool

    return cfg_bool("small_button")


def _no_btn_enabled() -> bool:
    """是否给本条消息关掉适配器的全局按钮。"""
    from ..funuid_config import cfg_bool

    return cfg_bool("no_global_button")


def _with_no_btn(content: str) -> str:
    """按配置在正文末尾补上 NO_BTN 标记（已存在就不重复加）。"""
    if not content or NO_BTN_MARK in content or not _no_btn_enabled():
        return content
    return f"{content}{NO_BTN_MARK}"


def _image_msg(image: bytes) -> Message:
    """图片字节 → base64 图片段（各玩法共用）。"""
    import base64

    return Message(type="image", data=f"base64://{base64.b64encode(image).decode()}")


def no_btn_segments() -> List[Message]:
    """图片单独发时用来带上 NO_BTN 标记的空文本段。

    适配器在 sendMsg 入口按「整条消息」判定：只要任意一段带标记，
    本条就不加全局按钮；标记会被剥掉，这段文本本身不留痕迹。
    """
    if not _no_btn_enabled():
        return []
    return [Message(type="text", data=NO_BTN_MARK)]


def text_msg(data: str) -> Message:
    """纯文本消息：统一走这里，才能带上 NO_BTN 标记。"""
    return Message(type="text", data=_with_no_btn(data))


class FunButton(Button):
    """多一个 ``enter_override``：显式控制「点了是否直接发送」。

    典型用法是谐音梗题面的「抢答」按钮：命令按钮但**不**自动发送，
    只把 `#抢答 ` 填进输入框，让玩家自己补答案。
    """

    enter_override: Optional[bool] = None


def md_message(content: str, buttons: Optional[Sequence[Sequence[Button]]] = None) -> List[Message]:
    """构造「Markdown 正文 + 底部按钮」消息列表。"""
    msg: List[Message] = [Message(type="markdown", data={"content": _with_no_btn(content)})]
    if buttons:
        rows = [[button for button in row] for row in buttons if row]
        if rows:
            msg.append(Message(type="buttons", data=rows))
    return msg


def btn(
    text: str,
    data: str,
    action: Literal[-1, 0, 1, 2] = 2,
    owner: str = "",
    enter: Optional[bool] = None,
) -> Button:
    """按钮：``data`` 是点击后回传、被框架当成用户消息再走一遍触发链的文本。

    ``action`` 语义严格按 GsCore 定义（``message_models.py``）：

    - ``1`` **回调按钮**：点了走平台交互事件，适配器把 ``button_data`` 当文本上报
    - ``2`` **命令按钮**：点了等于用户发送 ``data``（默认，无参数命令都用它）
    - ``0`` 跳转链接；``-1`` 自适应

    桥接端（ws-plugin）已按官方语义映射：``1`` → callback、``2`` → input，
    命令按钮会补 ``enter: true``（见 ``_button_payload``），
    所以私聊里点一下就直接把命令发出来。
    格子类玩法（舒尔特 / 找守岸人）显式传 ``1``，走回调注入那条路。

    **前缀**：插件统一用 ``#`` 前缀，所以命令按钮的 ``data`` 在这里自动补 ``#``，
    调用方照旧写 ``btn("抛竿", "抛竿")`` 即可。两类不补：

    - ``action == 0 / -1``（跳转 / 自适应，data 不是命令）

    **enter 规范（由调用方显式传入，不在这里猜）**：

    - 命令还要用户补内容的（``#评论``、``#抢答``、``#小猪图鉴详情`` 这类）
      → ``enter=False``：点了只把 ``#命令 `` 填进输入框，等用户打字再发；
    - 命令本身已经完整（``#抛竿``、``#购买 线香 2``、``#通过评论 3``、``#出售 全部``）
      → ``enter=True``（**默认值就是 True**，所以绝大多数按钮不用写）。

    想强调"这条点了会直接发出去"，可以在调用处显式写 ``enter=True``；
    需要用户补内容的**必须**显式写 ``enter=False``（默认不会帮你猜）。
    """
    # 回调(1)/命令(2)按钮的 data 都会作为「用户消息」回流，插件有 # 前缀，
    # 所以这里统一补 #（格子 payload 也补，正则侧写 ^#? 兼容两种）。
    if action in (1, 2) and data and not data.startswith("#"):
        data = f"#{data}"

    button = FunButton(text=text, data=data, pressed_text=text, action=action)
    if enter is not None:
        button.enter_override = enter
    if owner:
        # permisson=0 = 指定用户可按，specify_user_ids 里列出来的才点得动。
        # 这是 QQ 官方按钮自带的限制，客户端直接不让别人点，比事后校验可靠。
        button.permisson = 0
        button.specify_user_ids = [owner]
    return button


def _button_payload(button: Button) -> Dict[str, object]:
    """把 Button 转成 dict，并补上 ``enter`` / ``permission``。

    ws-plugin 的 ``toGSButton`` 会读 ``i.enter`` 透传给 QQBotfork 的
    ``action.enter``；GsCore 的 Button 模型没有这个字段，所以在这里补：
    ``action=2``（命令按钮）→ ``enter: true``，点了直接发送；
    回调（``action=1``）/ 跳转 → ``enter: false``。

    ``permisson`` 是 GsCore 模型里的字段名（少个 s，历史拼写），官方 API 叫
    ``permission``。这里两个都发一份，桥接端读哪个都能拿到「指定用户」权限。
    """
    payload: Dict[str, object] = dict(msgspec.to_builtins(button))
    override = payload.pop("enter_override", None)
    payload["enter"] = (button.action == 2) if override is None else bool(override)
    payload["permission"] = int(button.permisson)
    if _small_button():
        payload["small"] = True
    return payload


def buttons_message(rows: Sequence[Sequence[Button]]) -> Message:
    """单独的按钮消息（图文混排时按钮要单独一段）。"""
    return Message(
        type="buttons",
        data=[[_button_payload(button) for button in row] for row in rows if row],
    )


def panel(content: str, rows: Sequence[Sequence[Button]]) -> List[Message]:
    """Markdown 面板 + 按钮行。"""
    payload_rows = [
        [_button_payload(button) for button in row]
        for row in rows
        if row
    ]
    messages: List[Message] = [Message(type="markdown", data={"content": _with_no_btn(content)})]
    if payload_rows:
        messages.append(Message(type="buttons", data=payload_rows))
    return messages


# 使用反馈入口：菜单和短回复都带上，方便用户反馈
FEEDBACK_URL = "https://pd.qq.com/s/ebsqfd5e5?b=9"


def feedback_line() -> str:
    """反馈入口：**普通一行链接**，不要用 ``>`` 引用语法。

    引用块（``> xxx``）在 QQ 的 markdown 里会被渲染成单独一块，看起来像机器人
    又发了一条"只有链接"的消息。放在正文同一段里、只换一行，就是同一条消息里的一行。
    """
    return f"[使用反馈]({FEEDBACK_URL})"


def with_feedback(content: str) -> str:
    """给文案补上反馈入口（已经有就不重复加）。"""
    if FEEDBACK_URL in content:
        return content
    return f"{content}\n{feedback_line()}"


def tip(content: str, rows: Sequence[Sequence[Button]] = ()) -> List[Message]:
    """一句提示 + 下一步按钮（错误/冷却/买不起这类短回复统一走这里）。

    按钮由调用方按场景给（``rows`` 要写具体的出口，别留裸文本）。
    正文与「使用反馈」是**同一条 markdown** 里的相邻两行，不会拆成两条消息。
    """
    return panel(with_feedback(content), rows)


def with_image(image: Optional[bytes], messages: Sequence[Message]) -> List[Message]:
    """图 + 文案 + 按钮合成**一条**消息。

    正文里的 ``markdown`` 段降级成 ``text`` 段：桥接端会把 text 段拼进同一条
    markdown，而 markdown 段和图片段混发时会被吞掉（小猪那边验证过）。
    """
    out: List[Message] = []
    if image is not None:
        out.append(_image_msg(image))
    for msg in messages:
        if msg.type == "markdown" and isinstance(msg.data, dict):
            out.append(Message(type="text", data=str(msg.data.get("content", ""))))
        else:
            out.append(msg)
    return out


GROUP_NAV_PREFIX = "本群"


def nav(rows: Sequence[Sequence[Button]]) -> List[List[Button]]:
    """排行面板的导航行：私聊去掉「本群…」按钮，群聊原样保留。"""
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
    """在**第一条文字消息**末尾追加一段文字（原地修改并返回）。

    用途：抛竿/敲木鱼之后要补一句钥匙碎片提示。以前这里只认 ``msgs[0]``，
    但图文混排时第一条是图片段（``with_image`` 会把 markdown 降级成 text），
    追加就静默失效了。现在按「第一条能写字的消息」找：markdown 或 text 都行。

    没有可写的段（纯图片 / 空列表）就原样返回，不冒险。
    """
    if not tail or not msgs:
        return msgs

    for index, msg in enumerate(msgs):
        if msg.type == "markdown" and isinstance(msg.data, dict):
            if not isinstance(msg.data.get("content"), str):
                continue
            msgs[index] = Message(
                type="markdown",
                data={**msg.data, "content": f"{msg.data['content']}{tail}"},
            )
            return msgs
        if msg.type == "text" and isinstance(msg.data, str):
            msgs[index] = Message(type="text", data=f"{msg.data}{tail}")
            return msgs
    return msgs


def hr() -> str:
    """分隔线。"""
    return "***"
