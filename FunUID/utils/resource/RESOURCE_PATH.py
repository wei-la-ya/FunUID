"""FunUID 路径常量：所有运行时数据统一落在 data/FunUID/ 下。"""

from pathlib import Path

from gsuid_core.data_store import get_res_path

# data/FunUID/
MAIN_PATH: Path = get_res_path() / "FunUID"
MAIN_PATH.mkdir(parents=True, exist_ok=True)

# data/FunUID/config.json —— StringConfig 用
CONFIG_PATH: Path = MAIN_PATH / "config.json"

# data/FunUID/superpower.json —— 超能力题库（抽牌状态）
SUPERPOWER_PATH: Path = MAIN_PATH / "superpower.json"

# 插件自带的题库种子（随插件发布，只读）
# 本文件在 <仓库根>/FunUID/utils/resource/ 下，往上 3 层是 <仓库根>；
# resources 目录就在仓库根（与 FunUID 包同级），所以这里用 parents[3]。
PLUGIN_ROOT: Path = Path(__file__).resolve().parents[3]
SEED_PATH: Path = PLUGIN_ROOT / "resources" / "superpower_seed.json"
ICON_PATH: Path = PLUGIN_ROOT / "ICON.png"
