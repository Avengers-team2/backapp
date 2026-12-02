from fastapi import Depends

from app.repository.admin_payment_repository import AdminPaymentRepository, get_admin_payment_repository
from app.enum.payment_enum import PaymentStatus
from app.schema.common_schema import PageResponseDTO
from app.schema.admin_payment_schema import AdminPaymentResponseDTO, AdminPaymentUserDTO


# 관리자 결제 조회
class AdminPaymentService:

    def __init__(self, payment_repo: AdminPaymentRepository):
        self.payment_repo = payment_repo

    # 1. 결제 목록 (상태별)
    async def get_payment_list(
        self,
        page: int,
        size: int,
        payment_status: PaymentStatus | None = None,
        search: str | None = None
    ) -> PageResponseDTO[AdminPaymentResponseDTO]:
        offset = _calc_offset(page, size)
        rows, total = await self.payment_repo.find_payments_by_paging(offset, size, payment_status, search)

        items = [
            AdminPaymentResponseDTO(
                payment_id=payment.payment_id,
                subscription_id=payment.subscription_id,
                payment_order_id=payment.payment_order_id,
                payment_amount=int(payment.payment_amount),
                payment_status=payment.payment_status,
                payment_method=payment.payment_method,
                payment_paid_at=payment.payment_paid_at,
                payment_created_at=payment.payment_created_at,
                user=AdminPaymentUserDTO.model_validate(user)
            )
            for payment, user in rows
        ]

        total_pages = (total + size - 1) // size  # 올림 나눗셈
        return PageResponseDTO(
            total_count=total,
            total_pages=total_pages,
            offset=offset,
            limit=size,
            items=items
        )


def get_admin_payment_service(payment_repo: AdminPaymentRepository = Depends(get_admin_payment_repository)):
    return AdminPaymentService(payment_repo)


# 페이지 번호를 1 이상으로 맞추고 offset 계산
def _calc_offset(page: int, size: int) -> int:
    if page < 1:
        page = 1
    return (page - 1) * size
