from fastapi import APIRouter, Depends, Query

from app.schema.common_schema import ApiResponseDTO, PageResponseDTO
from app.schema.user_schema import UserClaimDTO
from app.schema.inquiry_schema import (
    InquiryCreateDTO, InquiryListResponseDTO, InquiryDetailResponseDTO
)
from app.service.inquiry_service import InquiryService, get_inquiry_service
from app.dependencie.auth_dependency import get_current_user

# 회원용 문의 (로그인 필요)
router = APIRouter()


# 1. 문의 작성 (POST /inquiries)
@router.post("", summary="문의 작성", response_model=ApiResponseDTO[int])
async def create_inquiry(
    inquiry: InquiryCreateDTO,
    user: UserClaimDTO = Depends(get_current_user),
    service: InquiryService = Depends(get_inquiry_service)
):
    inquiry_id = await service.create_inquiry(user.user_id, inquiry)
    return ApiResponseDTO(
        success=True, 
        message="문의 작성 성공", 
        data=inquiry_id
    )


# 2. 내 문의 목록 (GET /inquiries/me)
@router.get("/me", summary="내 문의 목록", response_model=ApiResponseDTO[PageResponseDTO[InquiryListResponseDTO]])
async def get_my_inquiries(
    page: int = Query(1, ge=1, description="페이지 번호"),
    size: int = Query(10, ge=1, le=50, description="페이지당 개수"),
    user: UserClaimDTO = Depends(get_current_user),
    service: InquiryService = Depends(get_inquiry_service)
):
    data = await service.get_my_inquiries(user.user_id, page, size)
    return ApiResponseDTO(
        success=True,
        message="내 문의 목록 조회 성공",
        data=data
    )


# 3. 내 문의 상세 (GET /inquiries/{inquiry_id}) - "/me"보다 아래에 있어야 함
@router.get("/{inquiry_id}", summary="내 문의 상세", response_model=ApiResponseDTO[InquiryDetailResponseDTO])
async def get_my_inquiry(
    inquiry_id: int,
    user: UserClaimDTO = Depends(get_current_user),
    service: InquiryService = Depends(get_inquiry_service)
):
    data = await service.get_my_inquiry_detail(user.user_id, inquiry_id)
    return ApiResponseDTO(
        success=True,
        message="내 문의 상세 조회 성공",
        data=data
    )


# 4. 내 문의 취소 (PATCH /inquiries/{inquiry_id}/cancel) - 답변 대기 중일 때만
@router.patch("/{inquiry_id}/cancel", summary="내 문의 취소", response_model=ApiResponseDTO[None])
async def cancel_my_inquiry(
    inquiry_id: int,
    user: UserClaimDTO = Depends(get_current_user),
    service: InquiryService = Depends(get_inquiry_service)
):
    await service.cancel_my_inquiry(user.user_id, inquiry_id)
    return ApiResponseDTO(
        success=True,
        message="문의 취소 성공"
    )
