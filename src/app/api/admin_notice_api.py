from fastapi import APIRouter, Depends, Query

from app.schema.common_schema import ApiResponseDTO, PageResponseDTO
from app.schema.admin_schema import AdminClaimDTO
from app.schema.notice_schema import (
    NoticeCreateDTO, NoticeUpdateDTO, NoticeListResponseDTO, NoticeDetailResponseDTO
)
from app.service.notice_service import NoticeService, get_notice_service
from app.dependencie.admin_dependency import require_admin

# 관리자용 공지 관리 (전부 require_admin)
router = APIRouter()


# 1. 공지 목록 (GET /admin/notices)
@router.get("", summary="[관리자] 공지 목록", response_model=ApiResponseDTO[PageResponseDTO[NoticeListResponseDTO]])
async def admin_get_notices(
    page: int = Query(1, ge=1, description="페이지 번호"),
    size: int = Query(10, ge=1, le=50, description="페이지당 개수"),
    keyword: str | None = Query(None, description="제목·내용 검색어"),
    admin: AdminClaimDTO = Depends(require_admin),
    service: NoticeService = Depends(get_notice_service)
):
    data = await service.get_notice_list(page, size, keyword)
    return ApiResponseDTO(success=True, message="공지 목록 조회 성공", data=data)


# 2. 공지 상세 (GET /admin/notices/{notice_id}) - 관리자는 조회수 안 올림
@router.get("/{notice_id}", summary="[관리자] 공지 상세", response_model=ApiResponseDTO[NoticeDetailResponseDTO])
async def admin_get_notice(
    notice_id: int,
    admin: AdminClaimDTO = Depends(require_admin),
    service: NoticeService = Depends(get_notice_service)
):
    data = await service.get_notice_detail(notice_id, increase_view=False)
    return ApiResponseDTO(success=True, message="공지 상세 조회 성공", data=data)


# 3. 공지 작성 (POST /admin/notices)
@router.post("", summary="[관리자] 공지 작성", response_model=ApiResponseDTO[int])
async def admin_create_notice(
    notice: NoticeCreateDTO,
    admin: AdminClaimDTO = Depends(require_admin),
    service: NoticeService = Depends(get_notice_service)
):
    notice_id = await service.create_notice(admin.admin_id, notice)
    return ApiResponseDTO(success=True, message="공지 작성 성공", data=notice_id)


# 4. 공지 수정 (PUT /admin/notices/{notice_id})
@router.put("/{notice_id}", summary="[관리자] 공지 수정", response_model=ApiResponseDTO[None])
async def admin_update_notice(
    notice_id: int,
    notice: NoticeUpdateDTO,
    admin: AdminClaimDTO = Depends(require_admin),
    service: NoticeService = Depends(get_notice_service)
):
    await service.update_notice(notice_id, notice)
    return ApiResponseDTO(success=True, message="공지 수정 성공")


# 5. 공지 삭제 (DELETE /admin/notices/{notice_id})
@router.delete("/{notice_id}", summary="[관리자] 공지 삭제", response_model=ApiResponseDTO[None])
async def admin_delete_notice(
    notice_id: int,
    admin: AdminClaimDTO = Depends(require_admin),
    service: NoticeService = Depends(get_notice_service)
):
    await service.delete_notice(notice_id)
    return ApiResponseDTO(success=True, message="공지 삭제 성공")
