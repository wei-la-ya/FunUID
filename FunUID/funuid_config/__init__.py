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
