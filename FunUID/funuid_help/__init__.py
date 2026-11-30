"""FunUID 帮助入口：不再出帮助图，改成「娱乐菜单」按钮面板。

历史：这里原本调 ``get_new_help`` 渲染一张长图。图里每条命令都要单独排版，
用户还得对着图手打命令；现在统一换成按钮 + ``mqqapi`` 可点击文本，
点一下就把命令发出去，也就不需要那张图了。
"""

import json
from typing import Dict
from pathlib import Path

import aiofiles
from PIL import Image

from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event
from gsuid_core.help.model import PluginHelp
from gsuid_core.help.utils import register_help

from ..utils.adapter import is_rich
from ..utils.help_text import chunked
from ..utils.menu import menu_messages

HELP_PATH = Path(__file__).parent / "help.json"
ICON_PATH = Path(__file__).parent.parent.parent / "ICON.png"

# 命令词不能叫「帮助」：插件已无前缀，sv_help 的 priority=1 会盖掉
# Core 自己那条 on_fullmatch("帮助")，群里打「帮助」就看不到插件一览了。
# 因此用独有词，并且必须是 on_fullmatch——on_command 会连「娱乐帮助xxx」一起吃掉。
HELP_KEYWORDS = ("娱乐菜单", "菜单", "娱乐帮助", "FunUID帮助", "funuid帮助")

sv_help: SV = SV("FunUID 菜单", pm=6, priority=1)


async def get_help_data() -> Dict[str, PluginHelp]:
    """命令清单（仍在，给 core 的插件一览与自检脚本用）。"""
    async with aiofiles.open(HELP_PATH, "rb") as file:
        return json.loads(await file.read())


@sv_help.on_fullmatch(HELP_KEYWORDS, block=True)
async def funuid_menu(bot: Bot, ev: Event) -> None:
    """娱乐菜单。

    - QQ Bot：按钮面板，点一下直接发命令
    - OneBot 等没有按钮的适配器：发分段纯文本帮助（带说明和〔主人〕标记）
    """
    if not is_rich(str(ev.bot_id)):
        for piece in chunked():
            await bot.send(piece)
        return
    await bot.send(menu_messages())


def register() -> None:
    icon = Image.open(ICON_PATH) if ICON_PATH.exists() else Image.new("RGB", (64, 64))
    register_help("FunUID", HELP_KEYWORDS[0], icon)


register()
