from pathlib import Path

p = Path(r"D:\code\FunUID\FunUID\utils\database\models.py")
s = p.read_text(encoding="utf-8")

# 舒尔特：本群最快
anchor = '''    @classmethod
    @with_read_session
    async def count_of('''
addition = '''    @classmethod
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
    async def count_of('''
assert anchor in s
s = s.replace(anchor, addition, 1)

# 守岸人：全量名次（成功次数降序、同次数比最快）
anchor2 = '''class FunPoint(BaseModel, table=True):'''
addition2 = '''    @classmethod
    @with_read_session
    async def rank_of(cls, session: AsyncSession, user_id: str, bot_id: str) -> int:
        """全服名次：成功次数降序、同次数比最快用时；没记录返回 0。"""
        rows = (
            await session.execute(select(cls).where(cls.bot_id == bot_id))
        ).scalars().all()
        mine = next((row for row in rows if row.user_id == user_id), None)
        if mine is None or mine.success <= 0:
            return 0

        def key(row: "FunShoreScore") -> tuple[int, int, str]:
            return (
                -row.success,
                row.best_ms if row.best_ms > 0 else 10**9,
                row.user_id,
            )

        ranked = sorted(rows, key=key)
        for index, row in enumerate(ranked, start=1):
            if row.user_id == user_id:
                return index
        return 0


'''
assert anchor2 in s
s = s.replace(anchor2, addition2 + anchor2, 1)
p.write_text(s, encoding="utf-8")
print("models ok")
