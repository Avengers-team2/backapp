from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))

# 경고 몇 회마다 한 단계 올라가는지
WARNINGS_PER_LEVEL = 3

# 단계별 정지 일수 (1단계 7일, 2단계 30일, 3단계 1년)
SUSPENSION_DAYS = {1: 7, 2: 30, 3: 365}

# 이 단계부터는 영구정지 (경고 12회). 영구정지를 해제한 뒤 다시 3회 쌓이면 또 영구정지
PERMANENT_LEVEL = 4


# 1) 유효 경고 수 -> 단계 (3회=1, 6회=2, 9회=3, 12회=4, 15회=5 ...)
def level_for(warning_count: int) -> int:
    return max(warning_count, 0) // WARNINGS_PER_LEVEL


# 2) 지금 정지 중인지 (영구정지이거나, 정지 종료 일시가 아직 안 지났으면)
def is_suspended(is_permanent: bool, suspended_until: datetime | None, now: datetime) -> bool:
    if is_permanent:
        return True
    return suspended_until is not None and suspended_until > now


# 3) 새 단계에 맞는 정지 계산 -> (영구정지 여부, 정지 종료 일시)
#    1) 영구정지 단계 이상이면 (True, None)
#    2) 이미 기간 정지 중이면 그 정지가 끝나는 날부터 이어서, 아니면 지금부터
#    3) 시작 시각 + 단계별 일수
def next_suspension(
    level: int, current_until: datetime | None, now: datetime
) -> tuple[bool, datetime | None]:
    if level >= PERMANENT_LEVEL:
        return True, None

    start = current_until if current_until is not None and current_until > now else now
    return False, start + timedelta(days=SUSPENSION_DAYS[level])


# 4) 글·댓글 작성 막을 때 보여줄 문구
def suspension_message(is_permanent: bool, suspended_until: datetime | None) -> str:
    if is_permanent:
        return "경고 누적으로 영구 정지된 계정이라 글·댓글을 작성할 수 없습니다. 이의가 있으면 문의하기(기타)로 남겨 주세요."

    until_text = suspended_until.astimezone(KST).strftime("%Y-%m-%d %H:%M")
    return f"경고 누적으로 {until_text}까지 글·댓글을 작성할 수 없습니다. 이의가 있으면 문의하기(기타)로 남겨 주세요."
