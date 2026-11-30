"""
상권×업종 예측 (임시 빈 껍데기)

옛 ML 패키지(app/data/analysis)를 쓰던 코드는 모두 지웠다.
새 모델(app/weights/sales_model.pth, closure_model.pth) 연결 때 아래 함수들을 다시 채운다.
지금은 모두 None 을 돌려주므로, 이 함수를 쓰는 기능은 '모델 없음' 상태로 동작한다.
"""


def sales_area_codes() -> set | None:
    """매출 데이터가 있는 상권 코드들. 모델 연결 전이라 None"""
    return None


def list_industries(trdar_cd: str) -> list | None:
    """상권 기준 업종 목록과 상태. 모델 연결 전이라 None"""
    return None


def get_model_store_count(trdar_cd: str, industry_cd: str) -> dict | None:
    """모델 기준 점포 수. 모델 연결 전이라 None"""
    return None


def industry_name(industry_cd: str) -> str | None:
    """모델 업종 이름. 모델 연결 전이라 None"""
    return None
