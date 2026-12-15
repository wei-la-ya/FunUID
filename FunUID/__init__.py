from gsuid_core.sv import Plugins

from .version import FunUID_version

Plugins(name='FunUID', prefix=['#', '/'], force_prefix=['#', '/'], allow_empty_prefix=False, alias=['funuid'])
__all__ = ['FunUID_version']
