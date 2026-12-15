import time
import asyncio
from typing import Dict, List, Tuple, Optional

from sqlmodel import Field, col
from sqlalchemy import asc, case, desc, func, text, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.engine import Engine, CursorResult
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from gsuid_core.logger import logger
from gsuid_core.server import on_core_start
from gsuid_core.webconsole.mount_app import PageSchema, GsAdminModel, site
from gsuid_core.utils.database.startup import exec_list
from gsuid_core.utils.database.base_models import BaseModel, engine, async_maker, with_session, with_read_session

BIG_MS = 10 ** 9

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
        row = FunMeritWallet(user_id=user_id, bot_id=bot_id, merit=int(merit or 0), earned=int(merit or 0), knocks=int(
            knocks or 0), incense=int(incense or 0), nickname=str(nickname or ''))
        session.add(row)
        return row

    @classmethod
    @with_session
    async def ensure_member(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, nickname: str=''
        ) -> None:
        if not group_id:
            return
        exists = (await session.execute(select(cls.user_id).where(cls.user_id == user_id).where(cls.bot_id == bot_id)
            .where(cls.group_id == group_id).limit(1))).first()
        if exists is not None:
            return
        session.add(cls(user_id=user_id, bot_id=bot_id, group_id=group_id, nickname=nickname))
        try:
            await session.flush()
        except IntegrityError:
            await session.rollback()

    @classmethod
    async def _bump_group(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, amount: int,
        knock_delta: int=0, incense_delta: int=0, nickname: str='') -> Optional['FunMerit']:
        if not group_id:
            return None
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(cls.group_id == group_id)
        row = (await session.execute(stmt)).scalar_one_or_none()
        if row is None:
            row = cls(user_id=user_id, bot_id=bot_id, group_id=group_id)
            session.add(row)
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
            await FunItem.add(user_id, bot_id, group_id, item, count)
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
        if (await session.execute(exists_stmt)).scalar_one_or_none() is None:
            return 0
        my_merit = await cls.total_of(user_id, bot_id)
        higher = select(func.count()).select_from(FunMeritWallet).where(FunMeritWallet.bot_id == bot_id).where(col(
            FunMeritWallet.user_id).in_(member_ids)).where(FunMeritWallet.merit > my_merit)
        return int((await session.execute(higher)).scalar() or 0) + 1

    @classmethod
    @with_read_session
    async def group_merit_of(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str) -> int:
        if not group_id:
            return 0
        stmt = select(cls.merit).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(cls
            .group_id == group_id)
        return int((await session.execute(stmt)).scalar() or 0)

    @classmethod
    @with_read_session
    async def total_of(cls, session: AsyncSession, user_id: str, bot_id: str) -> int:
        stmt = select(FunMeritWallet.merit).where(FunMeritWallet.user_id == user_id).where(FunMeritWallet
            .bot_id == bot_id)
        return int((await session.execute(stmt)).scalar() or 0)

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
        my_total = await cls.total_of(user_id, bot_id)
        if my_total <= 0:
            return 0
        higher = select(func.count()).select_from(FunMeritWallet).where(FunMeritWallet.bot_id == bot_id).where(
            FunMeritWallet.merit > my_total)
        return int((await session.execute(higher)).scalar() or 0) + 1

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
        result = await session.execute(stmt)
        row = result.scalar_one_or_none()
        if row is None:
            row = cls(user_id=user_id, bot_id=bot_id, group_id='', fish_id=fish_id, count=1)
            session.add(row)
        else:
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
        row = (await session.execute(stmt)).scalar_one_or_none()
        if row is None:
            return (0, False)
        stock = row.count - row.sold
        if stock <= 0:
            return (0, False)
        sold = min(stock, amount)
        row.sold += sold
        return (sold, True)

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
    @with_session
    async def get_or_create(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str) -> 'FunFishStat':
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id)
        result = await session.execute(stmt)
        row = result.scalar_one_or_none()
        if row is None:
            row = cls(user_id=user_id, bot_id=bot_id, group_id='')
            session.add(row)
        return row

    @classmethod
    @with_session
    async def ensure_daily_bait(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, today_key: str,
        daily: int) -> 'FunFishStat':
        row = await cls.get_or_create(user_id, bot_id, group_id)
        if row.bait_date != today_key:
            row.bait_date = today_key
            row.bait = max(row.bait, max(0, daily))
        return row

    @classmethod
    @with_session
    async def consume_bait(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, today_key: str,
        daily: int) -> tuple['FunFishStat', bool]:
        row = await cls.ensure_daily_bait(user_id, bot_id, group_id, today_key, daily)
        if row.bait <= 0:
            return (row, False)
        row.bait -= 1
        return (row, True)

    @classmethod
    @with_session
    async def add_bait(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, count: int, today_key: str,
        daily: int) -> 'FunFishStat':
        row = await cls.ensure_daily_bait(user_id, bot_id, group_id, today_key, daily)
        row.bait = max(0, row.bait + count)
        return row

    @classmethod
    @with_session
    async def consume_cast(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, today_key: str
        ) -> 'FunFishStat':
        row = await cls.get_or_create(user_id, bot_id, group_id)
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
        row = await cls.get_or_create(user_id, bot_id, group_id)
        row.water = water
        return row

    @classmethod
    @with_session
    async def add_tickets(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, count: int
        ) -> 'FunFishStat':
        row = await cls.get_or_create(user_id, bot_id, group_id)
        row.tickets = max(0, row.tickets + count)
        return row

class FunItem(BaseModel, table=True):
    __table_args__ = {'extend_existing': True}
    group_id: str = Field(default='', title='群号')
    item: str = Field(default='', title='物品 id')
    count: int = Field(default=0, title='数量')

    @classmethod
    @with_session
    async def add(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, item: str, delta: int) -> int:
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(cls.item == item)
        row = (await session.execute(stmt)).scalar_one_or_none()
        if row is None:
            row = cls(user_id=user_id, bot_id=bot_id, group_id='', item=item, count=0)
            session.add(row)
        row.count = max(0, row.count + delta)
        return row.count

    @classmethod
    @with_session
    async def claim_once(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, item: str) -> bool:
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(cls.item == item)
        row = (await session.execute(stmt)).scalars().first()
        if row is not None:
            if row.count > 0:
                return False
            row.count = 1
            return True
        session.add(cls(user_id=user_id, bot_id=bot_id, group_id='', item=item, count=1))
        try:
            await session.flush()
        except IntegrityError:
            await session.rollback()
            return False
        return True

    @classmethod
    @with_session
    async def spend(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, item: str, amount: int
        ) -> tuple[int, bool]:
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(cls.item == item)
        row = (await session.execute(stmt)).scalar_one_or_none()
        if row is None or row.count < amount:
            return (row.count if row is not None else 0, False)
        row.count -= amount
        return (row.count, True)

    @classmethod
    @with_read_session
    async def get_count(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, item: str) -> int:
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(cls.item == item)
        row = (await session.execute(stmt)).scalar_one_or_none()
        return row.count if row is not None else 0

    @classmethod
    @with_read_session
    async def list_of(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str) -> Dict[str, int]:
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id)
        rows = (await session.execute(stmt)).scalars().all()
        return {row.item: row.count for row in rows if row.count > 0}

@site.register_admin
class FunItemAdmin(GsAdminModel):
    pk_name = 'id'
    page_schema = PageSchema(label='FunUID 背包', icon='fa fa-suitcase')
    model = FunItem

class FunKeybox(BaseModel, table=True):
    __table_args__ = {'extend_existing': True}
    group_id: str = Field(default='', title='群号')
    pieces: int = Field(default=0, title='累计碎片')
    pieces_date: str = Field(default='', title='今日碎片日期')
    last_drop: str = Field(default='', title='上次掉落日期')
    keys: int = Field(default=0, title='持有钥匙')
    opens: int = Field(default=0, title='累计开箱')

    @classmethod
    @with_session
    async def get_or_create(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str) -> 'FunKeybox':
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id)
        result = await session.execute(stmt)
        row = result.scalar_one_or_none()
        if row is None:
            row = cls(user_id=user_id, bot_id=bot_id, group_id='')
            session.add(row)
        return row

    @classmethod
    @with_session
    async def add_fragment(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, today_key: str,
        need: int, key_item: str='') -> tuple['FunKeybox', bool, bool]:
        row = await cls.get_or_create(user_id, bot_id, group_id)
        if row.last_drop == today_key:
            return (row, False, False)
        if row.pieces_date != today_key:
            row.pieces_date = today_key
        row.pieces += 1
        row.last_drop = today_key
        if row.pieces >= max(1, need):
            row.pieces = 0
            if key_item:
                await FunItem.add(user_id, bot_id, group_id, key_item, 1)
            return (row, True, True)
        return (row, True, False)

    @classmethod
    @with_session
    async def use_key(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str) -> tuple['FunKeybox', bool]:
        row = await cls.get_or_create(user_id, bot_id, group_id)
        if row.keys <= 0:
            return (row, False)
        row.keys -= 1
        row.opens += 1
        return (row, True)

    @classmethod
    @with_session
    async def add_open(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str) -> 'FunKeybox':
        row = await cls.get_or_create(user_id, bot_id, group_id)
        row.opens += 1
        return row

    @classmethod
    @with_session
    async def add_pieces(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, count: int, need: int=3
        ) -> tuple['FunKeybox', int]:
        row = await cls.get_or_create(user_id, bot_id, group_id)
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
        row = await cls.get_or_create(user_id, bot_id, group_id)
        row.keys = max(0, row.keys + count)
        return row

    @classmethod
    @with_session
    async def open_rewards(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, merit_amount: int,
        today_key: str, ticket_count: int, nickname: str='', need: int=3, pieces: int=0, keys: int=0, points: int=0
        ) -> tuple['FunKeybox', Optional['FunMeritWallet'], Optional['FunFishStat'], bool]:
        box = await cls.get_or_create(user_id, bot_id, group_id)
        if box.keys <= 0:
            return (box, None, None, False)
        box.keys -= 1
        box.opens += 1
        merit = await FunMerit.add_merit(user_id, bot_id, group_id, merit_amount, today_key, nickname=nickname)
        stat = await FunFishStat.add_tickets(user_id, bot_id, group_id, ticket_count)
        if pieces > 0:
            box.pieces += pieces
        if keys > 0:
            box.keys += keys
        per_key = max(1, need)
        while box.pieces >= per_key:
            box.pieces -= per_key
            box.keys += 1
        if points > 0:
            await FunPoint.add_points(user_id, bot_id, group_id, points, nickname)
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
        result = await session.execute(stmt)
        return result.scalar_one_or_none()

    @classmethod
    @with_session
    async def put_day(cls, session: AsyncSession, bot_id: str, day: str, will: str, but: str) -> 'FunSuperpower':
        stmt = select(cls).where(cls.bot_id == bot_id).where(cls.day == day)
        row = (await session.execute(stmt)).scalar_one_or_none()
        if row is None:
            row = cls(bot_id=bot_id, user_id='global', day=day, will=will, but=but)
            session.add(row)
        else:
            row.will = will
            row.but = but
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
        result = await session.execute(stmt)
        row = result.scalar_one_or_none()
        return row.choice if row is not None else None

    @classmethod
    @with_session
    async def set_choice(cls, session: AsyncSession, bot_id: str, day: str, user_id: str, choice: str) -> None:
        stmt = select(cls).where(cls.bot_id == bot_id).where(cls.day == day).where(cls.user_id == user_id)
        result = await session.execute(stmt)
        row = result.scalar_one_or_none()
        if row is None:
            row = cls(bot_id=bot_id, user_id=user_id, day=day, choice=choice)
            session.add(row)
        else:
            row.choice = choice

    @classmethod
    @with_read_session
    async def choices_of(cls, session: AsyncSession, bot_id: str, day: str) -> Dict[str, str]:
        stmt = select(cls).where(cls.bot_id == bot_id).where(cls.day == day)
        result = await session.execute(stmt)
        return {row.user_id: row.choice for row in result.scalars().all()}

    @classmethod
    @with_read_session
    async def tally(cls, session: AsyncSession, bot_id: str, day: str) -> tuple[int, int]:
        stmt = select(cls).where(cls.bot_id == bot_id).where(cls.day == day)
        result = await session.execute(stmt)
        rows = list(result.scalars().all())
        press = sum((1 for row in rows if row.choice == 'press'))
        not_press = sum((1 for row in rows if row.choice == 'notPress'))
        return (press, not_press)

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
        max_seq = (await session.execute(select(func.coalesce(func.max(cls.seq), 0)).where(cls.bot_id == bot_id).where(
            cls.day == day))).scalar()
        next_seq = int(max_seq or 0) + 1
        row = cls(bot_id=bot_id, user_id=user_id, day=day, seq=next_seq, avatar=avatar, message=message, status=status,
            created_at=now_ts)
        session.add(row)
        return row

    @classmethod
    async def _by_seq(cls, session: AsyncSession, bot_id: str, day: str, seq: int) -> Optional['FunSuperpowerComment']:
        stmt = select(cls).where(cls.bot_id == bot_id).where(cls.day == day).where(cls.seq == seq)
        result = await session.execute(stmt)
        return result.scalar_one_or_none()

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
        row = await cls._by_seq(session, bot_id, day, seq)
        if row is None:
            return (False, None)
        raw = row.likes if kind == 'like' else row.dislikes
        users = [item for item in raw.split(',') if item]
        if user_id in users:
            return (False, row)
        users.append(user_id)
        joined = ','.join(users)
        if kind == 'like':
            row.likes = joined
        else:
            row.dislikes = joined
        return (True, row)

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
        result = await session.execute(stmt)
        row = result.scalar_one_or_none()
        if row is not None:
            if nickname:
                row.nickname = nickname
            return row
        row = cls(user_id=user_id, bot_id=bot_id, group_id=group_id, nickname=nickname)
        session.add(row)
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
        result = await session.execute(stmt)
        return result.scalar_one_or_none()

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
        return int((await session.execute(higher)).scalar() or 0) + 1

    @classmethod
    @with_read_session
    async def rank_group_of(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str) -> int:
        if not group_id:
            return 0
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(cls.group_id == group_id)
        row = (await session.execute(stmt)).scalar_one_or_none()
        if row is None or row.score <= 0:
            return 0
        higher = select(func.count()).select_from(cls).where(cls.bot_id == bot_id).where(cls.group_id == group_id
            ).where(cls.score > row.score)
        return int((await session.execute(higher)).scalar() or 0) + 1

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
        row = cls(user_id=user_id, bot_id=bot_id, date=date, pig_id=pig_id, group_id=group_id, is_new=is_new,
            copies_after=copies_after, growth=growth, makeup=makeup)
        session.add(row)
        try:
            await session.flush()
        except IntegrityError:
            await session.rollback()
            existing = (await session.execute(stmt)).scalars().first()
            if existing is not None:
                return (existing, False)
            raise
        return (row, True)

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
        result = await session.execute(stmt)
        return result.scalar_one_or_none()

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
        result = await session.execute(stmt)
        row = result.scalar_one_or_none()
        if row is None:
            row = cls(user_id=user_id, bot_id=bot_id, pig_id=pig_id, copies=1, growth_bonus=0, first_date=date)
            session.add(row)
        else:
            row.copies += 1
        return row

    @classmethod
    @with_session
    async def add_growth(cls, session: AsyncSession, user_id: str, bot_id: str, pig_id: str) -> Optional[
        'FunPigCollection']:
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(cls.pig_id == pig_id)
        result = await session.execute(stmt)
        row = result.scalar_one_or_none()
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
        session.add(cls(user_id=user_id, bot_id=bot_id, group_id=group_id, target_id=target_id, target_name=target_name,
            date=date, result='success', kind='urgent', created_at=created_at))
        return True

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
        result = await session.execute(stmt)
        return result.scalar_one_or_none()

    @classmethod
    @with_session
    async def save_charge(cls, session: AsyncSession, user_id: str, bot_id: str, charges: int, updated_at: int
        ) -> 'FunPigCharge':
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id)
        result = await session.execute(stmt)
        row = result.scalar_one_or_none()
        if row is None:
            row = cls(user_id=user_id, bot_id=bot_id, charges=charges, updated_at=updated_at)
            session.add(row)
        else:
            row.charges = charges
            row.updated_at = updated_at
        return row

    @classmethod
    @with_session
    async def consume_charge(cls, session: AsyncSession, user_id: str, bot_id: str, now: int, cap: int, recover: int
        ) -> Tuple['FunPigCharge', bool]:
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id)
        row = (await session.execute(stmt)).scalars().first()
        if row is None:
            row = cls(user_id=user_id, bot_id=bot_id, charges=cap, updated_at=now)
            session.add(row)
        else:
            gained = max(0, (now - row.updated_at) // max(1, recover))
            if gained > 0:
                row.charges = min(cap, row.charges + int(gained))
                row.updated_at = now if row.charges >= cap else row.updated_at + int(gained) * recover
        if row.charges <= 0:
            return (row, False)
        row.charges -= 1
        return (row, True)

class FunSchulteRecord(BaseModel, table=True):
    __table_args__ = {'extend_existing': True}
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

    @classmethod
    @with_read_session
    async def best_of(cls, session: AsyncSession, user_id: str, bot_id: str) -> Optional['FunSchulteRecord']:
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(cls.duration_ms > 0
            ).order_by(asc(col(cls.duration_ms))).limit(1)
        result = await session.execute(stmt)
        return result.scalar_one_or_none()

    @classmethod
    @with_read_session
    async def top(cls, session: AsyncSession, bot_id: str, limit: int=10) -> List['FunSchulteRecord']:
        best = select(cls.user_id, func.min(cls.duration_ms).label('best'), func.max(cls.nickname).label('nickname')
            ).where(cls.bot_id == bot_id).where(cls.duration_ms > 0).group_by(cls.user_id).subquery()
        stmt = select(best.c.user_id, best.c.nickname, best.c.best).order_by(asc(best.c.best), asc(best.c.user_id)
            ).limit(limit)
        result = await session.execute(stmt)
        return [cls(user_id=row[0], bot_id=bot_id, nickname=row[1] or '', duration_ms=int(row[2])) for row in result
            .all()]

    @classmethod
    @with_read_session
    async def top_group(cls, session: AsyncSession, bot_id: str, group_id: str, limit: int=10) -> List[
        'FunSchulteRecord']:
        best = select(cls.user_id, func.min(cls.duration_ms).label('best'), func.max(cls.nickname).label('nickname')
            ).where(cls.bot_id == bot_id).where(cls.group_id == group_id).where(cls.duration_ms > 0).group_by(cls
            .user_id).subquery()
        stmt = select(best.c.user_id, best.c.nickname, best.c.best).order_by(asc(best.c.best), asc(best.c.user_id)
            ).limit(limit)
        result = await session.execute(stmt)
        return [cls(user_id=row[0], bot_id=bot_id, group_id=group_id, nickname=row[1] or '', duration_ms=int(row[2]))
            for row in result.all()]

    @classmethod
    @with_read_session
    async def group_best_of(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str) -> Optional[
        'FunSchulteRecord']:
        if not group_id:
            return None
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(cls.group_id == group_id
            ).where(cls.duration_ms > 0).order_by(asc(col(cls.duration_ms))).limit(1)
        return (await session.execute(stmt)).scalar_one_or_none()

    @classmethod
    @with_read_session
    async def count_of(cls, session: AsyncSession, user_id: str, bot_id: str) -> int:
        stmt = select(func.count()).select_from(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id)
        return int((await session.execute(stmt)).scalar() or 0)

    @classmethod
    @with_read_session
    async def rank_of(cls, session: AsyncSession, user_id: str, bot_id: str) -> int:
        best = select(cls.user_id, func.min(cls.duration_ms).label('best')).where(cls.bot_id == bot_id).where(cls
            .duration_ms > 0).group_by(cls.user_id).subquery()
        mine = (await session.execute(select(best.c.best).where(best.c.user_id == user_id))).scalar_one_or_none()
        if mine is None:
            return 0
        higher = select(func.count()).select_from(best).where(best.c.best < mine)
        return int((await session.execute(higher)).scalar() or 0) + 1

    @classmethod
    @with_read_session
    async def rank_group_of(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str) -> int:
        if not group_id:
            return 0
        best = select(cls.user_id, func.min(cls.duration_ms).label('best')).where(cls.bot_id == bot_id).where(cls
            .group_id == group_id).where(cls.duration_ms > 0).group_by(cls.user_id).subquery()
        mine = (await session.execute(select(best.c.best).where(best.c.user_id == user_id))).scalar_one_or_none()
        if mine is None:
            return 0
        higher = select(func.count()).select_from(best).where(best.c.best < mine)
        return int((await session.execute(higher)).scalar() or 0) + 1

class Fun2048Record(BaseModel, table=True):
    __table_args__ = {'extend_existing': True}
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

    @classmethod
    @with_read_session
    async def best_of(cls, session: AsyncSession, user_id: str, bot_id: str) -> Optional['Fun2048Record']:
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(cls.score > 0).order_by(desc(
            col(cls.score))).limit(1)
        return (await session.execute(stmt)).scalar_one_or_none()

    @classmethod
    @with_read_session
    async def top(cls, session: AsyncSession, bot_id: str, limit: int=10) -> List['Fun2048Record']:
        best = select(cls.user_id, func.max(cls.score).label('best'), func.max(cls.nickname).label('nickname')).where(
            cls.bot_id == bot_id).where(cls.score > 0).group_by(cls.user_id).subquery()
        stmt = select(best.c.user_id, best.c.nickname, best.c.best).order_by(desc(best.c.best), asc(best.c.user_id)
            ).limit(limit)
        return [cls(user_id=r[0], bot_id=bot_id, nickname=r[1] or '', score=int(r[2])) for r in (await session.execute(
            stmt)).all()]

    @classmethod
    @with_read_session
    async def top_group(cls, session: AsyncSession, bot_id: str, group_id: str, limit: int=10) -> List['Fun2048Record']:
        best = select(cls.user_id, func.max(cls.score).label('best'), func.max(cls.nickname).label('nickname')).where(
            cls.bot_id == bot_id).where(cls.group_id == group_id).where(cls.score > 0).group_by(cls.user_id).subquery()
        stmt = select(best.c.user_id, best.c.nickname, best.c.best).order_by(desc(best.c.best), asc(best.c.user_id)
            ).limit(limit)
        return [cls(user_id=r[0], bot_id=bot_id, group_id=group_id, nickname=r[1] or '', score=int(r[2])) for r in (
            await session.execute(stmt)).all()]

    @classmethod
    @with_read_session
    async def group_best_of(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str) -> Optional[
        'Fun2048Record']:
        if not group_id:
            return None
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(cls.group_id == group_id
            ).where(cls.score > 0).order_by(desc(col(cls.score))).limit(1)
        return (await session.execute(stmt)).scalar_one_or_none()

    @classmethod
    @with_read_session
    async def count_of(cls, session: AsyncSession, user_id: str, bot_id: str) -> int:
        stmt = select(func.count()).select_from(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id)
        return int((await session.execute(stmt)).scalar() or 0)

    @classmethod
    @with_read_session
    async def rank_of(cls, session: AsyncSession, user_id: str, bot_id: str) -> int:
        best = select(cls.user_id, func.max(cls.score).label('best')).where(cls.bot_id == bot_id).where(cls.score > 0
            ).group_by(cls.user_id).subquery()
        mine = (await session.execute(select(best.c.best).where(best.c.user_id == user_id))).scalar_one_or_none()
        if mine is None:
            return 0
        higher = select(func.count()).select_from(best).where(best.c.best > mine)
        return int((await session.execute(higher)).scalar() or 0) + 1

    @classmethod
    @with_read_session
    async def rank_group_of(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str) -> int:
        if not group_id:
            return 0
        best = select(cls.user_id, func.max(cls.score).label('best')).where(cls.bot_id == bot_id).where(cls
            .group_id == group_id).where(cls.score > 0).group_by(cls.user_id).subquery()
        mine = (await session.execute(select(best.c.best).where(best.c.user_id == user_id))).scalar_one_or_none()
        if mine is None:
            return 0
        higher = select(func.count()).select_from(best).where(best.c.best > mine)
        return int((await session.execute(higher)).scalar() or 0) + 1

class FunMineRecord(BaseModel, table=True):
    __table_args__ = {'extend_existing': True}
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

    @classmethod
    @with_read_session
    async def best_of(cls, session: AsyncSession, user_id: str, bot_id: str) -> Optional['FunMineRecord']:
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(cls.duration_ms > 0
            ).order_by(asc(col(cls.duration_ms))).limit(1)
        return (await session.execute(stmt)).scalar_one_or_none()

    @classmethod
    @with_read_session
    async def top(cls, session: AsyncSession, bot_id: str, limit: int=10) -> List['FunMineRecord']:
        best = select(cls.user_id, func.min(cls.duration_ms).label('best'), func.max(cls.nickname).label('nickname')
            ).where(cls.bot_id == bot_id).where(cls.duration_ms > 0).group_by(cls.user_id).subquery()
        stmt = select(best.c.user_id, best.c.nickname, best.c.best).order_by(asc(best.c.best), asc(best.c.user_id)
            ).limit(limit)
        return [cls(user_id=r[0], bot_id=bot_id, nickname=r[1] or '', duration_ms=int(r[2])) for r in (await session
            .execute(stmt)).all()]

    @classmethod
    @with_read_session
    async def top_group(cls, session: AsyncSession, bot_id: str, group_id: str, limit: int=10) -> List['FunMineRecord']:
        best = select(cls.user_id, func.min(cls.duration_ms).label('best'), func.max(cls.nickname).label('nickname')
            ).where(cls.bot_id == bot_id).where(cls.group_id == group_id).where(cls.duration_ms > 0).group_by(cls
            .user_id).subquery()
        stmt = select(best.c.user_id, best.c.nickname, best.c.best).order_by(asc(best.c.best), asc(best.c.user_id)
            ).limit(limit)
        return [cls(user_id=r[0], bot_id=bot_id, group_id=group_id, nickname=r[1] or '', duration_ms=int(r[2])) for r in
            (await session.execute(stmt)).all()]

    @classmethod
    @with_read_session
    async def group_best_of(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str) -> Optional[
        'FunMineRecord']:
        if not group_id:
            return None
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(cls.group_id == group_id
            ).where(cls.duration_ms > 0).order_by(asc(col(cls.duration_ms))).limit(1)
        return (await session.execute(stmt)).scalar_one_or_none()

    @classmethod
    @with_read_session
    async def count_of(cls, session: AsyncSession, user_id: str, bot_id: str) -> int:
        stmt = select(func.count()).select_from(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id)
        return int((await session.execute(stmt)).scalar() or 0)

    @classmethod
    @with_read_session
    async def rank_of(cls, session: AsyncSession, user_id: str, bot_id: str) -> int:
        best = select(cls.user_id, func.min(cls.duration_ms).label('best')).where(cls.bot_id == bot_id).where(cls
            .duration_ms > 0).group_by(cls.user_id).subquery()
        mine = (await session.execute(select(best.c.best).where(best.c.user_id == user_id))).scalar_one_or_none()
        if mine is None:
            return 0
        higher = select(func.count()).select_from(best).where(best.c.best < mine)
        return int((await session.execute(higher)).scalar() or 0) + 1

    @classmethod
    @with_read_session
    async def rank_group_of(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str) -> int:
        if not group_id:
            return 0
        best = select(cls.user_id, func.min(cls.duration_ms).label('best')).where(cls.bot_id == bot_id).where(cls
            .group_id == group_id).where(cls.duration_ms > 0).group_by(cls.user_id).subquery()
        mine = (await session.execute(select(best.c.best).where(best.c.user_id == user_id))).scalar_one_or_none()
        if mine is None:
            return 0
        higher = select(func.count()).select_from(best).where(best.c.best < mine)
        return int((await session.execute(higher)).scalar() or 0) + 1

class Fun24Score(BaseModel, table=True):
    __table_args__ = {'extend_existing': True}
    group_id: str = Field(default='', title='群号')
    nickname: str = Field(default='', title='昵称快照')
    score: int = Field(default=0, title='答对次数')
    failed: int = Field(default=0, title='答错次数')

    @classmethod
    async def _get_or_create(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, nickname: str=''
        ) -> 'Fun24Score':
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(cls.group_id == group_id)
        row = (await session.execute(stmt)).scalar_one_or_none()
        if row is not None:
            if nickname:
                row.nickname = nickname
            return row
        row = cls(user_id=user_id, bot_id=bot_id, group_id=group_id, nickname=nickname)
        session.add(row)
        return row

    @classmethod
    @with_session
    async def add_correct(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, nickname: str=''
        ) -> 'Fun24Score':
        row = await cls._get_or_create(session, user_id, bot_id, group_id, nickname)
        row.score += 1
        return row

    @classmethod
    @with_session
    async def add_failed(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, nickname: str=''
        ) -> 'Fun24Score':
        row = await cls._get_or_create(session, user_id, bot_id, group_id, nickname)
        row.failed += 1
        return row

    @classmethod
    @with_read_session
    async def get_score(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str) -> Optional['Fun24Score']:
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(cls.group_id == group_id)
        return (await session.execute(stmt)).scalar_one_or_none()

    @classmethod
    @with_read_session
    async def top(cls, session: AsyncSession, bot_id: str, limit: int=10) -> List[Tuple[str, str, int]]:
        totals = select(cls.user_id, func.sum(cls.score).label('score'), func.max(cls.nickname).label('nickname')
            ).where(cls.bot_id == bot_id).where(cls.score > 0).group_by(cls.user_id).subquery()
        stmt = select(totals.c.user_id, totals.c.nickname, totals.c.score).order_by(desc(totals.c.score), asc(totals.c
            .user_id)).limit(limit)
        return [(r[0], r[1] or '', int(r[2] or 0)) for r in (await session.execute(stmt)).all()]

    @classmethod
    @with_read_session
    async def top_group(cls, session: AsyncSession, bot_id: str, group_id: str, limit: int=10) -> List['Fun24Score']:
        stmt = select(cls).where(cls.bot_id == bot_id).where(cls.group_id == group_id).where(cls.score > 0).order_by(
            desc(col(cls.score)), asc(col(cls.user_id))).limit(limit)
        return list((await session.execute(stmt)).scalars().all())

    @classmethod
    @with_read_session
    async def rank_of(cls, session: AsyncSession, user_id: str, bot_id: str) -> int:
        totals = select(cls.user_id, func.sum(cls.score).label('total')).where(cls.bot_id == bot_id).group_by(cls
            .user_id).subquery()
        mine = (await session.execute(select(totals.c.total).where(totals.c.user_id == user_id))).scalar_one_or_none()
        if not mine:
            return 0
        higher = select(func.count()).select_from(totals).where(totals.c.total > mine)
        return int((await session.execute(higher)).scalar() or 0) + 1

    @classmethod
    @with_read_session
    async def rank_group_of(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str) -> int:
        if not group_id:
            return 0
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(cls.group_id == group_id)
        row = (await session.execute(stmt)).scalar_one_or_none()
        if row is None or row.score <= 0:
            return 0
        higher = select(func.count()).select_from(cls).where(cls.bot_id == bot_id).where(cls.group_id == group_id
            ).where(cls.score > row.score)
        return int((await session.execute(higher)).scalar() or 0) + 1

class FunIdiomScore(BaseModel, table=True):
    __table_args__ = {'extend_existing': True}
    group_id: str = Field(default='', title='群号')
    nickname: str = Field(default='', title='昵称快照')
    score: int = Field(default=0, title='接龙成功次数')
    longest: int = Field(default=0, title='参与过的最长链长度')

    @classmethod
    async def _get_or_create(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, nickname: str=''
        ) -> 'FunIdiomScore':
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(cls.group_id == group_id)
        row = (await session.execute(stmt)).scalar_one_or_none()
        if row is not None:
            if nickname:
                row.nickname = nickname
            return row
        row = cls(user_id=user_id, bot_id=bot_id, group_id=group_id, nickname=nickname)
        session.add(row)
        return row

    @classmethod
    @with_session
    async def add_success(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, chain_len: int,
        nickname: str='') -> 'FunIdiomScore':
        row = await cls._get_or_create(session, user_id, bot_id, group_id, nickname)
        row.score += 1
        row.longest = max(row.longest, chain_len)
        return row

    @classmethod
    @with_read_session
    async def get_score(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str) -> Optional[
        'FunIdiomScore']:
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(cls.group_id == group_id)
        return (await session.execute(stmt)).scalar_one_or_none()

    @classmethod
    @with_read_session
    async def top(cls, session: AsyncSession, bot_id: str, limit: int=10) -> List[Tuple[str, str, int]]:
        totals = select(cls.user_id, func.sum(cls.score).label('score'), func.max(cls.nickname).label('nickname')
            ).where(cls.bot_id == bot_id).where(cls.score > 0).group_by(cls.user_id).subquery()
        stmt = select(totals.c.user_id, totals.c.nickname, totals.c.score).order_by(desc(totals.c.score), asc(totals.c
            .user_id)).limit(limit)
        return [(r[0], r[1] or '', int(r[2] or 0)) for r in (await session.execute(stmt)).all()]

    @classmethod
    @with_read_session
    async def top_group(cls, session: AsyncSession, bot_id: str, group_id: str, limit: int=10) -> List['FunIdiomScore']:
        stmt = select(cls).where(cls.bot_id == bot_id).where(cls.group_id == group_id).where(cls.score > 0).order_by(
            desc(col(cls.score)), asc(col(cls.user_id))).limit(limit)
        return list((await session.execute(stmt)).scalars().all())

    @classmethod
    @with_read_session
    async def rank_of(cls, session: AsyncSession, user_id: str, bot_id: str) -> int:
        totals = select(cls.user_id, func.sum(cls.score).label('total')).where(cls.bot_id == bot_id).group_by(cls
            .user_id).subquery()
        mine = (await session.execute(select(totals.c.total).where(totals.c.user_id == user_id))).scalar_one_or_none()
        if not mine:
            return 0
        higher = select(func.count()).select_from(totals).where(totals.c.total > mine)
        return int((await session.execute(higher)).scalar() or 0) + 1

    @classmethod
    @with_read_session
    async def rank_group_of(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str) -> int:
        if not group_id:
            return 0
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(cls.group_id == group_id)
        row = (await session.execute(stmt)).scalar_one_or_none()
        if row is None or row.score <= 0:
            return 0
        higher = select(func.count()).select_from(cls).where(cls.bot_id == bot_id).where(cls.group_id == group_id
            ).where(cls.score > row.score)
        return int((await session.execute(higher)).scalar() or 0) + 1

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
        row = FunPointWallet(user_id=user_id, bot_id=bot_id, score=int(score or 0), earned=int(earned or 0), spent=int(
            spent or 0), last_at=int(last_at or 0), nickname=str(nickname or ''))
        session.add(row)
        return row

    @classmethod
    @with_session
    async def ensure_member(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, nickname: str=''
        ) -> None:
        if not group_id:
            return
        exists = (await session.execute(select(cls.user_id).where(cls.user_id == user_id).where(cls.bot_id == bot_id)
            .where(cls.group_id == group_id).limit(1))).first()
        if exists is not None:
            return
        session.add(cls(user_id=user_id, bot_id=bot_id, group_id=group_id, nickname=nickname))
        try:
            await session.flush()
        except IntegrityError:
            await session.rollback()

    @classmethod
    async def _bump_group(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, amount: int,
        nickname: str='') -> Optional['FunPoint']:
        if not group_id:
            return None
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(cls.group_id == group_id)
        row = (await session.execute(stmt)).scalar_one_or_none()
        if row is None:
            row = cls(user_id=user_id, bot_id=bot_id, group_id=group_id)
            session.add(row)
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
                .bot_id == bot_id).where(FunPoint.group_id == group_id))).scalar_one_or_none()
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
        if (await session.execute(exists_stmt)).scalar_one_or_none() is None:
            return 0
        my_score = await cls.total_of(user_id, bot_id)
        higher = select(func.count()).select_from(FunPointWallet).where(FunPointWallet.bot_id == bot_id).where(col(
            FunPointWallet.user_id).in_(member_ids)).where(FunPointWallet.score > my_score)
        return int((await session.execute(higher)).scalar() or 0) + 1

    @classmethod
    @with_read_session
    async def group_score_of(cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str) -> int:
        if not group_id:
            return 0
        stmt = select(cls.score).where(cls.user_id == user_id).where(cls.bot_id == bot_id).where(cls
            .group_id == group_id)
        return int((await session.execute(stmt)).scalar() or 0)

    @classmethod
    @with_read_session
    async def total_of(cls, session: AsyncSession, user_id: str, bot_id: str) -> int:
        stmt = select(FunPointWallet.score).where(FunPointWallet.user_id == user_id).where(FunPointWallet
            .bot_id == bot_id)
        return int((await session.execute(stmt)).scalar() or 0)

    @classmethod
    @with_read_session
    async def rank_global_of(cls, session: AsyncSession, user_id: str, bot_id: str) -> int:
        my_total = await cls.total_of(user_id, bot_id)
        if my_total <= 0:
            return 0
        higher = select(func.count()).select_from(FunPointWallet).where(FunPointWallet.bot_id == bot_id).where(
            FunPointWallet.score > my_total)
        return int((await session.execute(higher)).scalar() or 0) + 1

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
        higher = select(func.count()).select_from(cls).where(cls.bot_id == bot_id).where(cls.success > my_success)
        count = int((await session.execute(higher)).scalar() or 0)
        same = select(func.count()).select_from(cls).where(cls.bot_id == bot_id).where(cls.success == my_success).where(
            cls.best_ms > 0).where(cls.best_ms < my_eff)
        count += int((await session.execute(same)).scalar() or 0)
        return count + 1

    @classmethod
    @with_session
    async def settle(cls, session: AsyncSession, user_id: str, bot_id: str, nickname: str, win: bool, elapsed_ms: int,
        reward: int, penalty: int, now: int) -> 'FunShoreScore':
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id)
        result = await session.execute(stmt)
        row = result.scalar_one_or_none()
        if row is None:
            row = cls(user_id=user_id, bot_id=bot_id, nickname=nickname)
            session.add(row)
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
        result = await session.execute(stmt)
        return result.scalar_one_or_none()

    @classmethod
    @with_session
    async def clear_cooldown(cls, session: AsyncSession, user_id: str, bot_id: str) -> None:
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id)
        result = await session.execute(stmt)
        row = result.scalar_one_or_none()
        if row is not None:
            row.last_at = 0

    @classmethod
    @with_session
    async def mark_start(cls, session: AsyncSession, user_id: str, bot_id: str, nickname: str, now: int
        ) -> 'FunShoreScore':
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id)
        result = await session.execute(stmt)
        row = result.scalar_one_or_none()
        if row is None:
            row = cls(user_id=user_id, bot_id=bot_id, nickname=nickname)
            session.add(row)
        elif nickname:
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
        row = (await session.execute(stmt)).scalar_one_or_none()
        if row is None:
            row = cls(user_id=user_id, bot_id=bot_id, group_id='', nickname=nickname, avatar_url=avatar_url, updated_at=
                int(time.time()))
            session.add(row)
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
        return (await session.execute(stmt)).scalar_one_or_none()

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
        row = cls(user_id=user_id, bot_id=bot_id, last_date=today, streak=1, best_streak=1, total_days=1)
        session.add(row)
        try:
            await session.flush()
        except IntegrityError:
            await session.rollback()
            existing = (await session.execute(select(cls).where(*where))).scalars().first()
            if existing is not None:
                return (existing, False, existing.streak)
            raise
        return (row, True, 1)

    @classmethod
    @with_read_session
    async def get_row(cls, session: AsyncSession, user_id: str, bot_id: str) -> Optional['FunSignIn']:
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id)
        return (await session.execute(stmt)).scalar_one_or_none()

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
        mine = (await session.execute(select(cls.total_days).where(cls.user_id == user_id).where(cls.bot_id == bot_id))
            ).scalar_one_or_none()
        if mine is None or mine <= 0:
            return 0
        higher = select(func.count()).select_from(cls).where(cls.bot_id == bot_id).where(cls.total_days > mine)
        return int((await session.execute(higher)).scalar() or 0) + 1

    @classmethod
    @with_read_session
    async def rank_streak_of(cls, session: AsyncSession, user_id: str, bot_id: str) -> int:
        mine = (await session.execute(select(cls.streak).where(cls.user_id == user_id).where(cls.bot_id == bot_id))
            ).scalar_one_or_none()
        if mine is None or mine <= 0:
            return 0
        higher = select(func.count()).select_from(cls).where(cls.bot_id == bot_id).where(cls.streak > mine)
        return int((await session.execute(higher)).scalar() or 0) + 1

@site.register_admin
class FunSignInAdmin(GsAdminModel):
    pk_name = 'id'
    page_schema = PageSchema(label='FunUID 签到', icon='fa fa-calendar-check-o')
    model = FunSignIn

@site.register_admin
class FunUserProfileAdmin(GsAdminModel):
    pk_name = 'id'
    page_schema = PageSchema(label='FunUID 用户档案', icon='fa fa-id-card')
    model = FunUserProfile

@site.register_admin
class FunMeritAdmin(GsAdminModel):
    pk_name = 'id'
    page_schema = PageSchema(label='FunUID 功德账本', icon='fa fa-hand-o-up')
    model = FunMerit

@site.register_admin
class FunFishRecordAdmin(GsAdminModel):
    pk_name = 'id'
    page_schema = PageSchema(label='FunUID 钓鱼图鉴', icon='fa fa-book')
    model = FunFishRecord

@site.register_admin
class FunKeyboxAdmin(GsAdminModel):
    pk_name = 'id'
    page_schema = PageSchema(label='FunUID 钥匙宝箱', icon='fa fa-key')
    model = FunKeybox

@site.register_admin
class FunSuperpowerCommentAdmin(GsAdminModel):
    pk_name = 'id'
    page_schema = PageSchema(label='FunUID 超能力评论', icon='fa fa-comments')
    model = FunSuperpowerComment

@site.register_admin
class FunPointAdmin(GsAdminModel):
    pk_name = 'id'
    page_schema = PageSchema(label='FunUID 积分', icon='fa fa-star')
    model = FunPoint

@site.register_admin
class FunShoreScoreAdmin(GsAdminModel):
    pk_name = 'id'
    page_schema = PageSchema(label='FunUID 找守岸人', icon='fa fa-eye')
    model = FunShoreScore

@site.register_admin
class FunSchulteRecordAdmin(GsAdminModel):
    pk_name = 'id'
    page_schema = PageSchema(label='FunUID 舒尔特成绩', icon='fa fa-clock-o')
    model = FunSchulteRecord

@site.register_admin
class FunXieyinScoreAdmin(GsAdminModel):
    pk_name = 'id'
    page_schema = PageSchema(label='FunUID 谐音梗积分', icon='fa fa-trophy')
    model = FunXieyinScore

@site.register_admin
class FunPigDailyAdmin(GsAdminModel):
    pk_name = 'id'
    page_schema = PageSchema(label='FunUID 今日小猪', icon='fa fa-calendar-check-o')
    model = FunPigDaily

@site.register_admin
class FunPigCollectionAdmin(GsAdminModel):
    pk_name = 'id'
    page_schema = PageSchema(label='FunUID 猪圈图鉴', icon='fa fa-paw')
    model = FunPigCollection

@site.register_admin
class FunPigRoastAdmin(GsAdminModel):
    pk_name = 'id'
    page_schema = PageSchema(label='FunUID 烤猪流水', icon='fa fa-fire')
    model = FunPigRoast

@site.register_admin
class FunPigChargeAdmin(GsAdminModel):
    pk_name = 'id'
    page_schema = PageSchema(label='FunUID 烤群友配额', icon='fa fa-battery-half')
    model = FunPigCharge

@site.register_admin
class Fun2048RecordAdmin(GsAdminModel):
    pk_name = 'id'
    page_schema = PageSchema(label='FunUID 2048 成绩', icon='fa fa-th')
    model = Fun2048Record

@site.register_admin
class FunMineRecordAdmin(GsAdminModel):
    pk_name = 'id'
    page_schema = PageSchema(label='FunUID 扫雷成绩', icon='fa fa-bomb')
    model = FunMineRecord

@site.register_admin
class Fun24ScoreAdmin(GsAdminModel):
    pk_name = 'id'
    page_schema = PageSchema(label='FunUID 24点战绩', icon='fa fa-calculator')
    model = Fun24Score

@site.register_admin
class FunIdiomScoreAdmin(GsAdminModel):
    pk_name = 'id'
    page_schema = PageSchema(label='FunUID 成语接龙战绩', icon='fa fa-link')
    model = FunIdiomScore
exec_list.extend(['ALTER TABLE FunMerit ADD COLUMN nickname TEXT DEFAULT ""',
    'ALTER TABLE FunSuperpowerComment ADD COLUMN seq INTEGER DEFAULT 0',
    'ALTER TABLE FunSuperpowerComment ADD COLUMN avatar TEXT DEFAULT ""',
    'ALTER TABLE FunSuperpowerComment ADD COLUMN created_at INTEGER DEFAULT 0',
    'ALTER TABLE FunXieyinScore ADD COLUMN robbed INTEGER DEFAULT 0',
    'ALTER TABLE FunXieyinScore ADD COLUMN failed INTEGER DEFAULT 0',
    'CREATE INDEX IF NOT EXISTS idx_funmerit_bot_group ON FunMerit (bot_id, group_id)',
    'CREATE INDEX IF NOT EXISTS idx_funpoint_bot_group ON FunPoint (bot_id, group_id)',
    'CREATE INDEX IF NOT EXISTS idx_funxieyin_bot_group ON FunXieyinScore (bot_id, group_id)',
    'CREATE INDEX IF NOT EXISTS idx_funschulte_bot_group ON FunSchulteRecord (bot_id, group_id)',
    'CREATE INDEX IF NOT EXISTS idx_funfishrecord_owner ON FunFishRecord (user_id, bot_id, group_id' ')',
    'CREATE INDEX IF NOT EXISTS idx_funitem_owner ON FunItem (user_id, bot_id, group_id)',
    'CREATE INDEX IF NOT EXISTS idx_funmeritwallet_bot ON FunMeritWallet (bot_id)',
    'CREATE INDEX IF NOT EXISTS idx_funpointwallet_bot ON FunPointWallet (bot_id)',
    'CREATE INDEX IF NOT EXISTS idx_funshorescore_bot ON FunShoreScore (bot_id)',
    'CREATE INDEX IF NOT EXISTS idx_funmeritwallet_rank ON FunMeritWallet (bot_id, merit)',
    'CREATE INDEX IF NOT EXISTS idx_funpointwallet_rank ON FunPointWallet (bot_id, score)',
    'CREATE INDEX IF NOT EXISTS idx_funshorescore_rank ON FunShoreScore (bot_id, success)',
    'CREATE INDEX IF NOT EXISTS idx_funxieyin_rank ON FunXieyinScore (bot_id, user_id, score)',
    'CREATE INDEX IF NOT EXISTS idx_funschulte_rank ON FunSchulteRecord (bot_id, user_id, duration_' 'ms)',
    'CREATE INDEX IF NOT EXISTS idx_fun2048_bot_group ON Fun2048Record (bot_id, group_id)',
    'CREATE INDEX IF NOT EXISTS idx_fun2048_rank ON Fun2048Record (bot_id, user_id, score)',
    'CREATE INDEX IF NOT EXISTS idx_funmine_bot_group ON FunMineRecord (bot_id, group_id)',
    'CREATE INDEX IF NOT EXISTS idx_funmine_rank ON FunMineRecord (bot_id, user_id, duration_ms)',
    'CREATE INDEX IF NOT EXISTS idx_fun24_bot_group ON Fun24Score (bot_id, group_id)',
    'CREATE INDEX IF NOT EXISTS idx_fun24_rank ON Fun24Score (bot_id, user_id, score)',
    'CREATE INDEX IF NOT EXISTS idx_funidiom_bot_group ON FunIdiomScore (bot_id, group_id)',
    'CREATE INDEX IF NOT EXISTS idx_funidiom_rank ON FunIdiomScore (bot_id, user_id, score)',
    'DELETE FROM FunMerit WHERE id NOT IN (SELECT MIN(id) FROM FunMerit GROUP BY user_id, bot_id, g' 'roup_id)',
    'DELETE FROM FunPoint WHERE id NOT IN (SELECT MIN(id) FROM FunPoint GROUP BY user_id, bot_id, g' 'roup_id)',
    'CREATE UNIQUE INDEX IF NOT EXISTS uq_funmerit_member ON FunMerit (user_id, bot_id, group_id)',
    'CREATE UNIQUE INDEX IF NOT EXISTS uq_funpoint_member ON FunPoint (user_id, bot_id, group_id)'])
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
    table = model.__table__.name
    key_cols = ('user_id', 'bot_id', *keys)
    group_by = ', '.join(key_cols)
    keep = 'MIN(id)' if sums else 'MAX(id)'
    where = ' AND '.join((f'{col} = :{col}' for col in key_cols))
    async with async_maker() as session:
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
    'CREATE UNIQUE INDEX IF NOT EXISTS uq_funuserprofile_owner ON funuserprofile (user_id, bot_id)',
    'CREATE UNIQUE INDEX IF NOT EXISTS uq_funsuperpowervote_user ON funsuperpowervote (user_id, bot' '_id, day)',
    'CREATE INDEX IF NOT EXISTS idx_funpigdaily_group_day ON funpigdaily (bot_id, group_id, date)',
    'CREATE INDEX IF NOT EXISTS idx_funpigroast_group_day ON funpigroast (bot_id, group_id, date)',
    'CREATE INDEX IF NOT EXISTS idx_funpigroast_user_day ON funpigroast (user_id, bot_id, date)',
    'CREATE INDEX IF NOT EXISTS idx_funsuperpowervote_day ON funsuperpowervote (bot_id, day)',
    'CREATE INDEX IF NOT EXISTS idx_funsuperpowercomment_day ON funsuperpowercomment (bot_id, day)']
_PRE_INDEX_DEDUP = ['DELETE FROM funsignin WHERE id NOT IN (SELECT MAX(id) FROM funsignin GROUP BY user_id, bot_id)',
    'DELETE FROM funsuperpowervote WHERE id NOT IN (SELECT MAX(id) FROM funsuperpowervote GROUP BY '
    'user_id, bot_id, day)']

async def _ensure_per_user_indexes() -> None:
    async with async_maker() as session:
        for statement in _PRE_INDEX_DEDUP + _PER_USER_INDEXES:
            await session.execute(text(statement))
        await session.commit()

async def _seed_wallets() -> None:
    from sqlalchemy import text as _text

    from gsuid_core.utils.database import base_models as _base_models
    statements = ['\n        DELETE FROM funmeritwallet WHERE id NOT IN (\n            SELECT id FROM (\n        '
        '        SELECT id, ROW_NUMBER() OVER (\n                    PARTITION BY user_id, bot_id ORDER'
        ' BY merit DESC, id DESC\n                ) AS rn FROM funmeritwallet\n            ) WHERE rn ='
        ' 1\n        )\n        ',
        '\n        DELETE FROM funpointwallet WHERE id NOT IN (\n            SELECT id FROM (\n        '
        '        SELECT id, ROW_NUMBER() OVER (\n                    PARTITION BY user_id, bot_id ORDER'
        ' BY score DESC, id DESC\n                ) AS rn FROM funpointwallet\n            ) WHERE rn ='
        ' 1\n        )\n        ',
        'CREATE UNIQUE INDEX IF NOT EXISTS uq_funmeritwallet_user ON FunMeritWallet (user_id, bot_id)',
        'CREATE UNIQUE INDEX IF NOT EXISTS uq_funpointwallet_user ON FunPointWallet (user_id, bot_id)', _insert_ignore(
        'funmeritwallet',
        'user_id, bot_id, nickname, merit, earned, today_merit, today_date, knocks, incense, knock_toda'
        'y, knock_date',
        "SELECT user_id, bot_id, MAX(nickname), SUM(merit), SUM(merit), 0, '', SUM(knocks), SUM(incense"
        "), 0, '' FROM funmerit GROUP BY user_id, bot_id"), _insert_ignore('funpointwallet',
        'user_id, bot_id, nickname, score, earned, spent, last_at',
        'SELECT user_id, bot_id, MAX(nickname), SUM(score), SUM(earned), SUM(spent), COALESCE(MAX(last_'
        'at), 0) FROM funpoint GROUP BY user_id, bot_id'),
        'UPDATE funmeritwallet SET earned = merit WHERE earned IS NULL OR earned < merit']
    async with _base_models.async_maker() as session:
        seeded = 0
        for index, statement in enumerate(statements):
            result = await session.execute(_text(statement))
            if index >= 4:
                seeded += _rowcount(result)
        await session.commit()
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
        count = await _merge_group_rows(model, keys, sums)
        if count:
            logger.info(f'[FunUID] {name} 合并历史群记录 {count} 条 → 按人一份')

async def _apply_schema_patch(statement: str) -> Optional[str]:
    async with async_maker() as session:
        result = (await asyncio.gather(session.execute(text(statement)), return_exceptions=True))[0]
        if isinstance(result, BaseException):
            await session.rollback()
            return str(result)
        await session.commit()
        return None
_SCHEMA_CHECK_DONE = False

async def _ensure_funuid_schema() -> None:
    global _SCHEMA_CHECK_DONE
    if not hasattr(engine, 'begin'):
        return
    if _SCHEMA_CHECK_DONE:
        return
    _SCHEMA_CHECK_DONE = True
    results = await asyncio.gather(*(_apply_schema_patch(statement) for statement in _FUNUID_SCHEMA_PATCHES),
        return_exceptions=True)
    migrate_results = []
    for step in (_seed_wallets, _cleanup_fake_groups, _seed_membership, _migrate_per_user_tables,
        _ensure_per_user_indexes):
        migrate_results.append(await asyncio.gather(step(), return_exceptions=True))
    for result in migrate_results:
        if isinstance(result, BaseException):
            logger.warning(f'[FunUID] 数据迁移/索引步骤失败: {result!r}')
    for statement, result in zip(_FUNUID_SCHEMA_PATCHES, results):
        if isinstance(result, BaseException):
            logger.debug(f'[FunUID] schema patch 失败: {statement} -> {result}')
        elif result:
            logger.debug(f'[FunUID] schema patch 跳过（已存在）: {result}')

@on_core_start(priority=-60)
async def _ensure_schema_on_start() -> None:
    await _ensure_funuid_schema()
logger.debug('[FunUID] 数据模型已定义')
