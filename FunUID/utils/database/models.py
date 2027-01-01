import time
import asyncio
from typing import Any, Dict, List, Self, Tuple, ClassVar, TypeVar, Optional, Callable

from sqlmodel import Field, col
from sqlalchemy import asc, case, desc, func, text, select, update, delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.engine import Engine, CursorResult
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from gsuid_core.logger import logger
from gsuid_core.server import on_core_start_before
from gsuid_core.webconsole.mount_app import PageSchema, GsAdminModel, site
from gsuid_core.utils.database.startup import exec_list
from gsuid_core.utils.database.base_models import BaseModel, engine, with_session
try:
    from gsuid_core.utils.database.base_models import with_read_session
except ImportError:
    with_read_session = with_session

BIG_MS = 10 ** 9
_M = TypeVar('_M')
def _first_stmt(stmt: Any) -> Any:
    return stmt.order_by(asc(text('id'))).limit(1)
async def _first_row(session: AsyncSession, stmt: Any) -> Any:
    return (await session.execute(_first_stmt(stmt))).scalars().first()
async def _try_insert(session: AsyncSession, row: _M) -> bool:
    try:
        async with session.begin_nested():
            session.add(row)
            await session.flush()
    except IntegrityError:
        return False
    return True
async def _get_or_create_row(session: AsyncSession, stmt: Any, factory: Callable[[], _M]) -> Tuple[_M, bool]:
    row = (await session.execute(_first_stmt(stmt))).scalars().first()
    if row is not None:
        return row, False
    candidate = factory()
    if await _try_insert(session, candidate):
        return candidate, True
    row = (await session.execute(_first_stmt(stmt))).scalars().first()
    if row is None:
        raise RuntimeError('插入冲突后未找到已有行')
    return row, False
class FunMeritWallet(BaseModel, table=True):
    __table_args__ = {'extend_existing': True}
    nickname: str = Field(default='', title='昵称快照')
    merit: int = Field(default=0, title='功德余额')
    earned: int = Field(default=0, title='累计获得功德（只增不减，解锁钓点看它）')
    today_merit: int = Field(default=0, title='今日功德')
    today_date: str = Field(default='', title='今日日期')
    knocks: int = Field(default=0, title='敲击次数')
    incense: int = Field(default=0, title='上香次数')
    incense_value: int = Field(default=0, title='香火值（按香档累计，里程碑给奖）')
    incense_date: str = Field(default='', title='上次补免费香烛的日期')
    knock_today: int = Field(default=0, title='今日敲木鱼所得功德')
    knock_date: str = Field(default='', title='敲木鱼计数日期')
class FunPointWallet(BaseModel, table=True):
    __table_args__ = {'extend_existing': True}
    nickname: str = Field(default='', title='昵称快照')
    score: int = Field(default=0, title='可用积分')
    earned: int = Field(default=0, title='累计获得')
    spent: int = Field(default=0, title='累计消耗')
    last_at: int = Field(default=0, title='最后变动时间戳')
class FunPlayStat(BaseModel, table=True):
    __table_args__ = {'extend_existing': True}
    feature: str = Field(default='', title='功能')
    count: int = Field(default=0, title='游玩次数')
    updated_at: int = Field(default=0, title='最后游玩时间')

    @classmethod
    @with_session
    async def bump(cls, session: AsyncSession, bot_id: str, feature: str, amount: int=1) -> None:
        now = int(time.time())
        cond = [cls.bot_id == bot_id, cls.feature == feature]
        result = await session.execute(update(cls).where(*cond).values(count=cls.count + amount, updated_at=now))
        if _rowcount(result):
            return
        row, created = await _get_or_create_row(session, select(cls).where(*cond),
            lambda: cls(user_id='', bot_id=bot_id, feature=feature, count=amount, updated_at=now))
        if not created:
            row.count = max(0, row.count + amount)
            row.updated_at = now

    @classmethod
    @with_read_session
    async def all_of(cls, session: AsyncSession, bot_id: str) -> Dict[str, int]:
        stmt = select(cls.feature, cls.count).where(cls.bot_id == bot_id)
        return {str(feature): int(count or 0) for feature, count in (await session.execute(stmt)).all()}
class FunMerit(BaseModel, table=True):
    __table_args__ = {'extend_existing': True}
    group_id: str = Field(default='', title='群号')
    nickname: str = Field(default='', title='昵称快照')
    merit: int = Field(default=0, title='本群累计功德')
    today_merit: int = Field(default=0, title='今日功德')
    today_date: str = Field(default='', title='今日日期')
    knocks: int = Field(default=0, title='敲击次数')
    incense: int = Field(default=0, title='上香次数')
    knock_today: int = Field(default=0, title='今日敲木鱼所得功德')
    knock_date: str = Field(default='', title='敲木鱼计数日期')
    @classmethod
    async def _wallet(cls, session: AsyncSession, user_id: str, bot_id: str, create: bool=False) -> Optional[
        'FunMeritWallet']:
        stmt = select(FunMeritWallet).where(FunMeritWallet.user_id == user_id).where(FunMeritWallet.bot_id == bot_id
            ).order_by(asc(col(FunMeritWallet.id))).limit(1)
        row = (await session.execute(stmt)).scalars().first()
        if row is not None or not create:
            return row
        agg = select(func.coalesce(func.sum(cls.merit), 0), func.coalesce(func.sum(cls.knocks), 0), func.coalesce(func
            .sum(cls.incense), 0), func.max(cls.nickname)).where(cls.user_id == user_id).where(cls.bot_id == bot_id)
        merit, knocks, incense, nickname = (await session.execute(agg)).one()
        wallet_stmt = select(FunMeritWallet).where(FunMeritWallet.user_id == user_id).where(FunMeritWallet.bot_id
            == bot_id)
        row, _ = await _get_or_create_row(session, wallet_stmt, lambda: FunMeritWallet(user_id=user_id, bot_id=bot_id,
            merit=int(merit or 0), earned=int(merit or 0), knocks=int(knocks or 0), incense=int(incense or 0),
            nickname=str(nickname or '')))
        return row
    @classmethod
    @with_session
    async def ensure_member(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, nickname: str=''
        ) -> None:
        if not group_id:
            return
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(cls.group_id == group_id)
        await _get_or_create_row(session, stmt, lambda: cls(user_id=user_id, bot_id=bot_id, group_id=group_id,
            nickname=nickname))
    @classmethod
    async def _bump_group(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, amount: int,
        knock_delta: int=0, incense_delta: int=0, nickname: str='') -> Optional['FunMerit']:
        if not group_id:
            return None
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(cls.group_id == group_id)
        row, _ = await _get_or_create_row(session, stmt, lambda: cls(user_id=user_id, bot_id=bot_id,
            group_id=group_id))
        row.merit = max(0, row.merit + amount)
        row.knocks = max(0, row.knocks + knock_delta)
        row.incense = max(0, row.incense + incense_delta)
        if nickname:
            row.nickname = nickname
        return row
    @classmethod
    @with_read_session
    async def get_merit(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str='') -> Optional[
        'FunMeritWallet']:
        return await cls._wallet(session, user_id, bot_id, create=False)
    @classmethod
    @with_session
    async def add_merit(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, amount: int,
        today_key: str, knock_delta: int=0, incense_delta: int=0, nickname: str='') -> 'FunMeritWallet':
        return await cls._add_merit(session, user_id, bot_id, group_id, amount, today_key, knock_delta, incense_delta,
            nickname)
    @classmethod
    async def _add_merit(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, amount: int,
        today_key: str, knock_delta: int=0, incense_delta: int=0, nickname: str='') -> 'FunMeritWallet':
        row = await cls._wallet(session, user_id, bot_id, create=True)
        if row is None:
            raise RuntimeError('功德钱包创建失败')
        if row.today_date != today_key:
            row.today_date = today_key
            row.today_merit = 0
        row.merit = max(0, row.merit + amount)
        if amount > 0:
            row.today_merit = max(0, row.today_merit + amount)
            row.earned = max(0, row.earned) + amount
        row.knocks = max(0, row.knocks + knock_delta)
        row.incense = max(0, row.incense + incense_delta)
        if nickname:
            row.nickname = nickname
        await cls._bump_group(session, user_id, bot_id, group_id, amount, knock_delta, incense_delta, nickname)
        return row
    @classmethod
    @with_session
    async def spend_merit(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, price: int) -> int:
        if price <= 0:
            return 0
        result = await session.execute(update(FunMeritWallet).where(FunMeritWallet.user_id == user_id).where(
            FunMeritWallet.bot_id == bot_id).where(FunMeritWallet.merit >= price).values(merit=FunMeritWallet.merit -
            price))
        if not _rowcount(result):
            return 0
        await cls._bump_group(session, user_id, bot_id, group_id, -price)
        return price
    @classmethod
    @with_session
    async def refund_merit(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, amount: int) -> None:
        if amount <= 0:
            return
        row = await cls._wallet(session, user_id, bot_id, create=True)
        if row is None:
            return
        row.merit += amount
        await cls._bump_group(session, user_id, bot_id, group_id, amount)
    @classmethod
    @with_session
    async def add_knock_merit(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, amount: int,
        today_key: str, cap: int, nickname: str='') -> tuple['FunMeritWallet', int]:
        row = await cls._wallet(session, user_id, bot_id, create=True)
        if row is None:
            raise RuntimeError('功德钱包创建失败')
        if row.today_date != today_key:
            row.today_date = today_key
            row.today_merit = 0
        if row.knock_date != today_key:
            row.knock_date = today_key
            row.knock_today = 0
        allowed = amount if cap <= 0 else max(0, cap - row.knock_today)
        gain = min(max(0, amount), allowed)
        if gain > 0:
            row.merit += gain
            row.today_merit += gain
            row.knock_today += gain
            row.earned = max(0, row.earned) + gain
        row.knocks += 1
        if nickname:
            row.nickname = nickname
        await cls._bump_group(session, user_id, bot_id, group_id, gain, 1, 0, nickname)
        return (row, gain)
    @classmethod
    @with_session
    async def burn_incense(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, value: int,
        nickname: str='') -> Tuple['FunMeritWallet', int]:
        row = await cls._wallet(session, user_id, bot_id, create=True)
        if row is None:
            raise RuntimeError('功德钱包创建失败')
        before = max(0, row.incense_value)
        row.incense = max(0, row.incense) + 1
        row.incense_value = before + max(0, value)
        if nickname:
            row.nickname = nickname
        await cls._bump_group(session, user_id, bot_id, group_id, 0, 0, 1, nickname)
        return (row, before)
    @classmethod
    @with_session
    async def claim_free_incense(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, today_key: str,
        count: int=1, item: str='') -> int:
        if count <= 0:
            return 0
        row = await cls._wallet(session, user_id, bot_id, create=True)
        if row is None:
            return 0
        if row.incense_date == today_key:
            return 0
        row.incense_date = today_key
        if item:
            await FunItem._add(session, user_id, bot_id, group_id, item, count)
        return count
    @classmethod
    @with_read_session
    async def top_members(cls, session: AsyncSession, bot_id: str, group_id: str, limit: int=10) -> List[
        'FunMeritWallet']:
        member_ids = select(cls.user_id).where(cls.bot_id == bot_id).where(cls.group_id == group_id)
        stmt = select(FunMeritWallet).where(FunMeritWallet.bot_id == bot_id).where(col(FunMeritWallet.user_id).in_(
            member_ids)).where(FunMeritWallet.merit > 0).order_by(desc(col(FunMeritWallet.merit)), asc(col(
            FunMeritWallet.user_id))).limit(limit)
        result = await session.execute(stmt)
        return list(result.scalars().all())
    @classmethod
    @with_read_session
    async def top_global(cls, session: AsyncSession, bot_id: str, limit: int=10) -> List[Tuple[str, str, int]]:
        stmt = select(FunMeritWallet.user_id, FunMeritWallet.nickname, FunMeritWallet.merit).where(FunMeritWallet
            .bot_id == bot_id).where(FunMeritWallet.merit > 0).order_by(desc(col(FunMeritWallet.merit)), asc(col(
            FunMeritWallet.user_id))).limit(limit)
        result = await session.execute(stmt)
        return [(row[0], row[1] or '', int(row[2] or 0)) for row in result.all()]
    @classmethod
    @with_read_session
    async def group_total_of(cls, session: AsyncSession, bot_id: str, group_id: str) -> int:
        stmt = select(func.coalesce(func.sum(cls.merit), 0)).where(cls.bot_id == bot_id).where(cls.group_id == group_id)
        return int((await session.execute(stmt)).scalar() or 0)
    @classmethod
    @with_read_session
    async def count_rows(cls, session: AsyncSession) -> int:
        stmt = select(func.count()).select_from(FunMeritWallet)
        return int((await session.execute(stmt)).scalar() or 0)
    @classmethod
    @with_read_session
    async def rank_of(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str) -> int:
        if not group_id:
            return 0
        member_ids = select(cls.user_id).where(cls.bot_id == bot_id).where(cls.group_id == group_id)
        exists_stmt = select(cls.user_id).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(cls
            .group_id == group_id)
        if (await session.execute(exists_stmt.limit(1))).first() is None:
            return 0
        my_merit = await cls._total_of(session, user_id, bot_id)
        if my_merit <= 0:
            return 0
        base = select(func.count()).select_from(FunMeritWallet).where(FunMeritWallet.bot_id == bot_id).where(col(
            FunMeritWallet.user_id).in_(member_ids))
        higher = base.where(FunMeritWallet.merit > my_merit)
        tied = base.where(FunMeritWallet.merit == my_merit).where(col(FunMeritWallet.user_id) < user_id)
        c1 = int((await session.execute(higher)).scalar() or 0)
        c2 = int((await session.execute(tied)).scalar() or 0)
        return c1 + c2 + 1
    @classmethod
    @with_read_session
    async def group_merit_of(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str) -> int:
        if not group_id:
            return 0
        stmt = select(cls.merit).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(cls
            .group_id == group_id)
        return int((await session.execute(stmt)).scalar() or 0)
    @classmethod
    async def _total_of(cls, session: AsyncSession, user_id: str, bot_id: str) -> int:
        stmt = select(FunMeritWallet.merit).where(FunMeritWallet.user_id == user_id).where(FunMeritWallet
            .bot_id == bot_id)
        return int((await session.execute(stmt.limit(1))).scalar() or 0)
    @classmethod
    @with_read_session
    async def total_of(cls, session: AsyncSession, user_id: str, bot_id: str) -> int:
        return await cls._total_of(session, user_id, bot_id)
    @classmethod
    @with_read_session
    async def progress_of(cls, session: AsyncSession, user_id: str, bot_id: str) -> int:
        stmt = select(FunMeritWallet.earned, FunMeritWallet.merit).where(FunMeritWallet.user_id == user_id).where(
            FunMeritWallet.bot_id == bot_id)
        row = (await session.execute(stmt)).first()
        if row is None:
            return 0
        return max(int(row[0] or 0), int(row[1] or 0))
    @classmethod
    @with_read_session
    async def rank_global_of(cls, session: AsyncSession, user_id: str, bot_id: str) -> int:
        my_total = await cls._total_of(session, user_id, bot_id)
        if my_total <= 0:
            return 0
        base = select(func.count()).select_from(FunMeritWallet).where(FunMeritWallet.bot_id == bot_id)
        higher = base.where(FunMeritWallet.merit > my_total)
        tied = base.where(FunMeritWallet.merit == my_total).where(col(FunMeritWallet.user_id) < user_id)
        c1 = int((await session.execute(higher)).scalar() or 0)
        c2 = int((await session.execute(tied)).scalar() or 0)
        return c1 + c2 + 1
class FunFishRecord(BaseModel, table=True):
    __table_args__ = {'extend_existing': True}
    group_id: str = Field(default='', title='群号')
    fish_id: str = Field(default='', title='鱼种 ID')
    count: int = Field(default=0, title='钓到次数')
    sold: int = Field(default=0, title='已出售数量')
    @classmethod
    @with_read_session
    async def count_rows(cls, session: AsyncSession) -> int:
        stmt = select(func.count()).select_from(cls)
        return int((await session.execute(stmt)).scalar() or 0)
    @classmethod
    @with_read_session
    async def total_catches(cls, session: AsyncSession) -> int:
        stmt = select(func.coalesce(func.sum(cls.count), 0))
        return int((await session.execute(stmt)).scalar() or 0)
    @classmethod
    @with_read_session
    async def get_dex(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str) -> List['FunFishRecord']:
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id)
        result = await session.execute(stmt)
        return list(result.scalars().all())
    @classmethod
    @with_session
    async def add_catch(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, fish_id: str
        ) -> 'FunFishRecord':
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(cls.fish_id == fish_id)
        row, created = await _get_or_create_row(session, stmt, lambda: cls(user_id=user_id, bot_id=bot_id,
            group_id='', fish_id=fish_id, count=1))
        if not created:
            row.count += 1
        return row
    @classmethod
    @with_read_session
    async def warehouse(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str) -> Dict[str, int]:
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id)
        rows = (await session.execute(stmt)).scalars().all()
        return {row.fish_id: row.count - row.sold for row in rows if row.count - row.sold > 0}
    @classmethod
    @with_session
    async def sell(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, fish_id: str, amount: int
        ) -> tuple[int, bool]:
        if amount <= 0:
            return (0, False)
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(cls.fish_id == fish_id)
        row = await _first_row(session, stmt)
        if row is None:
            return (0, False)
        stock = row.count - row.sold
        if stock <= 0:
            return (0, False)
        sold = min(stock, amount)
        row.sold += sold
        return (sold, True)


class FunFishCatch(BaseModel, table=True):
    __table_args__ = {'extend_existing': True}
    group_id: str = Field(default='', title='捕获时所在群聊')
    nickname: str = Field(default='', title='钓手昵称快照')
    token: str = Field(default='', index=True, title='单条渔获编号')
    fish_id: str = Field(default='', title='鱼种 ID')
    water: str = Field(default='pond', title='捕获水域')
    quality: float = Field(default=0.0, title='品质百分比')
    weight_g: float = Field(default=0.0, title='重量（克）')
    length_cm: float = Field(default=0.0, title='体长（厘米）')
    age_months: int = Field(default=1, title='月龄')
    stage: str = Field(default='成鱼', title='生长阶段')
    sex: str = Field(default='', title='性别')
    value: int = Field(default=1, title='出售价值（积分）')
    locked: bool = Field(default=False, title='是否上锁')
    sold: bool = Field(default=False, title='是否已出售')
    caught_at: int = Field(default=0, title='捕获时间戳')

    @classmethod
    @with_session
    async def record_catch(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, nickname: str,
        fish_id: str, water: str, token: str, quality: float, weight_g: float, length_cm: float, age_months: int,
        stage: str, sex: str, value: int, caught_at: int) -> tuple['FunFishCatch', 'FunFishRecord']:
        stmt = select(FunFishRecord).where(FunFishRecord.user_id == user_id).where(FunFishRecord.bot_id == bot_id
            ).where(FunFishRecord.fish_id == fish_id)
        record, created = await _get_or_create_row(session, stmt, lambda: FunFishRecord(user_id=user_id, bot_id=bot_id,
            group_id='', fish_id=fish_id, count=0))
        if created:
            record.count = 1
        else:
            record.count += 1
        row = cls(user_id=user_id, bot_id=bot_id, group_id=group_id, nickname=nickname, token=token, fish_id=fish_id,
            water=water, quality=quality, weight_g=weight_g, length_cm=length_cm, age_months=age_months, stage=stage,
            sex=sex, value=value, caught_at=caught_at)
        session.add(row)
        await session.flush()
        return (row, record)

    @classmethod
    @with_read_session
    async def get_owned(cls, session: AsyncSession, user_id: str, bot_id: str, token: str) -> Optional[
        'FunFishCatch']:
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(cls.token == token)
        return await _first_row(session, stmt)

    @classmethod
    @with_read_session
    async def list_of(cls, session: AsyncSession, user_id: str, bot_id: str) -> List['FunFishCatch']:
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id).order_by(desc(col(
            cls.caught_at)), desc(col(cls.id)))
        return list((await session.execute(stmt)).scalars().all())

    @classmethod
    @with_session
    async def materialize_legacy(cls, session: AsyncSession, user_id: str, bot_id: str) -> None:
        import secrets
        from ..fish_meta import roll_catch_details
        from ..data import FISH_BY_ID
        records = list((await session.execute(select(FunFishRecord).where(FunFishRecord.user_id == user_id).where(
            FunFishRecord.bot_id == bot_id))).scalars().all())
        catches = list((await session.execute(select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id))
            ).scalars().all())
        unsold: Dict[str, int] = {}
        for catch in catches:
            if not catch.sold:
                unsold[catch.fish_id] = unsold.get(catch.fish_id, 0) + 1
        now = int(time.time())
        added = False
        for record in records:
            fish = FISH_BY_ID.get(record.fish_id)
            if fish is None:
                continue
            missing = record.count - record.sold - unsold.get(record.fish_id, 0)
            for index in range(max(0, missing)):
                detail = roll_catch_details(fish)
                session.add(cls(user_id=user_id, bot_id=bot_id, group_id='', nickname='', token=secrets.token_hex(4),
                    fish_id=fish.id, water=fish.water, quality=detail.quality, weight_g=detail.weight_g, length_cm=
                    detail.length_cm, age_months=detail.age_months, stage=detail.stage, sex=detail.sex, value=detail.
                    value, caught_at=now - index))
                added = True
        if added:
            await session.flush()

    @classmethod
    @with_session
    async def toggle_lock(cls, session: AsyncSession, user_id: str, bot_id: str, token: str) -> Optional[
        'FunFishCatch']:
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(cls.token == token)
        row = await _first_row(session, stmt)
        if row is None:
            return None
        row.locked = not row.locked
        return row

    @classmethod
    @with_session
    async def sell_one(cls, session: AsyncSession, user_id: str, bot_id: str, token: str) -> tuple[
        Optional['FunFishCatch'], bool]:
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(cls.token == token)
        row = await _first_row(session, stmt)
        if row is None or row.sold or row.locked:
            return (row, False)
        row.sold = True
        record_stmt = select(FunFishRecord).where(FunFishRecord.user_id == user_id).where(FunFishRecord.bot_id ==
            bot_id).where(FunFishRecord.fish_id == row.fish_id)
        record = await _first_row(session, record_stmt)
        if record is not None:
            record.sold = min(record.count, record.sold + 1)
        return (row, True)


class FunFishProfile(BaseModel, table=True):
    __table_args__ = {'extend_existing': True}
    group_id: str = Field(default='', title='最近群号')
    stamina: int = Field(default=260, title='当前体力')
    stamina_at: int = Field(default=0, title='上次体力结算时间')
    count_date: str = Field(default='', title='每日免费竿计数日期')
    casts_today: int = Field(default=0, title='今日已抛竿数')
    order_date: str = Field(default='', title='今日渔单日期')
    order_water: str = Field(default='', title='今日渔单推荐钓点')
    order_target_a: str = Field(default='', title='今日渔单目标一')
    order_target_b: str = Field(default='', title='今日渔单目标二')
    order_flags: int = Field(default=0, title='今日渔单进度标记')
    order_rewarded: bool = Field(default=False, title='今日渔单奖励是否领取')
    seen_date: str = Field(default='', title='当日鱼种去重日期')
    seen_ids: str = Field(default='', title='当日已收集鱼种 ID')
    best_date: str = Field(default='', title='今日最佳计分日期')
    best_scores: str = Field(default='', title='今日最佳两竿渔获分')

    @staticmethod
    def _regenerate(row: 'FunFishProfile', now: int, cap: int, interval: int) -> None:
        cap = max(1, cap)
        if row.stamina_at <= 0:
            row.stamina_at = now
        if row.stamina >= cap:
            row.stamina = cap
            row.stamina_at = now
            return
        step = max(1, interval)
        elapsed = now - row.stamina_at
        if elapsed < step:
            return
        gained = elapsed // step
        row.stamina = min(cap, row.stamina + int(gained))
        row.stamina_at += int(gained) * step
        if row.stamina >= cap:
            row.stamina_at = now

    @classmethod
    async def _profile(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str) -> 'FunFishProfile':
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id)
        row, _ = await _get_or_create_row(session, stmt, lambda: cls(user_id=user_id, bot_id=bot_id, group_id=group_id))
        if group_id:
            row.group_id = group_id
        return row

    @classmethod
    @with_session
    async def get_profile(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, now: int, cap: int,
        interval: int, today: str) -> 'FunFishProfile':
        row = await cls._profile(session, user_id, bot_id, group_id)
        cls._regenerate(row, now, cap, interval)
        if row.count_date != today:
            row.count_date = today
            row.casts_today = 0
        return row

    @classmethod
    @with_session
    async def consume_cast(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, now: int, cap: int,
        interval: int, today: str) -> tuple['FunFishProfile', bool]:
        row = await cls._profile(session, user_id, bot_id, group_id)
        cls._regenerate(row, now, cap, interval)
        if row.count_date != today:
            row.count_date = today
            row.casts_today = 0
        if row.stamina <= 0:
            return (row, False)
        row.stamina -= 1
        row.casts_today += 1
        return (row, True)

    @classmethod
    @with_session
    async def record_daily(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, today: str,
        water: str, target_a: str, target_b: str, fish_id: str, score: int) -> tuple['FunFishProfile', bool, List[int]]:
        row = await cls._profile(session, user_id, bot_id, group_id)
        if row.order_date != today:
            row.order_date = today
            row.order_water = water
            row.order_target_a = target_a
            row.order_target_b = target_b
            row.order_flags = 0
            row.order_rewarded = False
        if row.seen_date != today:
            row.seen_date = today
            row.seen_ids = ''
        seen = {item for item in row.seen_ids.split(',') if item}
        seen.add(fish_id)
        row.seen_ids = ','.join(sorted(seen))
        flags = row.order_flags
        if fish_id == target_a:
            flags |= 1
        if fish_id == target_b:
            flags |= 2
        if len(seen) >= 3:
            flags |= 4
        row.order_flags = flags
        completed_now = flags == 7 and not row.order_rewarded
        if completed_now:
            row.order_rewarded = True
        if row.best_date != today:
            row.best_date = today
            row.best_scores = ''
        scores = [int(part) for part in row.best_scores.split(',') if part.isdigit()]
        scores.append(max(0, int(score)))
        scores = sorted(scores, reverse=True)[:2]
        row.best_scores = ','.join(str(value) for value in scores)
        return (row, completed_now, scores)


class FunFishStat(BaseModel, table=True):
    __table_args__ = {'extend_existing': True}
    group_id: str = Field(default='', title='群号')
    today_casts: int = Field(default=0, title='今日竿数')
    today_date: str = Field(default='', title='今日日期')
    total_casts: int = Field(default=0, title='累计竿数')
    water: str = Field(default='pond', title='当前钓点')
    tickets: int = Field(default=0, title='稀有抛竿券')
    bait: int = Field(default=0, title='鱼饵数量')
    bait_date: str = Field(default='', title='鱼饵发放日期')
    @classmethod
    async def _get_or_create(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str) -> 'FunFishStat':
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id)
        row, _ = await _get_or_create_row(session, stmt, lambda: cls(user_id=user_id, bot_id=bot_id, group_id=''))
        return row
    @classmethod
    @with_session
    async def get_or_create(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str) -> 'FunFishStat':
        return await cls._get_or_create(session, user_id, bot_id, group_id)
    @classmethod
    async def _ensure_daily_bait(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, today_key: str,
        daily: int) -> 'FunFishStat':
        row = await cls._get_or_create(session, user_id, bot_id, group_id)
        if row.bait_date != today_key:
            row.bait_date = today_key
            row.bait = max(row.bait, max(0, daily))
        return row
    @classmethod
    @with_session
    async def ensure_daily_bait(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, today_key: str,
        daily: int) -> 'FunFishStat':
        return await cls._ensure_daily_bait(session, user_id, bot_id, group_id, today_key, daily)
    @classmethod
    @with_session
    async def consume_bait(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, today_key: str,
        daily: int) -> tuple['FunFishStat', bool]:
        row = await cls._ensure_daily_bait(session, user_id, bot_id, group_id, today_key, daily)
        if row.bait <= 0:
            return (row, False)
        row.bait -= 1
        return (row, True)
    @classmethod
    @with_session
    async def add_bait(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, count: int, today_key: str,
        daily: int) -> 'FunFishStat':
        row = await cls._ensure_daily_bait(session, user_id, bot_id, group_id, today_key, daily)
        row.bait = max(0, row.bait + count)
        return row
    @classmethod
    @with_session
    async def consume_cast(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, today_key: str
        ) -> 'FunFishStat':
        row = await cls._get_or_create(session, user_id, bot_id, group_id)
        if row.today_date != today_key:
            row.today_date = today_key
            row.today_casts = 0
        row.today_casts += 1
        row.total_casts += 1
        return row
    @classmethod
    @with_session
    async def set_water(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, water: str
        ) -> 'FunFishStat':
        row = await cls._get_or_create(session, user_id, bot_id, group_id)
        row.water = water
        return row
    @classmethod
    async def _add_tickets(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, count: int
        ) -> 'FunFishStat':
        row = await cls._get_or_create(session, user_id, bot_id, group_id)
        row.tickets = max(0, row.tickets + count)
        return row
    @classmethod
    @with_session
    async def add_tickets(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, count: int
        ) -> 'FunFishStat':
        return await cls._add_tickets(session, user_id, bot_id, group_id, count)
class FunItem(BaseModel, table=True):
    __table_args__ = {'extend_existing': True}
    group_id: str = Field(default='', title='群号')
    item: str = Field(default='', title='物品 id')
    count: int = Field(default=0, title='数量')
    @classmethod
    async def _add(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, item: str, delta: int) -> int:
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(cls.item == item)
        row, _ = await _get_or_create_row(session, stmt, lambda: cls(user_id=user_id, bot_id=bot_id, group_id='',
            item=item, count=0))
        row.count = max(0, row.count + delta)
        return row.count
    @classmethod
    @with_session
    async def add(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, item: str, delta: int) -> int:
        return await cls._add(session, user_id, bot_id, group_id, item, delta)
    @classmethod
    @with_session
    async def claim_once(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, item: str) -> bool:
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(cls.item == item)
        row, created = await _get_or_create_row(session, stmt, lambda: cls(user_id=user_id, bot_id=bot_id,
            group_id='', item=item, count=1))
        if created:
            return True
        if row.count > 0:
            return False
        row.count = 1
        return True
    @classmethod
    @with_session
    async def spend(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, item: str, amount: int
        ) -> tuple[int, bool]:
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(cls.item == item)
        row = await _first_row(session, stmt)
        if row is None or row.count < amount:
            return (row.count if row is not None else 0, False)
        row.count -= amount
        return (row.count, True)
    @classmethod
    @with_read_session
    async def get_count(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, item: str) -> int:
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(cls.item == item)
        row = await _first_row(session, stmt)
        return row.count if row is not None else 0
    @classmethod
    @with_read_session
    async def list_of(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str) -> Dict[str, int]:
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id)
        rows = (await session.execute(stmt)).scalars().all()
        return {row.item: row.count for row in rows if row.count > 0}
class FunKeybox(BaseModel, table=True):
    __table_args__ = {'extend_existing': True}
    group_id: str = Field(default='', title='群号')
    pieces: int = Field(default=0, title='累计碎片')
    pieces_date: str = Field(default='', title='今日碎片日期')
    last_drop: str = Field(default='', title='上次掉落日期')
    keys: int = Field(default=0, title='持有钥匙')
    opens: int = Field(default=0, title='累计开箱')
    @classmethod
    async def _get_or_create(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str) -> 'FunKeybox':
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id)
        row, _ = await _get_or_create_row(session, stmt, lambda: cls(user_id=user_id, bot_id=bot_id, group_id=''))
        return row
    @classmethod
    @with_session
    async def get_or_create(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str) -> 'FunKeybox':
        return await cls._get_or_create(session, user_id, bot_id, group_id)
    @classmethod
    @with_session
    async def add_fragment(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, today_key: str,
        need: int, key_item: str='') -> tuple['FunKeybox', bool, bool]:
        row = await cls._get_or_create(session, user_id, bot_id, group_id)
        if row.last_drop == today_key:
            return (row, False, False)
        if row.pieces_date != today_key:
            row.pieces_date = today_key
        row.pieces += 1
        row.last_drop = today_key
        if row.pieces >= max(1, need):
            row.pieces = 0
            if key_item:
                await FunItem._add(session, user_id, bot_id, group_id, key_item, 1)
            return (row, True, True)
        return (row, True, False)
    @classmethod
    @with_session
    async def use_key(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str) -> tuple['FunKeybox', bool]:
        row = await cls._get_or_create(session, user_id, bot_id, group_id)
        if row.keys <= 0:
            return (row, False)
        row.keys -= 1
        row.opens += 1
        return (row, True)
    @classmethod
    @with_session
    async def add_open(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str) -> 'FunKeybox':
        row = await cls._get_or_create(session, user_id, bot_id, group_id)
        row.opens += 1
        return row
    @classmethod
    @with_session
    async def add_pieces(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, count: int, need: int=3
        ) -> tuple['FunKeybox', int]:
        row = await cls._get_or_create(session, user_id, bot_id, group_id)
        row.pieces += max(0, count)
        per_key = max(1, need)
        merged = 0
        while row.pieces >= per_key:
            row.pieces -= per_key
            merged += 1
        return (row, merged)
    @classmethod
    @with_session
    async def add_keys(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, count: int) -> 'FunKeybox':
        row = await cls._get_or_create(session, user_id, bot_id, group_id)
        row.keys = max(0, row.keys + count)
        return row
    @classmethod
    @with_session
    async def open_rewards(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, merit_amount: int,
        today_key: str, ticket_count: int, nickname: str='', need: int=3, pieces: int=0, keys: int=0, points: int=0
        ) -> tuple['FunKeybox', Optional['FunMeritWallet'], Optional['FunFishStat'], bool]:
        box = await cls._get_or_create(session, user_id, bot_id, group_id)
        if box.keys <= 0:
            return (box, None, None, False)
        box.keys -= 1
        box.opens += 1
        merit = await FunMerit._add_merit(session, user_id, bot_id, group_id, merit_amount, today_key,
            nickname=nickname)
        stat = await FunFishStat._add_tickets(session, user_id, bot_id, group_id, ticket_count)
        if pieces > 0:
            box.pieces += pieces
        if keys > 0:
            box.keys += keys
        per_key = max(1, need)
        while box.pieces >= per_key:
            box.pieces -= per_key
            box.keys += 1
        if points > 0:
            await FunPoint._add_points(session, user_id, bot_id, group_id, points, nickname)
        return (box, merit, stat, True)
class FunSuperpower(BaseModel, table=True):
    __table_args__ = {'extend_existing': True}
    day: str = Field(default='', title='日期')
    will: str = Field(default='', title='超能力')
    but: str = Field(default='', title='代价')
    @classmethod
    @with_read_session
    async def get_day(cls, session: AsyncSession, bot_id: str, day: str) -> Optional['FunSuperpower']:
        stmt = select(cls).where(cls.bot_id == bot_id).where(cls.day == day)
        return await _first_row(session, stmt)
    @classmethod
    @with_session
    async def put_day(cls, session: AsyncSession, bot_id: str, day: str, will: str, but: str) -> 'FunSuperpower':
        stmt = select(cls).where(cls.bot_id == bot_id).where(cls.day == day)
        row, created = await _get_or_create_row(session, stmt, lambda: cls(bot_id=bot_id, user_id='global', day=day,
            will=will, but=but))
        if not created:
            row.will = will
            row.but = but
        return row
    @classmethod
    @with_session
    async def reset_day(cls, session: AsyncSession, bot_id: str, day: str, will: str, but: str) -> 'FunSuperpower':
        stmt = select(cls).where(cls.bot_id == bot_id).where(cls.day == day)
        row, created = await _get_or_create_row(session, stmt, lambda: cls(bot_id=bot_id, user_id='global', day=day,
            will=will, but=but))
        if not created:
            row.will = will
            row.but = but
        await session.execute(delete(FunSuperpowerVote).where(FunSuperpowerVote.bot_id == bot_id).where(
            FunSuperpowerVote.day == day))
        await session.execute(delete(FunSuperpowerComment).where(FunSuperpowerComment.bot_id == bot_id).where(
            FunSuperpowerComment.day == day))
        return row
class FunSuperpowerVote(BaseModel, table=True):
    __table_args__ = {'extend_existing': True}
    group_id: str = Field(default='', title='群号')
    day: str = Field(default='', title='日期')
    choice: str = Field(default='', title='press / notPress')
    @classmethod
    @with_read_session
    async def get_choice(cls, session: AsyncSession, bot_id: str, day: str, user_id: str) -> Optional[str]:
        stmt = select(cls).where(cls.bot_id == bot_id).where(cls.day == day).where(cls.user_id == user_id)
        row = await _first_row(session, stmt)
        return row.choice if row is not None else None
    @classmethod
    @with_session
    async def set_choice(cls, session: AsyncSession, bot_id: str, day: str, user_id: str, choice: str) -> None:
        stmt = select(cls).where(cls.bot_id == bot_id).where(cls.day == day).where(cls.user_id == user_id)
        row, created = await _get_or_create_row(session, stmt, lambda: cls(bot_id=bot_id, user_id=user_id, day=day,
            choice=choice))
        if not created:
            row.choice = choice
    @classmethod
    @with_read_session
    async def choices_of(cls, session: AsyncSession, bot_id: str, day: str) -> Dict[str, str]:
        stmt = select(cls.user_id, cls.choice).where(cls.bot_id == bot_id).where(cls.day == day)
        result = await session.execute(stmt)
        return {str(r[0]): str(r[1] or '') for r in result.all()}
    @classmethod
    @with_read_session
    async def tally(cls, session: AsyncSession, bot_id: str, day: str) -> tuple[int, int]:
        stmt = select(cls.choice, func.count()).where(cls.bot_id == bot_id).where(cls.day == day).group_by(cls.choice)
        rows = (await session.execute(stmt)).all()
        counts = {str(r[0]): int(r[1] or 0) for r in rows}
        return (counts.get('press', 0), counts.get('notPress', 0))
def _apply_vote(row: 'FunSuperpowerComment', user_id: str, kind: str) -> bool:
    like_users = [item for item in row.likes.split(',') if item]
    dislike_users = [item for item in row.dislikes.split(',') if item]
    target, other = (like_users, dislike_users) if kind == 'like' else (dislike_users, like_users)
    if user_id in target:
        return False
    if user_id in other:
        other.remove(user_id)
    target.append(user_id)
    row.likes = ','.join(like_users)
    row.dislikes = ','.join(dislike_users)
    return True
class FunSuperpowerComment(BaseModel, table=True):
    __table_args__ = {'extend_existing': True}
    day: str = Field(default='', title='日期')
    seq: int = Field(default=0, title='当天编号')
    avatar: str = Field(default='', title='头像 URL')
    message: str = Field(default='', title='内容')
    status: str = Field(default='pending', title='pending/approved/rejected')
    likes: str = Field(default='', title='点赞用户，逗号分隔')
    dislikes: str = Field(default='', title='点踩用户，逗号分隔')
    created_at: int = Field(default=0, title='创建时间戳')
    @classmethod
    @with_read_session
    async def list_all(cls, session: AsyncSession, bot_id: str, day: str) -> List['FunSuperpowerComment']:
        stmt = select(cls).where(cls.bot_id == bot_id).where(cls.day == day).order_by(asc(col(cls.seq)))
        result = await session.execute(stmt)
        return list(result.scalars().all())
    @classmethod
    async def _by_status(cls, session: AsyncSession, bot_id: str, day: str, status: str) -> List['FunSuperpowerComment'
        ]:
        stmt = select(cls).where(cls.bot_id == bot_id).where(cls.day == day).where(cls.status == status).order_by(asc(
            col(cls.seq)))
        result = await session.execute(stmt)
        return list(result.scalars().all())
    @classmethod
    @with_read_session
    async def list_by_status(cls, session: AsyncSession, bot_id: str, day: str, status: str) -> List[
        'FunSuperpowerComment']:
        stmt = select(cls).where(cls.bot_id == bot_id).where(cls.day == day).where(cls.status == status).order_by(asc(
            col(cls.seq)))
        result = await session.execute(stmt)
        return list(result.scalars().all())
    @classmethod
    @with_session
    async def add_comment(cls, session: AsyncSession, bot_id: str, day: str, user_id: str, avatar: str, message: str,
        status: str, now_ts: int) -> 'FunSuperpowerComment':
        for _ in range(3):
            max_seq = (await session.execute(select(func.coalesce(func.max(cls.seq), 0)).where(cls.day == day))).scalar()
            next_seq = int(max_seq or 0) + 1
            row = cls(bot_id=bot_id, user_id=user_id, day=day, seq=next_seq, avatar=avatar, message=message,
                status=status, created_at=now_ts)
            if await _try_insert(session, row):
                return row
        raise RuntimeError('评论编号分配冲突，请重试')
    @classmethod
    async def _by_seq(cls, session: AsyncSession, bot_id: str, day: str, seq: int) -> Optional['FunSuperpowerComment']:
        stmt = select(cls).where(cls.bot_id == bot_id).where(cls.day == day).where(cls.seq == seq)
        return await _first_row(session, stmt)
    @classmethod
    @with_read_session
    async def get_by_seq(cls, session: AsyncSession, bot_id: str, day: str, seq: int) -> Optional['FunSuperpowerComment'
        ]:
        return await cls._by_seq(session, bot_id, day, seq)
    @classmethod
    @with_session
    async def review_comment(cls, session: AsyncSession, bot_id: str, day: str, seq: int, status: str) -> Optional[
        'FunSuperpowerComment']:
        row = await cls._by_seq(session, bot_id, day, seq)
        if row is None:
            return None
        if row.status != 'pending' and row.status != status:
            return row
        await session.execute(update(cls).where(cls.bot_id == bot_id).where(cls.day == day).where(cls.seq == seq)
            .values(status=status))
        await session.flush()
        return await cls._by_seq(session, bot_id, day, seq)
    @classmethod
    @with_session
    async def pass_all(cls, session: AsyncSession, bot_id: str, day: str) -> int:
        pending = await cls._by_status(session, bot_id, day, 'pending')
        if not pending:
            return 0
        await session.execute(update(cls).where(cls.bot_id == bot_id).where(cls.day == day).where(cls
            .status == 'pending').values(status='approved'))
        await session.flush()
        return len(pending)
    @classmethod
    @with_session
    async def toggle_like(cls, session: AsyncSession, bot_id: str, day: str, seq: int, user_id: str, kind: str
        ) -> tuple[bool, Optional['FunSuperpowerComment']]:
        stmt = select(cls).where(cls.bot_id == bot_id).where(cls.day == day).where(cls.seq == seq).where(cls.status ==
            'approved')
        row = await _first_row(session, stmt)
        if row is None:
            return (False, None)
        return (_apply_vote(row, user_id, kind), row)
    @classmethod
    @with_session
    async def toggle_like_by_id(cls, session: AsyncSession, bot_id: str, row_id: int, day: str, seq: int, user_id: str,
        kind: str, created_at: int=0) -> tuple[bool, Optional['FunSuperpowerComment']]:
        stmt = select(cls).where(cls.id == row_id).where(cls.bot_id == bot_id).where(cls.day == day).where(cls.status ==
            'approved')
        if seq > 0:
            stmt = stmt.where(cls.seq == seq)
        if created_at > 0:
            stmt = stmt.where(cls.created_at == created_at)
        row = (await session.execute(stmt.limit(1))).scalars().first()
        if row is None:
            return (False, None)
        return (_apply_vote(row, user_id, kind), row)
    @classmethod
    @with_read_session
    async def list_review_queue(cls, session: AsyncSession, day: str) -> List['FunSuperpowerComment']:
        stmt = select(cls).where(cls.day == day).where(cls.status == 'pending').order_by(asc(col(cls.seq)))
        result = await session.execute(stmt)
        return list(result.scalars().all())
    @classmethod
    @with_session
    async def review_by_id(cls, session: AsyncSession, row_id: int, day: str, status: str) -> Optional[
        'FunSuperpowerComment']:
        if row_id <= 0:
            return None
        stmt = select(cls).where(cls.day == day).where(cls.seq == row_id).order_by(asc(col(cls.id))).limit(1)
        row = (await session.execute(stmt)).scalars().first()
        if row is None:
            return None
        if row.status != 'pending' and row.status != status:
            return row
        await session.execute(update(cls).where(cls.id == row.id).values(status=status))
        await session.flush()
        return (await session.execute(select(cls).where(cls.id == row.id).limit(1))).scalars().first()
    @classmethod
    @with_session
    async def pass_all_review(cls, session: AsyncSession, day: str) -> int:
        pending = (await session.execute(select(func.count()).select_from(cls).where(cls.day == day).where(cls
            .status == 'pending'))).scalar()
        count = int(pending or 0)
        if not count:
            return 0
        await session.execute(update(cls).where(cls.day == day).where(cls.status == 'pending').values(status='approved'))
        await session.flush()
        return count
def like_count(row: FunSuperpowerComment) -> int:
    return len([item for item in row.likes.split(',') if item])
def dislike_count(row: FunSuperpowerComment) -> int:
    return len([item for item in row.dislikes.split(',') if item])

class FunXieyinScore(BaseModel, table=True):
    __table_args__ = {'extend_existing': True}
    group_id: str = Field(default='', title='群号')
    nickname: str = Field(default='', title='昵称快照')
    score: int = Field(default=0, title='答对次数')
    solved: int = Field(default=0, title='抢答成功次数（与答对同步）')
    robbed: int = Field(default=0, title='被抢答次数')
    failed: int = Field(default=0, title='答错次数')
    @classmethod
    async def _get_or_create(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, nickname: str=''
        ) -> 'FunXieyinScore':
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(cls.group_id == group_id)
        row, _ = await _get_or_create_row(session, stmt, lambda: cls(user_id=user_id, bot_id=bot_id,
            group_id=group_id, nickname=nickname))
        if nickname and row.nickname != nickname:
            row.nickname = nickname
        return row
    @classmethod
    @with_session
    async def add_correct(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, nickname: str=''
        ) -> 'FunXieyinScore':
        row = await cls._get_or_create(session, user_id, bot_id, group_id, nickname)
        row.score += 1
        row.solved += 1
        return row
    @classmethod
    @with_session
    async def add_stat(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, field: str, nickname: str=
        '') -> 'FunXieyinScore':
        row = await cls._get_or_create(session, user_id, bot_id, group_id, nickname)
        if field == 'robbed':
            row.robbed += 1
        elif field == 'failed':
            row.failed += 1
        return row
    @classmethod
    @with_read_session
    async def get_score(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str) -> Optional[
        'FunXieyinScore']:
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(cls.group_id == group_id)
        return await _first_row(session, stmt)
    @classmethod
    @with_read_session
    async def stats_of(cls, session: AsyncSession, user_id: str, bot_id: str) -> Tuple[int, int, int, int]:
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id)
        result = await session.execute(stmt)
        rows = list(result.scalars().all())
        return (sum((row.score for row in rows)), sum((row.solved for row in rows)), sum((row.robbed for row in rows)),
            sum((row.failed for row in rows)))
    @classmethod
    @with_read_session
    async def top(cls, session: AsyncSession, bot_id: str, limit: int=10) -> List[Tuple[str, str, int, int]]:
        totals = select(cls.user_id, func.sum(cls.score).label('score'), func.sum(cls.solved).label('solved'), func.max(
            cls.nickname).label('nickname')).where(cls.bot_id == bot_id).where(cls.score > 0).group_by(cls.user_id
            ).subquery()
        stmt = select(totals.c.user_id, totals.c.nickname, totals.c.score, totals.c.solved).order_by(desc(totals.c.score
            ), asc(totals.c.user_id)).limit(limit)
        result = await session.execute(stmt)
        return [(row[0], row[1] or '', int(row[2] or 0), int(row[3] or 0)) for row in result.all()]
    @classmethod
    @with_read_session
    async def top_group(cls, session: AsyncSession, bot_id: str, group_id: str, limit: int=10) -> List['FunXieyinScore'
        ]:
        stmt = select(cls).where(cls.bot_id == bot_id).where(cls.group_id == group_id).where(cls.score > 0).order_by(
            desc(col(cls.score)), asc(col(cls.user_id))).limit(limit)
        result = await session.execute(stmt)
        return list(result.scalars().all())
    @classmethod
    @with_read_session
    async def rank_of(cls, session: AsyncSession, user_id: str, bot_id: str) -> int:
        my_total = sum((row.score for row in (await session.execute(select(cls).where(cls.user_id == user_id).where(cls
            .bot_id == bot_id))).scalars().all()))
        if my_total <= 0:
            return 0
        totals = select(cls.user_id, func.sum(cls.score).label('total')).where(cls.bot_id == bot_id).group_by(cls
            .user_id).subquery()
        higher = select(func.count()).select_from(totals).where(totals.c.total > my_total)
        tied = select(func.count()).select_from(totals).where(totals.c.total == my_total).where(totals.c
            .user_id < user_id)
        return int((await session.execute(higher)).scalar() or 0) + int((await session.execute(tied)).scalar() or 0) + 1
    @classmethod
    @with_read_session
    async def rank_group_of(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str) -> int:
        if not group_id:
            return 0
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(cls.group_id == group_id)
        row = await _first_row(session, stmt)
        if row is None or row.score <= 0:
            return 0
        base = select(func.count()).select_from(cls).where(cls.bot_id == bot_id).where(cls.group_id == group_id)
        higher = await session.execute(base.where(cls.score > row.score))
        tied = await session.execute(base.where(cls.score == row.score).where(col(cls.user_id) < user_id))
        return int(higher.scalar() or 0) + int(tied.scalar() or 0) + 1

class FunPigDaily(BaseModel, table=True):
    __table_args__ = {'extend_existing': True}
    group_id: str = Field(default='', title='群号')
    date: str = Field(default='', title='日期 YYYY-MM-DD')
    pig_id: str = Field(default='', title='小猪 ID')
    is_new: bool = Field(default=False, title='是否首次收藏')
    copies_after: int = Field(default=0, title='抽完后的累计次数')
    growth: int = Field(default=0, title='本次成长 EX 等级')
    makeup: bool = Field(default=False, title='是否补签')
    @classmethod
    @with_read_session
    async def get_daily(cls, session: AsyncSession, user_id: str, bot_id: str, date: str) -> Optional['FunPigDaily']:
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(cls.date == date).order_by(
            asc(col(cls.id)))
        result = await session.execute(stmt)
        return result.scalars().first()
    @classmethod
    @with_session
    async def create_daily(cls, session: AsyncSession, user_id: str, bot_id: str, date: str, pig_id: str, group_id: str=
        '', is_new: bool=False, copies_after: int=1, growth: int=0, makeup: bool=False) -> Tuple['FunPigDaily', bool]:
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(cls.date == date).order_by(
            asc(col(cls.id)))
        result = await session.execute(stmt)
        row = result.scalars().first()
        if row is not None:
            return (row, False)
        row, created = await _get_or_create_row(session, stmt, lambda: cls(user_id=user_id, bot_id=bot_id,
            date=date, pig_id=pig_id, group_id=group_id, is_new=is_new, copies_after=copies_after, growth=growth,
            makeup=makeup))
        return (row, created)
    @classmethod
    @with_session
    async def update_daily(cls, session: AsyncSession, user_id: str, bot_id: str, date: str, is_new: bool,
        copies_after: int, growth: int) -> None:
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(cls.date == date).order_by(
            asc(col(cls.id)))
        row = (await session.execute(stmt)).scalars().first()
        if row is not None:
            row.is_new = is_new
            row.copies_after = copies_after
            row.growth = growth
    @classmethod
    @with_read_session
    async def list_recent(cls, session: AsyncSession, user_id: str, bot_id: str, limit: int=7) -> List['FunPigDaily']:
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id).order_by(desc(cls.date)).limit(
            limit)
        result = await session.execute(stmt)
        return list(result.scalars().all())
    @classmethod
    @with_read_session
    async def list_group_date(cls, session: AsyncSession, bot_id: str, group_id: str, date: str) -> List['FunPigDaily']:
        stmt = select(cls).where(cls.bot_id == bot_id).where(cls.group_id == group_id).where(cls.date == date)
        result = await session.execute(stmt)
        return list(result.scalars().all())

class FunPigCollection(BaseModel, table=True):
    __table_args__ = {'extend_existing': True}
    pig_id: str = Field(default='', title='小猪 ID')
    copies: int = Field(default=0, title='抽到次数')
    growth_bonus: int = Field(default=0, title='加餐成长')
    first_date: str = Field(default='', title='首次获得日期')
    @classmethod
    @with_read_session
    async def get_one(cls, session: AsyncSession, user_id: str, bot_id: str, pig_id: str) -> Optional['FunPigCollection'
        ]:
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(cls.pig_id == pig_id)
        return await _first_row(session, stmt)
    @classmethod
    @with_read_session
    async def list_all(cls, session: AsyncSession, user_id: str, bot_id: str) -> List['FunPigCollection']:
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id).order_by(desc(col(cls.copies)),
            asc(col(cls.pig_id)))
        result = await session.execute(stmt)
        return list(result.scalars().all())
    @classmethod
    @with_session
    async def add_copy(cls, session: AsyncSession, user_id: str, bot_id: str, pig_id: str, date: str
        ) -> 'FunPigCollection':
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(cls.pig_id == pig_id)
        row, created = await _get_or_create_row(session, stmt, lambda: cls(user_id=user_id, bot_id=bot_id,
            pig_id=pig_id, copies=1, growth_bonus=0, first_date=date))
        if not created:
            row.copies += 1
        return row
    @classmethod
    @with_session
    async def add_growth(cls, session: AsyncSession, user_id: str, bot_id: str, pig_id: str) -> Optional[
        'FunPigCollection']:
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(cls.pig_id == pig_id)
        row = await _first_row(session, stmt)
        if row is None:
            return None
        row.growth_bonus += 1
        return row

class FunPigRoast(BaseModel, table=True):
    __table_args__ = {'extend_existing': True}
    group_id: str = Field(default='', title='群号')
    target_id: str = Field(default='', title='目标用户 ID（自己烤自己是自己）')
    target_name: str = Field(default='', title='目标昵称快照')
    date: str = Field(default='', title='日期 YYYY-MM-DD')
    result: str = Field(default='', title='结果 success/escape/backfire')
    kind: str = Field(default='', title='类型 self/other/urgent')
    created_at: int = Field(default=0, title='时间戳（秒）')
    @classmethod
    @with_session
    async def add_roast(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, target_id: str,
        target_name: str, date: str, result: str, kind: str, created_at: int) -> 'FunPigRoast':
        row = cls(user_id=user_id, bot_id=bot_id, group_id=group_id, target_id=target_id, target_name=target_name, date=
            date, result=result, kind=kind, created_at=created_at)
        session.add(row)
        return row
    @classmethod
    @with_session
    async def claim_urgent_roast(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, target_id: str,
        target_name: str, date: str, created_at: int) -> bool:
        exists = (await session.execute(select(cls.id).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(
            cls.date == date).where(cls.kind == 'urgent').limit(1))).first()
        if exists is not None:
            return False
        return await _try_insert(session, cls(user_id=user_id, bot_id=bot_id, group_id=group_id, target_id=target_id,
            target_name=target_name, date=date, result='success', kind='urgent', created_at=created_at))
    @classmethod
    @with_session
    async def add_roast_feed(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, target_id: str,
        target_name: str, date: str, result: str, created_at: int, feed_pig_id: str) -> Tuple['FunPigRoast', Optional[
        'FunPigCollection']]:
        row = cls(user_id=user_id, bot_id=bot_id, group_id=group_id, target_id=target_id, target_name=target_name, date=
            date, result=result, kind='other', created_at=created_at)
        session.add(row)
        await session.flush()
        if result != 'success':
            return (row, None)
        prior = (await session.execute(select(cls.id).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(
            cls.date == date).where(cls.kind == 'other').where(cls.result == 'success').where(cls.id != row.id).limit(1)
            )).first()
        if prior is not None:
            return (row, None)
        collection = (await session.execute(select(FunPigCollection).where(FunPigCollection.user_id == user_id).where(
            FunPigCollection.bot_id == bot_id).where(FunPigCollection.pig_id == feed_pig_id))).scalars().first()
        if collection is not None:
            collection.growth_bonus += 1
        return (row, collection)
    @classmethod
    @with_session
    async def claim_self_roast(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, pig_id: str,
        pig_name: str, date: str, created_at: int) -> Tuple[bool, Optional['FunPigCollection']]:
        exists = (await session.execute(select(cls.id).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(
            cls.date == date).where(cls.kind == 'self').limit(1))).first()
        if exists is not None:
            return (False, None)
        session.add(cls(user_id=user_id, bot_id=bot_id, group_id=group_id, target_id=user_id, target_name=pig_name,
            date=date, result='success', kind='self', created_at=created_at))
        collection = (await session.execute(select(FunPigCollection).where(FunPigCollection.user_id == user_id).where(
            FunPigCollection.bot_id == bot_id).where(FunPigCollection.pig_id == pig_id))).scalars().first()
        if collection is not None:
            collection.growth_bonus += 1
        return (True, collection)
    @classmethod
    @with_read_session
    async def list_by_date(cls, session: AsyncSession, bot_id: str, group_id: str, date: str) -> List['FunPigRoast']:
        stmt = select(cls).where(cls.bot_id == bot_id).where(cls.group_id == group_id).where(cls.date == date).order_by(
            desc(col(cls.id))).limit(500)
        result = await session.execute(stmt)
        return list(result.scalars().all())
    @classmethod
    @with_read_session
    async def list_user_date(cls, session: AsyncSession, user_id: str, bot_id: str, date: str) -> List['FunPigRoast']:
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(cls.date == date).order_by(
            desc(col(cls.id))).limit(50)
        result = await session.execute(stmt)
        return list(result.scalars().all())

class FunPigCharge(BaseModel, table=True):
    __table_args__ = {'extend_existing': True}
    charges: int = Field(default=0, title='剩余次数')
    updated_at: int = Field(default=0, title='上次结算时间戳')
    @classmethod
    @with_read_session
    async def get_charge(cls, session: AsyncSession, user_id: str, bot_id: str) -> Optional['FunPigCharge']:
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id)
        return await _first_row(session, stmt)
    @classmethod
    @with_session
    async def save_charge(cls, session: AsyncSession, user_id: str, bot_id: str, charges: int, updated_at: int
        ) -> 'FunPigCharge':
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id)
        row, created = await _get_or_create_row(session, stmt, lambda: cls(user_id=user_id, bot_id=bot_id,
            charges=charges, updated_at=updated_at))
        if not created:
            row.charges = charges
            row.updated_at = updated_at
        return row
    @classmethod
    @with_session
    async def consume_charge(cls, session: AsyncSession, user_id: str, bot_id: str, now: int, cap: int, recover: int
        ) -> Tuple['FunPigCharge', bool]:
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id)
        row, created = await _get_or_create_row(session, stmt, lambda: cls(user_id=user_id, bot_id=bot_id,
            charges=cap, updated_at=now))
        if not created:
            gained = max(0, (now - row.updated_at) // max(1, recover))
            if gained > 0:
                row.charges = min(cap, row.charges + int(gained))
                row.updated_at = now if row.charges >= cap else row.updated_at + int(gained) * recover
        if row.charges <= 0:
            return (row, False)
        row.charges -= 1
        return (row, True)

class _BestBoard:
    _metric: ClassVar[str] = 'score'
    _higher: ClassVar[bool] = True
    @classmethod
    def _m(cls):
        return getattr(cls, cls._metric)
    @classmethod
    def _agg(cls):
        return func.max if cls._higher else func.min
    @classmethod
    def _ord(cls):
        return desc if cls._higher else asc
    @classmethod
    @with_read_session
    async def best_of(cls, session: AsyncSession, user_id: str, bot_id: str) -> Optional[Self]:
        m = cls._m()
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(m > 0).order_by(
            cls._ord()(col(m))).limit(1)
        return (await session.execute(stmt)).scalar_one_or_none()
    @classmethod
    async def _top_rows(cls, session: AsyncSession, bot_id: str, limit: int, group_id: str = ''):
        m = cls._m()
        best = select(cls.user_id, cls._agg()(m).label('best'), func.max(cls.nickname).label('nickname')).where(
            cls.bot_id == bot_id)
        best = best.where(cls.group_id == group_id) if group_id else best
        best = best.where(m > 0).group_by(cls.user_id).subquery()
        stmt = select(best.c.user_id, best.c.nickname, best.c.best).order_by(cls._ord()(best.c.best),
            asc(best.c.user_id)).limit(limit)
        return (await session.execute(stmt)).all()
    @classmethod
    @with_read_session
    async def top(cls, session: AsyncSession, bot_id: str, limit: int = 10) -> List[Self]:
        rows = await cls._top_rows(session, bot_id, limit)
        return [cls(user_id=r[0], bot_id=bot_id, nickname=r[1] or '', **{cls._metric: int(r[2])}) for r in rows]
    @classmethod
    @with_read_session
    async def top_group(cls, session: AsyncSession, bot_id: str, group_id: str, limit: int = 10) -> List[Self]:
        rows = await cls._top_rows(session, bot_id, limit, group_id)
        return [cls(user_id=r[0], bot_id=bot_id, group_id=group_id, nickname=r[1] or '', **{cls._metric: int(r[2])})
            for r in rows]
    @classmethod
    @with_read_session
    async def group_best_of(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str) -> Optional[Self]:
        if not group_id:
            return None
        m = cls._m()
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(cls.group_id == group_id
            ).where(m > 0).order_by(cls._ord()(col(m))).limit(1)
        return (await session.execute(stmt)).scalar_one_or_none()
    @classmethod
    @with_read_session
    async def count_of(cls, session: AsyncSession, user_id: str, bot_id: str) -> int:
        stmt = select(func.count()).select_from(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id)
        return int((await session.execute(stmt)).scalar() or 0)
    @classmethod
    async def _rank(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str = '') -> int:
        m = cls._m()
        best = select(cls.user_id, cls._agg()(m).label('best')).where(cls.bot_id == bot_id)
        best = best.where(cls.group_id == group_id) if group_id else best
        best = best.where(m > 0).group_by(cls.user_id).subquery()
        mine = (await session.execute(select(best.c.best).where(best.c.user_id == user_id))).scalar_one_or_none()
        if mine is None:
            return 0
        cond = best.c.best > mine if cls._higher else best.c.best < mine
        higher = select(func.count()).select_from(best).where(cond)
        tied = select(func.count()).select_from(best).where(best.c.best == mine).where(best.c.user_id < user_id)
        return int((await session.execute(higher)).scalar() or 0) + int((await session.execute(tied)).scalar() or 0) + 1
    @classmethod
    @with_read_session
    async def rank_of(cls, session: AsyncSession, user_id: str, bot_id: str) -> int:
        return await cls._rank(session, user_id, bot_id)
    @classmethod
    @with_read_session
    async def rank_group_of(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str) -> int:
        if not group_id:
            return 0
        return await cls._rank(session, user_id, bot_id, group_id)

class _SumBoard:
    @classmethod
    async def _get_or_create(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str,
        nickname: str = '') -> Self:
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(cls.group_id == group_id)
        row, _ = await _get_or_create_row(session, stmt, lambda: cls(user_id=user_id, bot_id=bot_id,
            group_id=group_id, nickname=nickname))
        if nickname and row.nickname != nickname:
            row.nickname = nickname
        return row
    @classmethod
    @with_read_session
    async def get_score(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str) -> Optional[Self]:
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(cls.group_id == group_id)
        return await _first_row(session, stmt)
    @classmethod
    @with_read_session
    async def top(cls, session: AsyncSession, bot_id: str, limit: int = 10) -> List[Tuple[str, str, int]]:
        totals = select(cls.user_id, func.sum(cls.score).label('score'), func.max(cls.nickname).label('nickname')
            ).where(cls.bot_id == bot_id).where(cls.score > 0).group_by(cls.user_id).subquery()
        stmt = select(totals.c.user_id, totals.c.nickname, totals.c.score).order_by(desc(totals.c.score),
            asc(totals.c.user_id)).limit(limit)
        return [(r[0], r[1] or '', int(r[2] or 0)) for r in (await session.execute(stmt)).all()]
    @classmethod
    @with_read_session
    async def top_group(cls, session: AsyncSession, bot_id: str, group_id: str, limit: int = 10) -> List[Self]:
        stmt = select(cls).where(cls.bot_id == bot_id).where(cls.group_id == group_id).where(cls.score > 0).order_by(
            desc(col(cls.score)), asc(col(cls.user_id))).limit(limit)
        return list((await session.execute(stmt)).scalars().all())
    @classmethod
    @with_read_session
    async def total_of(cls, session: AsyncSession, user_id: str, bot_id: str) -> int:
        stmt = select(func.coalesce(func.sum(cls.score), 0)).where(cls.bot_id == bot_id).where(cls
            .user_id == user_id).where(cls.score > 0)
        return int((await session.execute(stmt)).scalar() or 0)
    @classmethod
    @with_read_session
    async def rank_of(cls, session: AsyncSession, user_id: str, bot_id: str) -> int:
        totals = select(cls.user_id, func.sum(cls.score).label('total')).where(cls.bot_id == bot_id).where(
            cls.score > 0).group_by(cls.user_id).subquery()
        mine = (await session.execute(select(totals.c.total).where(totals.c.user_id == user_id))
            ).scalar_one_or_none()
        if not mine:
            return 0
        higher = select(func.count()).select_from(totals).where(totals.c.total > mine)
        tied = select(func.count()).select_from(totals).where(totals.c.total == mine).where(totals.c.user_id < user_id)
        return int((await session.execute(higher)).scalar() or 0) + int((await session.execute(tied)).scalar() or 0) + 1
    @classmethod
    @with_read_session
    async def rank_group_of(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str) -> int:
        if not group_id:
            return 0
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(cls.group_id == group_id)
        row = await _first_row(session, stmt)
        if row is None or row.score <= 0:
            return 0
        base = select(func.count()).select_from(cls).where(cls.bot_id == bot_id).where(cls.group_id == group_id)
        higher = await session.execute(base.where(cls.score > row.score))
        tied = await session.execute(base.where(cls.score == row.score).where(col(cls.user_id) < user_id))
        return int(higher.scalar() or 0) + int(tied.scalar() or 0) + 1

class FunSchulteRecord(_BestBoard, BaseModel, table=True):
    __table_args__ = {'extend_existing': True}
    _metric: ClassVar[str] = 'duration_ms'
    _higher: ClassVar[bool] = False
    group_id: str = Field(default='', title='群号')
    nickname: str = Field(default='', title='昵称快照')
    duration_ms: int = Field(default=0, title='用时（毫秒）')
    created_at: int = Field(default=0, title='完成时间戳（秒）')
    @classmethod
    @with_session
    async def add_record(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, nickname: str,
        duration_ms: int, created_at: int) -> 'FunSchulteRecord':
        row = cls(user_id=user_id, bot_id=bot_id, group_id=group_id, nickname=nickname, duration_ms=duration_ms,
            created_at=created_at)
        session.add(row)
        return row

class Fun2048Record(_BestBoard, BaseModel, table=True):
    __table_args__ = {'extend_existing': True}
    _metric: ClassVar[str] = 'score'
    _higher: ClassVar[bool] = True
    group_id: str = Field(default='', title='群号')
    nickname: str = Field(default='', title='昵称快照')
    score: int = Field(default=0, title='本局得分')
    created_at: int = Field(default=0, title='时间戳（秒）')
    @classmethod
    @with_session
    async def add_record(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, nickname: str,
        score: int, created_at: int) -> 'Fun2048Record':
        row = cls(user_id=user_id, bot_id=bot_id, group_id=group_id, nickname=nickname, score=score, created_at=
            created_at)
        session.add(row)
        return row

class FunMineRecord(_BestBoard, BaseModel, table=True):
    __table_args__ = {'extend_existing': True}
    _metric: ClassVar[str] = 'duration_ms'
    _higher: ClassVar[bool] = False
    group_id: str = Field(default='', title='群号')
    nickname: str = Field(default='', title='昵称快照')
    duration_ms: int = Field(default=0, title='用时（毫秒）')
    created_at: int = Field(default=0, title='完成时间戳（秒）')
    @classmethod
    @with_session
    async def add_record(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, nickname: str,
        duration_ms: int, created_at: int) -> 'FunMineRecord':
        row = cls(user_id=user_id, bot_id=bot_id, group_id=group_id, nickname=nickname, duration_ms=duration_ms,
            created_at=created_at)
        session.add(row)
        return row

class Fun24Score(_SumBoard, BaseModel, table=True):
    __table_args__ = {'extend_existing': True}
    group_id: str = Field(default='', title='群号')
    nickname: str = Field(default='', title='昵称快照')
    score: int = Field(default=0, title='答对次数')
    failed: int = Field(default=0, title='答错次数')
    @classmethod
    @with_session
    async def add_correct(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, nickname: str = ''
        ) -> 'Fun24Score':
        row = await cls._get_or_create(session, user_id, bot_id, group_id, nickname)
        row.score += 1
        return row
    @classmethod
    @with_session
    async def add_failed(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, nickname: str = ''
        ) -> 'Fun24Score':
        row = await cls._get_or_create(session, user_id, bot_id, group_id, nickname)
        row.failed += 1
        return row

class FunIdiomScore(_SumBoard, BaseModel, table=True):
    __table_args__ = {'extend_existing': True}
    group_id: str = Field(default='', title='群号')
    nickname: str = Field(default='', title='昵称快照')
    score: int = Field(default=0, title='接龙成功次数')
    longest: int = Field(default=0, title='参与过的最长链长度')
    @classmethod
    @with_session
    async def add_success(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, chain_len: int,
        nickname: str = '') -> 'FunIdiomScore':
        row = await cls._get_or_create(session, user_id, bot_id, group_id, nickname)
        row.score += 1
        row.longest = max(row.longest, chain_len)
        return row

class FunWuwaGuessStat(BaseModel, table=True):
    __table_args__ = {'extend_existing': True}
    nickname: str = Field(default='', title='昵称快照')
    final_wins: int = Field(default=0, title='最终胜场（本人猜中）')
    join_wins: int = Field(default=0, title='参与胜场（有效参与且本局获胜）')
    played: int = Field(default=0, title='参与局数（有过有效猜测）')
    active_days: str = Field(default='', title='活跃日期（北京时间 YYYY-MM-DD 逗号分隔）')
    @classmethod
    @with_session
    async def record_round(cls, session: AsyncSession, bot_id: str, participants: List[Tuple[str, str]],
        winner_id: str = '', won: bool = False, day: str = '') -> None:
        for uid, nickname in participants:
            if not uid:
                continue
            stmt = select(cls).where(cls.user_id == uid).where(cls.bot_id == bot_id)
            row, _ = await _get_or_create_row(session, stmt,
                lambda u=uid, n=nickname: cls(user_id=u, bot_id=bot_id, nickname=n))
            row.played = int(row.played or 0) + 1
            if won:
                row.join_wins = int(row.join_wins or 0) + 1
                if uid == winner_id:
                    row.final_wins = int(row.final_wins or 0) + 1
            if nickname:
                row.nickname = nickname
            if day:
                days = {item for item in str(row.active_days or '').split(',') if item}
                days.add(day)
                row.active_days = ','.join(sorted(days))
    @classmethod
    @with_read_session
    async def get_summary(cls, session: AsyncSession, user_id: str, bot_id: str) -> Tuple[int, int, int, int]:
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id)
        row = await _first_row(session, stmt)
        if row is None:
            return (0, 0, 0, 0)
        days = len({item for item in str(row.active_days or '').split(',') if item})
        return (int(row.final_wins or 0), int(row.join_wins or 0), int(row.played or 0), days)

class FunGenshinGuessStat(BaseModel, table=True):
    __table_args__ = {'extend_existing': True}
    nickname: str = Field(default='', title='昵称快照')
    final_wins: int = Field(default=0, title='最终胜场（本人猜中）')
    join_wins: int = Field(default=0, title='参与胜场（有效参与且本局获胜）')
    played: int = Field(default=0, title='参与局数（有过有效猜测）')
    active_days: str = Field(default='', title='活跃日期（北京时间 YYYY-MM-DD 逗号分隔）')
    @classmethod
    @with_session
    async def record_round(cls, session: AsyncSession, bot_id: str, participants: List[Tuple[str, str]],
        winner_id: str = '', won: bool = False, day: str = '') -> None:
        for uid, nickname in participants:
            if not uid:
                continue
            stmt = select(cls).where(cls.user_id == uid).where(cls.bot_id == bot_id)
            row, _ = await _get_or_create_row(session, stmt,
                lambda u=uid, n=nickname: cls(user_id=u, bot_id=bot_id, nickname=n))
            row.played = int(row.played or 0) + 1
            if won:
                row.join_wins = int(row.join_wins or 0) + 1
                if uid == winner_id:
                    row.final_wins = int(row.final_wins or 0) + 1
            if nickname:
                row.nickname = nickname
            if day:
                days = {item for item in str(row.active_days or '').split(',') if item}
                days.add(day)
                row.active_days = ','.join(sorted(days))
    @classmethod
    @with_read_session
    async def get_summary(cls, session: AsyncSession, user_id: str, bot_id: str) -> Tuple[int, int, int, int]:
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id)
        row = await _first_row(session, stmt)
        if row is None:
            return (0, 0, 0, 0)
        days = len({item for item in str(row.active_days or '').split(',') if item})
        return (int(row.final_wins or 0), int(row.join_wins or 0), int(row.played or 0), days)

class FunPoint(BaseModel, table=True):
    __table_args__ = {'extend_existing': True}
    group_id: str = Field(default='', title='群号')
    nickname: str = Field(default='', title='昵称快照')
    score: int = Field(default=0, title='本群累计积分')
    earned: int = Field(default=0, title='累计获得')
    spent: int = Field(default=0, title='累计消耗')
    last_at: int = Field(default=0, title='最后变动时间戳')
    @classmethod
    async def _wallet(cls, session: AsyncSession, user_id: str, bot_id: str, create: bool=False) -> Optional[
        'FunPointWallet']:
        stmt = select(FunPointWallet).where(FunPointWallet.user_id == user_id).where(FunPointWallet.bot_id == bot_id
            ).order_by(asc(col(FunPointWallet.id))).limit(1)
        row = (await session.execute(stmt)).scalars().first()
        if row is not None or not create:
            return row
        agg = select(func.coalesce(func.sum(cls.score), 0), func.coalesce(func.sum(cls.earned), 0), func.coalesce(func
            .sum(cls.spent), 0), func.coalesce(func.max(cls.last_at), 0), func.max(cls.nickname)).where(cls
            .user_id == user_id).where(cls.bot_id == bot_id)
        score, earned, spent, last_at, nickname = (await session.execute(agg)).one()
        wallet_stmt = select(FunPointWallet).where(FunPointWallet.user_id == user_id).where(FunPointWallet.bot_id
            == bot_id)
        row, _ = await _get_or_create_row(session, wallet_stmt, lambda: FunPointWallet(user_id=user_id, bot_id=bot_id,
            score=int(score or 0), earned=int(earned or 0), spent=int(spent or 0), last_at=int(last_at or 0),
            nickname=str(nickname or '')))
        return row
    @classmethod
    @with_session
    async def ensure_member(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, nickname: str=''
        ) -> None:
        if not group_id:
            return
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(cls.group_id == group_id)
        await _get_or_create_row(session, stmt, lambda: cls(user_id=user_id, bot_id=bot_id, group_id=group_id,
            nickname=nickname))
    @classmethod
    async def _bump_group(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, amount: int,
        nickname: str='') -> Optional['FunPoint']:
        if not group_id:
            return None
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(cls.group_id == group_id)
        row, _ = await _get_or_create_row(session, stmt, lambda: cls(user_id=user_id, bot_id=bot_id,
            group_id=group_id))
        if amount >= 0:
            row.score += amount
            row.earned += amount
        else:
            spend = min(row.score, -amount)
            row.score -= spend
            row.spent += spend
        if nickname:
            row.nickname = nickname
        row.last_at = int(time.time())
        return row
    @classmethod
    @with_session
    async def add_points(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, amount: int,
        nickname: str='') -> 'FunPointWallet':
        return await cls._add_points(session, user_id, bot_id, group_id, amount, nickname)
    @classmethod
    async def _add_points(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, amount: int,
        nickname: str='') -> 'FunPointWallet':
        row = await cls._wallet(session, user_id, bot_id, create=True)
        if row is None:
            raise RuntimeError('积分钱包创建失败')
        if amount >= 0:
            row.score += amount
            row.earned += amount
        else:
            spend = min(row.score, -amount)
            row.score -= spend
            row.spent += spend
        if nickname:
            row.nickname = nickname
        row.last_at = int(time.time())
        await cls._bump_group(session, user_id, bot_id, group_id, amount, nickname)
        return row
    @classmethod
    @with_session
    async def spend_points(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, amount: int) -> int:
        if amount <= 0:
            return 0
        row = await cls._wallet(session, user_id, bot_id, create=True)
        if row is None:
            return 0
        spent = min(row.score, amount)
        if spent:
            row.score -= spent
            row.spent += spent
            row.last_at = int(time.time())
            if group_id:
                await cls._bump_group(session, user_id, bot_id, group_id, -spent)
        return spent
    @classmethod
    @with_session
    async def refund_points(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, amount: int) -> None:
        if amount <= 0:
            return
        row = await cls._wallet(session, user_id, bot_id, create=True)
        if row is None:
            return
        row.score += amount
        row.spent = max(0, row.spent - amount)
        row.last_at = int(time.time())
        if group_id:
            grow = (await session.execute(select(FunPoint).where(FunPoint.user_id == user_id).where(FunPoint
                .bot_id == bot_id).where(FunPoint.group_id == group_id).limit(1))).scalars().first()
            if grow is not None:
                grow.score += amount
                grow.spent = max(0, grow.spent - amount)
    @classmethod
    @with_read_session
    async def get_points(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str='') -> Optional[
        'FunPointWallet']:
        return await cls._wallet(session, user_id, bot_id, create=False)
    @classmethod
    @with_read_session
    async def top(cls, session: AsyncSession, bot_id: str, limit: int=10) -> List[Tuple[str, str, int]]:
        stmt = select(FunPointWallet.user_id, FunPointWallet.nickname, FunPointWallet.score).where(FunPointWallet
            .bot_id == bot_id).where(FunPointWallet.score > 0).order_by(desc(col(FunPointWallet.score)), asc(col(
            FunPointWallet.user_id))).limit(limit)
        result = await session.execute(stmt)
        return [(row[0], row[1] or '', int(row[2] or 0)) for row in result.all()]
    @classmethod
    @with_read_session
    async def top_group(cls, session: AsyncSession, bot_id: str, group_id: str, limit: int=10) -> List['FunPointWallet'
        ]:
        member_ids = select(cls.user_id).where(cls.bot_id == bot_id).where(cls.group_id == group_id)
        stmt = select(FunPointWallet).where(FunPointWallet.bot_id == bot_id).where(col(FunPointWallet.user_id).in_(
            member_ids)).where(FunPointWallet.score > 0).order_by(desc(col(FunPointWallet.score)), asc(col(
            FunPointWallet.user_id))).limit(limit)
        result = await session.execute(stmt)
        return list(result.scalars().all())
    @classmethod
    @with_read_session
    async def rank_of(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str) -> int:
        if not group_id:
            return 0
        member_ids = select(cls.user_id).where(cls.bot_id == bot_id).where(cls.group_id == group_id)
        exists_stmt = select(cls.user_id).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(cls
            .group_id == group_id)
        if (await session.execute(exists_stmt.limit(1))).first() is None:
            return 0
        my_score = await cls._total_of(session, user_id, bot_id)
        if my_score <= 0:
            return 0
        base = select(func.count()).select_from(FunPointWallet).where(FunPointWallet.bot_id == bot_id).where(col(
            FunPointWallet.user_id).in_(member_ids))
        higher = base.where(FunPointWallet.score > my_score)
        tied = base.where(FunPointWallet.score == my_score).where(col(FunPointWallet.user_id) < user_id)
        c1 = int((await session.execute(higher)).scalar() or 0)
        c2 = int((await session.execute(tied)).scalar() or 0)
        return c1 + c2 + 1
    @classmethod
    @with_read_session
    async def group_score_of(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str) -> int:
        if not group_id:
            return 0
        stmt = select(cls.score).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(cls
            .group_id == group_id)
        return int((await session.execute(stmt)).scalar() or 0)
    @classmethod
    async def _total_of(cls, session: AsyncSession, user_id: str, bot_id: str) -> int:
        stmt = select(FunPointWallet.score).where(FunPointWallet.user_id == user_id).where(FunPointWallet
            .bot_id == bot_id)
        return int((await session.execute(stmt.limit(1))).scalar() or 0)
    @classmethod
    @with_read_session
    async def total_of(cls, session: AsyncSession, user_id: str, bot_id: str) -> int:
        return await cls._total_of(session, user_id, bot_id)
    @classmethod
    @with_read_session
    async def rank_global_of(cls, session: AsyncSession, user_id: str, bot_id: str) -> int:
        my_total = await cls._total_of(session, user_id, bot_id)
        if my_total <= 0:
            return 0
        base = select(func.count()).select_from(FunPointWallet).where(FunPointWallet.bot_id == bot_id)
        higher = base.where(FunPointWallet.score > my_total)
        tied = base.where(FunPointWallet.score == my_total).where(col(FunPointWallet.user_id) < user_id)
        c1 = int((await session.execute(higher)).scalar() or 0)
        c2 = int((await session.execute(tied)).scalar() or 0)
        return c1 + c2 + 1

class FunShoreScore(BaseModel, table=True):
    __table_args__ = {'extend_existing': True}
    nickname: str = Field(default='', title='昵称快照')
    score: int = Field(default=0, title='积分')
    success: int = Field(default=0, title='成功次数')
    failed: int = Field(default=0, title='失败次数')
    best_ms: int = Field(default=0, title='最快成功（毫秒，0=无）')
    last_at: int = Field(default=0, title='上次开局时间戳')
    @classmethod
    @with_read_session
    async def rank_of(cls, session: AsyncSession, user_id: str, bot_id: str) -> int:
        mine = (await session.execute(select(cls.success, cls.best_ms).where(cls.user_id == user_id).where(cls
            .bot_id == bot_id))).first()
        if mine is None or int(mine[0] or 0) <= 0:
            return 0
        my_success = int(mine[0])
        my_best = int(mine[1] or 0)
        my_eff = my_best if my_best > 0 else BIG_MS
        eff = case((cls.best_ms > 0, cls.best_ms), else_=BIG_MS)
        base = select(func.count()).select_from(cls).where(cls.bot_id == bot_id)
        c1 = int((await session.execute(base.where(cls.success > my_success))).scalar() or 0)
        c2 = int((await session.execute(base.where(cls.success == my_success).where(eff < my_eff))).scalar() or 0)
        c3 = int((await session.execute(base.where(cls.success == my_success).where(eff == my_eff).where(
            col(cls.user_id) < user_id))).scalar() or 0)
        return c1 + c2 + c3 + 1
    @classmethod
    @with_session
    async def settle(cls, session: AsyncSession, user_id: str, bot_id: str, nickname: str, win: bool, elapsed_ms: int,
        reward: int, penalty: int, now: int) -> 'FunShoreScore':
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id)
        row, _ = await _get_or_create_row(session, stmt, lambda: cls(user_id=user_id, bot_id=bot_id,
            nickname=nickname))
        if nickname:
            row.nickname = nickname
        if win:
            row.success += 1
            row.score += max(0, reward)
            if elapsed_ms > 0 and (row.best_ms <= 0 or elapsed_ms < row.best_ms):
                row.best_ms = elapsed_ms
        else:
            row.failed += 1
            row.score = max(0, row.score - max(0, penalty))
        row.last_at = now
        return row
    @classmethod
    @with_read_session
    async def top_success(cls, session: AsyncSession, bot_id: str, limit: int=10) -> List['FunShoreScore']:
        eff_best = case((cls.best_ms > 0, cls.best_ms), else_=10 ** 9)
        stmt = select(cls).where(cls.bot_id == bot_id).where(cls.success > 0).order_by(desc(col(cls.success)), asc(
            eff_best), asc(col(cls.user_id))).limit(limit)
        result = await session.execute(stmt)
        return list(result.scalars().all())
    @classmethod
    @with_read_session
    async def top_speed(cls, session: AsyncSession, bot_id: str, limit: int=10) -> List['FunShoreScore']:
        stmt = select(cls).where(cls.bot_id == bot_id).where(cls.best_ms > 0).order_by(asc(col(cls.best_ms)), desc(col(
            cls.success)), asc(col(cls.user_id))).limit(limit)
        result = await session.execute(stmt)
        return list(result.scalars().all())
    @classmethod
    @with_read_session
    async def get_score(cls, session: AsyncSession, user_id: str, bot_id: str) -> Optional['FunShoreScore']:
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id)
        return await _first_row(session, stmt)
    @classmethod
    @with_session
    async def clear_cooldown(cls, session: AsyncSession, user_id: str, bot_id: str) -> None:
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id)
        row = await _first_row(session, stmt)
        if row is not None:
            row.last_at = 0
    @classmethod
    @with_session
    async def mark_start(cls, session: AsyncSession, user_id: str, bot_id: str, nickname: str, now: int
        ) -> 'FunShoreScore':
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id)
        row, created = await _get_or_create_row(session, stmt, lambda: cls(user_id=user_id, bot_id=bot_id,
            nickname=nickname))
        if not created and nickname:
            row.nickname = nickname
        row.last_at = now
        return row

class FunUserProfile(BaseModel, table=True):
    __table_args__ = {'extend_existing': True}
    group_id: str = Field(default='', title='最近出现的群')
    nickname: str = Field(default='', title='昵称快照')
    avatar_url: str = Field(default='', title='头像 URL')
    updated_at: int = Field(default=0, title='更新时间戳')
    @classmethod
    @with_read_session
    async def names_of(cls, session: AsyncSession, bot_id: str, user_ids: List[str]) -> Dict[str, str]:
        if not user_ids:
            return {}
        stmt = select(cls).where(cls.bot_id == bot_id).where(col(cls.user_id).in_(list(user_ids)))
        result = await session.execute(stmt)
        return {row.user_id: row.nickname for row in result.scalars().all() if row.nickname}
    @classmethod
    @with_session
    async def touch(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str='', nickname: str='',
        avatar_url: str='') -> Optional['FunUserProfile']:
        if not avatar_url and (not nickname):
            return None
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id)
        row, created = await _get_or_create_row(session, stmt, lambda: cls(user_id=user_id, bot_id=bot_id, group_id='',
            nickname=nickname, avatar_url=avatar_url, updated_at=int(time.time())))
        if created:
            return row
        changed = False
        if avatar_url and row.avatar_url != avatar_url:
            row.avatar_url = avatar_url
            changed = True
        if nickname and row.nickname != nickname:
            row.nickname = nickname
            changed = True
        if group_id and row.group_id != group_id:
            row.group_id = group_id
            changed = True
        if changed:
            row.updated_at = int(time.time())
        return row
    @classmethod
    @with_read_session
    async def avatar_map(cls, session: AsyncSession, bot_id: str, user_ids: List[str]) -> Dict[str, str]:
        if not user_ids:
            return {}
        stmt = select(cls.user_id, cls.avatar_url).where(cls.bot_id == bot_id).where(col(cls.user_id).in_(list(user_ids)
            )).where(cls.avatar_url != '')
        rows = (await session.execute(stmt)).all()
        return {str(user_id): str(url) for user_id, url in rows}
    @classmethod
    @with_read_session
    async def profile_map(cls, session: AsyncSession, bot_id: str, user_ids: List[str]) -> Dict[str, tuple[str, str]]:
        if not user_ids:
            return {}
        stmt = select(cls.user_id, cls.avatar_url, cls.nickname).where(cls.bot_id == bot_id).where(col(cls.user_id).in_(
            list(user_ids)))
        rows = (await session.execute(stmt)).all()
        return {str(user_id): (str(url or ''), str(nickname or '')) for user_id, url, nickname in rows}
    @classmethod
    @with_read_session
    async def get_profile(cls, session: AsyncSession, user_id: str, bot_id: str) -> Optional['FunUserProfile']:
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id)
        return await _first_row(session, stmt)

class FunSignIn(BaseModel, table=True):
    __table_args__ = {'extend_existing': True}
    last_date: str = Field(default='', title='上次签到日期')
    streak: int = Field(default=0, title='连续天数')
    best_streak: int = Field(default=0, title='最长连续')
    total_days: int = Field(default=0, title='累计签到天数')
    @classmethod
    @with_session
    async def check_in(cls, session: AsyncSession, user_id: str, bot_id: str, today: str, yesterday: str) -> tuple[
        'FunSignIn', bool, int]:
        where = (cls.user_id == user_id, cls.bot_id == bot_id)
        new_streak = case((cls.last_date == yesterday, cls.streak + 1), else_=1)
        result = await session.execute(update(cls).where(*where).where(cls.last_date != today).values(streak=new_streak,
            last_date=today, total_days=cls.total_days + 1, best_streak=case((new_streak > cls.best_streak, new_streak),
            else_=cls.best_streak)))
        row = (await session.execute(select(cls).where(*where))).scalars().first()
        if _rowcount(result) and row is not None:
            return (row, True, row.streak)
        if row is not None:
            return (row, False, row.streak)
        candidate = cls(user_id=user_id, bot_id=bot_id, last_date=today, streak=1, best_streak=1, total_days=1)
        if await _try_insert(session, candidate):
            return (candidate, True, 1)
        existing = (await session.execute(select(cls).where(*where).limit(1))).scalars().first()
        if existing is not None:
            return (existing, False, existing.streak)
        raise RuntimeError('签到插入冲突后未找到已有行')
    @classmethod
    @with_read_session
    async def get_row(cls, session: AsyncSession, user_id: str, bot_id: str) -> Optional['FunSignIn']:
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id)
        return await _first_row(session, stmt)
    @classmethod
    @with_read_session
    async def count_today(cls, session: AsyncSession, bot_id: str, today: str) -> int:
        stmt = select(func.count()).select_from(cls).where(cls.bot_id == bot_id).where(cls.last_date == today)
        return int((await session.execute(stmt)).scalar() or 0)
    @classmethod
    @with_read_session
    async def top_total(cls, session: AsyncSession, bot_id: str, limit: int=10) -> List['FunSignIn']:
        stmt = select(cls).where(cls.bot_id == bot_id).where(cls.total_days > 0).order_by(desc(col(cls.total_days)),
            desc(col(cls.streak)), asc(col(cls.user_id))).limit(limit)
        return list((await session.execute(stmt)).scalars().all())
    @classmethod
    @with_read_session
    async def top_streak(cls, session: AsyncSession, bot_id: str, limit: int=10) -> List['FunSignIn']:
        stmt = select(cls).where(cls.bot_id == bot_id).where(cls.streak > 0).order_by(desc(col(cls.streak)), desc(col(
            cls.total_days)), asc(col(cls.user_id))).limit(limit)
        return list((await session.execute(stmt)).scalars().all())
    @classmethod
    @with_read_session
    async def rank_total_of(cls, session: AsyncSession, user_id: str, bot_id: str) -> int:
        mine = (await session.execute(select(cls.total_days, cls.streak).where(cls.user_id == user_id).where(cls
            .bot_id == bot_id))).first()
        if mine is None or int(mine[0] or 0) <= 0:
            return 0
        total, streak = int(mine[0]), int(mine[1] or 0)
        base = select(func.count()).select_from(cls).where(cls.bot_id == bot_id)
        c1 = await session.execute(base.where(cls.total_days > total))
        c2 = await session.execute(base.where(cls.total_days == total).where(cls.streak > streak))
        c3 = await session.execute(base.where(cls.total_days == total).where(cls.streak == streak).where(col(cls
            .user_id) < user_id))
        return int(c1.scalar() or 0) + int(c2.scalar() or 0) + int(c3.scalar() or 0) + 1
    @classmethod
    @with_read_session
    async def rank_streak_of(cls, session: AsyncSession, user_id: str, bot_id: str) -> int:
        mine = (await session.execute(select(cls.streak, cls.total_days).where(cls.user_id == user_id).where(cls
            .bot_id == bot_id))).first()
        if mine is None or int(mine[0] or 0) <= 0:
            return 0
        streak, total = int(mine[0]), int(mine[1] or 0)
        base = select(func.count()).select_from(cls).where(cls.bot_id == bot_id)
        c1 = await session.execute(base.where(cls.streak > streak))
        c2 = await session.execute(base.where(cls.streak == streak).where(cls.total_days > total))
        c3 = await session.execute(base.where(cls.streak == streak).where(cls.total_days == total).where(col(cls
            .user_id) < user_id))
        return int(c1.scalar() or 0) + int(c2.scalar() or 0) + int(c3.scalar() or 0) + 1
_ADMIN_SPECS = [
    ('FunItemAdmin', 'FunItem', 'FunUID 背包', 'fa fa-suitcase'),
    ('FunSignInAdmin', 'FunSignIn', 'FunUID 签到', 'fa fa-calendar-check-o'),
    ('FunUserProfileAdmin', 'FunUserProfile', 'FunUID 用户档案', 'fa fa-id-card'),
    ('FunMeritAdmin', 'FunMerit', 'FunUID 功德账本', 'fa fa-hand-o-up'),
    ('FunFishRecordAdmin', 'FunFishRecord', 'FunUID 钓鱼图鉴', 'fa fa-book'),
    ('FunFishCatchAdmin', 'FunFishCatch', 'FunUID 单条渔获', 'fa fa-fish'),
    ('FunFishProfileAdmin', 'FunFishProfile', 'FunUID 钓鱼成长', 'fa fa-line-chart'),
    ('FunKeyboxAdmin', 'FunKeybox', 'FunUID 钥匙宝箱', 'fa fa-key'),
    ('FunSuperpowerCommentAdmin', 'FunSuperpowerComment', 'FunUID 超能力评论', 'fa fa-comments'),
    ('FunPointAdmin', 'FunPoint', 'FunUID 积分', 'fa fa-star'),
    ('FunShoreScoreAdmin', 'FunShoreScore', 'FunUID 找守岸人', 'fa fa-eye'),
    ('FunSchulteRecordAdmin', 'FunSchulteRecord', 'FunUID 舒尔特成绩', 'fa fa-clock-o'),
    ('FunXieyinScoreAdmin', 'FunXieyinScore', 'FunUID 谐音梗积分', 'fa fa-trophy'),
    ('FunPigDailyAdmin', 'FunPigDaily', 'FunUID 今日小猪', 'fa fa-calendar-check-o'),
    ('FunPigCollectionAdmin', 'FunPigCollection', 'FunUID 猪圈图鉴', 'fa fa-paw'),
    ('FunPigRoastAdmin', 'FunPigRoast', 'FunUID 烤猪流水', 'fa fa-fire'),
    ('FunPigChargeAdmin', 'FunPigCharge', 'FunUID 烤群友配额', 'fa fa-battery-half'),
    ('Fun2048RecordAdmin', 'Fun2048Record', 'FunUID 2048 成绩', 'fa fa-th'),
    ('FunMineRecordAdmin', 'FunMineRecord', 'FunUID 扫雷成绩', 'fa fa-bomb'),
    ('Fun24ScoreAdmin', 'Fun24Score', 'FunUID 24点战绩', 'fa fa-calculator'),
    ('FunIdiomScoreAdmin', 'FunIdiomScore', 'FunUID 成语接龙战绩', 'fa fa-link'),
    ('FunWuwaGuessStatAdmin', 'FunWuwaGuessStat', 'FunUID 猜鸣潮战绩', 'fa fa-trophy'),
    ('FunGenshinGuessStatAdmin', 'FunGenshinGuessStat', 'FunUID 猜原神战绩', 'fa fa-trophy')
]
for _admin_name, _model_name, _label, _icon in _ADMIN_SPECS:
    globals()[_admin_name] = site.register_admin(type(_admin_name, (GsAdminModel,), {
        '__module__': __name__, 'pk_name': 'id',
        'page_schema': PageSchema(label=_label, icon=_icon), 'model': globals()[_model_name]}))
exec_list.extend([
    "ALTER TABLE funmerit ADD COLUMN nickname TEXT DEFAULT ''",
    'ALTER TABLE funsuperpowercomment ADD COLUMN seq INTEGER DEFAULT 0',
    "ALTER TABLE funsuperpowercomment ADD COLUMN avatar TEXT DEFAULT ''",
    'ALTER TABLE funsuperpowercomment ADD COLUMN created_at INTEGER DEFAULT 0',
    'ALTER TABLE funxieyinscore ADD COLUMN robbed INTEGER DEFAULT 0',
    'ALTER TABLE funxieyinscore ADD COLUMN failed INTEGER DEFAULT 0',
    'CREATE INDEX IF NOT EXISTS idx_funmerit_bot_group ON funmerit (bot_id, group_id)',
    'CREATE INDEX IF NOT EXISTS idx_funpoint_bot_group ON funpoint (bot_id, group_id)',
    'CREATE INDEX IF NOT EXISTS idx_funxieyin_bot_group ON funxieyinscore (bot_id, group_id)',
    'CREATE INDEX IF NOT EXISTS idx_funschulte_bot_group ON funschulterecord (bot_id, group_id)',
    'CREATE INDEX IF NOT EXISTS idx_funfishrecord_owner ON funfishrecord (user_id, bot_id, group_id)',
    'CREATE INDEX IF NOT EXISTS idx_funitem_owner ON funitem (user_id, bot_id, group_id)',
    'CREATE INDEX IF NOT EXISTS idx_funmeritwallet_bot ON funmeritwallet (bot_id)',
    'CREATE INDEX IF NOT EXISTS idx_funpointwallet_bot ON funpointwallet (bot_id)',
    'CREATE INDEX IF NOT EXISTS idx_funshorescore_bot ON funshorescore (bot_id)',
    'CREATE INDEX IF NOT EXISTS idx_funmeritwallet_rank ON funmeritwallet (bot_id, merit)',
    'CREATE INDEX IF NOT EXISTS idx_funpointwallet_rank ON funpointwallet (bot_id, score)',
    'CREATE INDEX IF NOT EXISTS idx_funshorescore_rank ON funshorescore (bot_id, success)',
    'CREATE INDEX IF NOT EXISTS idx_funxieyin_rank ON funxieyinscore (bot_id, user_id, score)',
    'CREATE INDEX IF NOT EXISTS idx_funschulte_rank ON funschulterecord (bot_id, user_id, duration_ms)',
    'CREATE INDEX IF NOT EXISTS idx_fun2048_bot_group ON fun2048record (bot_id, group_id)',
    'CREATE INDEX IF NOT EXISTS idx_fun2048_rank ON fun2048record (bot_id, user_id, score)',
    'CREATE INDEX IF NOT EXISTS idx_funmine_bot_group ON funminerecord (bot_id, group_id)',
    'CREATE INDEX IF NOT EXISTS idx_funmine_rank ON funminerecord (bot_id, user_id, duration_ms)',
    'CREATE INDEX IF NOT EXISTS idx_fun24_bot_group ON fun24score (bot_id, group_id)',
    'CREATE INDEX IF NOT EXISTS idx_fun24_rank ON fun24score (bot_id, user_id, score)',
    'CREATE INDEX IF NOT EXISTS idx_funidiom_bot_group ON funidiomscore (bot_id, group_id)',
    'CREATE INDEX IF NOT EXISTS idx_funidiom_rank ON funidiomscore (bot_id, user_id, score)',
    'DELETE FROM funmerit WHERE id NOT IN (SELECT MIN(id) FROM funmerit GROUP BY user_id, bot_id, group_id)',
    'DELETE FROM funpoint WHERE id NOT IN (SELECT MIN(id) FROM funpoint GROUP BY user_id, bot_id, group_id)',
    'CREATE UNIQUE INDEX IF NOT EXISTS uq_funmerit_member ON funmerit (user_id, bot_id, group_id)',
    'CREATE UNIQUE INDEX IF NOT EXISTS uq_funpoint_member ON funpoint (user_id, bot_id, group_id)',
])
_FUNUID_SCHEMA_PATCHES = ['ALTER TABLE funxieyinscore ADD COLUMN robbed INTEGER DEFAULT 0',
    'ALTER TABLE funxieyinscore ADD COLUMN failed INTEGER DEFAULT 0',
    "ALTER TABLE funsuperpowervote ADD COLUMN group_id TEXT NOT NULL DEFAULT ''",
    'ALTER TABLE funmerit ADD COLUMN knock_today INTEGER DEFAULT 0',
    "ALTER TABLE funmerit ADD COLUMN knock_date TEXT DEFAULT ''",
    'ALTER TABLE funmeritwallet ADD COLUMN earned INTEGER DEFAULT 0',
    'ALTER TABLE funmeritwallet ADD COLUMN incense_value INTEGER DEFAULT 0',
    "ALTER TABLE funmeritwallet ADD COLUMN incense_date TEXT DEFAULT ''",
    'ALTER TABLE funfishstat ADD COLUMN bait INTEGER DEFAULT 0',
    "ALTER TABLE funfishstat ADD COLUMN bait_date TEXT DEFAULT ''",
    'ALTER TABLE funfishrecord ADD COLUMN sold INTEGER DEFAULT 0']
_MERGE_PLAN: List[Tuple[str, Tuple[str, ...], Tuple[str, ...]]] = [('FunFishRecord', ('fish_id',), ('count', 'sold')), (
    'FunItem', ('item',), ('count',)), ('FunFishStat', (), ('today_casts', 'total_casts', 'tickets', 'bait')), (
    'FunKeybox', (), ('pieces', 'keys', 'opens')), ('FunPigDaily', ('date',), ()), ('FunPigCollection', ('pig_id',), (
    'copies', 'growth_bonus')), ('FunPigCharge', (), ('charges',)), ('FunUserProfile', (), ())]
def _dialect_name() -> str:
    eng: object = engine
    if isinstance(eng, (AsyncEngine, Engine)):
        return eng.dialect.name
    return 'sqlite'
def _rowcount(result: object) -> int:
    return result.rowcount if isinstance(result, CursorResult) else 0
def _insert_ignore(table: str, cols: str, select_sql: str) -> str:
    name = _dialect_name()
    if name == 'mysql':
        return f'INSERT IGNORE INTO {table} ({cols}) {select_sql}'
    if name == 'postgresql':
        return f'INSERT INTO {table} ({cols}) {select_sql} ON CONFLICT DO NOTHING'
    return f'INSERT OR IGNORE INTO {table} ({cols}) {select_sql}'
async def _merge_group_rows(model: type, keys: Tuple[str, ...], sums: Tuple[str, ...]) -> int:
    from gsuid_core.utils.database import base_models as _base_models
    table = model.__table__.name
    key_cols = ('user_id', 'bot_id', *keys)
    group_by = ', '.join(key_cols)
    keep = 'MIN(id)' if sums else 'MAX(id)'
    where = ' AND '.join((f'{col} = :{col}' for col in key_cols))
    async with _base_models.async_maker() as session:
        dup = (await session.execute(text(
            f'SELECT {group_by}, {keep} AS keep_id FROM {table} GROUP BY {group_by} HAVING COUNT(*) > 1'))).mappings(
            ).all()
        if not dup:
            return 0
        merged = 0
        for row in dup:
            params = {col: row[col] for col in key_cols}
            keep_id = row['keep_id']
            if sums:
                agg = ', '.join((f'COALESCE(SUM({col}), 0)' for col in sums))
                totals = (await session.execute(text(f'SELECT {agg} FROM {table} WHERE {where}'), params)).one()
                assignments = ', '.join((f'{col} = :sum_{i}' for i, col in enumerate(sums)))
                await session.execute(text(f'UPDATE {table} SET {assignments} WHERE id = :keep_id'), {**{
                    f'sum_{i}': int(totals[i] or 0) for i in range(len(sums))}, 'keep_id': keep_id})
            result = await session.execute(text(f'DELETE FROM {table} WHERE {where} AND id != :keep_id'), {**params,
                'keep_id': keep_id})
            merged += _rowcount(result)
        await session.commit()
        return merged
_PER_USER_INDEXES = ['CREATE UNIQUE INDEX IF NOT EXISTS uq_funfishstat_owner ON funfishstat (user_id, bot_id)',
    'CREATE UNIQUE INDEX IF NOT EXISTS uq_funfishrecord_owner ON funfishrecord (user_id, bot_id, fi' 'sh_id)',
    'CREATE UNIQUE INDEX IF NOT EXISTS uq_funitem_owner ON funitem (user_id, bot_id, item)',
    'CREATE UNIQUE INDEX IF NOT EXISTS uq_funkeybox_owner ON funkeybox (user_id, bot_id)',
    'CREATE UNIQUE INDEX IF NOT EXISTS uq_funpigdaily_day ON funpigdaily (user_id, bot_id, date)',
    'CREATE UNIQUE INDEX IF NOT EXISTS uq_funpigcollection_owner ON funpigcollection (user_id, bot_' 'id, pig_id)',
    'CREATE UNIQUE INDEX IF NOT EXISTS uq_funpigcharge_owner ON funpigcharge (user_id, bot_id)',
    'CREATE UNIQUE INDEX IF NOT EXISTS uq_funsignin_owner ON funsignin (user_id, bot_id)',
    'CREATE UNIQUE INDEX IF NOT EXISTS uq_funwuwaguess_owner ON funwuwaguessstat (user_id, bot_id)',
    'CREATE UNIQUE INDEX IF NOT EXISTS uq_fungenshiguess_owner ON fungenshinguessstat (user_id, bot_id)',
    'CREATE UNIQUE INDEX IF NOT EXISTS uq_funuserprofile_owner ON funuserprofile (user_id, bot_id)',
    'CREATE UNIQUE INDEX IF NOT EXISTS uq_funsuperpowervote_user ON funsuperpowervote (user_id, bot' '_id, day)',
    'CREATE INDEX IF NOT EXISTS idx_funpigdaily_group_day ON funpigdaily (bot_id, group_id, date)',
    'CREATE INDEX IF NOT EXISTS idx_funpigroast_group_day ON funpigroast (bot_id, group_id, date)',
    'CREATE INDEX IF NOT EXISTS idx_funpigroast_user_day ON funpigroast (user_id, bot_id, date)',
    'CREATE INDEX IF NOT EXISTS idx_funsuperpowervote_day ON funsuperpowervote (bot_id, day)',
    'CREATE INDEX IF NOT EXISTS idx_funsuperpowercomment_day ON funsuperpowercomment (bot_id, day)',
    'CREATE UNIQUE INDEX IF NOT EXISTS uq_funplaystat_feature ON funplaystat (bot_id, feature)',
    'CREATE UNIQUE INDEX IF NOT EXISTS uq_funshorescore_owner ON funshorescore (user_id, bot_id)',
    'CREATE UNIQUE INDEX IF NOT EXISTS uq_funxieyinscore_owner ON funxieyinscore (user_id, bot_id, group_id)',
    'CREATE UNIQUE INDEX IF NOT EXISTS uq_fun24score_owner ON fun24score (user_id, bot_id, group_id)',
    'CREATE UNIQUE INDEX IF NOT EXISTS uq_funidiomscore_owner ON funidiomscore (user_id, bot_id, group_id)',
    'CREATE UNIQUE INDEX IF NOT EXISTS uq_funsuperpower_day ON funsuperpower (bot_id, day)',
    'CREATE UNIQUE INDEX IF NOT EXISTS uq_funsuperpowercomment_seq ON funsuperpowercomment (bot_id, day, seq)']
_PRE_INDEX_DEDUP = ['DELETE FROM funsignin WHERE id NOT IN (SELECT MAX(id) FROM funsignin GROUP BY user_id, bot_id)',
    'DELETE FROM funsuperpowervote WHERE id NOT IN (SELECT MAX(id) FROM funsuperpowervote GROUP BY '
    'user_id, bot_id, day)']
def _dialect_sql(statement: str) -> str:
    if _dialect_name() == 'mysql':
        statement = statement.replace('CREATE UNIQUE INDEX IF NOT EXISTS', 'CREATE UNIQUE INDEX').replace(
            'CREATE INDEX IF NOT EXISTS', 'CREATE INDEX')
    return statement
def _benign_ddl_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(mark in msg for mark in ('already exists', 'duplicate column', 'duplicate key name', 'duplicate key',
        '1060', '1061', '42701', '42p07'))
async def _exec_statements(statements: List[str], label: str, count_indexes: Tuple[int, ...]=()) -> Tuple[int, int]:
    from gsuid_core.utils.database import base_models as _base_models
    total = 0
    failed = 0
    for idx, raw_stmt in enumerate(statements):
        statement = _dialect_sql(raw_stmt)
        async with _base_models.async_maker() as session:
            try:
                result = await session.execute(text(statement))
                await session.commit()
                if idx in count_indexes:
                    total += _rowcount(result)
            except Exception as exc:
                await session.rollback()
                if _benign_ddl_error(exc):
                    logger.debug(f'[FunUID] {label} 跳过已存在项: {str(exc)[:120]}')
                else:
                    failed += 1
                    logger.warning(f'[FunUID] {label} SQL 失败: {str(exc)[:200]}')
    return (total, failed)
async def _ensure_per_user_indexes() -> None:
    _, failed = await _exec_statements(list(_PRE_INDEX_DEDUP) + list(_PER_USER_INDEXES), '按人索引')
    if failed:
        raise RuntimeError(f'{failed} 条按人索引/去重 SQL 未生效')
async def _seed_wallets() -> None:
    statements = ['\n        DELETE FROM funmeritwallet WHERE id NOT IN (\n            SELECT id FROM (\n        '
        '        SELECT id, ROW_NUMBER() OVER (\n                    PARTITION BY user_id, bot_id ORDER'
        ' BY merit DESC, id DESC\n                ) AS rn FROM funmeritwallet\n            ) WHERE rn ='
        ' 1\n        )\n        ',
        '\n        DELETE FROM funpointwallet WHERE id NOT IN (\n            SELECT id FROM (\n        '
        '        SELECT id, ROW_NUMBER() OVER (\n                    PARTITION BY user_id, bot_id ORDER'
        ' BY score DESC, id DESC\n                ) AS rn FROM funpointwallet\n            ) WHERE rn ='
        ' 1\n        )\n        ',
        'CREATE UNIQUE INDEX IF NOT EXISTS uq_funmeritwallet_user ON funmeritwallet (user_id, bot_id)',
        'CREATE UNIQUE INDEX IF NOT EXISTS uq_funpointwallet_user ON funpointwallet (user_id, bot_id)', _insert_ignore(
        'funmeritwallet',
        'user_id, bot_id, nickname, merit, earned, today_merit, today_date, knocks, incense, knock_today, knock_date',
        "SELECT user_id, bot_id, MAX(nickname), SUM(merit), SUM(merit), 0, '', SUM(knocks), SUM(incense), 0, '' FROM funmerit GROUP BY user_id, bot_id"),
        _insert_ignore('funpointwallet', 'user_id, bot_id, nickname, score, earned, spent, last_at',
        'SELECT user_id, bot_id, MAX(nickname), SUM(score), SUM(earned), SUM(spent), COALESCE(MAX(last_at), 0) FROM funpoint GROUP BY user_id, bot_id'),
        'UPDATE funmeritwallet SET earned = merit WHERE earned IS NULL OR earned < merit']
    seeded, failed = await _exec_statements(statements, '钱包补齐', count_indexes=(4, 5))
    if failed:
        raise RuntimeError(f'{failed} 条钱包补齐 SQL 未生效')
    if seeded:
        logger.info(f'[FunUID] 钱包补齐 {seeded} 条（历史账本 → 按人余额）')
_FAKE_GROUP_TABLES = ('FunMerit', 'FunPoint')
async def _cleanup_fake_groups() -> None:
    from sqlalchemy import delete

    from gsuid_core.utils.database import base_models as _base_models
    async with _base_models.async_maker() as session:
        removed = 0
        for name in _FAKE_GROUP_TABLES:
            model = globals().get(name)
            if model is None:
                continue
            if 'group_id' not in model.__table__.columns:
                continue
            result = await session.execute(delete(model).where(model.group_id.in_(('None', ''))))
            removed += _rowcount(result)
        await session.commit()
        if removed:
            logger.info(f"[FunUID] 清理假群记录 {removed} 条（'None' / 空群号）")
async def _seed_membership() -> None:
    from sqlalchemy import text as _text

    from gsuid_core.utils.database import base_models as _base_models
    statements = [_insert_ignore('funmerit',
        'user_id, bot_id, group_id, nickname, merit, today_merit, today_date, knocks, incense, knock_to'
        'day, knock_date',
        "SELECT user_id, bot_id, group_id, nickname, 0, 0, '', 0, 0, 0, '' FROM funuserprofile WHERE gr" "oup_id != ''"
        ), _insert_ignore('funpoint', 'user_id, bot_id, group_id, nickname, score, earned, spent, last_at',
        "SELECT user_id, bot_id, group_id, nickname, 0, 0, 0, 0 FROM funuserprofile WHERE group_id != '" "'")]
    async with _base_models.async_maker() as session:
        seeded = 0
        for statement in statements:
            result = await session.execute(_text(statement))
            seeded += _rowcount(result)
        await session.commit()
        if seeded:
            logger.info(f'[FunUID] 本群名册补齐 {seeded} 条（来自用户档案）')
async def _migrate_per_user_tables() -> None:
    for name, keys, sums in _MERGE_PLAN:
        model = globals().get(name)
        if model is None:
            continue
        if 'group_id' not in model.__table__.columns:
            continue
        try:
            count = await _merge_group_rows(model, keys, sums)
        except Exception as exc:
            logger.warning(f'[FunUID] 合并 {name} 历史群记录失败: {exc!r}')
            continue
        if count:
            logger.info(f'[FunUID] {name} 合并历史群记录 {count} 条 → 按人一份')
async def _apply_schema_patch(statement: str) -> Optional[str]:
    from gsuid_core.utils.database import base_models as _base_models
    async with _base_models.async_maker() as session:
        try:
            await session.execute(text(statement))
            await session.commit()
            return None
        except Exception as exc:
            await session.rollback()
            return str(exc)
_SCHEMA_CHECK_DONE = False
_SCHEMA_LOCK = asyncio.Lock()
async def _ensure_funuid_schema() -> None:
    global _SCHEMA_CHECK_DONE
    if not hasattr(engine, 'begin') or _SCHEMA_CHECK_DONE:
        return
    async with _SCHEMA_LOCK:
        if _SCHEMA_CHECK_DONE:
            return
        ok = True
        for statement in _FUNUID_SCHEMA_PATCHES:
            error = await _apply_schema_patch(statement)
            if error and not _benign_ddl_error(Exception(error)):
                ok = False
                logger.warning(f'[FunUID] schema patch 失败: {statement} -> {error[:200]}')
        for label, step in (('钱包补齐', _seed_wallets), ('假群清理', _cleanup_fake_groups), ('名册补齐', _seed_membership),
            ('按人迁移', _migrate_per_user_tables), ('按人索引', _ensure_per_user_indexes)):
            try:
                await step()
            except Exception as exc:
                ok = False
                logger.warning(f'[FunUID] {label} 步骤失败: {exc!r}')
        if ok:
            _SCHEMA_CHECK_DONE = True
        else:
            logger.warning('[FunUID] 部分迁移步骤未完成，保留重试标记')
@on_core_start_before(priority=-75)
async def _ensure_schema_on_start() -> None:
    try:
        await _ensure_funuid_schema()
    except Exception as exc:
        logger.exception(f'[FunUID] 启动前数据库迁移异常: {exc!r}')
logger.debug('[FunUID] 数据模型已定义')
