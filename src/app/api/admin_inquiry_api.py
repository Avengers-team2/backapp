from fastapi import APIRouter, Depends, Query

from app.schema.common_schema import ApiResponseDTO, PageResponseDTO
from app.schema.admin_schema import AdminClaimDTO
from app.enum.inquiry_enum import InquiryStatus
from app.schema.inquiry_schema import (
    InquiryAnswerDTO, InquiryAdminListResponseDTO, InquiryAdminDetailResponseDTO
)
from app.service.inquiry_service import InquiryService, get_inquiry_service
from app.dependencie.admin_dependency import require_admin

# 관리자용 문의 관리 (전부 require_admin)
router = APIRouter()


# 1. 문의 목록 (GET /admin/inquiries?status=WAITING)
@router.get("", summary="[관리자] 문의 목록", response_model=ApiResponseDTO[PageResponseDTO[InquiryAdminListResponseDTO]])
async def admin_get_inquiries(
    page: int = Query(1, ge=1, description="페이지 번호"),
    size: int = Query(10, ge=1, le=50, description="페이지당 개수"),
    status: InquiryStatus | None = Query(None, description="답변 상태 (없으면 전체, WAITING, ANSWERED)"),
    keyword: str | None = Query(None, description="제목·내용 검색어"),
    admin: AdminClaimDTO = Depends(require_admin),
    service: InquiryService = Depends(get_inquiry_service)
):
    data = await service.get_inquiry_list(page, size, status, keyword)
    return ApiResponseDTO(
        success=True,
        message="문의 목록 조회 성공", 
        data=data
    )

# 2. 문의 상세 (GET /admin/inquiries/{inquiry_id})
@router.get("/{inquiry_id}", summary="[관리자] 문의 상세", response_model=ApiResponseDTO[InquiryAdminDetailResponseDTO])
async def admin_get_inquiry(
    inquiry_id: int,
    admin: AdminClaimDTO = Depends(require_admin),
    service: InquiryService = Depends(get_inquiry_service)
):
    data = await service.get_inquiry_detail(inquiry_id)
    return ApiResponseDTO(
        success=True,
        message="문의 상세 조회 성공", 
        data=data
    )


# 3. 답변 작성 (PUT /admin/inquiries/{inquiry_id}/answer) - 다시 보내면 답변 수정
@router.put("/{inquiry_id}/answer", summary="[관리자] 문의 답변", response_model=ApiResponseDTO[None])
async def admin_answer_inquiry(
    inquiry_id: int,
    answer: InquiryAnswerDTO,
    admin: AdminClaimDTO = Depends(require_admin),
    service: InquiryService = Depends(get_inquiry_service)
):
    await service.answer_inquiry(inquiry_id, admin.admin_id, answer)
    return ApiResponseDTO(
        success=True, 
        message="문의 답변 등록 성공"
    )