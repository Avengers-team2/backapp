from datetime import datetime, timedelta, timezone
from fastapi import Depends
from sqlalchemy import select, update, func, desc, or_
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.postgresql import get_postgresql_db
from app.model.notice_model import Notice
from app.schema.notice_schema import NoticeCreateDTO

KST = timezone(timedelta(hours=9))


class NoticeRepository:

    # 생성자 주입
    def __init__(self, db: AsyncSession):
        self.db = db

    # 1. 공지 작성 -> notice_id 리턴
    async def create_notice(self, admin_id: int, notice: NoticeCreateDTO) -> int:
        new_notice = Notice(admin_id=admin_id, **notice.model_dump())

        self.db.add(new_notice)
        await self.db.flush()
        return new_notice.notice_id


    # 2. 공지 하나 조회 (삭제된 공지 제외)
    async def get_by_id(self, notice_id: int) -> Notice | None:
        query = (
            select(Notice)
                .where(Notice.notice_id == notice_id,Notice.notice_deleted_at.is_(None))
        )
        result = await self.db.execute(query)
        return result.scalar_one_or_none()

    # 3. 공지 목록 (페이지) -> (공지 리스트, 전체 개수)
    async def find_notice_by_paging(
        self,
        offset: int,
        limit: int,
        search: str | None = None
    ):
        # 삭제된 공지 제외
        conditions = [Notice.notice_deleted_at.is_(None)]

        # 검색어가 있으면 제목·내용에서 찾기
        if search:
            conditions.append(
                or_(
                    Notice.notice_title.ilike(f"%{search}%"),
                    Notice.notice_content.ilike(f"%{search}%")
                )
            )

        # 상단 고정 먼저 -> 최신순
        query = (
            select(Notice)
                .where(*conditions)
                .order_by(desc(Notice.notice_is_pinned), desc(Notice.notice_id))
                .offset(offset)
                .limit(limit)
        )
        count_query = select(func.count(Notice.notice_id)).where(*conditions)

        count_result = await self.db.execute(count_query)
        total = count_result.scalar_one()
        result = await self.db.execute(query)
        return list(result.scalars().all()), total

    # 4. 공지 수정
    async def update_notice(self, notice_id: int, update_data: dict) -> None:
        query = (
            update(Notice)
                .where(Notice.notice_id == notice_id)
                .values(**update_data, notice_updated_at=datetime.now(KST))
        )
        await self.db.execute(query)

    # 5. 공지 삭제 (소프트 삭제: notice_deleted_at 기록)
    async def delete_notice(self, notice_id: int) -> None:
        query = (
            update(Notice)
                .where(Notice.notice_id == notice_id)
                .values(notice_deleted_at=datetime.now(KST))
        )
        await self.db.execute(query)

    # 6. 조회수 +1 (회원이 상세 볼 때)
    async def increase_view_count(self, notice_id: int) -> None:
        query = (
            update(Notice)
                .where(Notice.notice_id == notice_id)
                .values(notice_view_count=Notice.notice_view_count + 1)
        )
        await self.db.execute(query)


def get_notice_repository(db: AsyncSession = Depends(get_postgresql_db)):
    return NoticeRepository(db)
