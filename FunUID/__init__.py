"""FunUID 内层包入口：声明 Plugins 与插件级配置。

框架发现外层 ``__nest__.py`` 后会遍历本包下所有子模块自动 import，
子模块里的 ``@sv.on_xxx`` 因此被触发注册。

**前缀统一为 ``#`` 或 ``/``**：命令必须带其中一个才能触发
（``#抛竿``、``/抛竿``、``#签到``、``/签到`` 都行）。
框架拼前缀是纯字符串相加（``sv.py`` 的 ``_pk = _p + _k``，不加空格），
所以命令词本身保持裸词，前缀由这里统一加。

配套约定：

- 按钮的 ``data`` 也会带上 ``#``（``utils/msg.btn`` 自动补），
  这样点按钮等价于用户手动发 ``#命令``；
- 帮助图 / 文案里的示例一律写 ``#命令``。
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

# 配置项 only_qqbot 的真实落点：给 SV.on_* 注入入口守卫，
# 非 QQBot 适配器的事件直接不进入本插件的命令。
from .utils.botfilter import install as _install_bot_guard  # noqa: E402

_install_bot_guard()

__all__ = ["FunUID_version"]
