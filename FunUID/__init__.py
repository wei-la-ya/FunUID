"""FunUID 内层包入口：声明 Plugins 与插件级配置。

框架发现外层 ``__nest__.py`` 后会遍历本包下所有子模块自动 import，
子模块里的 ``@sv.on_xxx`` 因此被触发注册。

**前缀统一为 ``#`` 或 ``/``**：命令必须带其中一个才能触发
（``#抛竿``、``/抛竿``、``#签到``、``/签到`` 都行）。
框架拼前缀是纯字符串相加（``sv.py`` 的 ``_pk = _p + _k``，不加空格），
所以命令词本身保持裸词，前缀由这里统一加。

配套约定：

- 按钮走 Core 自己的规则：``data`` 保持裸命令，前缀写在 ``Button.prefix`` 上，由
  ``segment.process_buttons`` 拼到 ``data`` 前面（``utils/msg.btn`` 只写前缀）；
- 可交互文本 / 文案没有这种机制，由 ``utils/msg.cmd_text`` 按同一个前缀拼；
- 前缀值统一取 Core 的 ``get_plugin_available_prefix("FunUID")``，不写死 ``#``；
- 帮助图 / 文案里的示例仍写 ``#命令``（默认前缀）。
"""

from gsuid_core.sv import Plugins

from .version import FunUID_version

Plugins(
    name="FunUID",
    prefix=["#", "/"],
    force_prefix=["#", "/"],
    allow_empty_prefix=False,
    alias=["funuid"],
)

# 运行时适配：QQ Bot 发 markdown + 按钮，OneBot 等自动降级成纯文本。
# 各模块用 utils/botfilter.FunSV 注册命令（自动带冷却/范围/上下文守卫），
# 消息降级在 utils/msg.py 构造出口完成——不修改任何框架类。

__all__ = ["FunUID_version"]
