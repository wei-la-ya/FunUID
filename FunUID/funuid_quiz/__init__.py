from gsuid_core.bot import Bot
from gsuid_core.models import Event
from gsuid_core.sv import SV

from ..utils.botfilter import FunSV
from ..utils.event_fields import gid
from ..utils.fun_tests import answer, list_tests, quit_test, random_test, start_test

sv_funquiz: SV = FunSV('FunUID 趣味测试', pm=6, priority=5)


@sv_funquiz.on_fullmatch('趣味测试', block=True)
async def funquiz_menu(bot: Bot, ev: Event) -> None:
    await bot.send(list_tests())


@sv_funquiz.on_command('趣味测试分类', block=True)
async def funquiz_category(bot: Bot, ev: Event) -> None:
    await bot.send(list_tests(str(ev.text or '')))


@sv_funquiz.on_command('趣味测试开始', block=True)
async def funquiz_start(bot: Bot, ev: Event) -> None:
    messages, at_sender = await start_test(str(ev.bot_id), str(ev.user_id), str(ev.text or ''), group_id=gid(ev))
    await bot.send(messages, at_sender=at_sender)


@sv_funquiz.on_command('趣味测试随机', block=True)
async def funquiz_random(bot: Bot, ev: Event) -> None:
    messages, at_sender = await random_test(str(ev.bot_id), str(ev.user_id), str(ev.text or ''), group_id=gid(ev))
    await bot.send(messages, at_sender=at_sender)


@sv_funquiz.on_command('趣味测试答', block=True)
async def funquiz_answer(bot: Bot, ev: Event) -> None:
    messages, at_sender = await answer(str(ev.bot_id), str(ev.user_id), str(ev.text or ''), group_id=gid(ev))
    await bot.send(messages, at_sender=at_sender)


@sv_funquiz.on_fullmatch('退出趣味测试', block=True)
async def funquiz_quit(bot: Bot, ev: Event) -> None:
    await bot.send(quit_test(str(ev.bot_id), str(ev.user_id), group_id=gid(ev)))
