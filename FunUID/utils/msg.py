"""FunUID 消息渲染：统一 Markdown + 原生按钮的发送形态。

关键点（实测自 GsCore 的 MdAtTool 插件）：
  必须构造 ``Message(type="markdown", data={"content": ...})``。
  不能直接用 ``MessageSegment.markdown(字符串)`` —— 它的 data 是字符串，
  QQ 官方 API 要求 ``{"content": str}`` 对象，否则发送失败。
"""

import re
from typing import Dict, List, Tuple, Literal, Optional, Sequence
from dataclasses import dataclass

import msgspec

from gsuid_core.models import Message
from gsuid_core.message_models import Button

from .adapter import is_rich, md_to_plain, current_bot_id


@dataclass
class ActionResult:
    """消息结果与是否完成业务动作，供后置奖励按状态决策。"""

    messages: List[Message]
    succeeded: bool = False


# QQBotfork（>= dd69927c80）支持按条关闭全局按钮：
# 在 text / markdown 正文里放这个标记，适配器发送前会剥掉它并跳过全局按钮。
NO_BTN_MARK = "[[NO_BTN]]"

# 只含一个官方艾特标签的段（with_image 把它提到图片之前）
_AT_ONLY_RE = re.compile(r'<qqbot-at-user id="[^"]*" />')


def _small_button() -> bool:
    """是否给按钮传 ``small``（小按钮）。"""
    from ..funuid_config import cfg_bool

    return cfg_bool("small_button")


def _no_btn_enabled() -> bool:
    """是否给本条消息关掉适配器的全局按钮。"""
    from ..funuid_config import cfg_bool

    return cfg_bool("no_global_button")


def _with_no_btn(content: str) -> str:
    """按配置在正文末尾补上 NO_BTN 标记（已存在就不重复加）。

    标记只给 QQBotfork 看；非富适配器（OneBot 等）不加，免得白占字符。
    """
    if not content or NO_BTN_MARK in content or not _no_btn_enabled() or not is_rich(current_bot_id()):
        return content
    return f"{content}{NO_BTN_MARK}"


def _finish(messages: List[Message]) -> List[Message]:
    """构造出口：非富适配器（OneBot 等）就地降级成纯文本 + 命令提示。

    **只影响本插件构造的消息**——不 patch 框架 ``Bot.send``，其他插件与
    Core 自身的发送行为不受任何影响（旧实现的全局补丁见审核 P0-1）。
    适配器来源是 contextvar：命令 handler 由 ``botfilter.FunSV`` 守卫层设置，
    后台任务创建时拷贝上下文，跨会话推送用 ``adapter.adapter_context`` 显式切换。
    """
    if is_rich(current_bot_id()):
        return messages
    from .adapter import degrade

    result = degrade(messages)
    return result if isinstance(result, list) else messages


def _image_msg(image: bytes) -> Message:
    """图片字节 → base64 图片段（各玩法共用）。"""
    import base64

    return Message(type="image", data=f"base64://{base64.b64encode(image).decode()}")


def no_btn_segments() -> List[Message]:
    """图片单独发时用来带上 NO_BTN 标记的空文本段。

    适配器在 sendMsg 入口按「整条消息」判定：只要任意一段带标记，
    本条就不加全局按钮；标记会被剥掉，这段文本本身不留痕迹。
    非富适配器没有全局按钮这回事，直接不给段。
    """
    if not _no_btn_enabled() or not is_rich(current_bot_id()):
        return []
    return [Message(type="text", data=NO_BTN_MARK)]


def text_msg(data: str) -> Message:
    """纯文本消息：统一走这里，才能带上 NO_BTN 标记。"""
    if not is_rich(current_bot_id()):
        return Message(type="text", data=md_to_plain(data))
    return Message(type="text", data=_with_no_btn(data))


# ── 命令前缀：按钮 data / 可交互文本发出去的命令，必须带 Core 当前认的前缀才触发 ──
# 各玩法不写死 "#"，统一在这里拼（Core 的前缀规则见 sv.py 的 SV._on）。
_PLUGIN_NAME = "FunUID"
# 拿不到任何依据时兜底用的前缀（插件自己声明的默认值，见 FunUID/__init__.py）。
_DEFAULT_PREFIX = "#"
# 调用方历史上写死的前缀：拼之前先剥掉，再按 Core 当前的规则补回去。
_HARDCODED_PREFIXES = "#/"
# 这些触发器不参与前缀展开（sv.py 的 _PREFIXLESS_TYPES），扫的时候跳过。
_PREFIXLESS_TYPES = ("file", "meta", "message")


def _registered_prefixes() -> List[str]:
    """FunUID 已注册触发器实际在用的前缀（去重，顺序不保证）。"""
    from gsuid_core.sv import SL

    plugin = SL.plugins.get(_PLUGIN_NAME)
    if plugin is None:
        return []
    found: List[str] = []
    for sv in SL.lst.values():
        if getattr(sv, "plugins", None) is not plugin:
            continue
        for triggers in sv.TL.values():
            for trigger in triggers.values():
                if trigger.type in _PREFIXLESS_TYPES:
                    continue
                if trigger.prefix not in found:
                    found.append(trigger.prefix)
    return found


def _config_prefixes() -> List[str]:
    """插件配置里声明的前缀，按声明顺序（照 ``SV._on`` 的展开算法，去掉空串）。

    不用 ``get_plugin_available_prefix``：它在「force_prefix 空、prefix 非空」时
    会返回空串，而那种配置下命令其实必须带 prefix。
    """
    from gsuid_core.sv import SL

    plugin = SL.plugins.get(_PLUGIN_NAME)
    if plugin is None:
        return []
    prefixes = [item for item in plugin.prefix if item]
    if not plugin.disable_force_prefix:
        prefixes += [item for item in plugin.force_prefix if item]
    return prefixes


def _config_prefix() -> str:
    """没注册到触发器时的退路：按配置算。"""
    declared = _config_prefixes()
    if declared:
        return declared[0]
    from gsuid_core.sv import SL

    plugin = SL.plugins.get(_PLUGIN_NAME)
    # 一个前缀都没声明：允许空前缀就是裸命令；否则不会有任何命令能触发，兜底用默认。
    if plugin is not None and plugin.allow_empty_prefix:
        return ""
    return _DEFAULT_PREFIX


def cmd_prefix() -> str:
    """当前生效的插件命令前缀（空串 = 关掉了默认前缀，裸命令就能触发）。

    先看**已经注册进 Core 的触发器**实际认哪些前缀，再按配置声明顺序挑一个：
    WebConsole 改前缀只更新 ``Plugins`` 对象，触发器要等重载插件才重新注册，
    中间这段「配置」和「真能触发的命令」对不上，按触发器算才不会点不动。
    """
    registered = _registered_prefixes()
    if not registered:
        return _config_prefix()
    # SV._on 用 set() 展开前缀，注册顺序不固定，直接取「第一个注册的」会在 # 和 / 之间跳。
    for candidate in _config_prefixes():
        if candidate in registered:
            return candidate
    for prefix in registered:
        if prefix:
            return prefix
    return ""


def command_start() -> str:
    """Core 核心配置的「命令起始符」：handler 入口先剥掉它，不带整条丢弃。"""
    try:
        from gsuid_core.handler import command_start as starts
    except Exception:  # noqa: BLE001 - 拿不到就当没配
        return ""
    for start in starts or []:
        if start:
            return str(start)
    return ""


def cmd_text(command: str) -> str:
    """把命令拼成「现在发出去真能触发」的文本：命令起始符 + 插件前缀 + 命令词。

    调用方写死的前缀（``#`` / ``/``）先剥掉，再按 Core 当前的规则补回去。
    """
    body = str(command or "").lstrip(_HARDCODED_PREFIXES)
    return f"{command_start()}{cmd_prefix()}{body}"


def strip_prefix(text: str) -> str:
    """去掉命令起始符与插件前缀，还原成裸命令词（冷却键用）。"""
    body = str(text or "").strip()
    start = command_start()
    if start and body.startswith(start):
        body = body[len(start) :]
    prefix = cmd_prefix()
    if prefix and body.startswith(prefix):
        body = body[len(prefix) :]
    return body.lstrip(_HARDCODED_PREFIXES)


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
    return _finish(msg)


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

    **前缀**：回调(1) / 命令(2) 按钮的 ``data`` 会作为「用户消息」回流，所以这里
    统一走 ``cmd_text``——按 Core 当前的前缀规则拼（命令起始符 + 插件前缀），
    调用方照旧写裸命令 ``btn("抛竿", "抛竿")`` 即可；写死 ``#`` 的会被剥掉重拼。
    两类不拼：``action == 0 / -1``（跳转 / 自适应，data 不是命令）

    **enter 规范（由调用方显式传入，不在这里猜）**：

    - 命令还要用户补内容的（``#评论``、``#抢答``、``#小猪图鉴详情`` 这类）
      → ``enter=False``：点了只把 ``#命令 `` 填进输入框，等用户打字再发；
    - 命令本身已经完整（``#抛竿``、``#购买 线香 2``、``#通过评论 3``、``#出售 全部``）
      → ``enter=True``（**默认值就是 True**，所以绝大多数按钮不用写）。

    想强调"这条点了会直接发出去"，可以在调用处显式写 ``enter=True``；
    需要用户补内容的**必须**显式写 ``enter=False``（默认不会帮你猜）。
    """
    # 回调(1)/命令(2)按钮的 data 都会作为「用户消息」回流，必须带 Core 当前认的前缀
    # 才触发（格子 payload 也一样，正则侧写 ^#? 兼容两种）。
    if action in (1, 2) and data:
        data = cmd_text(data)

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
    """单独的按钮消息（图文混排时按钮要单独一段）。

    非富适配器上降级成一条「可用命令」文本段。
    """
    message = Message(
        type="buttons",
        data=[[_button_payload(button) for button in row] for row in nav(rows) if row],
    )
    finished = _finish([message])
    return finished[0] if finished else Message(type="text", data="")


def panel(content: str, rows: Sequence[Sequence[Button]]) -> List[Message]:
    """Markdown 面板 + 按钮行（私聊自动去掉「本群…」群-only 入口）。"""
    payload_rows = [[_button_payload(button) for button in row] for row in nav(rows) if row]
    messages: List[Message] = [Message(type="markdown", data={"content": _with_no_btn(content)})]
    if payload_rows:
        messages.append(Message(type="buttons", data=payload_rows))
    return _finish(messages)


# 使用反馈入口：**默认关闭**，按需开（配置 feedback_enable）；文案与链接可改
FEEDBACK_TEXT = "使用反馈"
FEEDBACK_URL = "https://pd.qq.com/s/ebsqfd5e5?b=9"


def feedback_line() -> str:
    """反馈入口：md 超链接一行（原生 md 支持超链接，同一条消息内可点）。

    默认关闭：``feedback_enable`` 打开才有；文案走 ``feedback_text``、链接走
    ``feedback_url``，链接留空也不显示。关闭时返回空串，调用方按需判断。
    桥接端 md-flase 已保护超链接不被抽成单独链接消息，这里保持超链接语法。
    """
    from ..funuid_config import cfg_str, cfg_bool

    if not cfg_bool("feedback_enable"):
        return ""
    url = cfg_str("feedback_url").strip()
    if not url:
        return ""
    text = cfg_str("feedback_text").strip() or FEEDBACK_TEXT
    return f"[{text}]({url})"


def with_feedback(content: str) -> str:
    """给文案补上反馈入口（关闭 / 链接为空 / 已经有，都原样返回）。"""
    line = feedback_line()
    if not line or line in content:
        return content
    return f"{content}\n{line}"


def tip(content: str, rows: Sequence[Sequence[Button]] = ()) -> List[Message]:
    """一句提示 + 下一步按钮（错误/冷却/买不起这类短回复统一走这里）。

    按钮由调用方按场景给（``rows`` 要写具体的出口，别留裸文本）。
    正文与「使用反馈」是**同一条 markdown** 里的相邻两行，不会拆成两条消息。
    """
    return panel(with_feedback(content), rows)


def with_image(image: Optional[bytes], messages: Sequence[Message]) -> List[Message]:
    """图 + 文案 + 按钮合成**一条**消息，开头的艾特段排在图片之前。

    正文里的 ``markdown`` 段降级成 ``text`` 段：桥接端会把 text 段拼进同一条
    markdown，而 markdown 段和图片段混发时会被吞掉（小猪那边验证过）。
    桥接按段序拼正文（图片也是内联进正文的），所以艾特要真在开头，
    就得把开头的艾特段提到图片段前面。
    """
    pending = list(messages)
    out: List[Message] = []
    while pending and _is_at_head(pending[0]):
        out.append(_nl_tail(_as_text(pending.pop(0))))
    if image is not None:
        out.append(_image_msg(image))
    for msg in pending:
        item = _as_text(msg)
        if item.type == "text" and isinstance(item.data, str):
            # 桥接按段序直接拼正文：图片/上一段结尾不换行的话，
            # 下一段的 ## 标题、> 引用会粘在上一行里变成字面符号
            if out and out[-1].type == "image" and not item.data.startswith("\n"):
                item = Message(type="text", data="\n" + item.data)
            item = _nl_tail(item)
        out.append(item)
    return _finish(out)


def _nl_tail(msg: Message) -> Message:
    if msg.type == "text" and isinstance(msg.data, str) and not msg.data.endswith("\n"):
        return Message(type="text", data=msg.data + "\n")
    return msg


def _as_text(msg: Message) -> Message:
    if msg.type == "markdown" and isinstance(msg.data, dict):
        return Message(type="text", data=str(msg.data.get("content", "")))
    return msg


def _is_at_head(msg: Message) -> bool:
    """是否是「只含一个艾特」的段（at 段或纯艾特标签的文本段）。"""
    if msg.type == "at":
        return True
    if msg.type not in ("markdown", "text"):
        return False
    data = msg.data
    text = data.get("content", "") if isinstance(data, dict) else data
    return bool(_AT_ONLY_RE.fullmatch(str(text).strip()))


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

    # 追加的尾巴也可能带 markdown（碎片提示的 **加粗** / > 引用）：
    # 非富适配器上先拍平，别让 OneBot 用户看到裸符号。
    if not is_rich(current_bot_id()):
        tail = md_to_plain(tail)
        if not tail:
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


def inline(label: str, command: str) -> str:
    """QQ 官方 bot 可交互文本：点了等于发送 command。

    官方文本交互语法 ``<qqbot-cmd-input text show reference>``（text/show 需 urlencode）。
    mqqapi://aio/inlinecmd 是客户端/fork 语法，官方 API 会 40011021 拒收整条。
    命令按 Core 当前的前缀规则拼（``cmd_text``），调用方写死 ``#`` 的会被剥掉重拼。
    """
    from urllib.parse import quote

    return f'<qqbot-cmd-input text="{quote(cmd_text(command))}" show="{quote(label)}" reference="false" />'


def _md_command(command: str) -> str:
    """mqqapi 链接里 ``command`` 参数的转义。

    - **ASCII 一律按 URL 规则转义**，只留 ``A-Za-z0-9-._~`` 原样：``#`` → ``%23``
      （不转义会被当成 URL 片段，command 和 enter/reply 一起丢），``&`` ``=`` ``?``
      ``+`` ``%`` 空格 ``(`` ``)`` 同理——前缀不管配成哪个 ASCII 字符都不会破坏链接；
    - **非 ASCII 的空白 / 控制 / 格式字符也转义**（U+3000、NBSP、U+2028、零宽字符）：
      留在链接里会被 markdown / URL 解析吃掉；
    - 其余非 ASCII（中文、emoji）保持原样——客户端对原样中文是认的。
    """
    import unicodedata
    from urllib.parse import quote

    out = []
    for ch in command:
        if ord(ch) < 128 or ch.isspace() or unicodedata.category(ch) in ("Cc", "Cf", "Cs"):
            out.append(quote(ch, safe=""))
        else:
            out.append(ch)
    return "".join(out)


def inline_md(label: str, command: str) -> str:
    """QQ 可交互文本（markdown 超链接形态）：点了等于直接发送 command。

    ``[展示文本](mqqapi://aio/inlinecmd?command=发送文本&enter=true&reply=false)``
    —— 客户端/fork 私有语法，官方文档不写；走 markdown 段发出，私聊点了直接发送。

    命令按 Core 当前的前缀规则拼（``cmd_text``），再按 ``_md_command`` 转义。
    """
    encoded = _md_command(cmd_text(command))
    return f"[{label}](mqqapi://aio/inlinecmd?command={encoded}&enter=true&reply=false)"


def at_tag(user_id: str) -> str:
    """QQ 官方 bot 艾特标签：``<qqbot-at-user id=openid />``。

    旧 ``<@openid>`` / ``<@!openid>`` 已弃用（会被客户端吞掉），见官方文本交互文档。
    """
    return f'<qqbot-at-user id="{user_id}" />'


def at_head(user_id: str, rich: bool) -> List[Message]:
    """图文消息开头的艾特首段（配合 ``with_image``，排在图片之前）。

    QQ 用 **text** 段而不是 markdown 段：桥接把 text 段按序拼进同一条 markdown，
    独立 markdown 段会被拆成另一条消息。OneBot 用原生 at 段。
    纯文本面板（无图）请直接把 ``at_tag`` 放在正文开头，别用这个。
    """
    if rich:
        return [Message(type="text", data=at_tag(user_id))]
    return [Message(type="at", data=user_id)]


def at_panel_head(user_id: str, group: bool) -> Tuple[str, List[Message]]:
    """无图面板开头的艾特（图文版见 ``at_head``）。

    富适配器群聊：官方 at 标签放正文第一行，返回前缀串（拼进 content 开头）；
    非富适配器群聊：另起一个原生 at 段；私聊不艾特。
    多人同群各玩各的时，靠开头这个艾特分清哪条回复是谁的；有艾特就不必再写昵称。
    """
    if not group or not user_id:
        return "", []
    if is_rich():
        return at_tag(user_id) + "\n", []
    return "", [Message(type="at", data=user_id)]
