import os
import json
import time
import base64
import random
import asyncio
import unicodedata
from typing import Set, Dict, List, Tuple, Optional, TypedDict
from pathlib import Path
from dataclasses import field, dataclass

from gsuid_core.bot import Bot
from gsuid_core.logger import logger
from gsuid_core.models import Message
from gsuid_core.server import on_core_start

from ..utils.msg import btn, tip, panel, at_head, cmd_text, text_msg, with_image, buttons_message
from ..utils.points import point_line, award_points
from ..funuid_config import cfg_int, cfg_str, cfg_bool
from ..utils.adapter import is_rich, is_private_context
from ..utils.cooldown import master_exempt
from ..utils.playstat import track
from ..utils.lifecycle import TaskGroup
from ..utils.rank_card import RankDelivery, sum_rank_view
from ..utils.event_fields import short_uid
from ..utils.database.models import FunXieyinScore
from ..utils.resource.RESOURCE_PATH import PLUGIN_ROOT, XIEYIN_IMAGE_PATH


class Level(TypedDict):
    id: int
    answer: str
    pun_word: str
    punned: str
    category: str

@dataclass
class Round:
    level: Level
    started_at: float
    bot: Optional[Bot]
    participants: Dict[str, str] = field(default_factory=dict)
    solved: bool = False
    starter_id: str = ''

@dataclass
class Delivery:
    image: Optional[bytes]
    messages: List[Message]
LEVELS_PATH: Path = PLUGIN_ROOT / 'resources' / 'xieyin_levels.json'
DEFAULT_IMAGE_DIR: Path = XIEYIN_IMAGE_PATH
BANNER_DIR: Path = PLUGIN_ROOT / 'resources' / 'xieyin_banner'
USER_AGENT = 'FunUID (+gsuid_core plugin)'
IMAGE_BUCKETS = ('1-1000', '1001-2000', '2001-3000', '3001-4000', '4001-5000', '5001-6000', '6001-7000', '7001-8000',
    '10001-12000')
ROUNDS: Dict[str, Round] = {}
COOLDOWN: Dict[str, float] = {}
TASKS = TaskGroup('谐音梗')
_PENDING: Set[str] = set()
_LEVELS: List[Level] = []
_LEVELS_LOADED = False
_IMAGES: Dict[int, Dict[int, Path]] = {}
_IMAGES_LOADED = False
def _as_level(item: object) -> Optional[Level]:
    if not isinstance(item, dict):
        return None
    raw_id = item.get('id')
    answer = item.get('original_phrase')
    if not isinstance(raw_id, int) or not isinstance(answer, str) or (not answer.strip()):
        return None
    pun_word = item.get('pun_word')
    punned = item.get('punned_phrase')
    category = item.get('category')
    return {'id': raw_id, 'answer': answer.strip(), 'pun_word': pun_word.strip() if isinstance(pun_word, str) else '',
        'punned': punned.strip() if isinstance(punned, str) else '', 'category': category.strip() if isinstance(
        category, str) else ''}
async def levels() -> List[Level]:
    global _LEVELS, _LEVELS_LOADED
    if _LEVELS_LOADED:
        return _LEVELS
    if not LEVELS_PATH.exists():
        return _LEVELS
    try:
        raw = json.loads(await asyncio.to_thread(LEVELS_PATH.read_text, encoding='utf-8'))
    except (OSError, ValueError) as exc:
        logger.warning(f'[FunUID] 谐音梗题库加载失败: {exc}')
        return _LEVELS
    if not isinstance(raw, list):
        return _LEVELS
    _LEVELS = [level for level in map(_as_level, raw) if level is not None]
    _LEVELS_LOADED = True
    return _LEVELS
IMAGE_SUFFIXES: Tuple[str, ...] = ('.jpg', '.png')
def _scan_images(base: Path) -> Dict[int, Dict[int, Path]]:
    found: Dict[int, Dict[int, Path]] = {}
    for bucket in IMAGE_BUCKETS:
        folder = base / bucket
        if not folder.is_dir():
            continue
        for file in sorted(folder.iterdir()):
            name = file.name
            suffix = file.suffix.lower()
            if not name.startswith('w') or suffix not in IMAGE_SUFFIXES:
                continue
            head, _, tail = name[1:-len(suffix)].partition('-')
            if not head.isdigit() or not tail.isdigit():
                continue
            index, part = (int(head), int(tail))
            current = found.setdefault(index, {})
            if part not in current or suffix == '.jpg':
                current[part] = file
    return found
async def image_map() -> Dict[int, Dict[int, Path]]:
    global _IMAGES, _IMAGES_LOADED
    if _IMAGES_LOADED:
        return _IMAGES
    _IMAGES_LOADED = True
    configured = cfg_str('xieyin_image_dir').strip()
    base = Path(configured) if configured else DEFAULT_IMAGE_DIR
    if not base.is_dir():
        return _IMAGES
    _IMAGES = await asyncio.to_thread(_scan_images, base)
    return _IMAGES
def _pack_repo() -> str:
    return cfg_str('xieyin_pack_repo').strip()
async def _git(*args: str, timeout: float=120.0) -> Tuple[int, str]:
    env = dict(os.environ, GIT_TERMINAL_PROMPT='0', GIT_ASKPASS='echo')
    try:
        proc = await asyncio.create_subprocess_exec('git', *args, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio
            .subprocess.PIPE, stderr=asyncio.subprocess.STDOUT, env=env)
    except (OSError, ValueError) as exc:
        return (127, str(exc))
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
        return (124, f'git 执行超时（>{int(timeout)}s）: {args[0] if args else ""}')
    except BaseException:
        if proc.returncode is None:
            proc.kill()
            await asyncio.shield(proc.wait())
        raise
    return (proc.returncode or 0, out.decode('utf-8', 'replace'))
def _count_images(base: Path) -> int:
    total = 0
    for bucket in IMAGE_BUCKETS:
        folder = base / bucket
        if folder.is_dir():
            total += sum((1 for p in folder.iterdir() if p.name.startswith('w') and p.suffix.lower() in IMAGE_SUFFIXES))
    return total
_ASSET_LOCK = asyncio.Lock()
_ASSET_SYNC_GEN = 0
_SYNC_SCHEDULED = False
async def ensure_assets(force: bool=False) -> Tuple[int, int, int]:
    global _ASSET_SYNC_GEN
    gen = _ASSET_SYNC_GEN
    async with _ASSET_LOCK:
        target = DEFAULT_IMAGE_DIR
        if _ASSET_SYNC_GEN != gen:
            count = await asyncio.to_thread(_count_images, target) if target.is_dir() else 0
            return (0, count, 0)
        try:
            result = await _ensure_assets_inner(force)
        except Exception as exc:
            logger.warning(f'[FunUID] 资源同步异常: {exc!r}')
            result = (0, 0, 1)
        _ASSET_SYNC_GEN += 1
        return result
async def _ensure_assets_inner(force: bool=False) -> Tuple[int, int, int]:
    repo = _pack_repo()
    if not repo:
        return (0, 0, 0)
    target = DEFAULT_IMAGE_DIR
    present = target.is_dir() and any(target.iterdir())
    has_git = (target / '.git').is_dir()
    if not force and has_git:
        code, out = await _git('-C', str(target), 'ls-files', '--deleted', timeout=30)
        if code == 0 and (not out.strip()):
            if not cfg_bool('xieyin_check_update'):
                return (0, await asyncio.to_thread(_count_images, target), 0)
            rcode, rout = await _git('-C', str(target), 'ls-remote', 'origin', 'main', timeout=30)
            _, lout = await _git('-C', str(target), 'rev-parse', 'HEAD', timeout=15)
            remote = rout.split()[0] if rout.strip() else ''
            if rcode != 0 or not remote or remote == lout.strip():
                return (0, await asyncio.to_thread(_count_images, target), 0)
    changed = failed = 0
    if has_git:
        code, _ = await _git('-C', str(target), 'fetch', '--depth', '1', 'origin', 'main')
        if code != 0:
            return (0, await asyncio.to_thread(_count_images, target), 1)
        code, _ = await _git('-C', str(target), 'reset', '--hard', 'FETCH_HEAD', timeout=60)
        changed = 1 if code == 0 else 0
        failed = 0 if code == 0 else 1
    elif present:
        await _git('-C', str(target), 'init', '-q')
        rcode, _ = await _git('-C', str(target), 'remote', 'add', 'origin', repo)
        if rcode != 0:
            await _git('-C', str(target), 'remote', 'set-url', 'origin', repo)
        code, _ = await _git('-C', str(target), 'fetch', '--depth', '1', 'origin', 'main')
        if code == 0:
            code, _ = await _git('-C', str(target), 'reset', '--hard', 'FETCH_HEAD', timeout=60)
            changed = 1 if code == 0 else 0
            failed = 0 if code == 0 else 1
        else:
            failed = 1
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
        code, out = await _git('clone', '--depth', '1', repo, str(target))
        if code != 0:
            logger.warning(f'[FunUID] 谐音梗资源 clone 失败: {out.strip()[-200:]}')
            return (0, 0, 1)
        changed = 1
    global _IMAGES_LOADED, _LEVELS_LOADED
    _IMAGES_LOADED = False
    _LEVELS_LOADED = False
    return (changed, await asyncio.to_thread(_count_images, target), failed)
def schedule_asset_sync(force: bool=False) -> None:
    global _SYNC_SCHEDULED
    if _SYNC_SCHEDULED:
        return
    async def _run() -> None:
        global _SYNC_SCHEDULED
        try:
            await ensure_assets(force=force)
        finally:
            _SYNC_SCHEDULED = False
    _SYNC_SCHEDULED = True
    TASKS.schedule(_run())
@on_core_start(priority=-50)
async def _startup_assets() -> None:
    if cfg_bool('xieyin_auto_download'):
        schedule_asset_sync()
def _key(bot_id: str, group_id: str, user_id: str='') -> str:
    if group_id:
        return f'{bot_id}:{group_id}'
    return f'{bot_id}:d:{user_id}'
def has_running(bot_id: str, group_id: str, user_id: str='') -> bool:
    running = ROUNDS.get(_key(bot_id, group_id, user_id))
    return running is not None and (not running.solved)
def _limit_seconds() -> int:
    return max(20, cfg_int('xieyin_expire'))
def _cooldown_seconds() -> int:
    return 0 if master_exempt() else max(0, cfg_int('xieyin_cooldown'))
def blanks(answer: str) -> str:
    return ' '.join(('_' for _ in answer))
def _normalize(text: str) -> str:
    raw = unicodedata.normalize('NFKC', str(text or ''))
    return ''.join((char for char in raw if not char.isspace() and char not in _PUNCT)).lower()
_PUNCT = set('，。、；：！？「」『』（）()【】[]{}<>《》,.;:!?"\'`~…—-_·\\/|')
def _remaining(running: Round) -> int:
    return max(0, _limit_seconds() - int(time.monotonic() - running.started_at))
def _answers_of(level: Level) -> List[str]:
    answers: List[str] = []
    for item in (level['punned'], level['answer']):
        if item and item not in answers:
            answers.append(item)
    return answers
_BANNERS: Dict[str, bytes] = {}
def _banner(name: str) -> Optional[bytes]:
    if name in _BANNERS:
        return _BANNERS[name]
    path = BANNER_DIR / f'{name}.jpg'
    if not path.is_file():
        return None
    data = path.read_bytes()
    _BANNERS[name] = data
    return data
def _resize_width() -> int:
    return max(0, min(1200, cfg_int('xieyin_image_width')))
TARGET_RATIO = (200, 114)
def _target_height(width: int) -> int:
    return max(1, round(width * TARGET_RATIO[1] / TARGET_RATIO[0]))
def _shrink(raw: bytes, width: int) -> bytes:
    if width <= 0:
        return raw
    from io import BytesIO

    from PIL import Image, ImageFilter
    height = _target_height(width)
    with Image.open(BytesIO(raw)) as image:
        source = image.convert('RGB')
        if source.size == (width, height):
            return raw
        scale = min(width / source.width, height / source.height)
        resized = source.resize((max(1, round(source.width * scale)), max(1, round(source.height * scale))), Image
            .Resampling.LANCZOS)
        background = source.getpixel((0, 0))
        canvas = Image.new('RGB', (width, height), background)
        canvas.paste(resized, ((width - resized.width) // 2, (height - resized.height) // 2))
        canvas = canvas.filter(ImageFilter.UnsharpMask(radius=0.8, percent=45, threshold=2))
        buffer = BytesIO()
        canvas.save(buffer, format='PNG', optimize=True)
        return buffer.getvalue()
async def _data_uri(path: Path) -> str:
    raw = await asyncio.to_thread(path.read_bytes)
    payload = await asyncio.to_thread(_shrink, raw, _resize_width())
    return f'base64://{base64.b64encode(payload).decode()}'
async def _question_messages(level: Level, error: str='', remaining: int=0, starter_id: str='') -> List[Message]:
    images = await image_map()
    pair = images.get(level['id'])
    if pair is not None and (1 not in pair or 2 not in pair):
        pair = None
    messages: List[Message] = [text_msg('🎯 挑战谐音梗\n\n')]
    if pair is not None:
        messages.append(Message(type='image', data=await _data_uri(pair[1])))
    messages.append(text_msg(f"这是 **{level['pun_word'] or '?'}**\n"))
    if pair is not None:
        messages.append(Message(type='image', data=await _data_uri(pair[2])))
    messages.append(text_msg(f"这是 {blanks(level['answer'])}\n\n"))
    if error:
        messages.append(text_msg(f'> ❌ {error}\n\n'))
        messages.append(text_msg(
            f"> 提示：题面类型为 **{level['category'] or '词语'}**\n> 当前剩余时间：**{remaining} 秒**\n> 作答：{cmd_text('猜 答案')} 或 {cmd_text('抢答 答案')}"))
        messages.append(buttons_message([[btn('抢答', '抢答 ', action=2, enter=False), btn('查看答案', '查看答案',
            owner=starter_id)], [btn('结束挑战', '结束挑战', owner=starter_id), btn('排行榜', '谐音梗排行榜')]]))
        return messages
    messages.append(text_msg(
        f"> 提示：题面类型为 **{level['category'] or '词语'}**\n> 答题限时：**{_limit_seconds()} 秒**\n> 作答：{cmd_text('猜 答案')} 或 {cmd_text('抢答 答案')}"))
    messages.append(buttons_message([[btn('抢答', '抢答 ', action=2, enter=False), btn('查看答案', '查看答案', owner=
        starter_id), btn('排行榜', '谐音梗排行榜')], [btn('本群排行', '本群谐音梗排行'), btn('结束挑战', '结束挑战',
        owner=starter_id)]]))
    return messages
async def _pick_level() -> Optional[Level]:
    pool = await levels()
    if not pool:
        return None
    available = set(await image_map())
    if available:
        usable = [level for level in pool if level['id'] in available]
        if usable:
            return random.choice(usable)
    return random.choice(pool)
def _answer_text(level: Level) -> str:
    answers = _answers_of(level)
    body = f"答案是 **{' / '.join(answers)}**"
    if level['punned'] and level['pun_word']:
        body += f"\n谐音梗：{level['pun_word']} → {level['punned']}"
    return body
async def _announce_timeout(bot: Bot, key: str, running: Round) -> None:
    await asyncio.sleep(_limit_seconds())
    current = ROUNDS.get(key)
    if current is None or current is not running or current.solved:
        return
    ROUNDS.pop(key, None)
    COOLDOWN.pop(key, None)
    content = '\n'.join(['## ⏰ 答题时间到', '', _answer_text(current.level), '',
        f"> 没人答对，本题作废。发送 `{cmd_text('谐音梗挑战')}` 再来一局。"])
    await bot.send(with_image(await asyncio.to_thread(_banner, 'answer_reveal'), panel(content, [[btn('再来一局',
        '谐音梗挑战'), btn('排行榜', '谐音梗排行榜')]])))
async def _start_level(bot: Optional[Bot], bot_id: str, group_id: str, starter_id: str='') -> Delivery:
    key = _key(bot_id, group_id, starter_id)
    level = await _pick_level()
    if level is None:
        return Delivery(None, tip('题库为空，暂时出不了题。', [[btn('娱乐菜单', '娱乐菜单'), btn('回首页', '首页')]]))
    now = time.monotonic()
    messages = await _question_messages(level, starter_id=starter_id)
    ROUNDS[key] = Round(level=level, started_at=now, bot=bot, starter_id=starter_id)
    await track('谐音梗猜谜', bot_id)
    COOLDOWN[key] = now
    if bot is not None:
        TASKS.schedule(_announce_timeout(bot, key, ROUNDS[key]))
    return Delivery(None, messages)
async def new_question(bot: Optional[Bot], bot_id: str, group_id: str, force: bool=False, starter_id: str=''
    ) -> Delivery:
    if not cfg_bool('xieyin_enable'):
        return Delivery(None, tip('谐音梗功能未开启。', [[btn('娱乐菜单', '娱乐菜单'), btn('回首页', '首页')]]))
    key = _key(bot_id, group_id, starter_id)
    if not force:
        now = time.monotonic()
        left = _cooldown_seconds() - (now - COOLDOWN.get(key, 0.0))
        if left > 0:
            return Delivery(None, tip(f'出题太快了，{int(left) + 1} 秒后再来。', [[btn('查看答案', '查看答案'), btn(
                '排行榜', '谐音梗排行榜')]]))
        running = ROUNDS.get(key)
        if running is not None and (not running.solved):
            busy = ('⏳ 你还有上一道题没答完，先答完这道吧。' if not group_id else
                '⏳ 本群已经有一道题在进行了，先答完这道吧。')
            return Delivery(None, tip(busy, [[btn('抢答', '抢答 ', action=2, enter=False), btn('查看答案', '查看答案')],
                [btn('排行榜', '谐音梗排行榜'), btn('回首页', '首页')]]))
        if key in _PENDING:
            return Delivery(None, tip('⏳ 正在出题，稍等一下再发。', [[btn('排行榜', '谐音梗排行榜'), btn('回首页',
                '首页')]]))
        _PENDING.add(key)
        COOLDOWN[key] = now
    try:
        return await _start_level(bot, bot_id, group_id, starter_id)
    finally:
        _PENDING.discard(key)
def _no_question() -> List[Message]:
    return panel(f"当前没有进行中的题目（也可能刚被抢答/正在结算），先发 `{cmd_text('谐音梗挑战')}`。", [[btn(
        '谐音梗挑战', '谐音梗挑战'), btn('排行榜', '谐音梗排行榜')]])
async def guess(bot: Optional[Bot], user_id: str, nickname: str, bot_id: str, group_id: str, text: str) -> List[Delivery
    ]:
    if not cfg_bool('xieyin_enable'):
        return [Delivery(None, tip('谐音梗功能未开启。', [[btn('娱乐菜单', '娱乐菜单'), btn('回首页', '首页')]]))]
    key = _key(bot_id, group_id, user_id)
    running = ROUNDS.get(key)
    if running is None or running.solved:
        return [Delivery(None, _no_question())]
    running.solved = True
    if _remaining(running) <= 0:
        ROUNDS.pop(key, None)
        COOLDOWN.pop(key, None)
        return [Delivery(None, tip(f'⏰ 答题时间已到！\n{_answer_text(running.level)}', [[btn('再来一局', '谐音梗挑战'),
            btn('排行榜', '谐音梗排行榜')]]))]
    level = running.level
    answer = _normalize(text)
    accepted = {_normalize(item) for item in _answers_of(level)}
    if not answer or (len(answer) < 2 and (not any((len(item) < 2 for item in accepted)))):
        running.solved = False
        return [Delivery(None, tip(f"🏃 请输入：`{cmd_text('抢答 你的答案')}`", [[btn('抢答', '抢答 ', action=2, enter=False),
            btn('查看答案', '查看答案')]]))]
    correct = answer in accepted
    name = nickname or short_uid(user_id, '选手')
    if not correct:
        running.participants[user_id] = name
        running.solved = False
        await FunXieyinScore.add_stat(user_id, bot_id, group_id, 'failed', nickname)
        current = ROUNDS.get(key)
        if current is None or current is not running or current.solved:
            return []
        shown = ' '.join(str(text).split())[:20]
        return [Delivery(None, await _question_messages(level, error=
            f'**{name}** 答案不对（你答的是「{shown}」），再猜猜看！', remaining=_remaining(running), starter_id=running
            .starter_id))]
    ROUNDS.pop(key, None)
    COOLDOWN.pop(key, None)
    elapsed = max(0, int(time.monotonic() - running.started_at))
    row = await FunXieyinScore.add_correct(user_id, bot_id, group_id, nickname)
    robbed_names: List[str] = []
    for other_id, other_name in running.participants.items():
        if other_id == user_id:
            continue
        await FunXieyinScore.add_stat(other_id, bot_id, group_id, 'robbed', other_name)
        robbed_names.append(other_name)
    point_gain, point_total = await award_points(user_id, bot_id, group_id, cfg_int('point_xieyin'), nickname)
    card = await asyncio.to_thread(_banner, 'answer_correct')
    result = panel('\n'.join(['🎉 **抢答成功！**', '', _answer_text(level), '',
        f'> 泰强啦，仅耗时 **{elapsed} 秒**，请收下我的夸夸！', f'> {point_line(point_gain, point_total)}',
        f'> 累计答对 **{row.score}** 题', *([f"> 💨 本轮被抢答：{'、'.join(robbed_names)}"] if robbed_names else [])]),
        [[btn('下一题', '谐音梗挑战'), btn('大神排行榜', '谐音梗排行榜')], [btn('本群排行', '本群谐音梗排行'), btn(
        '回首页', '首页')]])
    head = [] if is_private_context() else at_head(user_id, is_rich(bot_id))
    return [Delivery(card, head + result)]
async def reveal(bot: Optional[Bot], bot_id: str, group_id: str, user_id: str='', group_chat: bool=True) -> List[
    Delivery]:
    if not cfg_bool('xieyin_enable'):
        return [Delivery(None, tip('谐音梗功能未开启。', [[btn('娱乐菜单', '娱乐菜单'), btn('回首页', '首页')]]))]
    key = _key(bot_id, group_id, user_id)
    running = ROUNDS.get(key)
    if running is None or running.solved:
        return [Delivery(None, _no_question())]
    if group_chat and running.starter_id and user_id and (running.starter_id != user_id):
        return [Delivery(None, panel(
            f"⚠️ 这道题不是你出的，**只有出题人能看答案**。\n> 猜到了就直接 `{cmd_text('抢答 <答案>')}"
            f"`，或者等 100 秒自动揭晓。", [[btn('抢答', '抢答 ', action=2, enter=False), btn('排行榜', '谐音梗排行榜')
            ], [btn('回首页', '首页')]]))]
    running.solved = True
    ROUNDS.pop(key, None)
    COOLDOWN.pop(key, None)
    result = panel('\n'.join(['## 📖 答案揭晓', '', _answer_text(running.level), '',
        '> 本轮已结束，想继续就点下面的「再来一题」。']), [[btn('再来一题', '谐音梗挑战'), btn('排行榜', '谐音梗排行榜')
        ], [btn('本群排行', '本群谐音梗排行'), btn('回首页', '首页')]])
    return [Delivery(await asyncio.to_thread(_banner, 'answer_reveal'), result)]
async def end_challenge(bot_id: str, group_id: str, user_id: str='', group_chat: bool=True) -> List[Message]:
    key = _key(bot_id, group_id, user_id)
    running = ROUNDS.get(key)
    if group_chat and running is not None and running.starter_id and user_id:
        if running.starter_id != user_id:
            return panel(
                f"⚠️ 这道题是 **{short_uid(running.starter_id, '出题人')}** 出的，只有出题人能结束。你可以直接 `"
                f"{cmd_text('抢答 <答案>')}`。", [[btn('抢答', '抢答 ', action=2, enter=False), btn('查看答案',
                '查看答案')]])
    running = ROUNDS.pop(key, None)
    COOLDOWN.pop(key, None)
    if running is None:
        return panel('❌ 当前没有活跃的题目', [[btn('来一题', '谐音梗挑战'), btn('排行榜', '谐音梗排行榜')]])
    return panel(f'✅ 当前题目已结束\n{_answer_text(running.level)}', [[btn('再来一题', '谐音梗挑战'), btn('排行榜',
        '谐音梗排行榜')]])
async def _global_value(user_id: str, bot_id: str, _rank: int) -> int:
    return (await FunXieyinScore.stats_of(user_id, bot_id))[0]
async def rank_view(bot_id: str, user_id: str='', group_id: str='', nickname: str='') -> RankDelivery:
    return await sum_rank_view(FunXieyinScore, bot_id, user_id, group_id, ('🏆 本群谐音梗排行',
        '🏆 谐音梗全服排行'), '按答对次数', '题', '选手',
        f"还没有谐音梗战绩，发 `{cmd_text('谐音梗挑战')}` 来一局吧~", [[btn('谐音梗挑战', '谐音梗挑战'), btn('我的战绩',
        '我的战绩')], [btn('全服排行', '谐音梗排行榜'), btn('本群排行', '本群谐音梗排行')], [btn('回首页', '首页')]],
        global_value=_global_value, card_unit='', empty_nav=[[btn('谐音梗挑战', '谐音梗挑战'), btn('全服排行',
        '谐音梗排行榜')], [btn('本群排行', '本群谐音梗排行'), btn('回首页', '首页')]])
async def rank(bot_id: str, group_id: str='') -> List[Message]:
    delivery = await rank_view(bot_id, '', group_id)
    return delivery.messages
async def my_stats(user_id: str, bot_id: str, nickname: str) -> List[Message]:
    correct, robbed_count, robbed, failed = await FunXieyinScore.stats_of(user_id, bot_id)
    name = nickname or short_uid(user_id, '选手')
    content = '\n'.join([f'## 📊 {name} 的游玩战绩', '', f'> ✅ 累计答对：**{correct}** 题',
        f'> 🏆 抢答成功：**{robbed_count}** 次', f'> 💨 被抢答：**{robbed}** 次', f'> ❌ 答错：**{failed}** 次', '',
        '继续加油，冲击排行榜！'])
    return panel(content, [[btn('谐音梗挑战', '谐音梗挑战'), btn('排行榜', '谐音梗排行榜')]])
