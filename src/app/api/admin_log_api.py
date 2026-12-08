from fastapi import APIRouter, Depends, Query

from app.schema.common_schema import ApiResponseDTO, PageResponseDTO
from app.enum.admin_log_enum import AdminLogAction
from app.schema.admin_log_schema import AdminLogResponseDTO
from app.service.admin_log_service import AdminLogService, get_admin_log_service
from app.dependencie.admin_dependency import require_admin

# 관리자 '작업 기록' 카테고리 (전부 require_admin)
router = APIRouter(dependencies=[Depends(require_admin)])


# 1. 작업 기록 목록 (GET /admin/logs?action=WARN)
@router.get("", summary="[관리자] 작업 기록 목록", response_model=ApiResponseDTO[PageResponseDTO[AdminLogResponseDTO]])
async def admin_get_logs(
    page: int = Query(1, ge=1, description="페이지 번호"),
    size: int = Query(10, ge=1, le=50, description="페이지당 개수"),
    action: AdminLogAction | None = Query(
        None,
        description="작업 종류 (없으면 전체, WARN, WARNING_CANCEL, SANCTION_RELEASE, REPORT_PROCESS, POST_DELETE, INQUIRY_ANSWER, NOTICE_CREATE)"
    ),
    service: AdminLogService = Depends(get_admin_log_service)
):
    data = await service.get_log_list(page, size, action)
    return ApiResponseDTO(success=True, message="작업 기록 조회 성공", data=data)
