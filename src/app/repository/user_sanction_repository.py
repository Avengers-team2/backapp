from datetime import datetime
from fastapi import Depends
from sqlalchemy import select, func, desc, or_, and_
from sqlalchemy.orm import joinedload
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.postgresql import get_postgresql_db
from app.model.user_model import User
from app.model.post_model import Post
from app.model.post_report_model import PostReport
from app.model.inquiry_model import Inquiry
from app.model.user_warning_model import UserWarningRecord
from app.model.user_sanction_model import UserSanction
from app.enum.inquiry_enum import InquiryStatus
from app.enum.user_sanction_enum import SanctionStatusFilter


# 회원별 신고받은 글 수 (삭제된 글 포함)
def reported_post_count_subquery():
    return (
        select(func.count(func.distinct(Post.post_id)))
            .select_from(Post)
            .join(PostReport, PostReport.post_id == Post.post_id)
            .where(Post.user_id == User.user_id)
            .correlate(User)
            .scalar_subquery()
    )


# 회원별 답변 대기 중인 문의 수
def pending_inquiry_count_subquery():
    return (
        select(func.count(Inquiry.inquiry_id))
            .where(Inquiry.user_id == User.user_id, Inquiry.inquiry_status == InquiryStatus.WAITING)
            .correlate(User)
            .scalar_subquery()
    )


# 경고·정지 (commit 은 서비스에서)
class UserSanctionRepository:

    def __init__(self, db: AsyncSession):
        self.db = db

    # 1. 회원 제재 상태 조회 (없으면 None = 경고 받은 적 없음)
    async def get_sanction(self, user_id: int) -> UserSanction | None:
        result = await self.db.execute(select(UserSanction).where(UserSanction.user_id == user_id))
        return result.scalar_one_or_none()

    # 2. 회원 제재 상태 조회, 없으면 만들어서 리턴
    async def get_or_create_sanction(self, user_id: int) -> UserSanction:
        sanction = await self.get_sanction(user_id)
        if sanction is None:
            sanction = UserSanction(user_id=user_id, sanction_warning_count=0, sanction_level=0, sanction_is_permanent=False)
            self.db.add(sanction)
            await self.db.flush()
        return sanction

    # 3. 글 하나 조회 (삭제된 글 포함 - 관리자가 글을 지운 뒤에도 경고 가능)
    async def get_post_including_deleted(self, post_id: int) -> Post | None:
        result = await self.db.execute(select(Post).where(Post.post_id == post_id))
        return result.scalar_one_or_none()

    # 4. 회원 조회
    async def get_user(self, user_id: int) -> User | None:
        result = await self.db.execute(select(User).where(User.user_id == user_id))
        return result.scalar_one_or_none()

    # 5. 이 글로 받은 유효 경고가 있는지 (같은 글 중복 경고 방지)
    async def exists_active_warning_for_post(self, post_id: int) -> bool:
        query = select(
            select(UserWarningRecord.warning_id)
                .where(UserWarningRecord.post_id == post_id, UserWarningRecord.warning_cancelled_at.is_(None))
                .exists()
        )
        result = await self.db.execute(query)
        return bool(result.scalar())

    # 6. 경고 저장 -> 저장된 경고 리턴
    async def create_warning(self, user_id: int, post_id: int, admin_id: int, reason: str) -> UserWarningRecord:
        warning = UserWarningRecord(user_id=user_id, post_id=post_id, admin_id=admin_id, warning_reason=reason)
        self.db.add(warning)
        await self.db.flush()
        return warning

    # 7. 유효 경고 수 (취소 제외)
    async def count_active_warnings(self, user_id: int) -> int:
        query = select(func.count(UserWarningRecord.warning_id)).where(
            UserWarningRecord.user_id == user_id, UserWarningRecord.warning_cancelled_at.is_(None)
        )
        result = await self.db.execute(query)
        return result.scalar_one()

    # 8. 경고 하나 조회
    async def get_warning(self, warning_id: int) -> UserWarningRecord | None:
        result = await self.db.execute(select(UserWarningRecord).where(UserWarningRecord.warning_id == warning_id))
        return result.scalar_one_or_none()

    # 9. 회원 경고 내역 (글·관리자 같이, 최신순)
    async def list_warnings(self, user_id: int) -> list[UserWarningRecord]:
        query = (
            select(UserWarningRecord)
                .options(
                    joinedload(UserWarningRecord.post),
                    joinedload(UserWarningRecord.admin),
                    joinedload(UserWarningRecord.cancelled_admin)
                )
                .where(UserWarningRecord.user_id == user_id)
                .order_by(desc(UserWarningRecord.warning_id))
        )
        result = await self.db.execute(query)
        return list(result.scalars().all())

    # 9-1. 가장 최근 유효 경고 (취소된 경고 제외, 회원용 정지 안내 팝업의 사유)
    async def get_latest_active_warning(self, user_id: int) -> UserWarningRecord | None:
        query = (
            select(UserWarningRecord)
                .where(UserWarningRecord.user_id == user_id, UserWarningRecord.warning_cancelled_at.is_(None))
                .order_by(desc(UserWarningRecord.warning_id))
                .limit(1)
        )
        result = await self.db.execute(query)
        return result.scalar_one_or_none()

    # 10. 회원 문의 목록 (최신순, 이의 신청 확인용)
    async def list_inquiries(self, user_id: int, limit: int = 20) -> list[Inquiry]:
        query = (
            select(Inquiry)
                .where(Inquiry.user_id == user_id)
                .order_by(desc(Inquiry.inquiry_id))
                .limit(limit)
        )
        result = await self.db.execute(query)
        return list(result.scalars().all())

    # 11. 제재 회원 목록 (관리자) -> ([(회원, 제재 상태 또는 None, 신고받은 글 수, 대기 문의 수)], 전체 개수)
    #     답변 대기 문의가 많은 회원이 위로 (이의 신청부터 보이게)
    async def find_sanction_users(
        self,
        offset: int,
        limit: int,
        status_filter: SanctionStatusFilter,
        keyword: str | None,
        now: datetime
    ):
        reported_count = reported_post_count_subquery()
        pending_inquiry_count = pending_inquiry_count_subquery()

        # 정지 중 = 영구정지이거나 정지 종료 일시가 지금보다 뒤
        suspended = or_(
            UserSanction.sanction_is_permanent.is_(True),
            UserSanction.sanction_suspended_until > now
        )

        conditions = []
        if status_filter == SanctionStatusFilter.ALL:
            conditions.append(or_(reported_count > 0, UserSanction.user_id.is_not(None)))
        elif status_filter == SanctionStatusFilter.WARNED:
            conditions.append(and_(UserSanction.sanction_warning_count > 0, ~suspended))
        elif status_filter == SanctionStatusFilter.SUSPENDED:
            conditions.append(and_(
                UserSanction.sanction_is_permanent.is_(False),
                UserSanction.sanction_suspended_until > now
            ))
        elif status_filter == SanctionStatusFilter.PERMANENT:
            conditions.append(UserSanction.sanction_is_permanent.is_(True))

        if keyword:
            conditions.append(or_(
                User.user_nickname.ilike(f"%{keyword}%"),
                User.user_email.ilike(f"%{keyword}%")
            ))

        query = (
            select(
                User,
                UserSanction,
                reported_count.label("reported_post_count"),
                pending_inquiry_count.label("pending_inquiry_count")
            )
                .outerjoin(UserSanction, UserSanction.user_id == User.user_id)
                .where(*conditions)
                .order_by(desc("pending_inquiry_count"), desc(User.user_id))
                .offset(offset)
                .limit(limit)
        )
        count_query = (
            select(func.count(User.user_id))
                .select_from(User)
                .outerjoin(UserSanction, UserSanction.user_id == User.user_id)
                .where(*conditions)
        )

        count_result = await self.db.execute(count_query)
        total = count_result.scalar_one()
        result = await self.db.execute(query)
        return list(result.tuples().all()), total


def get_user_sanction_repository(db: AsyncSession = Depends(get_postgresql_db)):
    return UserSanctionRepository(db)
