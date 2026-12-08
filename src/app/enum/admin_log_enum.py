import enum


# 관리자 작업 기록 종류 (각 테이블에 남아 있는 처리 기록을 모아서 보여줌)
class AdminLogAction(str, enum.Enum):
    WARN = "WARN"                          # 경고 (user_warning)
    WARNING_CANCEL = "WARNING_CANCEL"      # 경고 취소 (user_warning)
    SANCTION_RELEASE = "SANCTION_RELEASE"  # 정지 해제 (user_sanction, 회원별 마지막 해제만)
    REPORT_PROCESS = "REPORT_PROCESS"      # 신고 처리 (post_report)
    POST_DELETE = "POST_DELETE"            # 관리자 글 삭제 (posts.post_deleted_by)
    INQUIRY_ANSWER = "INQUIRY_ANSWER"      # 문의 답변 (inquiry)
    NOTICE_CREATE = "NOTICE_CREATE"        # 공지 작성 (notices)


# 작업 대상 종류
class AdminLogTarget(str, enum.Enum):
    USER = "USER"
    POST = "POST"
    INQUIRY = "INQUIRY"
    NOTICE = "NOTICE"
