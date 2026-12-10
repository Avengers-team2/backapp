import enum

class InquiryType(str, enum.Enum):
    PAYMENT = "PAYMENT"  # 결제·구독
    SERVICE = "SERVICE"  # 서비스 이용
    ETC = "ETC"          # 기타

class InquiryStatus(str, enum.Enum):
    WAITING = "WAITING"    # 답변 대기
    ANSWERED = "ANSWERED"  # 답변 완료
    CANCELED = "CANCELED"  # 회원이 취소 (답변 불가)
