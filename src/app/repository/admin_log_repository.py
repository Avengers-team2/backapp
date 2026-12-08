from fastapi import Depends
from sqlalchemy import select, func, literal, cast, union_all, String, Text, BigInteger
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.postgresql import get_postgresql_db
from app.enum.admin_log_enum import AdminLogAction, AdminLogTarget
from app.model.admin_model import Admin
from app.model.user_warning_model import UserWarningRecord
from app.model.user_sanction_model import UserSanction
from app.model.post_report_model import PostReport
from app.model.post_model import Post
from app.model.inquiry_model import Inquiry
from app.model.notice_model import Notice


# 관리자 작업 기록 조회 (새 테이블 없이, 각 테이블에 남은 처리 기록을 UNION ALL 로 모음)
class AdminLogRepository:

    def __init__(self, db: AsyncSession):
        self.db = db

    # 1. 작업 기록 목록 (최신순) -> (행 목록, 전체 개수)
    async def find_logs_by_paging(self, offset: int, limit: int, action: AdminLogAction | None = None):
        logs = _build_log_union(action).subquery()

        query = (
            select(logs, Admin.admin_name)
                .join(Admin, Admin.admin_id == logs.c.admin_id)
                .order_by(logs.c.acted_at.desc())
                .offset(offset)
                .limit(limit)
        )
        result = await self.db.execute(query)
        rows = result.mappings().all()

        count_query = select(func.count()).select_from(logs)
        total = (await self.db.execute(count_query)).scalar_one()
        return rows, total


# 기록 하나의 모양을 맞춘다: action, acted_at, admin_id, target_type, target_id, detail
def _row(action: AdminLogAction, acted_at, admin_id, target: AdminLogTarget, target_id, detail):
    return select(
        literal(action.value, String).label("action"),
        acted_at.label("acted_at"),
        cast(admin_id, BigInteger).label("admin_id"),
        literal(target.value, String).label("target_type"),
        cast(target_id, BigInteger).label("target_id"),
        cast(detail, Text).label("detail"),
    )


# 작업 종류별 select 를 만들고 UNION ALL 로 합친다 (action 을 주면 그 종류만)
def _build_log_union(action: AdminLogAction | None):
    parts = {
        AdminLogAction.WARN: _row(
            AdminLogAction.WARN, UserWarningRecord.warning_created_at, UserWarningRecord.admin_id,
            AdminLogTarget.USER, UserWarningRecord.user_id, UserWarningRecord.warning_reason
        ),
        AdminLogAction.WARNING_CANCEL: _row(
            AdminLogAction.WARNING_CANCEL, UserWarningRecord.warning_cancelled_at, UserWarningRecord.warning_cancelled_by,
            AdminLogTarget.USER, UserWarningRecord.user_id, UserWarningRecord.warning_cancel_reason
        ).where(UserWarningRecord.warning_cancelled_at.is_not(None), UserWarningRecord.warning_cancelled_by.is_not(None)),
        AdminLogAction.SANCTION_RELEASE: _row(
            AdminLogAction.SANCTION_RELEASE, UserSanction.sanction_released_at, UserSanction.sanction_released_by,
            AdminLogTarget.USER, UserSanction.user_id, UserSanction.sanction_release_reason
        ).where(UserSanction.sanction_released_at.is_not(None), UserSanction.sanction_released_by.is_not(None)),
        AdminLogAction.REPORT_PROCESS: _row(
            AdminLogAction.REPORT_PROCESS, PostReport.post_report_processed_at, PostReport.post_report_processed_by,
            AdminLogTarget.POST, PostReport.post_id, cast(PostReport.post_report_status, String)  # RESOLVED / REJECTED
        ).where(PostReport.post_report_processed_at.is_not(None), PostReport.post_report_processed_by.is_not(None)),
        AdminLogAction.POST_DELETE: _row(
            AdminLogAction.POST_DELETE, Post.post_deleted_at, Post.post_deleted_by,
            AdminLogTarget.POST, Post.post_id, Post.post_title
        ).where(Post.post_deleted_at.is_not(None), Post.post_deleted_by.is_not(None)),
        AdminLogAction.INQUIRY_ANSWER: _row(
            AdminLogAction.INQUIRY_ANSWER, Inquiry.inquiry_answered_at, Inquiry.inquiry_answered_by,
            AdminLogTarget.INQUIRY, Inquiry.inquiry_id, Inquiry.inquiry_title
        ).where(Inquiry.inquiry_answered_at.is_not(None), Inquiry.inquiry_answered_by.is_not(None)),
        AdminLogAction.NOTICE_CREATE: _row(
            AdminLogAction.NOTICE_CREATE, Notice.notice_created_at, Notice.admin_id,
            AdminLogTarget.NOTICE, Notice.notice_id, Notice.notice_title
        ),
    }

    if action is not None:
        return parts[action]
    return union_all(*parts.values())


def get_admin_log_repository(db: AsyncSession = Depends(get_postgresql_db)):
    return AdminLogRepository(db)
