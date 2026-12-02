from datetime import datetime, timedelta, timezone
from fastapi import Depends
from sqlalchemy import select, update, func, desc, exists
from sqlalchemy.orm import joinedload
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.postgresql import get_postgresql_db
from app.model.post_report_model import PostReport
from app.enum.post_report_enum import PostReportStatus
from app.schema.post_report_schema import PostReportCreateDTO

KST = timezone(timedelta(hours=9))


class PostReportRepository:

    # 생성자 주입
    def __init__(self, db: AsyncSession):
        self.db = db

    # 1. 신고 저장 -> 저장된 신고 리턴
    async def create_report(self, user_id: int, post_id: int, report: PostReportCreateDTO) -> PostReport:
        new_report = PostReport(user_id=user_id, post_id=post_id, **report.model_dump())

        self.db.add(new_report)
        await self.db.flush()
        return new_report

    # 2. 같은 회원이 같은 글을 이미 신고했는지
    async def exists_report(self, user_id: int, post_id: int) -> bool:
        query = select(
            exists().where(PostReport.user_id == user_id, PostReport.post_id == post_id)
        )
        result = await self.db.execute(query)
        return result.scalar()

    # 3. 신고 하나 조회 (신고자·글·처리 관리자 같이)
    async def get_by_id(self, post_report_id: int) -> PostReport | None:
        query = (
            select(PostReport)
                .options(
                    joinedload(PostReport.user),
                    joinedload(PostReport.post),
                    joinedload(PostReport.processed_admin)
                )
                .where(PostReport.post_report_id == post_report_id)
        )
        result = await self.db.execute(query)
        return result.scalar_one_or_none()

    # 4. 신고 목록 (관리자) -> (신고 리스트, 전체 개수)
    async def find_reports_by_paging(
        self,
        offset: int,
        limit: int,
        report_status: PostReportStatus | None = None,
        post_id: int | None = None
    ):
        conditions = []

        # 처리 상태 (없으면 전체)
        if report_status:
            conditions.append(PostReport.post_report_status == report_status)

        # 특정 글의 신고만 보기
        if post_id:
            conditions.append(PostReport.post_id == post_id)

        query = (
            select(PostReport)
                .options(
                    joinedload(PostReport.user),
                    joinedload(PostReport.post),
                    joinedload(PostReport.processed_admin)
                )
                .where(*conditions)
                .order_by(desc(PostReport.post_report_id))
                .offset(offset)
                .limit(limit)
        )
        count_query = select(func.count(PostReport.post_report_id)).where(*conditions)

        count_result = await self.db.execute(count_query)
        total = count_result.scalar_one()
        result = await self.db.execute(query)
        return list(result.scalars().all()), total

    # 5. 신고 처리 (관리자): 상태·처리 일시·처리 관리자 기록
    async def process_report(self, post_report_id: int, admin_id: int, report_status: PostReportStatus) -> None:
        query = (
            update(PostReport)
                .where(PostReport.post_report_id == post_report_id)
                .values(
                    post_report_status=report_status,
                    post_report_processed_at=datetime.now(KST),
                    post_report_processed_by=admin_id
                )
        )
        await self.db.execute(query)

    # 6. 글을 삭제했을 때 그 글의 대기 중인 신고를 한 번에 처리 완료로
    async def resolve_pending_reports_by_post(self, post_id: int, admin_id: int) -> int:
        query = (
            update(PostReport)
                .where(
                    PostReport.post_id == post_id,
                    PostReport.post_report_status == PostReportStatus.PENDING
                )
                .values(
                    post_report_status=PostReportStatus.RESOLVED,
                    post_report_processed_at=datetime.now(KST),
                    post_report_processed_by=admin_id
                )
        )
        result = await self.db.execute(query)
        return result.rowcount


def get_post_report_repository(db: AsyncSession = Depends(get_postgresql_db)):
    return PostReportRepository(db)
