from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event

from ..utils.menu import minigame_menu_messages
from ..utils.botfilter import FunSV

sv_minigame: SV = FunSV('FunUID 小游戏菜单', pm=6, priority=5)
@sv_minigame.on_fullmatch(('小游戏菜单', '小游戏'), block=True)
async def minigame_menu(bot: Bot, ev: Event) -> None:
    await bot.send(minigame_menu_messages())
