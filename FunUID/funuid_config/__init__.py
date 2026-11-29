"""FunUID 配置读取封装。

统一从这里取配置，业务代码不直接摸 ``StringConfig``，也不用到处写 ``.data``。

**为什么用 isinstance 而不是 getattr**：插件代码红线禁止 ``getattr(obj, name, default)`` 兜底
（它会掩盖类型问题）。这里用 ``isinstance`` 守卫到具体配置类型，类型链完整，
配置项类型配错时也只会得到该类型的零值，而不是静默拿到错误类型。
"""

from gsuid_core.utils.plugins_config.models import (
    GsIntConfig,
    GsStrConfig,
    GsBoolConfig,
    GsFloatConfig,
    GsListStrConfig,
)
from gsuid_core.utils.plugins_config.gs_config import StringConfig

from .config_default import CONFIG_DEFAULT
from ..utils.resource.RESOURCE_PATH import CONFIG_PATH

funuid_config: StringConfig = StringConfig("FunUID", CONFIG_PATH, CONFIG_DEFAULT)


def cfg_bool(key: str) -> bool:
    """读布尔配置；键不存在或类型不符时返回 False。"""
    value = funuid_config.get_config(key)
    return value.data if isinstance(value, GsBoolConfig) else False


def cfg_int(key: str) -> int:
    """读整数配置；键不存在或类型不符时返回 0。"""
    value = funuid_config.get_config(key)
    return value.data if isinstance(value, GsIntConfig) else 0


def cfg_float(key: str) -> float:
    """读浮点配置；整数配置也能读（自动升为 float）。"""
    value = funuid_config.get_config(key)
    if isinstance(value, GsFloatConfig):
        return value.data
    if isinstance(value, GsIntConfig):
        return float(value.data)
    return 0.0


def cfg_str(key: str) -> str:
    """读字符串配置；键不存在或类型不符时返回空串。"""
    value = funuid_config.get_config(key)
    return value.data if isinstance(value, GsStrConfig) else ""


def cfg_list(key: str) -> list[str]:
    """读字符串列表配置；键不存在或类型不符时返回空列表。"""
    value = funuid_config.get_config(key)
    return value.data if isinstance(value, GsListStrConfig) else []
