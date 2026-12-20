from pathlib import Path

from gsuid_core.logger import logger
from gsuid_core.data_store import get_res_path

MAIN_PATH: Path = get_res_path() / 'FunUID'
MAIN_PATH.mkdir(parents=True, exist_ok=True)
CONFIG_PATH: Path = MAIN_PATH / 'config.json'
SUPERPOWER_PATH: Path = MAIN_PATH / 'superpower.json'
DORO_STATE_PATH: Path = MAIN_PATH / 'doro_state.json'
XIEYIN_IMAGE_PATH: Path = MAIN_PATH / 'xieyin_images'
XIEYIN_IMAGE_PATH.mkdir(parents=True, exist_ok=True)
DORO_IMAGE_PATH: Path = XIEYIN_IMAGE_PATH / 'doro'
def _register_backup_hints() -> None:
    try:
        from gsuid_core.utils.backup.hints import register_backup_path
    except ImportError:
        return
    from ..msg import cmd_text
    register_backup_path('FunUID', 'FunUID/xieyin_images', 'regenerable',
        f"谐音梗题图，可用 {cmd_text('同步谐音梗图')} 从 CNB 重新拉取")
    register_backup_path('FunUID', 'FunUID/xieyin_images/doro', 'regenerable',
        f"Doro 结局资源，可用 {cmd_text('同步Doro资源')} 从 CNB 重新拉取")
    register_backup_path('FunUID', 'FunUID/pig_resources', 'regenerable',
        f"小猪资源，可用 {cmd_text('同步小猪资源')} 重新拉取")
    register_backup_path('FunUID', 'FunUID/config.json', 'config', '插件配置', default_selected=True)
_register_backup_hints()
def _find_plugin_root() -> Path:
    here = Path(__file__).resolve()
    candidates = [here.parents[i] for i in (3, 2, 4) if i < len(here.parents)]
    for candidate in candidates:
        if (candidate / 'resources').is_dir() or (candidate / 'ICON.png').is_file():
            return candidate
    fallback = candidates[0] if candidates else here.parent
    logger.warning(f'[FunUID] 未找到插件根目录（resources/ 与 ICON.png 均缺失），暂用 {fallback}'
        f'；题库种子与图标可能不可用')
    return fallback
PLUGIN_ROOT: Path = _find_plugin_root()
TURTLE_SOUP_PATH: Path = PLUGIN_ROOT / 'resources' / 'turtle_soup.json'
FUN_TESTS_PATH: Path = PLUGIN_ROOT / 'resources' / 'fun_tests.json'
PSYTEST_TESTS_PATH: Path = PLUGIN_ROOT / 'resources' / 'psytest' / 'test_lib'
SEED_PATH: Path = PLUGIN_ROOT / 'resources' / 'superpower_seed.json'
ICON_PATH: Path = PLUGIN_ROOT / 'ICON.png'
