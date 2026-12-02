import enum

class PostReportReason(str, enum.Enum):
    SPAM = "SPAM"        # 스팸·광고
    ABUSE = "ABUSE"      # 욕설·비방
    ADULT = "ADULT"      # 음란·선정적인 내용
    PRIVACY = "PRIVACY"  # 개인정보 노출
    ETC = "ETC"          # 기타

class PostReportStatus(str, enum.Enum):
    PENDING = "PENDING"    # 처리 대기
    RESOLVED = "RESOLVED"  # 처리 완료
    REJECTED = "REJECTED"  # 반려
