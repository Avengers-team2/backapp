from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel  # JS 카멜 -> Snake로 변경해서 받기

# VO
class AnalysisVO(BaseModel):
    analysis_id: int
    input_id: int
    analysis_total_score: float | None = None
    analysis_grade: str | None = None
    analysis_sales_score: float | None = None
    analysis_competition_score: float | None = None
    analysis_customer_score: float | None = None
    analysis_time_score: float | None = None
    analysis_closure_score: float | None = None
    analysis_stability_score: float | None = None
    analysis_closure_grade: str | None = None
    analysis_predicted_sales: int | None = None
    analysis_predict_quarter: str | None = None
    analysis_model_version: str | None = None
    analysis_data_quarter: str
    analysis_result_detail: dict | None = None
    analysis_is_saved: bool = False
    analysis_created_at: datetime | None = None

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, from_attributes=True)
        

# 마이페이지 "저장한 상권분석" 목록 한 줄
class SavedAnalysisDTO(BaseModel):
    input_id: int                 # 결과 화면 이동(/analysis/result/{input_id})과 삭제에 사용
    analysis_id: int
    label: str                    # 예: "신사동 가로수길 · 커피 전문점"
    summary: str                  # 예: "강남구 · 커피 전문점 · 창업 준비"
    total_score: float | None = None      # 점수를 낼 수 없는 분석(noData)은 None
    predicted_sales: int | None = None    # 분기(3개월) 합계
    predict_quarter: str | None = None
    analyzed_at: datetime | None = None
    # 결과 화면 링크 쿼리용 (area·areaName·industry·industryCode). 지도 점포 마커·검색창 문구에 쓴다
    trdar_cd: str | None = None
    area_name: str | None = None
    industry_code: str | None = None
    industry_name: str | None = None


# 저장 요청 결과
class SaveStatusDTO(BaseModel):
    input_id: int
    is_saved: bool


# 선택 삭제 요청 / 결과
class SavedAnalysisDeleteDTO(BaseModel):
    input_ids: list[int] = Field(min_length=1, max_length=100)


class SavedAnalysisDeleteResultDTO(BaseModel):
    deleted_input_ids: list[int]  # 실제로 목록에서 빠진 것만 (남의 것·없는 것은 제외)
