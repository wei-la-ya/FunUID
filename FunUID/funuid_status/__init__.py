"""FunUID 状态卡：挂到「core 状态」里。

只查本地库、不调外部接口 —— 状态卡是并发渲染的，慢函数会拖垮整张图。
"""

from PIL import Image

from gsuid_core.status.plugin_status import register_status

from ..utils.database.models import FunMerit, FunFishRecord
from ..utils.resource.RESOURCE_PATH import ICON_PATH


async def get_merit_users() -> int:
    """有功德记录的用户数。"""
    rows = await FunMerit.select_rows()
    return len(rows) if rows else 0


async def get_fish_records() -> int:
    """图鉴总条目数。"""
    rows = await FunFishRecord.select_rows()
    return len(rows) if rows else 0


def register() -> None:
    icon = Image.open(ICON_PATH) if ICON_PATH.exists() else Image.new("RGB", (64, 64), "white")
    register_status(
        icon,
        "FunUID",
        {
            "功德用户": get_merit_users,
            "图鉴条目": get_fish_records,
        },
    )


register()
