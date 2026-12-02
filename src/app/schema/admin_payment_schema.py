from datetime import datetime
from pydantic import BaseModel, ConfigDict

from app.enum.payment_enum import PaymentStatus


# 결제한 회원 요약
class AdminPaymentUserDTO(BaseModel):
    user_id: int
    user_nickname: str | None = None
    user_email: str

    model_config = ConfigDict(from_attributes=True)


# 관리자 결제 목록 한 줄
class AdminPaymentResponseDTO(BaseModel):
    payment_id: int
    subscription_id: int
    payment_order_id: str
    payment_amount: int
    payment_status: PaymentStatus
    payment_method: str | None = None
    payment_paid_at: datetime
    payment_created_at: datetime | None = None
    user: AdminPaymentUserDTO

    model_config = ConfigDict(from_attributes=True)
