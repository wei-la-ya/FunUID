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

funuid_config: StringConfig = StringConfig('FunUID', CONFIG_PATH, CONFIG_DEFAULT)


def _write_config_and_refresh_feedback() -> None:
    StringConfig.write_config(funuid_config)
    from ..utils.msg import refresh_feedback_cache
    refresh_feedback_cache()


# 只包 funuid_config 实例自身，直接调类方法持久化：热重载重复赋值也只保留一层、不递归。
# set_config / update_config / WebConsole 保存最终都走 write_config，因此缓存只在保存时刷新，发送时不读配置。
funuid_config.write_config = _write_config_and_refresh_feedback
def cfg_bool(key: str) -> bool:
    value = funuid_config.get_config(key)
    return value.data if isinstance(value, GsBoolConfig) else False
def cfg_int(key: str) -> int:
    value = funuid_config.get_config(key)
    return value.data if isinstance(value, GsIntConfig) else 0
def cfg_float(key: str) -> float:
    value = funuid_config.get_config(key)
    if isinstance(value, GsFloatConfig):
        return value.data
    if isinstance(value, GsIntConfig):
        return float(value.data)
    return 0.0
def cfg_str(key: str) -> str:
    value = funuid_config.get_config(key)
    return value.data if isinstance(value, GsStrConfig) else ''
def cfg_list(key: str) -> list[str]:
    value = funuid_config.get_config(key)
    return value.data if isinstance(value, GsListStrConfig) else []
