import json
import re
from typing import Dict, Union
from pathlib import Path

import aiofiles
from PIL import Image

from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event
from gsuid_core.help.model import PluginHelp
from gsuid_core.help.utils import register_help
from gsuid_core.help.draw_new_plugin_help import get_new_help

from ..version import FunUID_version
from ..utils.menu import menu_messages
from ..utils.adapter import is_rich
from ..utils.botfilter import FunSV

HELP_PATH = Path(__file__).parent / 'help.json'
ICON_PATH = Path(__file__).parent.parent.parent / 'ICON.png'
HELP_KEYWORDS = ('娱乐菜单', '菜单', '娱乐帮助', 'FunUID帮助', 'funuid帮助')
sv_help: SV = FunSV('FunUID 菜单', pm=6, priority=1)
async def get_help_data() -> Dict[str, PluginHelp]:
    from ..utils.msg import cmd_text, cmd_prefix, command_start
    async with aiofiles.open(HELP_PATH, 'rb') as file:
        data = json.loads(await file.read())
    pref = f'{command_start()}{cmd_prefix()}'
    for group in data.values():
        if pref != '#':
            desc = group.get('desc')
            if isinstance(desc, str) and '#' in desc:
                group['desc'] = re.sub(r'(?<![\w#])#(?=\S)', lambda _: pref, desc)
        for item in group.get('data', []):
            item['eg'] = cmd_text(item.get('eg', ''))
    return data
async def help_image(pm: int=6) -> Union[str, bytes]:
    if ICON_PATH.exists():
        with Image.open(ICON_PATH) as im:
            icon = im.convert('RGBA')
    else:
        icon = Image.new('RGBA', (128, 128))
    return await get_new_help(plugin_name='FunUID', plugin_info={f'v{FunUID_version}': ''}, plugin_icon=icon,
        plugin_help=await get_help_data(), plugin_prefix='', help_mode='light', pm=pm, enable_cache=True)
@sv_help.on_fullmatch(HELP_KEYWORDS, block=True)
async def funuid_menu(bot: Bot, ev: Event) -> None:
    if is_rich(str(ev.bot_id)):
        await bot.send(menu_messages())
        return
    await bot.send(await help_image(int(ev.user_pm)))
def register() -> None:
    from ..utils.msg import cmd_text
    if ICON_PATH.exists():
        with Image.open(ICON_PATH) as im:
            icon = im.convert('RGBA')
    else:
        icon = Image.new('RGBA', (64, 64))
    register_help('FunUID', cmd_text(HELP_KEYWORDS[0]), icon)
register()
