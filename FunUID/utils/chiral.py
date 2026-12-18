import re
import time
import base64
import asyncio
from typing import Set, Dict, List, Tuple, Optional
from dataclasses import dataclass

import httpx

from gsuid_core.bot import Bot
from gsuid_core.logger import logger
from gsuid_core.models import Message

from .msg import btn, tip, panel, at_head, cmd_text, with_image, at_panel_head
from .points import award_points
from .adapter import is_rich
from .playstat import track
from .lifecycle import TaskGroup
from ..funuid_config import cfg_int, cfg_str, cfg_bool

DEFAULT_API = 'https://carbon.crystelf.top'
API_PATH = '/captcha/chiralCarbon/getChiralCarbonCaptcha'
_SPLIT = re.compile('[,，、\\s]+')

@dataclass
class Round:
    regions: Set[str]
    image: bytes
    bot: Optional[Bot] = None
    attempts: int = 0
    started_at: float = 0.0
    done: bool = False
ROUNDS: Dict[Tuple[str, str, str], Round] = {}
_ROUNDS_MAX = 500
TASKS = TaskGroup('手性碳')
def _key(bot_id: str, group_id: str, user_id: str) -> Tuple[str, str, str]:
    return (bot_id, group_id, '') if group_id else (bot_id, '', user_id)
def _timeout_seconds() -> int:
    return max(10, cfg_int('chiral_timeout') or 120)
def _max_attempts() -> int:
    return max(1, cfg_int('chiral_attempts') or 3)
async def fetch_question() -> Optional[Tuple[bytes, List[str]]]:
    url = (cfg_str('chiral_api_url').strip() or DEFAULT_API).rstrip('/')
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(f'{url}{API_PATH}', json={'answer': True, 'hint': cfg_bool('chiral_hint')})
        if resp.status_code != 200:
            logger.warning(f'[FunUID] 手性碳 API HTTP {resp.status_code}')
            return None
        body = resp.json()
    except (httpx.HTTPError, ValueError) as exc:
        logger.warning(f'[FunUID] 手性碳 API 请求失败: {exc}')
        return None
    if not isinstance(body, dict):
        return None
    inner = body.get('data')
    if isinstance(inner, dict) and isinstance(inner.get('data'), dict):
        inner = inner['data']
    if not isinstance(inner, dict):
        return None
    b64 = inner.get('base64')
    regions = inner.get('regions')
    if not isinstance(b64, str) or not isinstance(regions, list):
        return None
    if b64.startswith('data:'):
        b64 = b64.split(',', 1)[1]
    try:
        image = base64.b64decode(b64)
    except ValueError:
        return None
    answer = [str(r).strip().upper() for r in regions if str(r).strip()]
    if not image or not answer:
        return None
    return (image, answer)
def normalize(text: str) -> List[str]:
    import unicodedata
    plain = unicodedata.normalize('NFKC', str(text or ''))
    return [part for part in _SPLIT.split(plain.strip().upper()) if part]
def judge(user: List[str], correct: Set[str], hard: bool) -> bool:
    picked = set(user)
    if not picked:
        return False
    return correct.issubset(picked) if hard else bool(correct & picked)
def _prompt(region_count: int) -> str:
    lines = ['上图中有一块或多块区域含有手性碳原子（连四个不同基团的碳）。',
        f"发 `{cmd_text('手性碳答 区域代号')}` 作答，多个用逗号隔开（如 `{cmd_text('手性碳答 B3,D3')}" f"`）。"]
    lines.append(f'提示：本图共有 **{region_count}** 块手性碳区域。')
    return '\n'.join(lines)
async def start(bot: Bot, bot_id: str, group_id: str, user_id: str) -> List[Message]:
    if not cfg_bool('chiral_enable'):
        return tip('手性碳猜谜未开启。', [[btn('娱乐菜单', '娱乐菜单')]])
    question = await fetch_question()
    if question is None:
        return tip('手性碳题库接口暂时不可用，稍后再试。', [[btn('手性碳', '手性碳'), btn('娱乐菜单', '娱乐菜单')]])
    image, answer = question
    key = _key(bot_id, group_id, user_id)
    if len(ROUNDS) > _ROUNDS_MAX:
        for old_key in [k for k, r in ROUNDS.items() if r.done]:
            ROUNDS.pop(old_key, None)
    active = ROUNDS.get(key)
    if active is not None and (not active.done):
        scope = '本群' if group_id else '你'
        return tip(f'{scope}已有一局手性碳进行中，答完或超时后才能开新局。', [[btn('娱乐菜单', '娱乐菜单')]])
    round_ = Round(regions=set(answer), image=image, bot=bot, started_at=time.monotonic())
    ROUNDS[key] = round_
    await track('手性碳', bot_id)
    TASKS.schedule(_expire(key, round_))
    head = at_head(user_id, is_rich()) if group_id else []
    return with_image(image, head + panel(_prompt(len(answer)), [[btn('答', '手性碳答 ', action=2, enter=False)]]))
async def _expire(key: Tuple[str, str, str], round_: Round) -> None:
    await asyncio.sleep(_timeout_seconds())
    if ROUNDS.get(key) is not round_ or round_.done:
        return
    round_.done = True
    ROUNDS.pop(key, None)
    if round_.bot is not None:
        await round_.bot.send(tip(
            f"⏰ {_timeout_seconds()} 秒到，本局手性碳作废。答案是 **{'、'.join(sorted(round_.regions))}**。", [[btn(
            '再来一局', '手性碳'), btn('娱乐菜单', '娱乐菜单')]]))
async def answer(bot: Bot, bot_id: str, group_id: str, user_id: str, text: str) -> List[Message]:
    key = _key(bot_id, group_id, user_id)
    at, at_msgs = at_panel_head(user_id, bool(group_id))
    round_ = ROUNDS.get(key)
    if round_ is None or round_.done:
        return at_msgs + tip(f"{at}没有进行中的手性碳对局，发 `{cmd_text('手性碳')}` 开一局。", [[btn('手性碳', '手性碳'
            )]])
    picked = normalize(text)
    if not picked:
        return at_msgs + tip(f"{at}用法：`{cmd_text('手性碳答 B3')}` 或 `{cmd_text('手性碳答 B3,D3')}`。", [[btn(
            '手性碳', '手性碳')]])
    round_.attempts += 1
    hard = cfg_bool('chiral_hard')
    if judge(picked, round_.regions, hard):
        round_.done = True
        ROUNDS.pop(key, None)
        gain, total = await award_points(user_id, bot_id, group_id, max(0, cfg_int('chiral_reward')))
        elapsed = int(time.monotonic() - round_.started_at)
        return at_msgs + panel(f'{at}' + '\n'.join(['## 🧪 答对了！', '',
            f"> 手性碳区域：**{'、'.join(sorted(round_.regions))}**", f'> 用时 **{elapsed} 秒**',
            f'> 积分 **+{gain}**（当前 {total}）']), [[btn('再来一局', '手性碳'), btn('积分榜', '积分榜')], [btn(
            '娱乐菜单', '娱乐菜单')]])
    remaining = _max_attempts() - round_.attempts
    if remaining <= 0:
        round_.done = True
        ROUNDS.pop(key, None)
        return at_msgs + panel(f'{at}' + '\n'.join(['## 🧪 次数用完了', '',
            f"> 正确答案：**{'、'.join(sorted(round_.regions))}**"]), [[btn('再来一局', '手性碳'), btn('娱乐菜单',
            '娱乐菜单')]])
    return at_msgs + tip(f'{at}❌ 不对哦，还剩 **{remaining}** 次机会。', [[btn('手性碳', '手性碳'), btn('娱乐菜单',
        '娱乐菜单')]])
