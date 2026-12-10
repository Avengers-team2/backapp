from datetime import datetime, timedelta, timezone
from fastapi import Depends
from sqlalchemy import select, update, func, desc, or_
from sqlalchemy.orm import joinedload
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.postgresql import get_postgresql_db
from app.model.inquiry_model import Inquiry
from app.enum.inquiry_enum import InquiryStatus
from app.schema.inquiry_schema import InquiryCreateDTO

KST = timezone(timedelta(hours=9))


class InquiryRepository:

    # 생성자 주입
    def __init__(self, db: AsyncSession):
        self.db = db

    # 1. 문의 작성 -> inquiry_id 리턴
    async def create_inquiry(self, user_id: int, inquiry: InquiryCreateDTO) -> int:
        new_inquiry = Inquiry(user_id=user_id, **inquiry.model_dump())
        
        self.db.add(new_inquiry)
        await self.db.flush()
        return new_inquiry.inquiry_id

    # 2. 문의 하나 조회 (작성자·답변 관리자 같이 불러오기)
    async def get_by_id(self, inquiry_id: int) -> Inquiry | None:
        query = (
            select(Inquiry).options(joinedload(Inquiry.user), joinedload(Inquiry.answered_admin))
                .where(Inquiry.inquiry_id == inquiry_id)
        )
        result = await self.db.execute(query)
        return result.scalar_one_or_none()
    
    # 3. 내 문의 목록 (회원) -> (문의 리스트, 전체 개수)
    async def find_my_inquiries(self, user_id: int, offset: int, limit: int):
        query = (
            select(Inquiry)
                .where(Inquiry.user_id == user_id)
                .order_by(desc(Inquiry.inquiry_id))
                .offset(offset)
                .limit(limit)
        )
        count_query = select(func.count(Inquiry.inquiry_id)).where(Inquiry.user_id == user_id)

        count_result = await self.db.execute(count_query)
        total = count_result.scalar_one()
        result = await self.db.execute(query)
        return list(result.scalars().all()), total

    # 4. 문의 목록 (관리자) -> (문의 리스트, 전체 개수)
    async def find_inquiries_by_paging(
        self,
        offset: int,
        limit: int,
        inquiry_status: InquiryStatus | None = None,
        search: str | None = None
    ):
        conditions = []

        if inquiry_status:
            conditions.append(Inquiry.inquiry_status == inquiry_status)

        if search:
            conditions.append(
                or_(
                    Inquiry.inquiry_title.ilike(f"%{search}%"),
                    Inquiry.inquiry_content.ilike(f"%{search}%")
                )
            )

        query = (
            select(Inquiry)
                .options(joinedload(Inquiry.user))
                .where(*conditions)
                .order_by(desc(Inquiry.inquiry_id))
                .offset(offset)
                .limit(limit)
        )
        count_query = select(func.count(Inquiry.inquiry_id)).where(*conditions)

        count_result = await self.db.execute(count_query)
        total = count_result.scalar_one()
        result = await self.db.execute(query)
        return list(result.scalars().all()), total

    # 5. 답변 저장 (관리자)
    async def answer_inquiry(self, inquiry_id: int, admin_id: int, answer: str) -> None:
        query = (
            update(Inquiry)
                .where(Inquiry.inquiry_id == inquiry_id)
                .values(
                    inquiry_answer=answer,
                    inquiry_status=InquiryStatus.ANSWERED,
                    inquiry_answered_at=datetime.now(KST),
                    inquiry_answered_by=admin_id
                )
        )
        await self.db.execute(query)

    # 6. 문의 취소 (회원) - 답변 대기 중일 때만 바뀜 -> 바뀐 행 수 리턴 (0이면 이미 답변됐거나 취소됨)
    async def cancel_inquiry(self, inquiry_id: int) -> int:
        query = (
            update(Inquiry)
                .where(Inquiry.inquiry_id == inquiry_id, Inquiry.inquiry_status == InquiryStatus.WAITING)
                .values(inquiry_status=InquiryStatus.CANCELED)
        )
        result = await self.db.execute(query)
        return result.rowcount


def get_inquiry_repository(db: AsyncSession = Depends(get_postgresql_db)):
    return InquiryRepository(db)
