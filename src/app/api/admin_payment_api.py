from fastapi import APIRouter, Depends, Query

from app.schema.common_schema import ApiResponseDTO, PageResponseDTO
from app.schema.admin_schema import AdminClaimDTO
from app.enum.payment_enum import PaymentStatus
from app.schema.admin_payment_schema import AdminPaymentResponseDTO
from app.service.admin_payment_service import AdminPaymentService, get_admin_payment_service
from app.dependencie.admin_dependency import require_admin

# 관리자 결제 관리 (조회만, require_admin)
router = APIRouter()


# 1. 결제 목록 (GET /admin/payments?status=PAID)
@router.get("", summary="[관리자] 결제 목록", response_model=ApiResponseDTO[PageResponseDTO[AdminPaymentResponseDTO]])
async def admin_get_payments(
    page: int = Query(1, ge=1, description="페이지 번호"),
    size: int = Query(10, ge=1, le=50, description="페이지당 개수"),
    status: PaymentStatus | None = Query(None, description="결제 상태 (없으면 전체, READY, PAID, FAILED, CANCELED)"),
    keyword: str | None = Query(None, description="주문번호·닉네임·이메일 검색어"),
    admin: AdminClaimDTO = Depends(require_admin),
    service: AdminPaymentService = Depends(get_admin_payment_service)
):
    data = await service.get_payment_list(page, size, status, keyword)
    return ApiResponseDTO(success=True, message="결제 목록 조회 성공", data=data)
