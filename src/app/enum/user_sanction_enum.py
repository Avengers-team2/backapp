import enum


# 관리자 제재 회원 목록 탭
class SanctionStatusFilter(str, enum.Enum):
    ALL = "ALL"              # 전체 (신고받은 글이 있거나 경고 기록이 있는 작성자)
    WARNED = "WARNED"        # 경고 중 (유효 경고가 있지만 지금 정지는 아님)
    SUSPENDED = "SUSPENDED"  # 기간 정지 중
    PERMANENT = "PERMANENT"  # 영구정지
