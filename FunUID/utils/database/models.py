"""FunUID 数据模型。

原 Yunzai 版用扁平 JSON KV 存储，迁到 GsCore 后改成 SQLModel 表：
一张表管一类数据，并把核心表注册到 WebConsole 便于管理员直接看/改。

字段设计原则：
- ``bot_id`` 由基类 ``BaseModel`` 提供，再配 ``group_id`` / ``user_id``
  三键定位"谁在哪个群的哪份数据"。
- 计数类字段一律给默认值，避免历史行读出 None。
- 列表型字段（小时分布 / 高频词）序列化成字符串，避免 SQLModel 嵌 JSON 列的复杂度。
"""

import time
import asyncio
import contextlib
from typing import Dict, List, Tuple, Optional

from sqlmodel import Field, SQLModel, col
from sqlalchemy import asc, case, desc, func, text, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from gsuid_core.logger import logger
from gsuid_core.server import on_core_start
from gsuid_core.webconsole.mount_app import PageSchema, GsAdminModel, site
from gsuid_core.utils.database.startup import exec_list
from gsuid_core.utils.database.base_models import (
    BaseModel,
    engine,
    async_maker,
    with_session,
    with_read_session,
)

from ..lifecycle import track_tasks

# 「没有有效用时」用一个足够大的值排在最后
BIG_MS = 10**9


class FunMeritWallet(BaseModel, table=True):
    """功德余额：**按人（user + bot）一本账**，与群无关。

    私聊、A 群、B 群加到的功德都进这一行，所以同一个人在哪儿的余额都一样。
    群内排行另由 ``FunMerit`` 记录（只在群聊里累加）。
    """

    __table_args__ = {"extend_existing": True}

    nickname: str = Field(default="", title="昵称快照")
    merit: int = Field(default=0, title="功德余额")
    earned: int = Field(default=0, title="累计获得功德（只增不减，解锁钓点看它）")
    today_merit: int = Field(default=0, title="今日功德")
    today_date: str = Field(default="", title="今日日期")
    knocks: int = Field(default=0, title="敲击次数")
    incense: int = Field(default=0, title="上香次数")
    incense_value: int = Field(default=0, title="香火值（按香档累计，里程碑给奖）")
    incense_date: str = Field(default="", title="上次补免费香烛的日期")
    knock_today: int = Field(default=0, title="今日敲木鱼所得功德")
    knock_date: str = Field(default="", title="敲木鱼计数日期")


class FunPointWallet(BaseModel, table=True):
    """积分余额：同样按人一本账，与群无关。"""

    __table_args__ = {"extend_existing": True}

    nickname: str = Field(default="", title="昵称快照")
    score: int = Field(default=0, title="可用积分")
    earned: int = Field(default=0, title="累计获得")
    spent: int = Field(default=0, title="累计消耗")
    last_at: int = Field(default=0, title="最后变动时间戳")


class FunMerit(BaseModel, table=True):
    """群内功德累计（一行 = 某人在某群的功德），只用于本群排行。

    真正的余额在 ``FunMeritWallet``：私聊和各个群共用同一份，
    所以同一个人的功德在哪儿看都一样。
    """

    __table_args__ = {"extend_existing": True}

    group_id: str = Field(default="", title="群号")
    nickname: str = Field(default="", title="昵称快照")
    merit: int = Field(default=0, title="本群累计功德")
    today_merit: int = Field(default=0, title="今日功德")
    today_date: str = Field(default="", title="今日日期")
    knocks: int = Field(default=0, title="敲击次数")
    incense: int = Field(default=0, title="上香次数")
    knock_today: int = Field(default=0, title="今日敲木鱼所得功德")
    knock_date: str = Field(default="", title="敲木鱼计数日期")

    # ---------------- 钱包（按人，跨群共用） ----------------

    @classmethod
    async def _wallet(
        cls,
        session: AsyncSession,
        user_id: str,
        bot_id: str,
        create: bool = False,
    ) -> Optional["FunMeritWallet"]:
        """取（或建）这个人的功德余额；``group_id`` 不参与。"""
        stmt = (
            select(FunMeritWallet)
            .where(FunMeritWallet.user_id == user_id)
            .where(FunMeritWallet.bot_id == bot_id)
            .order_by(asc(col(FunMeritWallet.id)))
            .limit(1)
        )
        row = (await session.execute(stmt)).scalars().first()
        if row is not None or not create:
            return row

        # 老数据播种：把历史各群的功德/敲击合计成一份余额
        agg = (
            select(
                func.coalesce(func.sum(cls.merit), 0),
                func.coalesce(func.sum(cls.knocks), 0),
                func.coalesce(func.sum(cls.incense), 0),
                func.max(cls.nickname),
            )
            .where(cls.user_id == user_id)
            .where(cls.bot_id == bot_id)
        )
        merit, knocks, incense, nickname = (await session.execute(agg)).one()
        row = FunMeritWallet(
            user_id=user_id,
            bot_id=bot_id,
            merit=int(merit or 0),
            # 老账本没记过「累计获得」，用当前余额当它（解锁进度不会回退）
            earned=int(merit or 0),
            knocks=int(knocks or 0),
            incense=int(incense or 0),
            nickname=str(nickname or ""),
        )
        session.add(row)
        return row

    @classmethod
    @with_session
    async def ensure_member(
        cls,
        session: AsyncSession,
        user_id: str,
        bot_id: str,
        group_id: str,
        nickname: str = "",
    ) -> None:
        """在群里出现过就登记一行（功德可以是 0）。

        本群榜的「名额」来自这张表：只要在这个群触发过命令就算本群的人，
        数值仍取全局余额。撞唯一索引即忽略，并发/重复调用都安全。
        """
        if not group_id:
            return
        exists = (
            await session.execute(
                select(cls.user_id)
                .where(cls.user_id == user_id)
                .where(cls.bot_id == bot_id)
                .where(cls.group_id == group_id)
                .limit(1)
            )
        ).first()
        if exists is not None:
            return
        session.add(cls(user_id=user_id, bot_id=bot_id, group_id=group_id, nickname=nickname))
        try:
            await session.flush()
        except IntegrityError:
            # 并发登记撞唯一索引 uq_funmerit_member：已有人登记过，忽略
            await session.rollback()

    @classmethod
    async def _bump_group(
        cls,
        session: AsyncSession,
        user_id: str,
        bot_id: str,
        group_id: str,
        amount: int,
        knock_delta: int = 0,
        incense_delta: int = 0,
        nickname: str = "",
    ) -> Optional["FunMerit"]:
        """更新本群累计（只有群聊才记账，私聊不写）。"""
        if not group_id:
            return None
        stmt = (
            select(cls)
            .where(cls.user_id == user_id)
            .where(cls.bot_id == bot_id)
            .where(cls.group_id == group_id)
        )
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
    async def get_merit(
        cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str = ""
    ) -> Optional["FunMeritWallet"]:
        """功德余额（按人）；``group_id`` 保留只为兼容旧调用。"""
        return await cls._wallet(session, user_id, bot_id, create=False)

    @classmethod
    @with_session
    async def add_merit(
        cls,
        session: AsyncSession,
        user_id: str,
        bot_id: str,
        group_id: str,
        amount: int,
        today_key: str,
        knock_delta: int = 0,
        incense_delta: int = 0,
        nickname: str = "",
    ) -> "FunMeritWallet":
        """加/扣功德：改钱包（跨群共用），同时在群聊里累加本群额度。

        传负数就是扣；扣到 0 为止，不会出现负功德。

        ``today_merit`` / ``earned`` 只统计**进账**：上香、买鱼饵、买钥匙这类
        消耗不会把「今日功德」冲成负数，也不会倒扣累计获得（否则解锁钓点会回退）。
        """
        row = await cls._wallet(session, user_id, bot_id, create=True)
        if row is None:  # pragma: no cover - create=True 不会返回 None
            raise RuntimeError("功德钱包创建失败")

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

        await cls._bump_group(
            session, user_id, bot_id, group_id, amount, knock_delta, incense_delta, nickname
        )
        return row

    @classmethod
    @with_session
    async def spend_merit(
        cls,
        session: AsyncSession,
        user_id: str,
        bot_id: str,
        group_id: str,
        price: int,
    ) -> int:
        """原子扣功德，返回实扣额（余额不足返回 0，一分不扣）。

        「查余额 + 扣款」必须是同一条条件 UPDATE：分成两步时并发购买
        都能通过余额检查，而 add_merit 扣到 0 为止，等于付一份钱拿两份货。
        """
        if price <= 0:
            return 0
        result = await session.execute(
            update(FunMeritWallet)
            .where(FunMeritWallet.user_id == user_id)
            .where(FunMeritWallet.bot_id == bot_id)
            .where(FunMeritWallet.merit >= price)
            .values(merit=FunMeritWallet.merit - price)
        )
        if not result.rowcount:
            return 0
        await cls._bump_group(session, user_id, bot_id, group_id, -price)
        return price

    @classmethod
    @with_session
    async def refund_merit(
        cls,
        session: AsyncSession,
        user_id: str,
        bot_id: str,
        group_id: str,
        amount: int,
    ) -> None:
        """退还刚扣的功德：只回余额，**不算进账**（不刷 earned/今日功德）。"""
        if amount <= 0:
            return
        row = await cls._wallet(session, user_id, bot_id, create=True)
        if row is None:  # pragma: no cover
            return
        row.merit += amount
        await cls._bump_group(session, user_id, bot_id, group_id, amount)

    @classmethod
    @with_session
    async def add_knock_merit(
        cls,
        session: AsyncSession,
        user_id: str,
        bot_id: str,
        group_id: str,
        amount: int,
        today_key: str,
        cap: int,
        nickname: str = "",
    ) -> tuple["FunMeritWallet", int]:
        """敲木鱼加功德，受**每日敲击上限**约束。

        返回 ``(钱包行, 实际到账功德)``；``cap <= 0`` 表示不限。
        上限只约束「敲木鱼」这一种来源，钓鱼/开箱的功德不受影响。
        """
        row = await cls._wallet(session, user_id, bot_id, create=True)
        if row is None:  # pragma: no cover
            raise RuntimeError("功德钱包创建失败")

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

        await cls._bump_group(
            session, user_id, bot_id, group_id, gain, 1, 0, nickname
        )
        return row, gain

    @classmethod
    @with_session
    async def burn_incense(
        cls,
        session: AsyncSession,
        user_id: str,
        bot_id: str,
        group_id: str,
        value: int,
        nickname: str = "",
    ) -> Tuple["FunMeritWallet", int]:
        """记一次上香：次数 +1、香火值 +``value``；返回 (钱包行, **加值前**的香火值)。

        香本身在 ``FunItem`` 里扣（商店买的），这里只写账。
        里程碑判定必须用本方法返回的 before 值：调用方另开读会话取 before
        再烧香，并发两炷香会读到同一个 before，同一档奖励发两次。
        """
        row = await cls._wallet(session, user_id, bot_id, create=True)
        if row is None:  # pragma: no cover
            raise RuntimeError("功德钱包创建失败")
        before = max(0, row.incense_value)
        row.incense = max(0, row.incense) + 1
        row.incense_value = before + max(0, value)
        if nickname:
            row.nickname = nickname
        await cls._bump_group(session, user_id, bot_id, group_id, 0, 0, 1, nickname)
        return row, before

    @classmethod
    @with_session
    async def claim_free_incense(
        cls,
        session: AsyncSession,
        user_id: str,
        bot_id: str,
        group_id: str,
        today_key: str,
        count: int = 1,
        item: str = "",
    ) -> int:
        """领今天的免费香烛：返回该发几支（今天已领过就是 0）。

        传 ``item`` 时香烛在**同一写事务**里进背包：先标记日期再另行
        FunItem.add 的话，第二步失败就白白损失当天的免费香。
        """
        if count <= 0:
            return 0
        row = await cls._wallet(session, user_id, bot_id, create=True)
        if row is None:  # pragma: no cover
            return 0
        if row.incense_date == today_key:
            return 0
        row.incense_date = today_key
        if item:
            await FunItem.add(user_id, bot_id, group_id, item, count)
        return count

    # ---------------- 排行 ----------------

    @classmethod
    @with_read_session
    async def top_members(
        cls, session: AsyncSession, bot_id: str, group_id: str, limit: int = 10
    ) -> List["FunMeritWallet"]:
        """本群功德榜。

        **名额**来自本群（在这个群触发过的人），**数值**用全局余额 ——
        同一个人的功德在哪看都一样。
        """
        member_ids = (
            select(cls.user_id)
            .where(cls.bot_id == bot_id)
            .where(cls.group_id == group_id)
        )
        stmt = (
            select(FunMeritWallet)
            .where(FunMeritWallet.bot_id == bot_id)
            .where(col(FunMeritWallet.user_id).in_(member_ids))
            .where(FunMeritWallet.merit > 0)
            .order_by(desc(col(FunMeritWallet.merit)), asc(col(FunMeritWallet.user_id)))
            .limit(limit)
        )
        result = await session.execute(stmt)
        return list(result.scalars().all())

    @classmethod
    @with_read_session
    async def top_global(
        cls, session: AsyncSession, bot_id: str, limit: int = 10
    ) -> List[Tuple[str, str, int]]:
        """全服功德榜：直接取余额，返回 ``[(user_id, nickname, 功德)]``。"""
        stmt = (
            select(
                FunMeritWallet.user_id,
                FunMeritWallet.nickname,
                FunMeritWallet.merit,
            )
            .where(FunMeritWallet.bot_id == bot_id)
            .where(FunMeritWallet.merit > 0)
            .order_by(desc(col(FunMeritWallet.merit)), asc(col(FunMeritWallet.user_id)))
            .limit(limit)
        )
        result = await session.execute(stmt)
        return [(row[0], row[1] or "", int(row[2] or 0)) for row in result.all()]

    @classmethod
    @with_read_session
    async def group_total_of(
        cls, session: AsyncSession, bot_id: str, group_id: str
    ) -> int:
        """整群本群累计功德合计：SUM 下推 SQL，不物化整行、不受行数截断。"""
        stmt = (
            select(func.coalesce(func.sum(cls.merit), 0))
            .where(cls.bot_id == bot_id)
            .where(cls.group_id == group_id)
        )
        return int((await session.execute(stmt)).scalar() or 0)

    @classmethod
    @with_read_session
    async def count_rows(cls, session: AsyncSession) -> int:
        """有功德余额的人数（按人，不再按群）。"""
        stmt = select(func.count()).select_from(FunMeritWallet)
        return int((await session.execute(stmt)).scalar() or 0)

    @classmethod
    @with_read_session
    async def rank_of(
        cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str
    ) -> int:
        """本群功德名次；没有记录返回 0。"""
        if not group_id:
            return 0
        member_ids = (
            select(cls.user_id)
            .where(cls.bot_id == bot_id)
            .where(cls.group_id == group_id)
        )
        exists_stmt = (
            select(cls.user_id)
            .where(cls.user_id == user_id)
            .where(cls.bot_id == bot_id)
            .where(cls.group_id == group_id)
        )
        if (await session.execute(exists_stmt)).scalar_one_or_none() is None:
            return 0

        my_merit = await cls.total_of(user_id, bot_id)
        higher = (
            select(func.count())
            .select_from(FunMeritWallet)
            .where(FunMeritWallet.bot_id == bot_id)
            .where(col(FunMeritWallet.user_id).in_(member_ids))
            .where(FunMeritWallet.merit > my_merit)
        )
        return int((await session.execute(higher)).scalar() or 0) + 1

    @classmethod
    @with_read_session
    async def group_merit_of(
        cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str
    ) -> int:
        """本群功德（群榜用）。"""
        if not group_id:
            return 0
        stmt = (
            select(cls.merit)
            .where(cls.user_id == user_id)
            .where(cls.bot_id == bot_id)
            .where(cls.group_id == group_id)
        )
        return int((await session.execute(stmt)).scalar() or 0)

    @classmethod
    @with_read_session
    async def total_of(cls, session: AsyncSession, user_id: str, bot_id: str) -> int:
        """全服功德合计：直接读余额。"""
        stmt = (
            select(FunMeritWallet.merit)
            .where(FunMeritWallet.user_id == user_id)
            .where(FunMeritWallet.bot_id == bot_id)
        )
        return int((await session.execute(stmt)).scalar() or 0)

    @classmethod
    @with_read_session
    async def progress_of(cls, session: AsyncSession, user_id: str, bot_id: str) -> int:
        """解锁进度 = **累计获得功德**（只增不减）。

        钓点解锁看这个，不看可花余额：上香 / 买鱼饵 / 买钥匙把钱花掉之后，
        已经解锁的钓点不会突然上锁（DESIGN.md 7.2）。
        老数据没有 ``earned`` 时回落到余额，保证不会比余额还低。
        """
        stmt = (
            select(FunMeritWallet.earned, FunMeritWallet.merit)
            .where(FunMeritWallet.user_id == user_id)
            .where(FunMeritWallet.bot_id == bot_id)
        )
        row = (await session.execute(stmt)).first()
        if row is None:
            return 0
        return max(int(row[0] or 0), int(row[1] or 0))

    @classmethod
    @with_read_session
    async def rank_global_of(
        cls, session: AsyncSession, user_id: str, bot_id: str
    ) -> int:
        """全服功德名次；没有记录返回 0。"""
        my_total = await cls.total_of(user_id, bot_id)
        if my_total <= 0:
            return 0

        higher = (
            select(func.count())
            .select_from(FunMeritWallet)
            .where(FunMeritWallet.bot_id == bot_id)
            .where(FunMeritWallet.merit > my_total)
        )
        return int((await session.execute(higher)).scalar() or 0) + 1


class FunFishRecord(BaseModel, table=True):
    """钓鱼图鉴：每条鱼一行，按「群 + 人」隔离。"""

    __table_args__ = {"extend_existing": True}

    group_id: str = Field(default="", title="群号")
    fish_id: str = Field(default="", title="鱼种 ID")
    count: int = Field(default=0, title="钓到次数")
    sold: int = Field(default=0, title="已出售数量")

    @classmethod
    @with_read_session
    async def count_rows(cls, session: AsyncSession) -> int:
        """图鉴收录行数（每人每鱼种一行），状态卡用。"""
        stmt = select(func.count()).select_from(cls)
        return int((await session.execute(stmt)).scalar() or 0)

    @classmethod
    @with_read_session
    async def total_catches(cls, session: AsyncSession) -> int:
        """累计钓获次数（count 求和）。"""
        stmt = select(func.coalesce(func.sum(cls.count), 0))
        return int((await session.execute(stmt)).scalar() or 0)

    @classmethod
    @with_read_session
    async def get_dex(
        cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str
    ) -> List["FunFishRecord"]:
        stmt = (
            select(cls)
            .where(cls.user_id == user_id)
            .where(cls.bot_id == bot_id)
        )
        result = await session.execute(stmt)
        return list(result.scalars().all())

    @classmethod
    @with_session
    async def add_catch(
        cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, fish_id: str
    ) -> "FunFishRecord":
        """记录一次钓获，返回更新后的行（count 已累加）。"""
        stmt = (
            select(cls)
            .where(cls.user_id == user_id)
            .where(cls.bot_id == bot_id)
            .where(cls.fish_id == fish_id)
        )
        result = await session.execute(stmt)
        row = result.scalar_one_or_none()

        if row is None:
            row = cls(
                user_id=user_id, bot_id=bot_id, group_id="", fish_id=fish_id, count=1
            )
            session.add(row)
        else:
            row.count += 1
        return row


    @classmethod
    @with_read_session
    async def warehouse(
        cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str
    ) -> Dict[str, int]:
        """可出售数量：``{fish_id: 存量}``（钓到次数 - 已卖出）。"""
        stmt = (
            select(cls)
            .where(cls.user_id == user_id)
            .where(cls.bot_id == bot_id)
        )
        rows = (await session.execute(stmt)).scalars().all()
        return {row.fish_id: row.count - row.sold for row in rows if row.count - row.sold > 0}

    @classmethod
    @with_session
    async def sell(
        cls,
        session: AsyncSession,
        user_id: str,
        bot_id: str,
        group_id: str,
        fish_id: str,
        amount: int,
    ) -> tuple[int, bool]:
        """卖出若干条，返回 (实际卖出, 是否成功)。"""
        if amount <= 0:
            return 0, False
        stmt = (
            select(cls)
            .where(cls.user_id == user_id)
            .where(cls.bot_id == bot_id)
            .where(cls.fish_id == fish_id)
        )
        row = (await session.execute(stmt)).scalar_one_or_none()
        if row is None:
            return 0, False

        stock = row.count - row.sold
        if stock <= 0:
            return 0, False

        sold = min(stock, amount)
        row.sold += sold
        return sold, True


class FunFishStat(BaseModel, table=True):
    """钓鱼统计：今日竿数 / 累计竿数 / 当前水域 / 稀有券。"""

    __table_args__ = {"extend_existing": True}

    group_id: str = Field(default="", title="群号")
    today_casts: int = Field(default=0, title="今日竿数")
    today_date: str = Field(default="", title="今日日期")
    total_casts: int = Field(default=0, title="累计竿数")
    water: str = Field(default="pond", title="当前钓点")
    tickets: int = Field(default=0, title="稀有抛竿券")
    bait: int = Field(default=0, title="鱼饵数量")
    bait_date: str = Field(default="", title="鱼饵发放日期")

    @classmethod
    @with_session
    async def get_or_create(
        cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str
    ) -> "FunFishStat":
        stmt = (
            select(cls)
            .where(cls.user_id == user_id)
            .where(cls.bot_id == bot_id)
        )
        result = await session.execute(stmt)
        row = result.scalar_one_or_none()

        if row is None:
            # 背包/统计按人一份，不再按群拆
            row = cls(user_id=user_id, bot_id=bot_id, group_id="")
            session.add(row)
        return row

    @classmethod
    @with_session
    async def ensure_daily_bait(
        cls,
        session: AsyncSession,
        user_id: str,
        bot_id: str,
        group_id: str,
        today_key: str,
        daily: int,
    ) -> "FunFishStat":
        """每天补满鱼饵：跨天补到当天配额，**保留昨天花钱买的剩余**（不累积免费额度）。"""
        row = await cls.get_or_create(user_id, bot_id, group_id)
        if row.bait_date != today_key:
            row.bait_date = today_key
            row.bait = max(row.bait, max(0, daily))
        return row

    @classmethod
    @with_session
    async def consume_bait(
        cls,
        session: AsyncSession,
        user_id: str,
        bot_id: str,
        group_id: str,
        today_key: str,
        daily: int,
    ) -> tuple["FunFishStat", bool]:
        """用掉一个鱼饵；返回 (行, 是否成功)。跨天先补满再扣。"""
        row = await cls.ensure_daily_bait(
            user_id, bot_id, group_id, today_key, daily
        )
        if row.bait <= 0:
            return row, False
        row.bait -= 1
        return row, True

    @classmethod
    @with_session
    async def add_bait(
        cls,
        session: AsyncSession,
        user_id: str,
        bot_id: str,
        group_id: str,
        count: int,
        today_key: str,
        daily: int,
    ) -> "FunFishStat":
        """买鱼饵：先补当天配额，再加。"""
        row = await cls.ensure_daily_bait(
            user_id, bot_id, group_id, today_key, daily
        )
        row.bait = max(0, row.bait + count)
        return row

    @classmethod
    @with_session
    async def consume_cast(
        cls,
        session: AsyncSession,
        user_id: str,
        bot_id: str,
        group_id: str,
        today_key: str,
    ) -> "FunFishStat":
        """消耗一竿：返回自增后的行，调用方据此判断是否用了券。"""
        row = await cls.get_or_create(user_id, bot_id, group_id)
        if row.today_date != today_key:
            row.today_date = today_key
            row.today_casts = 0
        row.today_casts += 1
        row.total_casts += 1
        return row

    @classmethod
    @with_session
    async def set_water(
        cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, water: str
    ) -> "FunFishStat":
        """切换钓点。"""
        row = await cls.get_or_create(user_id, bot_id, group_id)
        row.water = water
        return row

    @classmethod
    @with_session
    async def add_tickets(
        cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, count: int
    ) -> "FunFishStat":
        """增减稀有抛竿券（负数表示消耗）。"""
        row = await cls.get_or_create(user_id, bot_id, group_id)
        row.tickets = max(0, row.tickets + count)
        return row


class FunItem(BaseModel, table=True):
    """通用背包：钥匙 / 稀有券都按「等级 + 数量」存在这里。

    用一张表而不是给 FunKeybox 加一堆列，等级以后再扩也不用改表结构。
    物品 id 形如 ``key_wood`` / ``ticket_gold``。
    """

    __table_args__ = {"extend_existing": True}

    group_id: str = Field(default="", title="群号")
    item: str = Field(default="", title="物品 id")
    count: int = Field(default=0, title="数量")

    @classmethod
    @with_session
    async def add(
        cls,
        session: AsyncSession,
        user_id: str,
        bot_id: str,
        group_id: str,
        item: str,
        delta: int,
    ) -> int:
        """增减物品，返回新数量（不会低于 0）。"""
        stmt = (
            select(cls)
            .where(cls.user_id == user_id)
            .where(cls.bot_id == bot_id)
            .where(cls.item == item)
        )
        row = (await session.execute(stmt)).scalar_one_or_none()
        if row is None:
            row = cls(user_id=user_id, bot_id=bot_id, group_id="", item=item, count=0)
            session.add(row)
        row.count = max(0, row.count + delta)
        return row.count

    @classmethod
    @with_session
    async def claim_once(
        cls,
        session: AsyncSession,
        user_id: str,
        bot_id: str,
        group_id: str,
        item: str,
    ) -> bool:
        """一次性标记（成就徽记等）：第一次返回 True 并记 1，之后永远 False。

        检查与写入在同一写事务里完成，并发结算只有一路能拿到 True。
        """
        stmt = (
            select(cls)
            .where(cls.user_id == user_id)
            .where(cls.bot_id == bot_id)
            .where(cls.item == item)
        )
        row = (await session.execute(stmt)).scalars().first()
        if row is not None:
            if row.count > 0:
                return False
            row.count = 1
            return True
        session.add(cls(user_id=user_id, bot_id=bot_id, group_id="", item=item, count=1))
        try:
            await session.flush()
        except IntegrityError:
            await session.rollback()
            return False
        return True

    @classmethod
    @with_session
    async def spend(
        cls,
        session: AsyncSession,
        user_id: str,
        bot_id: str,
        group_id: str,
        item: str,
        amount: int,
    ) -> tuple[int, bool]:
        """扣物品；返回 (剩余, 是否成功)。不够就不扣。"""
        stmt = (
            select(cls)
            .where(cls.user_id == user_id)
            .where(cls.bot_id == bot_id)
            .where(cls.item == item)
        )
        row = (await session.execute(stmt)).scalar_one_or_none()
        if row is None or row.count < amount:
            return (row.count if row is not None else 0), False
        row.count -= amount
        return row.count, True

    @classmethod
    @with_read_session
    async def get_count(
        cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, item: str
    ) -> int:
        stmt = (
            select(cls)
            .where(cls.user_id == user_id)
            .where(cls.bot_id == bot_id)
            .where(cls.item == item)
        )
        row = (await session.execute(stmt)).scalar_one_or_none()
        return row.count if row is not None else 0

    @classmethod
    @with_read_session
    async def list_of(
        cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str
    ) -> Dict[str, int]:
        stmt = (
            select(cls)
            .where(cls.user_id == user_id)
            .where(cls.bot_id == bot_id)
        )
        rows = (await session.execute(stmt)).scalars().all()
        return {row.item: row.count for row in rows if row.count > 0}


@site.register_admin
class FunItemAdmin(GsAdminModel):
    pk_name = "id"
    page_schema = PageSchema(label="FunUID 背包", icon="fa fa-suitcase")  # type: ignore
    model = FunItem


class FunKeybox(BaseModel, table=True):
    """钥匙：跨日累计碎片数 + 存着的钥匙数 + 累计开箱。"""

    __table_args__ = {"extend_existing": True}

    group_id: str = Field(default="", title="群号")
    pieces: int = Field(default=0, title="累计碎片")
    pieces_date: str = Field(default="", title="今日碎片日期")
    last_drop: str = Field(default="", title="上次掉落日期")
    keys: int = Field(default=0, title="持有钥匙")
    opens: int = Field(default=0, title="累计开箱")

    @classmethod
    @with_session
    async def get_or_create(
        cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str
    ) -> "FunKeybox":
        stmt = (
            select(cls)
            .where(cls.user_id == user_id)
            .where(cls.bot_id == bot_id)
        )
        result = await session.execute(stmt)
        row = result.scalar_one_or_none()

        if row is None:
            # 背包/统计按人一份，不再按群拆
            row = cls(user_id=user_id, bot_id=bot_id, group_id="")
            session.add(row)
        return row

    @classmethod
    @with_session
    async def add_fragment(
        cls,
        session: AsyncSession,
        user_id: str,
        bot_id: str,
        group_id: str,
        today_key: str,
        need: int,
        key_item: str = "",
    ) -> tuple["FunKeybox", bool, bool]:
        """每天最多掉一片；返回 (行, 是否掉落, 是否合成钥匙)。

        **钥匙只存在 ``FunItem`` 里**（``key_wood`` 等，按等级分开）。
        传 ``key_item`` 时合成成功的钥匙在**同一写事务**里进背包：
        先清碎片再另行 FunItem.add 的话，第二步失败碎片就白丢了。
        """
        row = await cls.get_or_create(user_id, bot_id, group_id)
        # 幂等检查必须在写事务内：同时敲木鱼/抛竿时也只能领一片。
        if row.last_drop == today_key:
            return row, False, False

        if row.pieces_date != today_key:
            row.pieces_date = today_key

        row.pieces += 1
        row.last_drop = today_key

        if row.pieces >= max(1, need):
            row.pieces = 0
            if key_item:
                await FunItem.add(user_id, bot_id, group_id, key_item, 1)
            return row, True, True
        return row, True, False

    @classmethod
    @with_session
    async def use_key(
        cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str
    ) -> tuple["FunKeybox", bool]:
        """（历史接口）消耗一把钥匙开箱。

        生产路径不用它：钥匙存在 ``FunItem``（按等级分开），开箱走
        ``hub.open_box`` → ``FunItem.spend``。这里只操作 ``keys`` 这个遗留计数。
        """
        row = await cls.get_or_create(user_id, bot_id, group_id)
        if row.keys <= 0:
            return row, False
        row.keys -= 1
        row.opens += 1
        return row, True

    @classmethod
    @with_session
    async def add_open(
        cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str
    ) -> "FunKeybox":
        """开箱计数 +1（钥匙本身在 FunItem 里扣）。"""
        row = await cls.get_or_create(user_id, bot_id, group_id)
        row.opens += 1
        return row

    @classmethod
    @with_session
    async def add_pieces(
        cls,
        session: AsyncSession,
        user_id: str,
        bot_id: str,
        group_id: str,
        count: int,
        need: int = 3,
    ) -> tuple["FunKeybox", int]:
        """宝箱额外给的碎片：不受「每天一片」限制。

        返回 ``(行, 这次就地合成了几把木头钥匙)``。合出来的钥匙要由调用方写进
        ``FunItem`` —— 本表的 ``keys`` 只是历史遗留计数，不再当钱用。
        """
        row = await cls.get_or_create(user_id, bot_id, group_id)
        row.pieces += max(0, count)
        per_key = max(1, need)
        merged = 0
        while row.pieces >= per_key:
            row.pieces -= per_key
            merged += 1
        return row, merged

    @classmethod
    @with_session
    async def add_keys(
        cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, count: int
    ) -> "FunKeybox":
        """买/奖励钥匙（不消耗、不计数开箱）。"""
        row = await cls.get_or_create(user_id, bot_id, group_id)
        row.keys = max(0, row.keys + count)
        return row

    @classmethod
    @with_session
    async def open_rewards(
        cls,
        session: AsyncSession,
        user_id: str,
        bot_id: str,
        group_id: str,
        merit_amount: int,
        today_key: str,
        ticket_count: int,
        nickname: str = "",
        need: int = 3,
        pieces: int = 0,
        keys: int = 0,
        points: int = 0,
    ) -> tuple["FunKeybox", Optional["FunMeritWallet"], Optional["FunFishStat"], bool]:
        """（历史接口）原子消费钥匙并发放宝箱奖励。

        生产路径走 ``hub.open_box``：那时钥匙已经按等级存在 ``FunItem``，
        这里操作的 ``keys`` 只是遗留计数。保留是为了老脚本/管理口沿用。
        奖励可以是：功德 / 稀有抛竿券 / 碎片 / 钥匙 / 积分。
        """
        box = await cls.get_or_create(user_id, bot_id, group_id)
        if box.keys <= 0:
            return box, None, None, False

        box.keys -= 1
        box.opens += 1

        merit = await FunMerit.add_merit(
            user_id, bot_id, group_id, merit_amount, today_key, nickname=nickname
        )
        stat = await FunFishStat.add_tickets(user_id, bot_id, group_id, ticket_count)

        # 碎片进账，够了就自动合钥匙（不受「每天一片」的限制）
        if pieces > 0:
            box.pieces += pieces
        if keys > 0:
            box.keys += keys
        per_key = max(1, need)
        while box.pieces >= per_key:
            box.pieces -= per_key
            box.keys += 1

        if points > 0:
            await FunPoint.add_points(
                user_id, bot_id, group_id, points, nickname
            )

        return box, merit, stat, True


class FunSuperpower(BaseModel, table=True):
    """今日超能力：每天一条题目记录。

    与原版 ``today-superpower-plugin`` 一致：**一天一条**，
    数据维度只有「日期」，不区分群 —— 原版就是全机器人共享一道题。
    """

    __table_args__ = {"extend_existing": True}

    day: str = Field(default="", title="日期")
    will: str = Field(default="", title="超能力")
    but: str = Field(default="", title="代价")

    @classmethod
    @with_read_session
    async def get_day(
        cls, session: AsyncSession, bot_id: str, day: str
    ) -> Optional["FunSuperpower"]:
        stmt = select(cls).where(cls.bot_id == bot_id).where(cls.day == day)
        result = await session.execute(stmt)
        return result.scalar_one_or_none()

    @classmethod
    @with_session
    async def put_day(
        cls, session: AsyncSession, bot_id: str, day: str, will: str, but: str
    ) -> "FunSuperpower":
        """写入/覆盖某天的题（对应原版 ``db.set(today, data)``）。

        **必须用当前写会话查询**：``get_day`` 走的是只读会话，拿到的对象
        不属于本事务，改它不会落库。
        """
        stmt = select(cls).where(cls.bot_id == bot_id).where(cls.day == day)
        row = (await session.execute(stmt)).scalar_one_or_none()
        if row is None:
            row = cls(bot_id=bot_id, user_id="global", day=day, will=will, but=but)
            session.add(row)
        else:
            row.will = will
            row.but = but
        return row


class FunSuperpowerVote(BaseModel, table=True):
    """超能力投票：每人每天一条，改主意就更新这条。

    对应原版记录里的 ``user: {userId: 'press'|'notPress'}``；
    ``press`` / ``notPress`` 两个计数由本表推导，避免原版手工 +1/-1 时的漂移。
    """

    __table_args__ = {"extend_existing": True}

    # 老库（早期版本建的表）里 group_id 是 NOT NULL 且没有默认值，
    # 模型必须带上这个字段，否则 INSERT 会撞 IntegrityError。
    group_id: str = Field(default="", title="群号")
    day: str = Field(default="", title="日期")
    choice: str = Field(default="", title="press / notPress")

    @classmethod
    @with_read_session
    async def get_choice(
        cls, session: AsyncSession, bot_id: str, day: str, user_id: str
    ) -> Optional[str]:
        stmt = (
            select(cls)
            .where(cls.bot_id == bot_id)
            .where(cls.day == day)
            .where(cls.user_id == user_id)
        )
        result = await session.execute(stmt)
        row = result.scalar_one_or_none()
        return row.choice if row is not None else None

    @classmethod
    @with_session
    async def set_choice(
        cls, session: AsyncSession, bot_id: str, day: str, user_id: str, choice: str
    ) -> None:
        stmt = (
            select(cls)
            .where(cls.bot_id == bot_id)
            .where(cls.day == day)
            .where(cls.user_id == user_id)
        )
        result = await session.execute(stmt)
        row = result.scalar_one_or_none()

        if row is None:
            row = cls(bot_id=bot_id, user_id=user_id, day=day, choice=choice)
            session.add(row)
        else:
            row.choice = choice

    @classmethod
    @with_read_session
    async def choices_of(
        cls, session: AsyncSession, bot_id: str, day: str
    ) -> Dict[str, str]:
        """当天所有人（含指定人）的 ``user_id -> choice`` 映射。"""
        stmt = select(cls).where(cls.bot_id == bot_id).where(cls.day == day)
        result = await session.execute(stmt)
        return {row.user_id: row.choice for row in result.scalars().all()}

    @classmethod
    @with_read_session
    async def tally(cls, session: AsyncSession, bot_id: str, day: str) -> tuple[int, int]:
        """返回 (按下数, 不按数)，等价于原版的 ``press`` / ``notPress`` 字段。"""
        stmt = select(cls).where(cls.bot_id == bot_id).where(cls.day == day)
        result = await session.execute(stmt)
        rows = list(result.scalars().all())
        press = sum(1 for row in rows if row.choice == "press")
        not_press = sum(1 for row in rows if row.choice == "notPress")
        return press, not_press


class FunSuperpowerComment(BaseModel, table=True):
    """超能力评论 + 审核状态。

    对应原版 ``review: [{id, userId, avatar, message, status, like, dislike, createdAt}]``：
    - ``seq`` 是当天的显示编号，从 1 开始（原版 ``review.length + 1``）
    - ``likes`` / ``dislikes`` 存逗号分隔的用户 ID，等价于原版 ``like: {userId: true}``
    """

    __table_args__ = {"extend_existing": True}

    day: str = Field(default="", title="日期")
    seq: int = Field(default=0, title="当天编号")
    avatar: str = Field(default="", title="头像 URL")
    message: str = Field(default="", title="内容")
    status: str = Field(default="pending", title="pending/approved/rejected")
    likes: str = Field(default="", title="点赞用户，逗号分隔")
    dislikes: str = Field(default="", title="点踩用户，逗号分隔")
    created_at: int = Field(default=0, title="创建时间戳")

    @classmethod
    @with_read_session
    async def list_all(
        cls, session: AsyncSession, bot_id: str, day: str
    ) -> List["FunSuperpowerComment"]:
        stmt = (
            select(cls)
            .where(cls.bot_id == bot_id)
            .where(cls.day == day)
            .order_by(asc(col(cls.seq)))
        )
        result = await session.execute(stmt)
        return list(result.scalars().all())

    @classmethod
    async def _by_status(
        cls, session: AsyncSession, bot_id: str, day: str, status: str
    ) -> List["FunSuperpowerComment"]:
        """在**调用方给的会话**里按状态查（写方法用它）。"""
        stmt = (
            select(cls)
            .where(cls.bot_id == bot_id)
            .where(cls.day == day)
            .where(cls.status == status)
            .order_by(asc(col(cls.seq)))
        )
        result = await session.execute(stmt)
        return list(result.scalars().all())

    @classmethod
    @with_read_session
    async def list_by_status(
        cls, session: AsyncSession, bot_id: str, day: str, status: str
    ) -> List["FunSuperpowerComment"]:
        stmt = (
            select(cls)
            .where(cls.bot_id == bot_id)
            .where(cls.day == day)
            .where(cls.status == status)
            .order_by(asc(col(cls.seq)))
        )
        result = await session.execute(stmt)
        return list(result.scalars().all())

    @classmethod
    @with_session
    async def add_comment(
        cls,
        session: AsyncSession,
        bot_id: str,
        day: str,
        user_id: str,
        avatar: str,
        message: str,
        status: str,
        now_ts: int,
    ) -> "FunSuperpowerComment":
        """新增评论，``seq`` 取当天最大值 + 1（对应原版 ``review.length + 1``）。

        用 ``MAX(seq)`` 让库算，别把当天全部评论读进内存。
        """
        max_seq = (
            await session.execute(
                select(func.coalesce(func.max(cls.seq), 0))
                .where(cls.bot_id == bot_id)
                .where(cls.day == day)
            )
        ).scalar()
        next_seq = int(max_seq or 0) + 1

        row = cls(
            bot_id=bot_id,
            user_id=user_id,
            day=day,
            seq=next_seq,
            avatar=avatar,
            message=message,
            status=status,
            created_at=now_ts,
        )
        session.add(row)
        return row

    @classmethod
    async def _by_seq(
        cls, session: AsyncSession, bot_id: str, day: str, seq: int
    ) -> Optional["FunSuperpowerComment"]:
        """在**调用方给的会话**里按 seq 查（写方法必须用它，不能用只读会话）。"""
        stmt = (
            select(cls)
            .where(cls.bot_id == bot_id)
            .where(cls.day == day)
            .where(cls.seq == seq)
        )
        result = await session.execute(stmt)
        return result.scalar_one_or_none()

    @classmethod
    @with_read_session
    async def get_by_seq(
        cls, session: AsyncSession, bot_id: str, day: str, seq: int
    ) -> Optional["FunSuperpowerComment"]:
        return await cls._by_seq(session, bot_id, day, seq)

    @classmethod
    @with_session
    async def review_comment(
        cls, session: AsyncSession, bot_id: str, day: str, seq: int, status: str
    ) -> Optional["FunSuperpowerComment"]:
        """审核：语义与原版 ``setStatus`` 一致。

        - 找不到 → ``None``
        - 已审核且目标状态不同 → **原样返回**（调用方据此提示「已审核」）
        - 否则写入并返回
        """
        row = await cls._by_seq(session, bot_id, day, seq)
        if row is None:
            return None
        if row.status != "pending" and row.status != status:
            return row

        # 直接用 UPDATE：不依赖对象是否挂在当前会话上，写完再回读一遍校验
        await session.execute(
            update(cls)
            .where(cls.bot_id == bot_id)
            .where(cls.day == day)
            .where(cls.seq == seq)
            .values(status=status)
        )
        await session.flush()
        return await cls._by_seq(session, bot_id, day, seq)

    @classmethod
    @with_session
    async def pass_all(cls, session: AsyncSession, bot_id: str, day: str) -> int:
        """一键通过当天所有待审，返回处理条数（对应原版 ``passAll``）。"""
        pending = await cls._by_status(session, bot_id, day, "pending")
        if not pending:
            return 0
        await session.execute(
            update(cls)
            .where(cls.bot_id == bot_id)
            .where(cls.day == day)
            .where(cls.status == "pending")
            .values(status="approved")
        )
        await session.flush()
        return len(pending)

    @classmethod
    @with_session
    async def toggle_like(
        cls, session: AsyncSession, bot_id: str, day: str, seq: int, user_id: str, kind: str
    ) -> tuple[bool, Optional["FunSuperpowerComment"]]:
        """点赞 / 点踩。

        对应原版 ``addLike``：**同一人重复点同一项返回 False**（不取消）。
        """
        row = await cls._by_seq(session, bot_id, day, seq)
        if row is None:
            return False, None

        raw = row.likes if kind == "like" else row.dislikes
        users = [item for item in raw.split(",") if item]
        if user_id in users:
            return False, row

        users.append(user_id)
        joined = ",".join(users)
        if kind == "like":
            row.likes = joined
        else:
            row.dislikes = joined
        return True, row


def like_count(row: FunSuperpowerComment) -> int:
    """点赞数（原版 ``Object.keys(like).length``）。"""
    return len([item for item in row.likes.split(",") if item])


def dislike_count(row: FunSuperpowerComment) -> int:
    """点踩数。"""
    return len([item for item in row.dislikes.split(",") if item])


class FunXieyinScore(BaseModel, table=True):
    """谐音梗战绩（字段对齐 xyg-plugin 的 ``scores`` 表）。

    xyg 用一张全局表记 ``correct_count`` / ``rob_count`` / ``robbed_count`` /
    ``fail_count``；这里保留 ``group_id``（一行 = 某人在某群），
    排行榜与「我的战绩」按用户汇总，语义与它一致。
    """

    __table_args__ = {"extend_existing": True}

    group_id: str = Field(default="", title="群号")
    nickname: str = Field(default="", title="昵称快照")
    score: int = Field(default=0, title="答对次数")
    solved: int = Field(default=0, title="抢答成功次数（与答对同步）")
    robbed: int = Field(default=0, title="被抢答次数")
    failed: int = Field(default=0, title="答错次数")

    @classmethod
    async def _get_or_create(
        cls,
        session: AsyncSession,
        user_id: str,
        bot_id: str,
        group_id: str,
        nickname: str = "",
    ) -> "FunXieyinScore":
        stmt = (
            select(cls)
            .where(cls.user_id == user_id)
            .where(cls.bot_id == bot_id)
            .where(cls.group_id == group_id)
        )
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
    async def add_correct(
        cls,
        session: AsyncSession,
        user_id: str,
        bot_id: str,
        group_id: str,
        nickname: str = "",
    ) -> "FunXieyinScore":
        """抢答成功：答对 +1、抢答成功 +1（xyg 里 correct_count 与 rob_count 同步加）。"""
        row = await cls._get_or_create(session, user_id, bot_id, group_id, nickname)
        row.score += 1
        row.solved += 1
        return row

    @classmethod
    @with_session
    async def add_stat(
        cls,
        session: AsyncSession,
        user_id: str,
        bot_id: str,
        group_id: str,
        field: str,
        nickname: str = "",
    ) -> "FunXieyinScore":
        """加一项统计：``robbed``（被抢答）或 ``failed``（答错）。"""
        row = await cls._get_or_create(session, user_id, bot_id, group_id, nickname)
        if field == "robbed":
            row.robbed += 1
        elif field == "failed":
            row.failed += 1
        return row

    @classmethod
    @with_read_session
    async def get_score(
        cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str
    ) -> Optional["FunXieyinScore"]:
        stmt = (
            select(cls)
            .where(cls.user_id == user_id)
            .where(cls.bot_id == bot_id)
            .where(cls.group_id == group_id)
        )
        result = await session.execute(stmt)
        return result.scalar_one_or_none()

    @classmethod
    @with_read_session
    async def stats_of(
        cls, session: AsyncSession, user_id: str, bot_id: str
    ) -> Tuple[int, int, int, int]:
        """某人跨群的合计战绩：``(答对, 抢答成功, 被抢答, 答错)``。"""
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id)
        result = await session.execute(stmt)
        rows = list(result.scalars().all())
        return (
            sum(row.score for row in rows),
            sum(row.solved for row in rows),
            sum(row.robbed for row in rows),
            sum(row.failed for row in rows),
        )

    @classmethod
    @with_read_session
    async def top(
        cls, session: AsyncSession, bot_id: str, limit: int = 10
    ) -> List[Tuple[str, str, int, int]]:
        """全局排行（跨群汇总）：``[(user_id, nickname, 答对, 抢答成功)]``。"""
        # 跨群按人汇总交给 SQL，不再整表读进内存
        totals = (
            select(
                cls.user_id,
                func.sum(cls.score).label("score"),
                func.sum(cls.solved).label("solved"),
                func.max(cls.nickname).label("nickname"),
            )
            .where(cls.bot_id == bot_id)
            .where(cls.score > 0)
            .group_by(cls.user_id)
            .subquery()
        )
        stmt = (
            select(totals.c.user_id, totals.c.nickname, totals.c.score, totals.c.solved)
            .order_by(desc(totals.c.score), asc(totals.c.user_id))
            .limit(limit)
        )
        result = await session.execute(stmt)
        return [
            (row[0], row[1] or "", int(row[2] or 0), int(row[3] or 0))
            for row in result.all()
        ]


    @classmethod
    @with_read_session
    async def top_group(
        cls, session: AsyncSession, bot_id: str, group_id: str, limit: int = 10
    ) -> List["FunXieyinScore"]:
        """本群排行：按答对数降序。"""
        stmt = (
            select(cls)
            .where(cls.bot_id == bot_id)
            .where(cls.group_id == group_id)
            .where(cls.score > 0)
            .order_by(desc(col(cls.score)), asc(col(cls.user_id)))
            .limit(limit)
        )
        result = await session.execute(stmt)
        return list(result.scalars().all())


    @classmethod
    @with_read_session
    async def rank_of(
        cls, session: AsyncSession, user_id: str, bot_id: str
    ) -> int:
        """全服名次（跨群汇总答对数）；没上榜返回 0。"""
        my_total = sum(
            row.score
            for row in (
                await session.execute(
                    select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id)
                )
            ).scalars().all()
        )
        if my_total <= 0:
            return 0
        totals = (
            select(cls.user_id, func.sum(cls.score).label("total"))
            .where(cls.bot_id == bot_id)
            .group_by(cls.user_id)
            .subquery()
        )
        higher = select(func.count()).select_from(totals).where(totals.c.total > my_total)
        return int((await session.execute(higher)).scalar() or 0) + 1

    @classmethod
    @with_read_session
    async def rank_group_of(
        cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str
    ) -> int:
        """本群名次；本群没记录返回 0。"""
        if not group_id:
            return 0
        stmt = (
            select(cls)
            .where(cls.user_id == user_id)
            .where(cls.bot_id == bot_id)
            .where(cls.group_id == group_id)
        )
        row = (await session.execute(stmt)).scalar_one_or_none()
        if row is None or row.score <= 0:
            return 0
        higher = (
            select(func.count())
            .select_from(cls)
            .where(cls.bot_id == bot_id)
            .where(cls.group_id == group_id)
            .where(cls.score > row.score)
        )
        return int((await session.execute(higher)).scalar() or 0) + 1


class FunPigDaily(BaseModel, table=True):
    """今日小猪：每人每天一只，抽出来就不再变（原版 rollpig 的 daily roll）。"""

    __table_args__ = {"extend_existing": True}

    group_id: str = Field(default="", title="群号")
    date: str = Field(default="", title="日期 YYYY-MM-DD")
    pig_id: str = Field(default="", title="小猪 ID")
    is_new: bool = Field(default=False, title="是否首次收藏")
    copies_after: int = Field(default=0, title="抽完后的累计次数")
    growth: int = Field(default=0, title="本次成长 EX 等级")
    makeup: bool = Field(default=False, title="是否补签")

    @classmethod
    @with_read_session
    async def get_daily(
        cls, session: AsyncSession, user_id: str, bot_id: str, date: str
    ) -> Optional["FunPigDaily"]:
        stmt = (
            select(cls)
            .where(cls.user_id == user_id)
            .where(cls.bot_id == bot_id)
            .where(cls.date == date)
            .order_by(asc(col(cls.id)))
        )
        result = await session.execute(stmt)
        return result.scalars().first()

    @classmethod
    @with_session
    async def create_daily(
        cls,
        session: AsyncSession,
        user_id: str,
        bot_id: str,
        date: str,
        pig_id: str,
        group_id: str = "",
        is_new: bool = False,
        copies_after: int = 1,
        growth: int = 0,
        makeup: bool = False,
    ) -> Tuple["FunPigDaily", bool]:
        """原子占位当日记录：返回 (行, 是否本次新建)。

        **调用方必须先拿到 created=True 再发收藏/积分**，否则并发两条
        「今日小猪」会双发奖励。唯一索引 uq_funpigdaily_day 兜底。
        """
        stmt = (
            select(cls)
            .where(cls.user_id == user_id)
            .where(cls.bot_id == bot_id)
            .where(cls.date == date)
            .order_by(asc(col(cls.id)))
        )
        result = await session.execute(stmt)
        row = result.scalars().first()
        if row is not None:
            return row, False

        row = cls(
            user_id=user_id,
            bot_id=bot_id,
            date=date,
            pig_id=pig_id,
            group_id=group_id,
            is_new=is_new,
            copies_after=copies_after,
            growth=growth,
            makeup=makeup,
        )
        session.add(row)
        try:
            await session.flush()
        except IntegrityError:
            await session.rollback()
            existing = (await session.execute(stmt)).scalars().first()
            if existing is not None:
                return existing, False
            raise
        return row, True

    @classmethod
    @with_session
    async def update_daily(
        cls,
        session: AsyncSession,
        user_id: str,
        bot_id: str,
        date: str,
        is_new: bool,
        copies_after: int,
        growth: int,
    ) -> None:
        """占位成功后回填收藏结果（抽猪流程：先占位 → 加收藏 → 回填）。"""
        stmt = (
            select(cls)
            .where(cls.user_id == user_id)
            .where(cls.bot_id == bot_id)
            .where(cls.date == date)
            .order_by(asc(col(cls.id)))
        )
        row = (await session.execute(stmt)).scalars().first()
        if row is not None:
            row.is_new = is_new
            row.copies_after = copies_after
            row.growth = growth

    @classmethod
    @with_read_session
    async def list_recent(
        cls, session: AsyncSession, user_id: str, bot_id: str, limit: int = 7
    ) -> List["FunPigDaily"]:
        """最近几次抽取（新的在前），用于昨日回顾与连续重复统计。"""
        stmt = (
            select(cls)
            .where(cls.user_id == user_id)
            .where(cls.bot_id == bot_id)
            .order_by(desc(cls.date))
            .limit(limit)
        )
        result = await session.execute(stmt)
        return list(result.scalars().all())

    @classmethod
    @with_read_session
    async def list_group_date(
        cls, session: AsyncSession, bot_id: str, group_id: str, date: str
    ) -> List["FunPigDaily"]:
        """某群某天所有抽猪记录（用于群排行与活跃人数）。"""
        stmt = (
            select(cls)
            .where(cls.bot_id == bot_id)
            .where(cls.group_id == group_id)
            .where(cls.date == date)
        )
        result = await session.execute(stmt)
        return list(result.scalars().all())


class FunPigCollection(BaseModel, table=True):
    """猪圈图鉴：一只猪一行。

    ``copies`` 是真实抽到次数，``growth_bonus`` 是「烤猪加餐」额外加的成长；
    两者分开存，本命猪才能按真实次数排，EX 等级则按 ``copies - 1 + bonus`` 算
    （与原版 ``expert_level_from_copies`` 一致，上限 5）。
    """

    __table_args__ = {"extend_existing": True}

    pig_id: str = Field(default="", title="小猪 ID")
    copies: int = Field(default=0, title="抽到次数")
    growth_bonus: int = Field(default=0, title="加餐成长")
    first_date: str = Field(default="", title="首次获得日期")

    @classmethod
    @with_read_session
    async def get_one(
        cls, session: AsyncSession, user_id: str, bot_id: str, pig_id: str
    ) -> Optional["FunPigCollection"]:
        stmt = (
            select(cls)
            .where(cls.user_id == user_id)
            .where(cls.bot_id == bot_id)
            .where(cls.pig_id == pig_id)
        )
        result = await session.execute(stmt)
        return result.scalar_one_or_none()

    @classmethod
    @with_read_session
    async def list_all(
        cls, session: AsyncSession, user_id: str, bot_id: str
    ) -> List["FunPigCollection"]:
        stmt = (
            select(cls)
            .where(cls.user_id == user_id)
            .where(cls.bot_id == bot_id)
            .order_by(desc(col(cls.copies)), asc(col(cls.pig_id)))
        )
        result = await session.execute(stmt)
        return list(result.scalars().all())

    @classmethod
    @with_session
    async def add_copy(
        cls,
        session: AsyncSession,
        user_id: str,
        bot_id: str,
        pig_id: str,
        date: str,
    ) -> "FunPigCollection":
        """抽到一只：次数 +1；第一次收藏时记下日期。"""
        stmt = (
            select(cls)
            .where(cls.user_id == user_id)
            .where(cls.bot_id == bot_id)
            .where(cls.pig_id == pig_id)
        )
        result = await session.execute(stmt)
        row = result.scalar_one_or_none()

        if row is None:
            row = cls(
                user_id=user_id,
                bot_id=bot_id,
                pig_id=pig_id,
                copies=1,
                growth_bonus=0,
                first_date=date,
            )
            session.add(row)
        else:
            row.copies += 1
        return row

    @classmethod
    @with_session
    async def add_growth(
        cls, session: AsyncSession, user_id: str, bot_id: str, pig_id: str
    ) -> Optional["FunPigCollection"]:
        """烤猪加餐：成长 +1（不增加 copies）。未收藏则返回 None。"""
        stmt = (
            select(cls)
            .where(cls.user_id == user_id)
            .where(cls.bot_id == bot_id)
            .where(cls.pig_id == pig_id)
        )
        result = await session.execute(stmt)
        row = result.scalar_one_or_none()
        if row is None:
            return None
        row.growth_bonus += 1
        return row


class FunPigRoast(BaseModel, table=True):
    """烤猪 / 烤群友流水：既是排行榜依据，也是「昨日被烤次数」的来源。"""

    __table_args__ = {"extend_existing": True}

    group_id: str = Field(default="", title="群号")
    target_id: str = Field(default="", title="目标用户 ID（自己烤自己是自己）")
    target_name: str = Field(default="", title="目标昵称快照")
    date: str = Field(default="", title="日期 YYYY-MM-DD")
    result: str = Field(default="", title="结果 success/escape/backfire")
    kind: str = Field(default="", title="类型 self/other/urgent")
    created_at: int = Field(default=0, title="时间戳（秒）")

    @classmethod
    @with_session
    async def add_roast(
        cls,
        session: AsyncSession,
        user_id: str,
        bot_id: str,
        group_id: str,
        target_id: str,
        target_name: str,
        date: str,
        result: str,
        kind: str,
        created_at: int,
    ) -> "FunPigRoast":
        row = cls(
            user_id=user_id,
            bot_id=bot_id,
            group_id=group_id,
            target_id=target_id,
            target_name=target_name,
            date=date,
            result=result,
            kind=kind,
            created_at=created_at,
        )
        session.add(row)
        return row

    @classmethod
    @with_session
    async def claim_urgent_roast(
        cls,
        session: AsyncSession,
        user_id: str,
        bot_id: str,
        group_id: str,
        target_id: str,
        target_name: str,
        date: str,
        created_at: int,
    ) -> bool:
        """原子占住「今天加急一次」：查历史与写流水同一写事务，连点/并发只有一路成功。"""
        exists = (
            await session.execute(
                select(cls.id)
                .where(cls.user_id == user_id)
                .where(cls.bot_id == bot_id)
                .where(cls.date == date)
                .where(cls.kind == "urgent")
                .limit(1)
            )
        ).first()
        if exists is not None:
            return False
        session.add(
            cls(
                user_id=user_id,
                bot_id=bot_id,
                group_id=group_id,
                target_id=target_id,
                target_name=target_name,
                date=date,
                result="success",
                kind="urgent",
                created_at=created_at,
            )
        )
        return True

    @classmethod
    @with_session
    async def add_roast_feed(
        cls,
        session: AsyncSession,
        user_id: str,
        bot_id: str,
        group_id: str,
        target_id: str,
        target_name: str,
        date: str,
        result: str,
        created_at: int,
        feed_pig_id: str,
    ) -> Tuple["FunPigRoast", Optional["FunPigCollection"]]:
        """记一次烤群友流水；若这是**今日首次成功**，同事务给自家猪加餐 +1。

        「是否首次」在写事务里对着已落库的流水判（排除本条），
        并发两竿不会都判成首次而 double 加餐。返回 (流水, 加餐后的收藏或 None)。
        """
        row = cls(
            user_id=user_id,
            bot_id=bot_id,
            group_id=group_id,
            target_id=target_id,
            target_name=target_name,
            date=date,
            result=result,
            kind="other",
            created_at=created_at,
        )
        session.add(row)
        await session.flush()
        if result != "success":
            return row, None
        prior = (
            await session.execute(
                select(cls.id)
                .where(cls.user_id == user_id)
                .where(cls.bot_id == bot_id)
                .where(cls.date == date)
                .where(cls.kind == "other")
                .where(cls.result == "success")
                .where(cls.id != row.id)
                .limit(1)
            )
        ).first()
        if prior is not None:
            return row, None
        collection = (
            await session.execute(
                select(FunPigCollection)
                .where(FunPigCollection.user_id == user_id)
                .where(FunPigCollection.bot_id == bot_id)
                .where(FunPigCollection.pig_id == feed_pig_id)
            )
        ).scalars().first()
        if collection is not None:
            collection.growth_bonus += 1
        return row, collection

    @classmethod
    @with_session
    async def claim_self_roast(
        cls,
        session: AsyncSession,
        user_id: str,
        bot_id: str,
        group_id: str,
        pig_id: str,
        pig_name: str,
        date: str,
        created_at: int,
    ) -> Tuple[bool, Optional["FunPigCollection"]]:
        """原子占住「今天烤自己一次」：已烤过返回 (False, None)。

        占位成功时同一写事务里记流水 + 收藏成长 +1，
        避免「查历史 → 加成长 → 记流水」三步之间被并发重复加餐。
        """
        exists = (
            await session.execute(
                select(cls.id)
                .where(cls.user_id == user_id)
                .where(cls.bot_id == bot_id)
                .where(cls.date == date)
                .where(cls.kind == "self")
                .limit(1)
            )
        ).first()
        if exists is not None:
            return False, None
        session.add(
            cls(
                user_id=user_id,
                bot_id=bot_id,
                group_id=group_id,
                target_id=user_id,
                target_name=pig_name,
                date=date,
                result="success",
                kind="self",
                created_at=created_at,
            )
        )
        collection = (
            await session.execute(
                select(FunPigCollection)
                .where(FunPigCollection.user_id == user_id)
                .where(FunPigCollection.bot_id == bot_id)
                .where(FunPigCollection.pig_id == pig_id)
            )
        ).scalars().first()
        if collection is not None:
            collection.growth_bonus += 1
        return True, collection

    @classmethod
    @with_read_session
    async def list_by_date(
        cls, session: AsyncSession, bot_id: str, group_id: str, date: str
    ) -> List["FunPigRoast"]:
        stmt = (
            select(cls)
            .where(cls.bot_id == bot_id)
            .where(cls.group_id == group_id)
            .where(cls.date == date)
            .order_by(desc(col(cls.id)))
            .limit(500)
        )
        result = await session.execute(stmt)
        return list(result.scalars().all())

    @classmethod
    @with_read_session
    async def list_user_date(
        cls, session: AsyncSession, user_id: str, bot_id: str, date: str
    ) -> List["FunPigRoast"]:
        """某人某天参与的烤猪流水（含出手与被烤）。"""
        stmt = (
            select(cls)
            .where(cls.user_id == user_id)
            .where(cls.bot_id == bot_id)
            .where(cls.date == date)
            .order_by(desc(col(cls.id)))
            .limit(50)
        )
        result = await session.execute(stmt)
        return list(result.scalars().all())


class FunPigCharge(BaseModel, table=True):
    """烤群友配额：默认 2 次，每 8 小时自然恢复 1 次。

    ``updated_at`` 是「上次结算时间」的 Unix 秒；读取时按经过时间补算，
    这样既不需要定时任务，也不会因为重启丢进度。
    """

    __table_args__ = {"extend_existing": True}

    charges: int = Field(default=0, title="剩余次数")
    updated_at: int = Field(default=0, title="上次结算时间戳")

    @classmethod
    @with_read_session
    async def get_charge(
        cls, session: AsyncSession, user_id: str, bot_id: str
    ) -> Optional["FunPigCharge"]:
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id)
        result = await session.execute(stmt)
        return result.scalar_one_or_none()

    @classmethod
    @with_session
    async def save_charge(
        cls,
        session: AsyncSession,
        user_id: str,
        bot_id: str,
        charges: int,
        updated_at: int,
    ) -> "FunPigCharge":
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
    async def consume_charge(
        cls,
        session: AsyncSession,
        user_id: str,
        bot_id: str,
        now: int,
        cap: int,
        recover: int,
    ) -> Tuple["FunPigCharge", bool]:
        """原子「补算恢复 + 扣一次配额」：返回 (行, 是否扣成功)。

        读事务算恢复、写事务存绝对值的两步做法，并发两烤会互相覆盖，
        一份配额烤两次。恢复与扣减必须在同一写事务里完成。
        """
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id)
        row = (await session.execute(stmt)).scalars().first()
        if row is None:
            row = cls(user_id=user_id, bot_id=bot_id, charges=cap, updated_at=now)
            session.add(row)
        else:
            gained = max(0, (now - row.updated_at) // max(1, recover))
            if gained > 0:
                row.charges = min(cap, row.charges + int(gained))
                row.updated_at = (
                    now if row.charges >= cap else row.updated_at + int(gained) * recover
                )
        if row.charges <= 0:
            return row, False
        row.charges -= 1
        return row, True


class FunSchulteRecord(BaseModel, table=True):
    """舒尔特方格成绩（一行 = 一次完成）。

    原版（elaina-plugins-schulte）把成绩写进插件目录的 ``data/ShuErTe.db``，
    排行取「每人最快一次」；这里一行一次，最快成绩与排行都由查询算出来。
    """

    __table_args__ = {"extend_existing": True}

    group_id: str = Field(default="", title="群号")
    nickname: str = Field(default="", title="昵称快照")
    duration_ms: int = Field(default=0, title="用时（毫秒）")
    created_at: int = Field(default=0, title="完成时间戳（秒）")

    @classmethod
    @with_session
    async def add_record(
        cls,
        session: AsyncSession,
        user_id: str,
        bot_id: str,
        group_id: str,
        nickname: str,
        duration_ms: int,
        created_at: int,
    ) -> "FunSchulteRecord":
        row = cls(
            user_id=user_id,
            bot_id=bot_id,
            group_id=group_id,
            nickname=nickname,
            duration_ms=duration_ms,
            created_at=created_at,
        )
        session.add(row)
        return row

    @classmethod
    @with_read_session
    async def best_of(
        cls, session: AsyncSession, user_id: str, bot_id: str
    ) -> Optional["FunSchulteRecord"]:
        """个人最快一次（跨群）。"""
        stmt = (
            select(cls)
            .where(cls.user_id == user_id)
            .where(cls.bot_id == bot_id)
            .where(cls.duration_ms > 0)
            .order_by(asc(col(cls.duration_ms)))
            .limit(1)
        )
        result = await session.execute(stmt)
        return result.scalar_one_or_none()

    @classmethod
    @with_read_session
    async def top(
        cls, session: AsyncSession, bot_id: str, limit: int = 10
    ) -> List["FunSchulteRecord"]:
        """全服排行：每人取最快一次，按用时升序。

        用 ``GROUP BY user_id + MIN(duration_ms)`` 在库里算，
        不再把整表读进 Python 去重（记录多时会很慢）。
        """
        best = (
            select(
                cls.user_id,
                func.min(cls.duration_ms).label("best"),
                func.max(cls.nickname).label("nickname"),
            )
            .where(cls.bot_id == bot_id)
            .where(cls.duration_ms > 0)
            .group_by(cls.user_id)
            .subquery()
        )
        stmt = (
            select(best.c.user_id, best.c.nickname, best.c.best)
            .order_by(asc(best.c.best), asc(best.c.user_id))
            .limit(limit)
        )
        result = await session.execute(stmt)
        return [
            cls(
                user_id=row[0],
                bot_id=bot_id,
                nickname=row[1] or "",
                duration_ms=int(row[2]),
            )
            for row in result.all()
        ]

    @classmethod
    @with_read_session
    async def top_group(
        cls, session: AsyncSession, bot_id: str, group_id: str, limit: int = 10
    ) -> List["FunSchulteRecord"]:
        """本群排行：每人取本群最快一次，按用时升序（SQL 聚合）。"""
        best = (
            select(
                cls.user_id,
                func.min(cls.duration_ms).label("best"),
                func.max(cls.nickname).label("nickname"),
            )
            .where(cls.bot_id == bot_id)
            .where(cls.group_id == group_id)
            .where(cls.duration_ms > 0)
            .group_by(cls.user_id)
            .subquery()
        )
        stmt = (
            select(best.c.user_id, best.c.nickname, best.c.best)
            .order_by(asc(best.c.best), asc(best.c.user_id))
            .limit(limit)
        )
        result = await session.execute(stmt)
        return [
            cls(
                user_id=row[0],
                bot_id=bot_id,
                group_id=group_id,
                nickname=row[1] or "",
                duration_ms=int(row[2]),
            )
            for row in result.all()
        ]

    @classmethod
    @with_read_session
    async def group_best_of(
        cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str
    ) -> Optional["FunSchulteRecord"]:
        """本群最快的一次（群榜的「你的排名」用）。"""
        if not group_id:
            return None
        stmt = (
            select(cls)
            .where(cls.user_id == user_id)
            .where(cls.bot_id == bot_id)
            .where(cls.group_id == group_id)
            .where(cls.duration_ms > 0)
            .order_by(asc(col(cls.duration_ms)))
            .limit(1)
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    @classmethod
    @with_read_session
    async def count_of(
        cls, session: AsyncSession, user_id: str, bot_id: str
    ) -> int:
        """完成次数（个人）。"""
        stmt = (
            select(func.count())
            .select_from(cls)
            .where(cls.user_id == user_id)
            .where(cls.bot_id == bot_id)
        )
        return int((await session.execute(stmt)).scalar() or 0)


    @classmethod
    @with_read_session
    async def rank_of(cls, session: AsyncSession, user_id: str, bot_id: str) -> int:
        """全服名次（跨群取最快一次）；没成绩返回 0。SQL 聚合，不整表加载。"""
        best = (
            select(cls.user_id, func.min(cls.duration_ms).label("best"))
            .where(cls.bot_id == bot_id)
            .where(cls.duration_ms > 0)
            .group_by(cls.user_id)
            .subquery()
        )
        mine = (
            await session.execute(select(best.c.best).where(best.c.user_id == user_id))
        ).scalar_one_or_none()
        if mine is None:
            return 0
        higher = select(func.count()).select_from(best).where(best.c.best < mine)
        return int((await session.execute(higher)).scalar() or 0) + 1

    @classmethod
    @with_read_session
    async def rank_group_of(
        cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str
    ) -> int:
        """本群名次；本群没成绩返回 0。"""
        if not group_id:
            return 0
        best = (
            select(cls.user_id, func.min(cls.duration_ms).label("best"))
            .where(cls.bot_id == bot_id)
            .where(cls.group_id == group_id)
            .where(cls.duration_ms > 0)
            .group_by(cls.user_id)
            .subquery()
        )
        mine = (
            await session.execute(select(best.c.best).where(best.c.user_id == user_id))
        ).scalar_one_or_none()
        if mine is None:
            return 0
        higher = select(func.count()).select_from(best).where(best.c.best < mine)
        return int((await session.execute(higher)).scalar() or 0) + 1


class Fun2048Record(BaseModel, table=True):
    """2048 成绩（一行 = 一局结束的分数），排行取每人最高分。"""

    __table_args__ = {"extend_existing": True}

    group_id: str = Field(default="", title="群号")
    nickname: str = Field(default="", title="昵称快照")
    score: int = Field(default=0, title="本局得分")
    created_at: int = Field(default=0, title="时间戳（秒）")

    @classmethod
    @with_session
    async def add_record(
        cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str,
        nickname: str, score: int, created_at: int,
    ) -> "Fun2048Record":
        row = cls(
            user_id=user_id, bot_id=bot_id, group_id=group_id,
            nickname=nickname, score=score, created_at=created_at,
        )
        session.add(row)
        return row

    @classmethod
    @with_read_session
    async def best_of(
        cls, session: AsyncSession, user_id: str, bot_id: str
    ) -> Optional["Fun2048Record"]:
        stmt = (
            select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id)
            .where(cls.score > 0).order_by(desc(col(cls.score))).limit(1)
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    @classmethod
    @with_read_session
    async def top(
        cls, session: AsyncSession, bot_id: str, limit: int = 10
    ) -> List["Fun2048Record"]:
        best = (
            select(cls.user_id, func.max(cls.score).label("best"), func.max(cls.nickname).label("nickname"))
            .where(cls.bot_id == bot_id).where(cls.score > 0).group_by(cls.user_id).subquery()
        )
        stmt = (
            select(best.c.user_id, best.c.nickname, best.c.best)
            .order_by(desc(best.c.best), asc(best.c.user_id)).limit(limit)
        )
        return [
            cls(user_id=r[0], bot_id=bot_id, nickname=r[1] or "", score=int(r[2]))
            for r in (await session.execute(stmt)).all()
        ]

    @classmethod
    @with_read_session
    async def top_group(
        cls, session: AsyncSession, bot_id: str, group_id: str, limit: int = 10
    ) -> List["Fun2048Record"]:
        best = (
            select(cls.user_id, func.max(cls.score).label("best"), func.max(cls.nickname).label("nickname"))
            .where(cls.bot_id == bot_id).where(cls.group_id == group_id)
            .where(cls.score > 0).group_by(cls.user_id).subquery()
        )
        stmt = (
            select(best.c.user_id, best.c.nickname, best.c.best)
            .order_by(desc(best.c.best), asc(best.c.user_id)).limit(limit)
        )
        return [
            cls(user_id=r[0], bot_id=bot_id, group_id=group_id, nickname=r[1] or "", score=int(r[2]))
            for r in (await session.execute(stmt)).all()
        ]

    @classmethod
    @with_read_session
    async def group_best_of(
        cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str
    ) -> Optional["Fun2048Record"]:
        if not group_id:
            return None
        stmt = (
            select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id)
            .where(cls.group_id == group_id).where(cls.score > 0)
            .order_by(desc(col(cls.score))).limit(1)
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    @classmethod
    @with_read_session
    async def count_of(cls, session: AsyncSession, user_id: str, bot_id: str) -> int:
        stmt = (
            select(func.count()).select_from(cls)
            .where(cls.user_id == user_id).where(cls.bot_id == bot_id)
        )
        return int((await session.execute(stmt)).scalar() or 0)

    @classmethod
    @with_read_session
    async def rank_of(cls, session: AsyncSession, user_id: str, bot_id: str) -> int:
        best = (
            select(cls.user_id, func.max(cls.score).label("best"))
            .where(cls.bot_id == bot_id).where(cls.score > 0).group_by(cls.user_id).subquery()
        )
        mine = (
            await session.execute(select(best.c.best).where(best.c.user_id == user_id))
        ).scalar_one_or_none()
        if mine is None:
            return 0
        higher = select(func.count()).select_from(best).where(best.c.best > mine)
        return int((await session.execute(higher)).scalar() or 0) + 1

    @classmethod
    @with_read_session
    async def rank_group_of(
        cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str
    ) -> int:
        if not group_id:
            return 0
        best = (
            select(cls.user_id, func.max(cls.score).label("best"))
            .where(cls.bot_id == bot_id).where(cls.group_id == group_id)
            .where(cls.score > 0).group_by(cls.user_id).subquery()
        )
        mine = (
            await session.execute(select(best.c.best).where(best.c.user_id == user_id))
        ).scalar_one_or_none()
        if mine is None:
            return 0
        higher = select(func.count()).select_from(best).where(best.c.best > mine)
        return int((await session.execute(higher)).scalar() or 0) + 1


class FunMineRecord(BaseModel, table=True):
    """扫雷成绩（一行 = 一次通关），排行取每人最快用时。"""

    __table_args__ = {"extend_existing": True}

    group_id: str = Field(default="", title="群号")
    nickname: str = Field(default="", title="昵称快照")
    duration_ms: int = Field(default=0, title="用时（毫秒）")
    created_at: int = Field(default=0, title="完成时间戳（秒）")

    @classmethod
    @with_session
    async def add_record(
        cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str,
        nickname: str, duration_ms: int, created_at: int,
    ) -> "FunMineRecord":
        row = cls(
            user_id=user_id, bot_id=bot_id, group_id=group_id,
            nickname=nickname, duration_ms=duration_ms, created_at=created_at,
        )
        session.add(row)
        return row

    @classmethod
    @with_read_session
    async def best_of(
        cls, session: AsyncSession, user_id: str, bot_id: str
    ) -> Optional["FunMineRecord"]:
        stmt = (
            select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id)
            .where(cls.duration_ms > 0).order_by(asc(col(cls.duration_ms))).limit(1)
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    @classmethod
    @with_read_session
    async def top(
        cls, session: AsyncSession, bot_id: str, limit: int = 10
    ) -> List["FunMineRecord"]:
        best = (
            select(cls.user_id, func.min(cls.duration_ms).label("best"), func.max(cls.nickname).label("nickname"))
            .where(cls.bot_id == bot_id).where(cls.duration_ms > 0).group_by(cls.user_id).subquery()
        )
        stmt = (
            select(best.c.user_id, best.c.nickname, best.c.best)
            .order_by(asc(best.c.best), asc(best.c.user_id)).limit(limit)
        )
        return [
            cls(user_id=r[0], bot_id=bot_id, nickname=r[1] or "", duration_ms=int(r[2]))
            for r in (await session.execute(stmt)).all()
        ]

    @classmethod
    @with_read_session
    async def top_group(
        cls, session: AsyncSession, bot_id: str, group_id: str, limit: int = 10
    ) -> List["FunMineRecord"]:
        best = (
            select(cls.user_id, func.min(cls.duration_ms).label("best"), func.max(cls.nickname).label("nickname"))
            .where(cls.bot_id == bot_id).where(cls.group_id == group_id)
            .where(cls.duration_ms > 0).group_by(cls.user_id).subquery()
        )
        stmt = (
            select(best.c.user_id, best.c.nickname, best.c.best)
            .order_by(asc(best.c.best), asc(best.c.user_id)).limit(limit)
        )
        return [
            cls(user_id=r[0], bot_id=bot_id, group_id=group_id, nickname=r[1] or "", duration_ms=int(r[2]))
            for r in (await session.execute(stmt)).all()
        ]

    @classmethod
    @with_read_session
    async def group_best_of(
        cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str
    ) -> Optional["FunMineRecord"]:
        if not group_id:
            return None
        stmt = (
            select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id)
            .where(cls.group_id == group_id).where(cls.duration_ms > 0)
            .order_by(asc(col(cls.duration_ms))).limit(1)
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    @classmethod
    @with_read_session
    async def count_of(cls, session: AsyncSession, user_id: str, bot_id: str) -> int:
        stmt = (
            select(func.count()).select_from(cls)
            .where(cls.user_id == user_id).where(cls.bot_id == bot_id)
        )
        return int((await session.execute(stmt)).scalar() or 0)

    @classmethod
    @with_read_session
    async def rank_of(cls, session: AsyncSession, user_id: str, bot_id: str) -> int:
        best = (
            select(cls.user_id, func.min(cls.duration_ms).label("best"))
            .where(cls.bot_id == bot_id).where(cls.duration_ms > 0).group_by(cls.user_id).subquery()
        )
        mine = (
            await session.execute(select(best.c.best).where(best.c.user_id == user_id))
        ).scalar_one_or_none()
        if mine is None:
            return 0
        higher = select(func.count()).select_from(best).where(best.c.best < mine)
        return int((await session.execute(higher)).scalar() or 0) + 1

    @classmethod
    @with_read_session
    async def rank_group_of(
        cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str
    ) -> int:
        if not group_id:
            return 0
        best = (
            select(cls.user_id, func.min(cls.duration_ms).label("best"))
            .where(cls.bot_id == bot_id).where(cls.group_id == group_id)
            .where(cls.duration_ms > 0).group_by(cls.user_id).subquery()
        )
        mine = (
            await session.execute(select(best.c.best).where(best.c.user_id == user_id))
        ).scalar_one_or_none()
        if mine is None:
            return 0
        higher = select(func.count()).select_from(best).where(best.c.best < mine)
        return int((await session.execute(higher)).scalar() or 0) + 1


class Fun24Score(BaseModel, table=True):
    """24点战绩（一行 = 某人在某群），抢答答对计 score，答错计 failed。"""

    __table_args__ = {"extend_existing": True}

    group_id: str = Field(default="", title="群号")
    nickname: str = Field(default="", title="昵称快照")
    score: int = Field(default=0, title="答对次数")
    failed: int = Field(default=0, title="答错次数")

    @classmethod
    async def _get_or_create(
        cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, nickname: str = ""
    ) -> "Fun24Score":
        stmt = (
            select(cls).where(cls.user_id == user_id)
            .where(cls.bot_id == bot_id).where(cls.group_id == group_id)
        )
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
    async def add_correct(
        cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, nickname: str = ""
    ) -> "Fun24Score":
        row = await cls._get_or_create(session, user_id, bot_id, group_id, nickname)
        row.score += 1
        return row

    @classmethod
    @with_session
    async def add_failed(
        cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, nickname: str = ""
    ) -> "Fun24Score":
        row = await cls._get_or_create(session, user_id, bot_id, group_id, nickname)
        row.failed += 1
        return row

    @classmethod
    @with_read_session
    async def get_score(
        cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str
    ) -> Optional["Fun24Score"]:
        stmt = (
            select(cls).where(cls.user_id == user_id)
            .where(cls.bot_id == bot_id).where(cls.group_id == group_id)
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    @classmethod
    @with_read_session
    async def top(
        cls, session: AsyncSession, bot_id: str, limit: int = 10
    ) -> List[Tuple[str, str, int]]:
        totals = (
            select(cls.user_id, func.sum(cls.score).label("score"), func.max(cls.nickname).label("nickname"))
            .where(cls.bot_id == bot_id).where(cls.score > 0).group_by(cls.user_id).subquery()
        )
        stmt = (
            select(totals.c.user_id, totals.c.nickname, totals.c.score)
            .order_by(desc(totals.c.score), asc(totals.c.user_id)).limit(limit)
        )
        return [(r[0], r[1] or "", int(r[2] or 0)) for r in (await session.execute(stmt)).all()]

    @classmethod
    @with_read_session
    async def top_group(
        cls, session: AsyncSession, bot_id: str, group_id: str, limit: int = 10
    ) -> List["Fun24Score"]:
        stmt = (
            select(cls).where(cls.bot_id == bot_id).where(cls.group_id == group_id)
            .where(cls.score > 0).order_by(desc(col(cls.score)), asc(col(cls.user_id))).limit(limit)
        )
        return list((await session.execute(stmt)).scalars().all())

    @classmethod
    @with_read_session
    async def rank_of(cls, session: AsyncSession, user_id: str, bot_id: str) -> int:
        totals = (
            select(cls.user_id, func.sum(cls.score).label("total"))
            .where(cls.bot_id == bot_id).group_by(cls.user_id).subquery()
        )
        mine = (
            await session.execute(select(totals.c.total).where(totals.c.user_id == user_id))
        ).scalar_one_or_none()
        if not mine:
            return 0
        higher = select(func.count()).select_from(totals).where(totals.c.total > mine)
        return int((await session.execute(higher)).scalar() or 0) + 1

    @classmethod
    @with_read_session
    async def rank_group_of(
        cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str
    ) -> int:
        if not group_id:
            return 0
        stmt = (
            select(cls).where(cls.user_id == user_id)
            .where(cls.bot_id == bot_id).where(cls.group_id == group_id)
        )
        row = (await session.execute(stmt)).scalar_one_or_none()
        if row is None or row.score <= 0:
            return 0
        higher = (
            select(func.count()).select_from(cls).where(cls.bot_id == bot_id)
            .where(cls.group_id == group_id).where(cls.score > row.score)
        )
        return int((await session.execute(higher)).scalar() or 0) + 1


class FunIdiomScore(BaseModel, table=True):
    """成语接龙战绩（一行 = 某人在某群），接龙成功计 score。"""

    __table_args__ = {"extend_existing": True}

    group_id: str = Field(default="", title="群号")
    nickname: str = Field(default="", title="昵称快照")
    score: int = Field(default=0, title="接龙成功次数")
    longest: int = Field(default=0, title="参与过的最长链长度")

    @classmethod
    async def _get_or_create(
        cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str, nickname: str = ""
    ) -> "FunIdiomScore":
        stmt = (
            select(cls).where(cls.user_id == user_id)
            .where(cls.bot_id == bot_id).where(cls.group_id == group_id)
        )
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
    async def add_success(
        cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str,
        chain_len: int, nickname: str = "",
    ) -> "FunIdiomScore":
        row = await cls._get_or_create(session, user_id, bot_id, group_id, nickname)
        row.score += 1
        row.longest = max(row.longest, chain_len)
        return row

    @classmethod
    @with_read_session
    async def get_score(
        cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str
    ) -> Optional["FunIdiomScore"]:
        stmt = (
            select(cls).where(cls.user_id == user_id)
            .where(cls.bot_id == bot_id).where(cls.group_id == group_id)
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    @classmethod
    @with_read_session
    async def top(
        cls, session: AsyncSession, bot_id: str, limit: int = 10
    ) -> List[Tuple[str, str, int]]:
        totals = (
            select(cls.user_id, func.sum(cls.score).label("score"), func.max(cls.nickname).label("nickname"))
            .where(cls.bot_id == bot_id).where(cls.score > 0).group_by(cls.user_id).subquery()
        )
        stmt = (
            select(totals.c.user_id, totals.c.nickname, totals.c.score)
            .order_by(desc(totals.c.score), asc(totals.c.user_id)).limit(limit)
        )
        return [(r[0], r[1] or "", int(r[2] or 0)) for r in (await session.execute(stmt)).all()]

    @classmethod
    @with_read_session
    async def top_group(
        cls, session: AsyncSession, bot_id: str, group_id: str, limit: int = 10
    ) -> List["FunIdiomScore"]:
        stmt = (
            select(cls).where(cls.bot_id == bot_id).where(cls.group_id == group_id)
            .where(cls.score > 0).order_by(desc(col(cls.score)), asc(col(cls.user_id))).limit(limit)
        )
        return list((await session.execute(stmt)).scalars().all())

    @classmethod
    @with_read_session
    async def rank_of(cls, session: AsyncSession, user_id: str, bot_id: str) -> int:
        totals = (
            select(cls.user_id, func.sum(cls.score).label("total"))
            .where(cls.bot_id == bot_id).group_by(cls.user_id).subquery()
        )
        mine = (
            await session.execute(select(totals.c.total).where(totals.c.user_id == user_id))
        ).scalar_one_or_none()
        if not mine:
            return 0
        higher = select(func.count()).select_from(totals).where(totals.c.total > mine)
        return int((await session.execute(higher)).scalar() or 0) + 1

    @classmethod
    @with_read_session
    async def rank_group_of(
        cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str
    ) -> int:
        if not group_id:
            return 0
        stmt = (
            select(cls).where(cls.user_id == user_id)
            .where(cls.bot_id == bot_id).where(cls.group_id == group_id)
        )
        row = (await session.execute(stmt)).scalar_one_or_none()
        if row is None or row.score <= 0:
            return 0
        higher = (
            select(func.count()).select_from(cls).where(cls.bot_id == bot_id)
            .where(cls.group_id == group_id).where(cls.score > row.score)
        )
        return int((await session.execute(higher)).scalar() or 0) + 1


class FunPoint(BaseModel, table=True):
    """群内积分累计（一行 = 某人在某群的积分），只用于本群排行。

    余额在 ``FunPointWallet``：私聊和各个群共用同一份。
    """

    __table_args__ = {"extend_existing": True}

    group_id: str = Field(default="", title="群号")
    nickname: str = Field(default="", title="昵称快照")
    score: int = Field(default=0, title="本群累计积分")
    earned: int = Field(default=0, title="累计获得")
    spent: int = Field(default=0, title="累计消耗")
    last_at: int = Field(default=0, title="最后变动时间戳")

    # ---------------- 钱包（按人，跨群共用） ----------------

    @classmethod
    async def _wallet(
        cls,
        session: AsyncSession,
        user_id: str,
        bot_id: str,
        create: bool = False,
    ) -> Optional["FunPointWallet"]:
        stmt = (
            select(FunPointWallet)
            .where(FunPointWallet.user_id == user_id)
            .where(FunPointWallet.bot_id == bot_id)
            .order_by(asc(col(FunPointWallet.id)))
            .limit(1)
        )
        row = (await session.execute(stmt)).scalars().first()
        if row is not None or not create:
            return row

        # 老数据播种：历史各群积分合计成一份余额
        agg = (
            select(
                func.coalesce(func.sum(cls.score), 0),
                func.coalesce(func.sum(cls.earned), 0),
                func.coalesce(func.sum(cls.spent), 0),
                func.coalesce(func.max(cls.last_at), 0),
                func.max(cls.nickname),
            )
            .where(cls.user_id == user_id)
            .where(cls.bot_id == bot_id)
        )
        score, earned, spent, last_at, nickname = (await session.execute(agg)).one()
        row = FunPointWallet(
            user_id=user_id,
            bot_id=bot_id,
            score=int(score or 0),
            earned=int(earned or 0),
            spent=int(spent or 0),
            last_at=int(last_at or 0),
            nickname=str(nickname or ""),
        )
        session.add(row)
        return row

    @classmethod
    @with_session
    async def ensure_member(
        cls,
        session: AsyncSession,
        user_id: str,
        bot_id: str,
        group_id: str,
        nickname: str = "",
    ) -> None:
        """群内出现登记（本群积分榜的名额来源），撞唯一索引即忽略。"""
        if not group_id:
            return
        exists = (
            await session.execute(
                select(cls.user_id)
                .where(cls.user_id == user_id)
                .where(cls.bot_id == bot_id)
                .where(cls.group_id == group_id)
                .limit(1)
            )
        ).first()
        if exists is not None:
            return
        session.add(cls(user_id=user_id, bot_id=bot_id, group_id=group_id, nickname=nickname))
        try:
            await session.flush()
        except IntegrityError:
            await session.rollback()

    @classmethod
    async def _bump_group(
        cls,
        session: AsyncSession,
        user_id: str,
        bot_id: str,
        group_id: str,
        amount: int,
        nickname: str = "",
    ) -> Optional["FunPoint"]:
        if not group_id:
            return None
        stmt = (
            select(cls)
            .where(cls.user_id == user_id)
            .where(cls.bot_id == bot_id)
            .where(cls.group_id == group_id)
        )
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
    async def add_points(
        cls,
        session: AsyncSession,
        user_id: str,
        bot_id: str,
        group_id: str,
        amount: int,
        nickname: str = "",
    ) -> "FunPointWallet":
        """加/扣积分：改钱包（跨群共用），同时在群聊里累加本群额度。"""
        row = await cls._wallet(session, user_id, bot_id, create=True)
        if row is None:  # pragma: no cover
            raise RuntimeError("积分钱包创建失败")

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
    async def spend_points(
        cls,
        session: AsyncSession,
        user_id: str,
        bot_id: str,
        group_id: str,
        amount: int,
    ) -> int:
        """原子扣除积分，返回实际扣除量。"""
        if amount <= 0:
            return 0
        row = await cls._wallet(session, user_id, bot_id, create=True)
        if row is None:  # pragma: no cover
            return 0
        spent = min(row.score, amount)
        if spent:
            row.score -= spent
            row.spent += spent
            row.last_at = int(time.time())
            # 本群额度同步减少，保证群榜合计不超过真实拥有
            if group_id:
                await cls._bump_group(session, user_id, bot_id, group_id, -spent)
        return spent

    @classmethod
    @with_session
    async def refund_points(
        cls,
        session: AsyncSession,
        user_id: str,
        bot_id: str,
        group_id: str,
        amount: int,
    ) -> None:
        """退还刚扣的积分：只回余额、冲减累计消耗，**不算进账**。

        并发兜底退款若走 add_points 会被记进 earned/今日进账，可刷累计与群榜。
        """
        if amount <= 0:
            return
        row = await cls._wallet(session, user_id, bot_id, create=True)
        if row is None:  # pragma: no cover
            return
        row.score += amount
        row.spent = max(0, row.spent - amount)
        row.last_at = int(time.time())
        # 群账本只冲减 spent、回补 score；不能走 _bump_group(+)，那会记进 earned 虚增群累计
        if group_id:
            grow = (
                await session.execute(
                    select(FunPoint)
                    .where(FunPoint.user_id == user_id)
                    .where(FunPoint.bot_id == bot_id)
                    .where(FunPoint.group_id == group_id)
                )
            ).scalar_one_or_none()
            if grow is not None:
                grow.score += amount
                grow.spent = max(0, grow.spent - amount)

    @classmethod
    @with_read_session
    async def get_points(
        cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str = ""
    ) -> Optional["FunPointWallet"]:
        """积分余额（按人）；``group_id`` 保留只为兼容旧调用。"""
        return await cls._wallet(session, user_id, bot_id, create=False)

    # ---------------- 排行 ----------------

    @classmethod
    @with_read_session
    async def top(
        cls, session: AsyncSession, bot_id: str, limit: int = 10
    ) -> List[Tuple[str, str, int]]:
        """全服积分榜：直接取余额。"""
        stmt = (
            select(
                FunPointWallet.user_id,
                FunPointWallet.nickname,
                FunPointWallet.score,
            )
            .where(FunPointWallet.bot_id == bot_id)
            .where(FunPointWallet.score > 0)
            .order_by(desc(col(FunPointWallet.score)), asc(col(FunPointWallet.user_id)))
            .limit(limit)
        )
        result = await session.execute(stmt)
        return [(row[0], row[1] or "", int(row[2] or 0)) for row in result.all()]

    @classmethod
    @with_read_session
    async def top_group(
        cls, session: AsyncSession, bot_id: str, group_id: str, limit: int = 10
    ) -> List["FunPointWallet"]:
        """本群积分榜：名额来自本群，数值用全局余额。"""
        member_ids = (
            select(cls.user_id)
            .where(cls.bot_id == bot_id)
            .where(cls.group_id == group_id)
        )
        stmt = (
            select(FunPointWallet)
            .where(FunPointWallet.bot_id == bot_id)
            .where(col(FunPointWallet.user_id).in_(member_ids))
            .where(FunPointWallet.score > 0)
            .order_by(desc(col(FunPointWallet.score)), asc(col(FunPointWallet.user_id)))
            .limit(limit)
        )
        result = await session.execute(stmt)
        return list(result.scalars().all())

    @classmethod
    @with_read_session
    async def rank_of(
        cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str
    ) -> int:
        """本群积分名次；没有记录返回 0。"""
        if not group_id:
            return 0
        member_ids = (
            select(cls.user_id)
            .where(cls.bot_id == bot_id)
            .where(cls.group_id == group_id)
        )
        exists_stmt = (
            select(cls.user_id)
            .where(cls.user_id == user_id)
            .where(cls.bot_id == bot_id)
            .where(cls.group_id == group_id)
        )
        if (await session.execute(exists_stmt)).scalar_one_or_none() is None:
            return 0

        my_score = await cls.total_of(user_id, bot_id)
        higher = (
            select(func.count())
            .select_from(FunPointWallet)
            .where(FunPointWallet.bot_id == bot_id)
            .where(col(FunPointWallet.user_id).in_(member_ids))
            .where(FunPointWallet.score > my_score)
        )
        return int((await session.execute(higher)).scalar() or 0) + 1

    @classmethod
    @with_read_session
    async def group_score_of(
        cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str
    ) -> int:
        """本群积分（群榜用）。"""
        if not group_id:
            return 0
        stmt = (
            select(cls.score)
            .where(cls.user_id == user_id)
            .where(cls.bot_id == bot_id)
            .where(cls.group_id == group_id)
        )
        return int((await session.execute(stmt)).scalar() or 0)

    @classmethod
    @with_read_session
    async def total_of(cls, session: AsyncSession, user_id: str, bot_id: str) -> int:
        """全服积分合计：直接读余额。"""
        stmt = (
            select(FunPointWallet.score)
            .where(FunPointWallet.user_id == user_id)
            .where(FunPointWallet.bot_id == bot_id)
        )
        return int((await session.execute(stmt)).scalar() or 0)

    @classmethod
    @with_read_session
    async def rank_global_of(
        cls, session: AsyncSession, user_id: str, bot_id: str
    ) -> int:
        """全服积分名次；没有记录返回 0。"""
        my_total = await cls.total_of(user_id, bot_id)
        if my_total <= 0:
            return 0

        higher = (
            select(func.count())
            .select_from(FunPointWallet)
            .where(FunPointWallet.bot_id == bot_id)
            .where(FunPointWallet.score > my_total)
        )
        return int((await session.execute(higher)).scalar() or 0) + 1


class FunShoreScore(BaseModel, table=True):
    """找守岸人积分与战绩（一行 = 一个人）。

    对应参考玩法里的「积分」：成功 +5、失败 -1（不低于 0），
    ``last_at`` 记上次开局时间，用来算 60 秒冷却。
    """

    __table_args__ = {"extend_existing": True}

    nickname: str = Field(default="", title="昵称快照")
    score: int = Field(default=0, title="积分")
    success: int = Field(default=0, title="成功次数")
    failed: int = Field(default=0, title="失败次数")
    best_ms: int = Field(default=0, title="最快成功（毫秒，0=无）")
    last_at: int = Field(default=0, title="上次开局时间戳")

    @classmethod
    @with_read_session
    async def rank_of(cls, session: AsyncSession, user_id: str, bot_id: str) -> int:
        """全服名次：成功次数降序、同次数比最快用时；没记录返回 0。

        用两条 COUNT 算名次，不把整张表读进内存。
        """
        mine = (
            await session.execute(
                select(cls.success, cls.best_ms)
                .where(cls.user_id == user_id)
                .where(cls.bot_id == bot_id)
            )
        ).first()
        if mine is None or int(mine[0] or 0) <= 0:
            return 0

        my_success = int(mine[0])
        my_best = int(mine[1] or 0)
        my_eff = my_best if my_best > 0 else BIG_MS

        higher = (
            select(func.count())
            .select_from(cls)
            .where(cls.bot_id == bot_id)
            .where(cls.success > my_success)
        )
        count = int((await session.execute(higher)).scalar() or 0)

        # 同成功次数：比我更快的才算压在我前面（没有有效用时的排在最后）
        same = (
            select(func.count())
            .select_from(cls)
            .where(cls.bot_id == bot_id)
            .where(cls.success == my_success)
            .where(cls.best_ms > 0)
            .where(cls.best_ms < my_eff)
        )
        count += int((await session.execute(same)).scalar() or 0)
        return count + 1

    @classmethod
    @with_session
    async def settle(
        cls,
        session: AsyncSession,
        user_id: str,
        bot_id: str,
        nickname: str,
        win: bool,
        elapsed_ms: int,
        reward: int,
        penalty: int,
        now: int,
    ) -> "FunShoreScore":
        """结算一次：成功加分并刷新最快，失败扣分（不低于 0）。"""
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
            # 锚点确定性早于点击，elapsed 恒非负；正数即真实测量，直接记最快
            if elapsed_ms > 0 and (row.best_ms <= 0 or elapsed_ms < row.best_ms):
                row.best_ms = elapsed_ms
        else:
            row.failed += 1
            row.score = max(0, row.score - max(0, penalty))

        row.last_at = now
        return row

    @classmethod
    @with_read_session
    async def top_success(
        cls, session: AsyncSession, bot_id: str, limit: int = 10
    ) -> List["FunShoreScore"]:
        """全服成功榜：成功次数降序，同次数比最快用时（没有有效用时的排最后）。

        排序和截断都交给 SQL，库里有多少人都不影响响应时间。
        """
        eff_best = case((cls.best_ms > 0, cls.best_ms), else_=10**9)
        stmt = (
            select(cls)
            .where(cls.bot_id == bot_id)
            .where(cls.success > 0)
            .order_by(
                desc(col(cls.success)),
                asc(eff_best),
                asc(col(cls.user_id)),
            )
            .limit(limit)
        )
        result = await session.execute(stmt)
        return list(result.scalars().all())

    @classmethod
    @with_read_session
    async def top_speed(
        cls, session: AsyncSession, bot_id: str, limit: int = 10
    ) -> List["FunShoreScore"]:
        """全服速度榜：按**最快成功用时**升序（没有有效用时的不上榜）。"""
        stmt = (
            select(cls)
            .where(cls.bot_id == bot_id)
            .where(cls.best_ms > 0)
            .order_by(asc(col(cls.best_ms)), desc(col(cls.success)), asc(col(cls.user_id)))
            .limit(limit)
        )
        result = await session.execute(stmt)
        return list(result.scalars().all())

    @classmethod
    @with_read_session
    async def get_score(
        cls, session: AsyncSession, user_id: str, bot_id: str
    ) -> Optional["FunShoreScore"]:
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id)
        result = await session.execute(stmt)
        return result.scalar_one_or_none()

    @classmethod
    @with_session
    async def clear_cooldown(
        cls, session: AsyncSession, user_id: str, bot_id: str
    ) -> None:
        """静默超时用：把冷却清零，让玩家可以立刻重开一局。"""
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id)
        result = await session.execute(stmt)
        row = result.scalar_one_or_none()
        if row is not None:
            row.last_at = 0

    @classmethod
    @with_session
    async def mark_start(
        cls, session: AsyncSession, user_id: str, bot_id: str, nickname: str, now: int
    ) -> "FunShoreScore":
        """开局只刷新时间戳与昵称（冷却从这一刻算）。"""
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


# ---- WebConsole 注册（管理员可在后台直接看/改）----


class FunUserProfile(BaseModel, table=True):
    """用户档案：缓存头像 URL 与昵称，出图时直接用，不用再去猜/去查。

    榜单图要给 50 个人拉头像，如果每次都靠 ``q1.qlogo.cn`` 猜号，遇到
    openid 这类非 QQ 号就必然失败。这里把适配器上报过的 ``sender.avatar``
    存下来，渲染时优先用它。
    """

    __table_args__ = {"extend_existing": True}

    group_id: str = Field(default="", title="最近出现的群")
    nickname: str = Field(default="", title="昵称快照")
    avatar_url: str = Field(default="", title="头像 URL")
    updated_at: int = Field(default=0, title="更新时间戳")

    @classmethod
    @with_read_session
    async def names_of(
        cls, session: AsyncSession, bot_id: str, user_ids: List[str]
    ) -> Dict[str, str]:
        """批量取昵称（``user_id -> nickname``）。"""
        if not user_ids:
            return {}
        stmt = (
            select(cls)
            .where(cls.bot_id == bot_id)
            .where(col(cls.user_id).in_(list(user_ids)))
        )
        result = await session.execute(stmt)
        return {
            row.user_id: row.nickname
            for row in result.scalars().all()
            if row.nickname
        }

    @classmethod
    @with_session
    async def touch(
        cls,
        session: AsyncSession,
        user_id: str,
        bot_id: str,
        group_id: str = "",
        nickname: str = "",
        avatar_url: str = "",
    ) -> Optional["FunUserProfile"]:
        """记录/刷新一个用户的头像与昵称；没有可写内容时不动库。"""
        if not avatar_url and not nickname:
            return None

        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id)
        row = (await session.execute(stmt)).scalar_one_or_none()

        if row is None:
            row = cls(
                user_id=user_id,
                bot_id=bot_id,
                group_id="",
                nickname=nickname,
                avatar_url=avatar_url,
                updated_at=int(time.time()),
            )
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
    async def avatar_map(
        cls, session: AsyncSession, bot_id: str, user_ids: List[str]
    ) -> Dict[str, str]:
        """批量取头像 URL：``{user_id: url}``（没有的就不在字典里）。"""
        if not user_ids:
            return {}
        stmt = (
            select(cls.user_id, cls.avatar_url)
            .where(cls.bot_id == bot_id)
            .where(col(cls.user_id).in_(list(user_ids)))
            .where(cls.avatar_url != "")
        )
        rows = (await session.execute(stmt)).all()
        return {str(user_id): str(url) for user_id, url in rows}

    @classmethod
    @with_read_session
    async def profile_map(
        cls, session: AsyncSession, bot_id: str, user_ids: List[str]
    ) -> Dict[str, tuple[str, str]]:
        """批量取档案：``{user_id: (avatar_url, nickname)}``。"""
        if not user_ids:
            return {}
        stmt = (
            select(cls.user_id, cls.avatar_url, cls.nickname)
            .where(cls.bot_id == bot_id)
            .where(col(cls.user_id).in_(list(user_ids)))
        )
        rows = (await session.execute(stmt)).all()
        return {
            str(user_id): (str(url or ""), str(nickname or ""))
            for user_id, url, nickname in rows
        }

    @classmethod
    @with_read_session
    async def get_profile(
        cls, session: AsyncSession, user_id: str, bot_id: str
    ) -> Optional["FunUserProfile"]:
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id)
        return (await session.execute(stmt)).scalar_one_or_none()


class FunSignIn(BaseModel, table=True):
    """每日签到：一行 = 一个人（跨群共用一个签到周期）。"""

    __table_args__ = {"extend_existing": True}

    last_date: str = Field(default="", title="上次签到日期")
    streak: int = Field(default=0, title="连续天数")
    best_streak: int = Field(default=0, title="最长连续")
    total_days: int = Field(default=0, title="累计签到天数")

    @classmethod
    @with_session
    async def check_in(
        cls,
        session: AsyncSession,
        user_id: str,
        bot_id: str,
        today: str,
        yesterday: str,
    ) -> tuple["FunSignIn", bool, int]:
        """签到一次，返回 (行, 是否新签到, 连续天数)。

        「没签过今天」的判定与更新在同一条条件 UPDATE 里完成，
        并发两条签到只有一条能拿到 fresh=True（跨数据库后端也成立）。
        """
        where = (cls.user_id == user_id, cls.bot_id == bot_id)
        new_streak = case((cls.last_date == yesterday, cls.streak + 1), else_=1)
        result = await session.execute(
            update(cls)
            .where(*where)
            .where(cls.last_date != today)
            .values(
                streak=new_streak,
                last_date=today,
                total_days=cls.total_days + 1,
                best_streak=case(
                    (new_streak > cls.best_streak, new_streak),
                    else_=cls.best_streak,
                ),
            )
        )
        row = (await session.execute(select(cls).where(*where))).scalars().first()
        # rowcount>0 只说明 UPDATE 命中过；SELECT 前若被并发删行，row 可能是 None
        if result.rowcount and row is not None:
            return row, True, row.streak
        if row is not None:
            return row, False, row.streak

        row = cls(
            user_id=user_id,
            bot_id=bot_id,
            last_date=today,
            streak=1,
            best_streak=1,
            total_days=1,
        )
        session.add(row)
        try:
            await session.flush()
        except IntegrityError:
            # 并发首签撞唯一索引：以先写入者为准
            await session.rollback()
            existing = (await session.execute(select(cls).where(*where))).scalars().first()
            if existing is not None:
                return existing, False, existing.streak
            raise
        return row, True, 1

    @classmethod
    @with_read_session
    async def get_row(
        cls, session: AsyncSession, user_id: str, bot_id: str
    ) -> Optional["FunSignIn"]:
        stmt = select(cls).where(cls.user_id == user_id).where(cls.bot_id == bot_id)
        return (await session.execute(stmt)).scalar_one_or_none()

    @classmethod
    @with_read_session
    async def count_today(cls, session: AsyncSession, bot_id: str, today: str) -> int:
        """今天已签到的人数（签到回复里「今日第 N 个签到」的 N）。"""
        stmt = (
            select(func.count())
            .select_from(cls)
            .where(cls.bot_id == bot_id)
            .where(cls.last_date == today)
        )
        return int((await session.execute(stmt)).scalar() or 0)

    @classmethod
    @with_read_session
    async def top_total(
        cls, session: AsyncSession, bot_id: str, limit: int = 10
    ) -> List["FunSignIn"]:
        """累计签到榜：天数降序，同天数比连续、再比 ID（稳定序）。"""
        stmt = (
            select(cls)
            .where(cls.bot_id == bot_id)
            .where(cls.total_days > 0)
            .order_by(desc(col(cls.total_days)), desc(col(cls.streak)), asc(col(cls.user_id)))
            .limit(limit)
        )
        return list((await session.execute(stmt)).scalars().all())

    @classmethod
    @with_read_session
    async def top_streak(
        cls, session: AsyncSession, bot_id: str, limit: int = 10
    ) -> List["FunSignIn"]:
        """连续签到榜：当前连续降序，同连续比累计、再比 ID。"""
        stmt = (
            select(cls)
            .where(cls.bot_id == bot_id)
            .where(cls.streak > 0)
            .order_by(desc(col(cls.streak)), desc(col(cls.total_days)), asc(col(cls.user_id)))
            .limit(limit)
        )
        return list((await session.execute(stmt)).scalars().all())

    @classmethod
    @with_read_session
    async def rank_total_of(cls, session: AsyncSession, user_id: str, bot_id: str) -> int:
        """累计榜名次（未上榜返回 0）；并列同名次（只数严格更大的）。"""
        mine = (
            await session.execute(
                select(cls.total_days).where(cls.user_id == user_id).where(cls.bot_id == bot_id)
            )
        ).scalar_one_or_none()
        if mine is None or mine <= 0:
            return 0
        higher = (
            select(func.count())
            .select_from(cls)
            .where(cls.bot_id == bot_id)
            .where(cls.total_days > mine)
        )
        return int((await session.execute(higher)).scalar() or 0) + 1

    @classmethod
    @with_read_session
    async def rank_streak_of(cls, session: AsyncSession, user_id: str, bot_id: str) -> int:
        """连续榜名次（未上榜返回 0）；并列同名次。"""
        mine = (
            await session.execute(
                select(cls.streak).where(cls.user_id == user_id).where(cls.bot_id == bot_id)
            )
        ).scalar_one_or_none()
        if mine is None or mine <= 0:
            return 0
        higher = (
            select(func.count())
            .select_from(cls)
            .where(cls.bot_id == bot_id)
            .where(cls.streak > mine)
        )
        return int((await session.execute(higher)).scalar() or 0) + 1


@site.register_admin
class FunSignInAdmin(GsAdminModel):
    pk_name = "id"
    page_schema = PageSchema(label="FunUID 签到", icon="fa fa-calendar-check-o")  # type: ignore
    model = FunSignIn


@site.register_admin
class FunUserProfileAdmin(GsAdminModel):
    pk_name = "id"
    page_schema = PageSchema(label="FunUID 用户档案", icon="fa fa-id-card")  # type: ignore
    model = FunUserProfile


@site.register_admin
class FunMeritAdmin(GsAdminModel):
    pk_name = "id"
    page_schema = PageSchema(label="FunUID 功德账本", icon="fa fa-hand-o-up")  # type: ignore
    model = FunMerit


@site.register_admin
class FunFishRecordAdmin(GsAdminModel):
    pk_name = "id"
    page_schema = PageSchema(label="FunUID 钓鱼图鉴", icon="fa fa-book")  # type: ignore
    model = FunFishRecord


@site.register_admin
class FunKeyboxAdmin(GsAdminModel):
    pk_name = "id"
    page_schema = PageSchema(label="FunUID 钥匙宝箱", icon="fa fa-key")  # type: ignore
    model = FunKeybox


@site.register_admin
class FunSuperpowerCommentAdmin(GsAdminModel):
    pk_name = "id"
    page_schema = PageSchema(label="FunUID 超能力评论", icon="fa fa-comments")  # type: ignore
    model = FunSuperpowerComment


@site.register_admin
class FunPointAdmin(GsAdminModel):
    pk_name = "id"
    page_schema = PageSchema(label="FunUID 积分", icon="fa fa-star")  # type: ignore
    model = FunPoint


@site.register_admin
class FunShoreScoreAdmin(GsAdminModel):
    pk_name = "id"
    page_schema = PageSchema(label="FunUID 找守岸人", icon="fa fa-eye")  # type: ignore
    model = FunShoreScore


@site.register_admin
class FunSchulteRecordAdmin(GsAdminModel):
    pk_name = "id"
    page_schema = PageSchema(label="FunUID 舒尔特成绩", icon="fa fa-clock-o")  # type: ignore
    model = FunSchulteRecord


@site.register_admin
class FunXieyinScoreAdmin(GsAdminModel):
    pk_name = "id"
    page_schema = PageSchema(label="FunUID 谐音梗积分", icon="fa fa-trophy")  # type: ignore
    model = FunXieyinScore


@site.register_admin
class FunPigDailyAdmin(GsAdminModel):
    pk_name = "id"
    page_schema = PageSchema(label="FunUID 今日小猪", icon="fa fa-calendar-check-o")  # type: ignore
    model = FunPigDaily


@site.register_admin
class FunPigCollectionAdmin(GsAdminModel):
    pk_name = "id"
    page_schema = PageSchema(label="FunUID 猪圈图鉴", icon="fa fa-paw")  # type: ignore
    model = FunPigCollection


@site.register_admin
class FunPigRoastAdmin(GsAdminModel):
    pk_name = "id"
    page_schema = PageSchema(label="FunUID 烤猪流水", icon="fa fa-fire")  # type: ignore
    model = FunPigRoast


@site.register_admin
class FunPigChargeAdmin(GsAdminModel):
    pk_name = "id"
    page_schema = PageSchema(label="FunUID 烤群友配额", icon="fa fa-battery-half")  # type: ignore
    model = FunPigCharge


@site.register_admin
class Fun2048RecordAdmin(GsAdminModel):
    pk_name = "id"
    page_schema = PageSchema(label="FunUID 2048 成绩", icon="fa fa-th")  # type: ignore
    model = Fun2048Record


@site.register_admin
class FunMineRecordAdmin(GsAdminModel):
    pk_name = "id"
    page_schema = PageSchema(label="FunUID 扫雷成绩", icon="fa fa-bomb")  # type: ignore
    model = FunMineRecord


@site.register_admin
class Fun24ScoreAdmin(GsAdminModel):
    pk_name = "id"
    page_schema = PageSchema(label="FunUID 24点战绩", icon="fa fa-calculator")  # type: ignore
    model = Fun24Score


@site.register_admin
class FunIdiomScoreAdmin(GsAdminModel):
    pk_name = "id"
    page_schema = PageSchema(label="FunUID 成语接龙战绩", icon="fa fa-link")  # type: ignore
    model = FunIdiomScore


# ---- Schema 迁移 ----
# 已部署的库不会自动加列，这里在 on_core_start_before 阶段补齐。
# 列已存在时 ALTER 会失败，框架捕获后继续，不影响启动。
exec_list.extend(
    [
        'ALTER TABLE FunMerit ADD COLUMN nickname TEXT DEFAULT ""',
        'ALTER TABLE FunSuperpowerComment ADD COLUMN seq INTEGER DEFAULT 0',
        'ALTER TABLE FunSuperpowerComment ADD COLUMN avatar TEXT DEFAULT ""',
        'ALTER TABLE FunSuperpowerComment ADD COLUMN created_at INTEGER DEFAULT 0',
        'ALTER TABLE FunXieyinScore ADD COLUMN robbed INTEGER DEFAULT 0',
        'ALTER TABLE FunXieyinScore ADD COLUMN failed INTEGER DEFAULT 0',
        # ---- 热表索引：排行/查询都按 (bot_id, group_id) 过滤 ----
        "CREATE INDEX IF NOT EXISTS idx_funmerit_bot_group ON FunMerit (bot_id, group_id)",
        "CREATE INDEX IF NOT EXISTS idx_funpoint_bot_group ON FunPoint (bot_id, group_id)",
        "CREATE INDEX IF NOT EXISTS idx_funxieyin_bot_group ON FunXieyinScore (bot_id, group_id)",
        "CREATE INDEX IF NOT EXISTS idx_funschulte_bot_group ON FunSchulteRecord (bot_id, group_id)",
        "CREATE INDEX IF NOT EXISTS idx_funfishrecord_owner ON FunFishRecord (user_id, bot_id, group_id)",
        "CREATE INDEX IF NOT EXISTS idx_funitem_owner ON FunItem (user_id, bot_id, group_id)",
        "CREATE INDEX IF NOT EXISTS idx_funmeritwallet_bot ON FunMeritWallet (bot_id)",
        "CREATE INDEX IF NOT EXISTS idx_funpointwallet_bot ON FunPointWallet (bot_id)",
        "CREATE INDEX IF NOT EXISTS idx_funshorescore_bot ON FunShoreScore (bot_id)",
        # 排行专用：排序 + LIMIT 走索引，数据再多也不用全表排序
        "CREATE INDEX IF NOT EXISTS idx_funmeritwallet_rank ON FunMeritWallet (bot_id, merit)",
        "CREATE INDEX IF NOT EXISTS idx_funpointwallet_rank ON FunPointWallet (bot_id, score)",
        "CREATE INDEX IF NOT EXISTS idx_funshorescore_rank ON FunShoreScore (bot_id, success)",
        "CREATE INDEX IF NOT EXISTS idx_funxieyin_rank ON FunXieyinScore (bot_id, user_id, score)",
        "CREATE INDEX IF NOT EXISTS idx_funschulte_rank ON FunSchulteRecord (bot_id, user_id, duration_ms)",
        "CREATE INDEX IF NOT EXISTS idx_fun2048_bot_group ON Fun2048Record (bot_id, group_id)",
        "CREATE INDEX IF NOT EXISTS idx_fun2048_rank ON Fun2048Record (bot_id, user_id, score)",
        "CREATE INDEX IF NOT EXISTS idx_funmine_bot_group ON FunMineRecord (bot_id, group_id)",
        "CREATE INDEX IF NOT EXISTS idx_funmine_rank ON FunMineRecord (bot_id, user_id, duration_ms)",
        "CREATE INDEX IF NOT EXISTS idx_fun24_bot_group ON Fun24Score (bot_id, group_id)",
        "CREATE INDEX IF NOT EXISTS idx_fun24_rank ON Fun24Score (bot_id, user_id, score)",
        "CREATE INDEX IF NOT EXISTS idx_funidiom_bot_group ON FunIdiomScore (bot_id, group_id)",
        "CREATE INDEX IF NOT EXISTS idx_funidiom_rank ON FunIdiomScore (bot_id, user_id, score)",
        "DELETE FROM FunMerit WHERE id NOT IN (SELECT MIN(id) FROM FunMerit GROUP BY user_id, bot_id, group_id)",
        "DELETE FROM FunPoint WHERE id NOT IN (SELECT MIN(id) FROM FunPoint GROUP BY user_id, bot_id, group_id)",
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_funmerit_member ON FunMerit (user_id, bot_id, group_id)",
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_funpoint_member ON FunPoint (user_id, bot_id, group_id)",
    ]
)


# ---- 插件自建 schema ----
# core 的 create_all 在插件 import 之前就跑完了，插件的表/新列只能自己补。
# 插件 import 发生在 core 的异步 main 里，所以这里能拿到运行中的 loop。

_FUNUID_SCHEMA_PATCHES = [
    "ALTER TABLE funxieyinscore ADD COLUMN robbed INTEGER DEFAULT 0",
    "ALTER TABLE funxieyinscore ADD COLUMN failed INTEGER DEFAULT 0",
    "ALTER TABLE funsuperpowervote ADD COLUMN group_id TEXT NOT NULL DEFAULT ''",
    # 木鱼每日上限 / 钓鱼鱼饵：老库补列
    "ALTER TABLE funmerit ADD COLUMN knock_today INTEGER DEFAULT 0",
    "ALTER TABLE funmerit ADD COLUMN knock_date TEXT DEFAULT ''",
    # 功德钱包补「累计获得」列（解锁钓点看它，见 FunMerit.progress_of）
    "ALTER TABLE funmeritwallet ADD COLUMN earned INTEGER DEFAULT 0",
    # 上香改了玩法：香材从商店买，这里记香火值与「今天补过免费香没有」
    "ALTER TABLE funmeritwallet ADD COLUMN incense_value INTEGER DEFAULT 0",
    "ALTER TABLE funmeritwallet ADD COLUMN incense_date TEXT DEFAULT ''",
    "ALTER TABLE funfishstat ADD COLUMN bait INTEGER DEFAULT 0",
    "ALTER TABLE funfishstat ADD COLUMN bait_date TEXT DEFAULT ''",
    "ALTER TABLE funfishrecord ADD COLUMN sold INTEGER DEFAULT 0",
]




# ---------------- 老数据合并（群维度 → 按人一份） ----------------

# (模型, 额外主键列, 需要求和的列)
_MERGE_PLAN: List[Tuple[str, Tuple[str, ...], Tuple[str, ...]]] = [
    ("FunFishRecord", ("fish_id",), ("count", "sold")),
    ("FunItem", ("item",), ("count",)),
    ("FunFishStat", (), ("today_casts", "total_casts", "tickets", "bait")),
    ("FunKeybox", (), ("pieces", "keys", "opens")),
    ("FunPigDaily", ("date",), ()),
    ("FunPigCollection", ("pig_id",), ("copies", "growth_bonus")),
    # FunPigRoast 是流水表（同一天烤同一人多次合法），不能按人合并：
    # 合并会删掉同日其余烤人记录，被烤榜变少、加急/加餐去重失效可重复领
    ("FunPigCharge", (), ("charges",)),
    ("FunUserProfile", (), ()),
]


def _dialect_name() -> str:
    dialect = getattr(engine, "dialect", None)
    return getattr(dialect, "name", "sqlite")


def _insert_ignore(table: str, cols: str, select_sql: str) -> str:
    """「存在即忽略」的 INSERT ... SELECT，按数据库方言生成。"""
    name = _dialect_name()
    if name == "mysql":
        return f"INSERT IGNORE INTO {table} ({cols}) {select_sql}"
    if name == "postgresql":
        return f"INSERT INTO {table} ({cols}) {select_sql} ON CONFLICT DO NOTHING"
    return f"INSERT OR IGNORE INTO {table} ({cols}) {select_sql}"


async def _merge_group_rows(
    model: type, keys: Tuple[str, ...], sums: Tuple[str, ...]
) -> int:
    """把同一 (user_id, bot_id, *keys) 的历史多群行合并成一行。

    - 有求和列：合计写进保留行（计数类数据不丢）；
    - 无求和列：保留最新一行（状态类数据以最近为准）。
    表名/列名全部来自模块内的 _MERGE_PLAN 常量与模型元数据，无注入面。
    """
    table = model.__table__.name
    key_cols = ("user_id", "bot_id", *keys)
    group_by = ", ".join(key_cols)
    keep = "MIN(id)" if sums else "MAX(id)"
    where = " AND ".join(f"{col} = :{col}" for col in key_cols)

    async with async_maker() as session:
        dup = (
            await session.execute(
                text(
                    f"SELECT {group_by}, {keep} AS keep_id FROM {table} "
                    f"GROUP BY {group_by} HAVING COUNT(*) > 1"
                )
            )
        ).mappings().all()
        if not dup:
            return 0

        merged = 0
        for row in dup:
            params = {col: row[col] for col in key_cols}
            keep_id = row["keep_id"]
            if sums:
                agg = ", ".join(f"COALESCE(SUM({col}), 0)" for col in sums)
                totals = (
                    await session.execute(
                        text(f"SELECT {agg} FROM {table} WHERE {where}"), params
                    )
                ).one()
                assignments = ", ".join(f"{col} = :sum_{i}" for i, col in enumerate(sums))
                await session.execute(
                    text(f"UPDATE {table} SET {assignments} WHERE id = :keep_id"),
                    {
                        **{f"sum_{i}": int(totals[i] or 0) for i in range(len(sums))},
                        "keep_id": keep_id,
                    },
                )
            result = await session.execute(
                text(f"DELETE FROM {table} WHERE {where} AND id != :keep_id"),
                {**params, "keep_id": keep_id},
            )
            merged += int(result.rowcount or 0)
        await session.commit()
        return merged


# 合并完成后才能建的唯一索引：从此并发也插不出第二条「按人一份」
_PER_USER_INDEXES = [
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_funfishstat_owner ON funfishstat (user_id, bot_id)",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_funfishrecord_owner ON funfishrecord (user_id, bot_id, fish_id)",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_funitem_owner ON funitem (user_id, bot_id, item)",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_funkeybox_owner ON funkeybox (user_id, bot_id)",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_funpigdaily_day ON funpigdaily (user_id, bot_id, date)",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_funpigcollection_owner ON funpigcollection (user_id, bot_id, pig_id)",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_funpigcharge_owner ON funpigcharge (user_id, bot_id)",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_funsignin_owner ON funsignin (user_id, bot_id)",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_funuserprofile_owner ON funuserprofile (user_id, bot_id)",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_funsuperpowervote_user ON funsuperpowervote (user_id, bot_id, day)",
    # 高频点查/群榜过滤的组合索引
    "CREATE INDEX IF NOT EXISTS idx_funpigdaily_group_day ON funpigdaily (bot_id, group_id, date)",
    "CREATE INDEX IF NOT EXISTS idx_funpigroast_group_day ON funpigroast (bot_id, group_id, date)",
    "CREATE INDEX IF NOT EXISTS idx_funpigroast_user_day ON funpigroast (user_id, bot_id, date)",
    "CREATE INDEX IF NOT EXISTS idx_funsuperpowervote_day ON funsuperpowervote (bot_id, day)",
    "CREATE INDEX IF NOT EXISTS idx_funsuperpowercomment_day ON funsuperpowercomment (bot_id, day)",
]

# 这两张表不在 _MERGE_PLAN 里，建唯一索引前先去掉历史重复行（保留最新）
_PRE_INDEX_DEDUP = [
    "DELETE FROM funsignin WHERE id NOT IN (SELECT MAX(id) FROM funsignin GROUP BY user_id, bot_id)",
    "DELETE FROM funsuperpowervote WHERE id NOT IN "
    "(SELECT MAX(id) FROM funsuperpowervote GROUP BY user_id, bot_id, day)",
]



async def _ensure_per_user_indexes() -> None:
    async with async_maker() as session:
        for statement in _PRE_INDEX_DEDUP + _PER_USER_INDEXES:
            await session.execute(text(statement))
        await session.commit()




async def _seed_wallets() -> None:
    """把历史账本补成钱包行，并保证「一人一行」。

    钱包是新增表：老库只有 ``FunMerit`` / ``FunPoint``（按群一行），
    没有钱包就意味着这些人查不到 —— 榜会直接空掉。

    之前用 ORM 先查后插，插件热重载时两次初始化并发跑过，插出了重复行；
    现在改成「去重 → 建唯一索引 → INSERT OR IGNORE ... SELECT」，天然幂等。
    """
    from sqlalchemy import text as _text

    from gsuid_core.utils.database import base_models as _base_models

    statements = [
        # 1) 去掉历史重复行（同一人保留功德/积分最高的那条）
        """
        DELETE FROM funmeritwallet WHERE id NOT IN (
            SELECT id FROM (
                SELECT id, ROW_NUMBER() OVER (
                    PARTITION BY user_id, bot_id ORDER BY merit DESC, id DESC
                ) AS rn FROM funmeritwallet
            ) WHERE rn = 1
        )
        """,
        """
        DELETE FROM funpointwallet WHERE id NOT IN (
            SELECT id FROM (
                SELECT id, ROW_NUMBER() OVER (
                    PARTITION BY user_id, bot_id ORDER BY score DESC, id DESC
                ) AS rn FROM funpointwallet
            ) WHERE rn = 1
        )
        """,
        # 2) 唯一索引：以后谁再并发也插不进第二条
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_funmeritwallet_user "
        "ON FunMeritWallet (user_id, bot_id)",
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_funpointwallet_user "
        "ON FunPointWallet (user_id, bot_id)",
        # 3) 缺啥补啥（并发安全）
        _insert_ignore(
            "funmeritwallet",
            "user_id, bot_id, nickname, merit, earned, today_merit, today_date, "
            "knocks, incense, knock_today, knock_date",
            "SELECT user_id, bot_id, MAX(nickname), SUM(merit), SUM(merit), 0, '', "
            "SUM(knocks), SUM(incense), 0, '' "
            "FROM funmerit GROUP BY user_id, bot_id",
        ),
        _insert_ignore(
            "funpointwallet",
            "user_id, bot_id, nickname, score, earned, spent, last_at",
            "SELECT user_id, bot_id, MAX(nickname), SUM(score), SUM(earned), "
            "SUM(spent), COALESCE(MAX(last_at), 0) "
            "FROM funpoint GROUP BY user_id, bot_id",
        ),
        # 4) 老钱包行补「累计获得」：至少等于当前余额，解锁进度不会因为升级回退
        "UPDATE funmeritwallet SET earned = merit WHERE earned IS NULL OR earned < merit",
    ]

    async with _base_models.async_maker() as session:
        seeded = 0
        for index, statement in enumerate(statements):
            result = await session.execute(_text(statement))
            if index >= 4:
                seeded += int(result.rowcount or 0)
        await session.commit()
        if seeded:
            logger.info(f"[FunUID] 钱包补齐 {seeded} 条（历史账本 → 按人余额）")


# 老代码 str(ev.group_id) 会把私聊写成字符串 "None"，gid() 之后写成 ""。
# 这两种都不是真群，留着只会污染数据（余额已进钱包），启动时清理掉。
# 只清理「余额已进钱包」的两张表。
# 谐音梗 / 舒尔特没有钱包兜底，私聊那几行删了就真丢分，
# 留着也不影响群榜（那些行的群号永远匹配不到真群）。
_FAKE_GROUP_TABLES = (
    "FunMerit",
    "FunPoint",
)


async def _cleanup_fake_groups() -> None:
    """删除 ``group_id`` 为 ``'None'`` / ``''`` 的假群行（余额已在钱包里）。"""
    from sqlalchemy import delete

    from gsuid_core.utils.database import base_models as _base_models

    async with _base_models.async_maker() as session:
        removed = 0
        for name in _FAKE_GROUP_TABLES:
            model = globals().get(name)
            if model is None:
                continue
            if "group_id" not in model.__table__.columns:
                continue
            result = await session.execute(
                delete(model).where(model.group_id.in_(("None", "")))
            )
            removed += int(result.rowcount or 0)
        await session.commit()
        if removed:
            logger.info(f"[FunUID] 清理假群记录 {removed} 条（'None' / 空群号）")



async def _seed_membership() -> None:
    """用「用户档案里最近出现的群」补一批本群成员。

    本群榜要的是「谁在这个群出现过」，而老数据里这张名册几乎是空的
    （大部分活动都在私聊），导致本群榜看着像空的。
    ``FunUserProfile.group_id`` 记着每个人最近活跃的群，正好拿来补。
    """
    from sqlalchemy import text as _text

    from gsuid_core.utils.database import base_models as _base_models

    statements = [
        _insert_ignore(
            "funmerit",
            "user_id, bot_id, group_id, nickname, merit, today_merit, today_date, "
            "knocks, incense, knock_today, knock_date",
            "SELECT user_id, bot_id, group_id, nickname, 0, 0, '', 0, 0, 0, '' "
            "FROM funuserprofile WHERE group_id != ''",
        ),
        _insert_ignore(
            "funpoint",
            "user_id, bot_id, group_id, nickname, score, earned, spent, last_at",
            "SELECT user_id, bot_id, group_id, nickname, 0, 0, 0, 0 "
            "FROM funuserprofile WHERE group_id != ''",
        ),
    ]

    async with _base_models.async_maker() as session:
        seeded = 0
        for statement in statements:
            result = await session.execute(_text(statement))
            seeded += int(result.rowcount or 0)
        await session.commit()
        if seeded:
            logger.info(f"[FunUID] 本群名册补齐 {seeded} 条（来自用户档案）")

async def _migrate_per_user_tables() -> None:
    """启动时把各玩法表统一成「按人一份」。"""
    for name, keys, sums in _MERGE_PLAN:
        model = globals().get(name)
        if model is None:
            continue
        if "group_id" not in model.__table__.columns:
            continue  # 本来就没有群维度的表不用合并
        count = await _merge_group_rows(model, keys, sums)
        if count:
            logger.info(f"[FunUID] {name} 合并历史群记录 {count} 条 → 按人一份")

async def _apply_schema_patch(statement: str) -> Optional[str]:
    """执行一条 ALTER；列已存在时把错误信息返回给调用方，不抛异常。"""
    async with async_maker() as session:
        result = (await asyncio.gather(session.execute(text(statement)), return_exceptions=True))[0]
        if isinstance(result, BaseException):
            await session.rollback()
            return str(result)
        await session.commit()
        return None


_SCHEMA_CHECK_DONE = False
_SCHEMA_TASK: Optional[asyncio.Task] = None
track_tasks("schema", lambda: [_SCHEMA_TASK] if _SCHEMA_TASK is not None else [])


async def _ensure_funuid_schema() -> None:
    """建表 + 给老库补列（幂等；已存在会报错，忽略即可）。"""
    global _SCHEMA_CHECK_DONE
    # 测试 / 未初始化环境里 engine 可能还是个占位字符串，直接跳过
    if not hasattr(engine, "begin"):
        return
    # import 期任务与 on_core_start 兜底只跑一份，避免并发双跑
    if _SCHEMA_CHECK_DONE:
        return
    _SCHEMA_CHECK_DONE = True

    async with engine.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all)

    results = await asyncio.gather(
        *(_apply_schema_patch(statement) for statement in _FUNUID_SCHEMA_PATCHES),
        return_exceptions=True,
    )
    # 历史各群行合并成「按人一份」，失败不影响启动
    migrate_results = []
    for step in (
        _seed_wallets,
        _cleanup_fake_groups,
        _seed_membership,
        _migrate_per_user_tables,
        _ensure_per_user_indexes,
    ):
        migrate_results.append(await asyncio.gather(step(), return_exceptions=True))
    for result in migrate_results:
        if isinstance(result, BaseException):
            logger.warning(f"[FunUID] 数据迁移/索引步骤失败: {result!r}")
    for statement, result in zip(_FUNUID_SCHEMA_PATCHES, results):
        if isinstance(result, BaseException):
            logger.debug(f"[FunUID] schema patch 失败: {statement} -> {result}")
        elif result:
            logger.debug(f"[FunUID] schema patch 跳过（已存在）: {result}")


def _schedule_schema_patch() -> None:
    global _SCHEMA_TASK
    coro = _ensure_funuid_schema()
    # import 时可能没有事件循环（测试 / 离线脚本）：那时不排任务，交给 on_core_start 兜底
    with contextlib.suppress(RuntimeError):
        # 持有引用，防止任务被 GC 提前回收
        _SCHEMA_TASK = asyncio.create_task(coro)
        return
    coro.close()
    logger.debug("[FunUID] 无运行中事件循环，schema 自检交给 on_core_start")


@on_core_start(priority=-60)
async def _ensure_schema_on_start() -> None:
    """兜底：万一 import 阶段没排上任务，Core 启动时再补一次（幂等）。"""
    await _ensure_funuid_schema()


_schedule_schema_patch()

logger.debug("[FunUID] 数据模型已定义")
