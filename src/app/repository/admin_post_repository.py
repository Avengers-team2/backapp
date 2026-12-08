from fastapi import Depends
from sqlalchemy import select, update, func, desc, or_
from sqlalchemy.orm import joinedload
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.postgresql import get_postgresql_db
from app.model.post_model import Post
from app.model.post_report_model import PostReport
from app.enum.post_report_enum import PostReportStatus


# 글별 신고 수 서브쿼리 (pending_only면 처리 안 한 신고만)
def report_count_subquery(pending_only: bool = False):
    query = (
        select(func.count(PostReport.post_report_id))
            .where(PostReport.post_id == Post.post_id)
    )
    if pending_only:
        query = query.where(PostReport.post_report_status == PostReportStatus.PENDING)
    return query.correlate(Post).scalar_subquery()


# 관리자 글 관리용 (기존 PostRepository는 건드리지 않고 따로 둠)
class AdminPostRepository:

    def __init__(self, db: AsyncSession):
        self.db = db

    # 1. 글 목록 (관리자) -> ([(글, 신고 수, 대기 신고 수)], 전체 개수)
    async def find_posts_for_admin(
        self,
        offset: int,
        limit: int,
        reported_only: bool = False,
        search: str | None = None
    ):
        report_count = report_count_subquery()
        pending_count = report_count_subquery(pending_only=True)

        # 삭제된 글 제외
        conditions = [Post.post_deleted_at.is_(None)]

        # "신고된 글" 탭: 처리 안 한 신고가 있는 글만
        if reported_only:
            conditions.append(pending_count > 0)

        if search:
            conditions.append(
                or_(
                    Post.post_title.ilike(f"%{search}%"),
                    Post.post_content.ilike(f"%{search}%")
                )
            )

        query = (
            select(Post, report_count.label("report_count"), pending_count.label("pending_report_count"))
                .options(joinedload(Post.user))
                .where(*conditions)
                .order_by(desc(Post.post_id))
                .offset(offset)
                .limit(limit)
        )
        count_query = select(func.count(Post.post_id)).where(*conditions)

        count_result = await self.db.execute(count_query)
        total = count_result.scalar_one()
        result = await self.db.execute(query)
        return list(result.tuples().all()), total

    # 2. 삭제 안 된 글 하나 조회
    async def get_post(self, post_id: int) -> Post | None:
        query = select(Post).where(Post.post_id == post_id, Post.post_deleted_at.is_(None))
        result = await self.db.execute(query)
        return result.scalar_one_or_none()

    # 3. 글 삭제 (소프트 삭제, 삭제한 관리자 기록, commit은 서비스에서)
    async def delete_post(self, post_id: int, admin_id: int) -> None:
        query = (
            update(Post)
                .where(Post.post_id == post_id, Post.post_deleted_at.is_(None))
                .values(post_deleted_at=func.now(), post_deleted_by=admin_id)
        )
        await self.db.execute(query)


def get_admin_post_repository(db: AsyncSession = Depends(get_postgresql_db)):
    return AdminPostRepository(db)
