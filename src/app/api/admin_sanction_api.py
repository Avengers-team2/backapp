from fastapi import APIRouter, Depends, Query

from app.schema.common_schema import ApiResponseDTO, PageResponseDTO
from app.schema.admin_schema import AdminClaimDTO
from app.enum.user_sanction_enum import SanctionStatusFilter
from app.schema.user_sanction_schema import (
    SanctionStateDTO,
    SanctionUserListItemDTO,
    SanctionUserDetailDTO,
    SanctionReleaseDTO,
    WarningCancelDTO,
)
from app.service.user_sanction_service import UserSanctionService, get_user_sanction_service
from app.dependencie.admin_dependency import require_admin

# 관리자 '제재 회원' 카테고리 (전부 require_admin)
# 경고 주기는 글 기준이라 /admin/posts/{post_id}/warnings 에 있음
router = APIRouter()


# 1. 제재 회원 목록 (GET /admin/sanctions?status=SUSPENDED)
@router.get("", summary="[관리자] 제재 회원 목록", response_model=ApiResponseDTO[PageResponseDTO[SanctionUserListItemDTO]])
async def admin_get_sanction_users(
    page: int = Query(1, ge=1, description="페이지 번호"),
    size: int = Query(10, ge=1, le=50, description="페이지당 개수"),
    status: SanctionStatusFilter = Query(SanctionStatusFilter.ALL, description="ALL, WARNED(경고 중), SUSPENDED(기간 정지), PERMANENT(영구정지)"),
    keyword: str | None = Query(None, description="닉네임·이메일 검색어"),
    admin: AdminClaimDTO = Depends(require_admin),
    service: UserSanctionService = Depends(get_user_sanction_service)
):
    data = await service.get_sanction_users(page, size, status, keyword)
    return ApiResponseDTO(success=True, message="제재 회원 목록 조회 성공", data=data)


# 2. 제재 회원 상세 (GET /admin/sanctions/{user_id}) - 제재 상태, 경고 내역, 문의 목록
@router.get("/{user_id}", summary="[관리자] 제재 회원 상세", response_model=ApiResponseDTO[SanctionUserDetailDTO])
async def admin_get_sanction_user(
    user_id: int,
    admin: AdminClaimDTO = Depends(require_admin),
    service: UserSanctionService = Depends(get_user_sanction_service)
):
    data = await service.get_sanction_user_detail(user_id)
    return ApiResponseDTO(success=True, message="제재 회원 상세 조회 성공", data=data)


# 3. 정지 해제 (POST /admin/sanctions/{user_id}/release) - 경고 수는 그대로, 지금 정지만 끝냄
@router.post("/{user_id}/release", summary="[관리자] 정지 해제", response_model=ApiResponseDTO[SanctionStateDTO])
async def admin_release_sanction(
    user_id: int,
    release_dto: SanctionReleaseDTO,
    admin: AdminClaimDTO = Depends(require_admin),
    service: UserSanctionService = Depends(get_user_sanction_service)
):
    data = await service.release(user_id, admin.admin_id, release_dto.release_reason)
    return ApiResponseDTO(success=True, message="정지 해제 완료", data=data)


# 4. 경고 취소 (POST /admin/sanctions/{user_id}/warnings/{warning_id}/cancel) - 억울한 경고
@router.post(
    "/{user_id}/warnings/{warning_id}/cancel",
    summary="[관리자] 경고 취소",
    response_model=ApiResponseDTO[SanctionStateDTO]
)
async def admin_cancel_warning(
    user_id: int,
    warning_id: int,
    cancel_dto: WarningCancelDTO,
    admin: AdminClaimDTO = Depends(require_admin),
    service: UserSanctionService = Depends(get_user_sanction_service)
):
    data = await service.cancel_warning(user_id, warning_id, admin.admin_id, cancel_dto.cancel_reason)
    return ApiResponseDTO(success=True, message="경고 취소 완료", data=data)
