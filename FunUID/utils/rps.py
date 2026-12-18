from typing import List

from gsuid_core.models import Message

from .msg import btn, tip, panel, at_panel_head, feedback_line
from .points import award_points
from .cooldown import RoundCooldown
from .playstat import track

HANDS = ('剪刀', '石头', '布')
EMOJI = {'剪刀': '✌️', '石头': '✊', '布': '✋'}
COUNTER = {'剪刀': '石头', '石头': '布', '布': '剪刀'}
_REWARD = 2
_COOLDOWN = RoundCooldown('rps_cooldown')
def _buttons() -> List[List]:
    return [[btn(f'{EMOJI[hand]} {hand}', f'猜拳 {hand}') for hand in HANDS]]
async def play(bot_id: str, user_id: str, group_id: str, text: str, group_chat: bool=True) -> List[Message]:
    at, at_msgs = at_panel_head(user_id, group_chat)
    left = _COOLDOWN.left((bot_id, user_id))
    if left > 0:
        return at_msgs + tip(f'{at}⏳ 猜拳冷却中，还要等 {int(left) + 1} 秒。', [[btn('娱乐菜单', '娱乐菜单')]])
    arg = str(text or '').strip()
    if not arg:
        return at_msgs + panel(f'{at}先出一手', _buttons())
    if arg not in COUNTER:
        return at_msgs + panel(f'{at}只有 剪刀 / 石头 / 布', _buttons())
    mine = COUNTER[arg]
    _COOLDOWN.mark((bot_id, user_id))
    await track('猜拳', bot_id)
    gain, _total = await award_points(user_id, bot_id, group_id, _REWARD)
    content = f'{at}你出：{arg}\n我出：{mine}\n你输了！ 获得{gain}积分。'
    line = feedback_line()
    if line:
        content += f'\n\n> {line}'
    rows = [[btn('再来一局', '猜拳'), btn('井字棋', '井字棋'), btn('五子棋', '五子棋')], [btn('娱乐菜单', '娱乐菜单')]]
    return at_msgs + panel(content, rows)
