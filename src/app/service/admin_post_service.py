from fastapi import Depends, HTTPException, status

from app.repository.admin_post_repository import AdminPostRepository, get_admin_post_repository
from app.repository.post_report_repository import PostReportRepository, get_post_report_repository
from app.enum.post_report_enum import PostReportStatus
from app.schema.common_schema import PageResponseDTO
from app.schema.admin_post_schema import AdminPostListResponseDTO, AdminReportProcessDTO
from app.schema.post_report_schema import PostReportAdminResponseDTO


# 관리자 글 관리 + 신고 처리 (예외처리, 트랜잭션 관리)
class AdminPostService:

    def __init__(self, post_repo: AdminPostRepository, report_repo: PostReportRepository):
        self.post_repo = post_repo
        self.report_repo = report_repo

    # 1. 글 목록 (전체 / 신고된 글)
    async def get_post_list(
        self, page: int, size: int, reported_only: bool = False, search: str | None = None
    ) -> PageResponseDTO[AdminPostListResponseDTO]:
        offset = _calc_offset(page, size)
        rows, total = await self.post_repo.find_posts_for_admin(offset, size, reported_only, search)

        items = []
        for post, report_count, pending_count in rows:
            dto = AdminPostListResponseDTO.model_validate(post)
            dto.report_count = report_count
            dto.pending_report_count = pending_count
            items.append(dto)

        return _build_page(items, total, offset, size)

    # 2. 신고 목록 (처리 상태별, 특정 글만도 가능)
    async def get_report_list(
        self,
        page: int,
        size: int,
        report_status: PostReportStatus | None = None,
        post_id: int | None = None
    ) -> PageResponseDTO[PostReportAdminResponseDTO]:
        offset = _calc_offset(page, size)
        reports, total = await self.report_repo.find_reports_by_paging(offset, size, report_status, post_id)
        items = [PostReportAdminResponseDTO.model_validate(r) for r in reports]
        return _build_page(items, total, offset, size)

    # 3. 신고 처리 (처리 완료 / 반려)
    async def process_report(
        self, post_report_id: int, admin_id: int, process_dto: AdminReportProcessDTO
    ) -> PostReportAdminResponseDTO:
        if process_dto.post_report_status == PostReportStatus.PENDING:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="처리 상태는 RESOLVED 또는 REJECTED만 가능합니다."
            )

        report = await self.report_repo.get_by_id(post_report_id)
        if report is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="신고 내역이 없습니다."
            )

        await self.report_repo.process_report(post_report_id, admin_id, process_dto.post_report_status)
        await self.report_repo.db.commit()

        # 바뀐 값(상태·처리 관리자)으로 다시 조회해서 리턴
        self.report_repo.db.expire(report)
        updated = await self.report_repo.get_by_id(post_report_id)
        return PostReportAdminResponseDTO.model_validate(updated)

    # 4. 글 삭제 (관리자) + 그 글의 대기 중인 신고는 처리 완료로
    async def delete_post(self, post_id: int, admin_id: int) -> int:
        if await self.post_repo.get_post(post_id) is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="게시글이 없거나 이미 삭제되었습니다."
            )

        await self.post_repo.delete_post(post_id, admin_id)
        resolved_count = await self.report_repo.resolve_pending_reports_by_post(post_id, admin_id)
        await self.report_repo.db.commit()
        return resolved_count


def get_admin_post_service(
    post_repo: AdminPostRepository = Depends(get_admin_post_repository),
    report_repo: PostReportRepository = Depends(get_post_report_repository)
):
    return AdminPostService(post_repo, report_repo)


# 페이지 번호를 1 이상으로 맞추고 offset 계산
def _calc_offset(page: int, size: int) -> int:
    if page < 1:
        page = 1
    return (page - 1) * size


# 목록을 PageResponseDTO로 변환
def _build_page(items: list, total: int, offset: int, size: int) -> PageResponseDTO:
    total_pages = (total + size - 1) // size  # 올림 나눗셈
    return PageResponseDTO(
        total_count=total,
        total_pages=total_pages,
        offset=offset,
        limit=size,
        items=items
    )
