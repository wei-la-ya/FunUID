"""FunUID 帮助入口。

两条路，按适配器走：

- **QQ Bot**（有按钮）：``#娱乐菜单`` 发按钮面板，点一下直接开玩；
- **OneBot 等没有按钮引导**：改发 core 的帮助图（``get_new_help``），
  图里按 ``help.json`` 的 ``pm`` 字段区分主人与普通用户，
  主人能看到「主人命令」分组，普通用户看不到。

帮助图由框架渲染并缓存，插件不自己画。
"""

import json
from typing import Dict, Union
from pathlib import Path

import aiofiles
from PIL import Image

from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event
from gsuid_core.help.model import PluginHelp
from gsuid_core.help.utils import register_help
from gsuid_core.status.plugin_status import register_status
from gsuid_core.help.draw_new_plugin_help import get_new_help

from ..version import FunUID_version
from ..utils.menu import EXTRA_LINKS, ALL_FEATURES, menu_messages
from ..utils.adapter import is_rich
from ..utils.botfilter import FunSV

HELP_PATH = Path(__file__).parent / "help.json"
ICON_PATH = Path(__file__).parent.parent.parent / "ICON.png"

# 命令词不能叫「帮助」：插件已带 # 前缀，sv_help 的 priority=1 会盖掉
# Core 自己那条 on_fullmatch("帮助")，群里打「帮助」就看不到插件一览了。
HELP_KEYWORDS = ("娱乐菜单", "菜单", "娱乐帮助", "FunUID帮助", "funuid帮助")

sv_help: SV = FunSV("FunUID 菜单", pm=6, priority=1)


async def get_help_data() -> Dict[str, PluginHelp]:
    """命令清单（core 帮助一览与帮助图共用）。"""
    async with aiofiles.open(HELP_PATH, "rb") as file:
        return json.loads(await file.read())


async def help_image(pm: int = 6) -> Union[str, bytes]:
    """按用户权限渲染 core 帮助图（``pm`` 越小权限越高）。"""
    icon = Image.open(ICON_PATH) if ICON_PATH.exists() else Image.new("RGB", (128, 128))
    return await get_new_help(
        plugin_name="FunUID",
        plugin_info={f"v{FunUID_version}": ""},
        plugin_icon=icon,
        plugin_help=await get_help_data(),
        # help.json 里的 eg 已经自带 # 前缀，这里不能再拼一次（否则显示 ##抛竿）
        plugin_prefix="",
        help_mode="light",
        pm=pm,
        enable_cache=True,
    )


@sv_help.on_fullmatch(HELP_KEYWORDS, block=True)
async def funuid_menu(bot: Bot, ev: Event) -> None:
    """娱乐菜单 / 帮助。

    - 有按钮的适配器：按钮面板
    - 没有按钮的适配器：core 帮助图（主人/普通用户各一份）
    """
    if is_rich(str(ev.bot_id)):
        await bot.send(menu_messages())
        return
    await bot.send(await help_image(int(ev.user_pm)))


async def _status_version() -> str:
    return f"v{FunUID_version}"


async def _status_features() -> int:
    return len(ALL_FEATURES) + len(EXTRA_LINKS)


async def _status_help_groups() -> int:
    return len(await get_help_data())


def register() -> None:
    icon = Image.open(ICON_PATH) if ICON_PATH.exists() else Image.new("RGB", (64, 64))
    register_help("FunUID", HELP_KEYWORDS[0], icon)
    register_status(
        icon,
        "FunUID",
        {
            "版本": _status_version,
            "玩法入口": _status_features,
            "帮助分组": _status_help_groups,
        },
    )


register()
