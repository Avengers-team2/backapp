from datetime import datetime, time
from typing import Literal
from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator
from pydantic.alias_generators import to_camel


# VO
class AnalysisInputVO(BaseModel):
    input_id: int
    user_id: int
    input_trdar_cd: str
    input_industry_large: str | None = None
    input_industry_mid: str | None = None
    input_industry_small: str
    input_store_size: str | None = None
    input_is_franchise: bool | None = None
    input_franchise_brand: str | None = None
    input_opening_time: time | None = None
    input_closing_time: time | None = None
    input_operating_days: str | None = None
    input_target_ages: str | None = None
    input_target_gender: str | None = None
    input_extra_note: str | None = None
    input_use_purpose: str | None = None
    input_requested_at: datetime 
    input_deposit_budget: int | None = None
    input_monthly_rent_max: int | None = None
    input_interior_budget_max: int | None = None

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, from_attributes=True)


# DTO
# 각 항목은 영문 이름(trdar_cd 등)과 프론트 한글 이름(상권_코드 등) 둘 다 받는다.
class AnalysisInputCreateDTO(BaseModel):
    trdar_cd: str = Field(validation_alias=AliasChoices("trdar_cd", "상권_코드"), pattern=r"^\d+$", max_length=20)  # 상권 코드 (숫자 문자열 또는 정수)
    industry_code: str = Field(validation_alias=AliasChoices("industry_code", "업종_소분류"), min_length=1, max_length=10)  # 업종 소분류 코드 (예: CS300009)
    deposit_min: int | None = Field(default=None, validation_alias=AliasChoices("deposit_min", "예산_최소"), ge=0)  # 저장만 하고 계산에는 쓰지 않는다
    deposit_max: int = Field(validation_alias=AliasChoices("deposit_max", "예산_최대"), gt=0)  # 예산 최대값 (만원, 필수). 저장만 하고 계산에는 쓰지 않는다
    monthly_rent_max: int | None = Field(default=None, ge=0)
    interior_budget_max: int | None = Field(default=None, ge=0)
    store_size: str | None = Field(default=None, validation_alias=AliasChoices("store_size", "매장_규모"))  # 소/중/대 (저장만)
    operating_times: list[str] = Field(default=[], validation_alias=AliasChoices("operating_times", "운영_시간대"))  # 새벽/오전/오후/저녁. 빈 목록 = 4구간 전체
    operating_days: list[str] = Field(default=[], validation_alias=AliasChoices("operating_days", "영업_요일"))  # 월~일. 빈 목록 = 7일 전체
    target_ages: list[str] | str = Field(default=[], validation_alias=AliasChoices("target_ages", "타깃_연령대"))  # 청년/중년/장년 목록, 또는 "상관없음" (빈 목록도 전체)
    target_gender: Literal["남성", "여성", "상관없음"] = Field(validation_alias=AliasChoices("target_gender", "타깃_성별"))  # 필수. 남성/여성/상관없음
    business_status: str | None = Field(default=None, validation_alias=AliasChoices("business_status", "분석_목적"), max_length=30)  # 선택 항목. 비워도 된다 (저장만)
    is_franchise: Literal["예", "아니오"] | None = Field(default=None, validation_alias=AliasChoices("is_franchise", "프랜차이즈_여부"))  # 예 / 아니오
    franchise_brand: str | None = Field(default=None, max_length=100)
    extra_note: str | None = Field(default=None, max_length=500)

    @field_validator("trdar_cd", mode="before")
    @classmethod
    def _code_to_str(cls, v):
        return str(v) if isinstance(v, int) else v


class AreaSearchResponseDTO(BaseModel):
    code: str
    name: str
    gu: str
    dong: str
    # 지도 이동용 중심 좌표 (폴리곤 파일이 없으면 None)
    center_lat: float | None = None
    center_lng: float | None = None
    # 매출 데이터가 있는 상권인지. False 면 점수 없이 정보판만 나간다 (모델을 못 불러오면 None)
    has_sales_data: bool | None = None


class AreaPolygonResponseDTO(BaseModel):
    code: str
    name: str
    type_name: str
    gu: str
    dong: str
    area_m2: int
    center_lat: float
    center_lng: float
    distance_m: int  # 검색 좌표에서 상권 경계까지 거리(m). 상권 안이면 0
    geometry: dict   # 표준 GeoJSON Polygon / MultiPolygon, 좌표 순서는 [경도, 위도]
    # 카카오지도용: [폴리곤][고리][점{lat, lng}]. 고리의 첫 번째는 바깥 경계, 나머지는 구멍
    kakao_polygons: list[list[list[dict[str, float]]]]


class AreaLocateResponseDTO(BaseModel):
    matched: str  # inside(상권 안) / nearby(근처 상권) / none(없음)
    items: list[AreaPolygonResponseDTO]


class BrandSearchResponseDTO(BaseModel):
    id: str
    name: str
    category: str
    alias_of: str | None = None
    disclosure_url: str | None = None
