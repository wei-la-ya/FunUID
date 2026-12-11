"""FunUID 路径常量：所有运行时数据统一落在 data/FunUID/ 下。"""

from pathlib import Path

from gsuid_core.logger import logger
from gsuid_core.data_store import get_res_path

# data/FunUID/
MAIN_PATH: Path = get_res_path() / "FunUID"
MAIN_PATH.mkdir(parents=True, exist_ok=True)

# data/FunUID/config.json —— StringConfig 用
CONFIG_PATH: Path = MAIN_PATH / "config.json"

# data/FunUID/superpower.json —— 超能力题库（抽牌状态）
SUPERPOWER_PATH: Path = MAIN_PATH / "superpower.json"

# 谐音梗外置题图：CNB 资源库浅克隆到这里（运行时下载素材，不进插件包目录）
XIEYIN_IMAGE_PATH: Path = MAIN_PATH / "xieyin_images"
XIEYIN_IMAGE_PATH.mkdir(parents=True, exist_ok=True)


def _register_backup_hints() -> None:
    """告诉框架 data/ 下哪些是可重新下载的资源（WebConsole 备份建议）。"""
    try:
        from gsuid_core.utils.backup.hints import register_backup_path
    except ImportError:
        return  # 旧 Core 没有该模块，跳过
    from ..msg import cmd_text

    register_backup_path(
        "FunUID", "FunUID/xieyin_images", "regenerable",
        f"谐音梗题图，可用 {cmd_text('同步谐音梗图')} 从 CNB 重新拉取",
    )
    register_backup_path(
        "FunUID", "FunUID/pig_resources", "regenerable",
        f"小猪资源，可用 {cmd_text('同步小猪资源')} 重新拉取",
    )
    register_backup_path(
        "FunUID", "FunUID/config.json", "config", "插件配置", default_selected=True,
    )


_register_backup_hints()

# 插件自带的题库种子（随插件发布，只读）
# 本文件通常在 <仓库根>/FunUID/utils/resource/ 下，往上 3 层是 <仓库根>；
# resources 目录就在仓库根（与 FunUID 包同级）。布局变了（少/多一层目录）
# 时 parents[3] 会指错，这里做存在性校验并尝试常见回退位置。


def _find_plugin_root() -> Path:
    here = Path(__file__).resolve()
    candidates = [here.parents[i] for i in (3, 2, 4) if i < len(here.parents)]
    for candidate in candidates:
        if (candidate / "resources").is_dir() or (candidate / "ICON.png").is_file():
            return candidate
    fallback = candidates[0] if candidates else here.parent
    logger.warning(
        f"[FunUID] 未找到插件根目录（resources/ 与 ICON.png 均缺失），"
        f"暂用 {fallback}；题库种子与图标可能不可用"
    )
    return fallback


PLUGIN_ROOT: Path = _find_plugin_root()
SEED_PATH: Path = PLUGIN_ROOT / "resources" / "superpower_seed.json"
ICON_PATH: Path = PLUGIN_ROOT / "ICON.png"
