"""FunUID 状态卡：挂到「core 状态」里。

只查本地库、不调外部接口 —— 状态卡是并发渲染的，慢函数会拖垮整张图。
"""

from PIL import Image

from gsuid_core.status.plugin_status import register_status

from ..utils.database.models import FunMerit, FunFishRecord
from ..utils.resource.RESOURCE_PATH import ICON_PATH


async def get_merit_users() -> int:
    """功德账本行数（每群每人一行）。"""
    return await FunMerit.count_rows()


async def get_fish_records() -> int:
    """图鉴收录行数（每人每鱼种一行）。"""
    return await FunFishRecord.count_rows()


async def get_total_catches() -> int:
    """累计钓获次数。"""
    return await FunFishRecord.total_catches()


def register() -> None:
    icon = Image.open(ICON_PATH) if ICON_PATH.exists() else Image.new("RGB", (64, 64), "white")
    register_status(
        icon,
        "FunUID",
        {
            "功德账本": get_merit_users,
            "图鉴收录": get_fish_records,
            "累计钓获": get_total_catches,
        },
    )


register()
