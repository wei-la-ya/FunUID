from pathlib import Path

from gsuid_core.sv import Plugins

from .version import FunUID_version

Plugins(name='FunUID', prefix=['#', '/'], force_prefix=['#', '/'], allow_empty_prefix=False, alias=['funuid'])
# Core 按 plugins/ 下第一层目录名给 SV 绑定 Plugins；外层目录被改名时补一个同名前缀配置，
# 避免 SV 落到框架默认空前缀模板，把「签到」「商店」等词注册成无前缀触发器。
_OUTER_DIR = Path(__file__).parent.parent.name
if _OUTER_DIR and _OUTER_DIR != 'FunUID':
    Plugins(name=_OUTER_DIR, prefix=['#', '/'], force_prefix=['#', '/'], allow_empty_prefix=False)
__all__ = ['FunUID_version']
