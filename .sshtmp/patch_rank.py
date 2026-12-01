from pathlib import Path

p = Path(r"D:\code\FunUID\FunUID\utils\database\models.py")
s = p.read_text(encoding="utf-8")

# ---------------- 谐音梗：全量名次 ----------------
anchor = '''class FunPigDaily(BaseModel, table=True):'''
addition = '''    @classmethod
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


'''
assert anchor in s
s = s.replace(anchor, addition + anchor, 1)

# ---------------- 舒尔特：全量名次（按最快用时） ----------------
anchor2 = '''class FunPoint(BaseModel, table=True):'''
addition2 = '''    @classmethod
    @with_read_session
    async def rank_of(cls, session: AsyncSession, user_id: str, bot_id: str) -> int:
        """全服名次（跨群取最快一次）；没成绩返回 0。"""
        rows = (
            await session.execute(
                select(cls)
                .where(cls.user_id == user_id)
                .where(cls.bot_id == bot_id)
                .where(cls.duration_ms > 0)
            )
        ).scalars().all()
        if not rows:
            return 0
        my_best = min(row.duration_ms for row in rows)

        all_rows = (
            await session.execute(
                select(cls).where(cls.bot_id == bot_id).where(cls.duration_ms > 0)
            )
        ).scalars().all()
        best: dict[str, int] = {}
        for row in all_rows:
            current = best.get(row.user_id)
            if current is None or row.duration_ms < current:
                best[row.user_id] = row.duration_ms
        return sum(1 for value in best.values() if value < my_best) + 1

    @classmethod
    @with_read_session
    async def rank_group_of(
        cls, session: AsyncSession, user_id: str, bot_id: str, group_id: str
    ) -> int:
        """本群名次；本群没成绩返回 0。"""
        if not group_id:
            return 0
        mine = (
            await session.execute(
                select(cls)
                .where(cls.user_id == user_id)
                .where(cls.bot_id == bot_id)
                .where(cls.group_id == group_id)
                .where(cls.duration_ms > 0)
            )
        ).scalars().all()
        if not mine:
            return 0
        my_best = min(row.duration_ms for row in mine)

        rows = (
            await session.execute(
                select(cls)
                .where(cls.bot_id == bot_id)
                .where(cls.group_id == group_id)
                .where(cls.duration_ms > 0)
            )
        ).scalars().all()
        best: dict[str, int] = {}
        for row in rows:
            current = best.get(row.user_id)
            if current is None or row.duration_ms < current:
                best[row.user_id] = row.duration_ms
        return sum(1 for value in best.values() if value < my_best) + 1


'''
assert anchor2 in s
s = s.replace(anchor2, addition2 + anchor2, 1)

p.write_text(s, encoding="utf-8")
print("ranks added")
