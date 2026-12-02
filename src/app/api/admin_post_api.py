from fastapi import APIRouter, Depends, Query

from app.schema.common_schema import ApiResponseDTO, PageResponseDTO
from app.schema.admin_schema import AdminClaimDTO
from app.enum.post_report_enum import PostReportStatus
from app.schema.admin_post_schema import AdminPostListResponseDTO, AdminReportProcessDTO
from app.schema.post_report_schema import PostReportAdminResponseDTO
from app.service.admin_post_service import AdminPostService, get_admin_post_service
from app.dependencie.admin_dependency import require_admin

# 관리자 글 관리 + 신고 처리 (전부 require_admin)
# 공지 탭은 /admin/notices 를 사용
router = APIRouter()


# 1. 글 목록 (GET /admin/posts?reported=true)
@router.get("", summary="[관리자] 글 목록", response_model=ApiResponseDTO[PageResponseDTO[AdminPostListResponseDTO]])
async def admin_get_posts(
    page: int = Query(1, ge=1, description="페이지 번호"),
    size: int = Query(10, ge=1, le=50, description="페이지당 개수"),
    reported: bool = Query(False, description="true면 처리 안 한 신고가 있는 글만 (신고된 글 탭)"),
    keyword: str | None = Query(None, description="제목·내용 검색어"),
    admin: AdminClaimDTO = Depends(require_admin),
    service: AdminPostService = Depends(get_admin_post_service)
):
    data = await service.get_post_list(page, size, reported, keyword)
    return ApiResponseDTO(success=True, message="글 목록 조회 성공", data=data)


# 2. 신고 목록 (GET /admin/posts/reports?status=PENDING&post_id=3)
@router.get("/reports", summary="[관리자] 신고 목록", response_model=ApiResponseDTO[PageResponseDTO[PostReportAdminResponseDTO]])
async def admin_get_reports(
    page: int = Query(1, ge=1, description="페이지 번호"),
    size: int = Query(10, ge=1, le=50, description="페이지당 개수"),
    status: PostReportStatus | None = Query(None, description="처리 상태 (없으면 전체, PENDING, RESOLVED, REJECTED)"),
    post_id: int | None = Query(None, description="특정 글의 신고만 보기"),
    admin: AdminClaimDTO = Depends(require_admin),
    service: AdminPostService = Depends(get_admin_post_service)
):
    data = await service.get_report_list(page, size, status, post_id)
    return ApiResponseDTO(success=True, message="신고 목록 조회 성공", data=data)


# 3. 신고 처리 (PATCH /admin/posts/reports/{post_report_id})
@router.patch("/reports/{post_report_id}", summary="[관리자] 신고 처리", response_model=ApiResponseDTO[PostReportAdminResponseDTO])
async def admin_process_report(
    post_report_id: int,
    process_dto: AdminReportProcessDTO,
    admin: AdminClaimDTO = Depends(require_admin),
    service: AdminPostService = Depends(get_admin_post_service)
):
    data = await service.process_report(post_report_id, admin.admin_id, process_dto)
    return ApiResponseDTO(success=True, message="신고 처리 완료", data=data)


# 4. 글 삭제 (DELETE /admin/posts/{post_id}) - 대기 중인 신고는 처리 완료로 바뀜
@router.delete("/{post_id}", summary="[관리자] 글 삭제", response_model=ApiResponseDTO[int])
async def admin_delete_post(
    post_id: int,
    admin: AdminClaimDTO = Depends(require_admin),
    service: AdminPostService = Depends(get_admin_post_service)
):
    resolved_count = await service.delete_post(post_id, admin.admin_id)
    return ApiResponseDTO(
        success=True,
        message="글 삭제 완료",
        data=resolved_count  # 함께 처리 완료된 신고 수
    )
