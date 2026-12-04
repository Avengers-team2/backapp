import asyncio

from fastapi import Depends, HTTPException, status

from app.service.analysis_engine_service import MODEL_VERSION
from app.service.analysis_engine_service import area_codes_with_data, industries_for_area
from app.service.analysis_engine_service import resolve_area
from app.service.analysis_engine_service import next_quarter
from app.service.analysis_engine_service import UnknownIndustry
from app.service.analysis_engine_service import (
    ALL_DAYS,
    all_codes,
    group_of,
    ALL_SLOTS,
    ANY,
    ForecastInput,
    InvalidCondition,
    build_condition,
    previous_quarter_code,
    run_forecast,
)
from app.infrastructure.external.franchise_api import BrandApiError, load_brands
from app.repository.analysis_input_repository import AnalysisInputRepository, get_analysis_input_repository
from app.schema.support_schema import MyAnalysisOptionDTO
from app.schema.analysis_schema import SavedAnalysisDTO, SaveStatusDTO, SavedAnalysisDeleteResultDTO
from app.schema.analysis_input_schema import (
    AnalysisInputCreateDTO,
    AreaLocateResponseDTO,
    AreaPolygonResponseDTO,
    AreaSearchResponseDTO,
    BrandSearchResponseDTO,
)
from app.infrastructure.external.store_api import StoreApiError
from app.service import analysis_insights as insights
from app.util.industry_map_util import front_industries_by_code, label_by_code, to_industry_code
from app.util.store_industry_map import has_rule
from app.util.trdar_store_util import classify_stores, get_area_stores
from app.util.trdar_geo_util import areas_in_bounds, find_trdar_by_point, get_trdar_center, get_trdar_polygon, is_geo_data_loaded
from app.util.trdar_util import exists_trdar, find_trdar, load_trdar_list, normalize, search_trdar

FRANCHISE_MAP = {"예": True, "아니오": False}

SEARCH_LIMIT = 8
MY_ANALYSIS_LIMIT = 10
# 프론트 예산 입력은 만원 단위다. DB 의 금액은 원 단위이므로 저장할 때 1만을 곱한다
MANWON = 10_000


def _load_context_or_none():
    """점수용 추가 데이터. DB 를 못 읽으면 None (해당 항목만 점수 없이 사유를 보여준다)."""
    from app.service.analysis_engine_service import load_context
    try:
        return load_context()
    except Exception:
        return None


def _load_model_or_none():
    """최종모델2 (final_model2_10.pth). 파일이 없거나 깨졌으면 None."""
    from app.service.analysis_engine_service import load_model
    try:
        return load_model()
    except Exception:
        return None


def _build_ai_comment(result: dict) -> str | None:
    """분석 결과 값을 Gemini에 보내 자연어 해설을 받는다. 프롬프트는 app/llm_prompt/analysis_engine_prompt.md.
    키가 없거나 호출이 실패하면 None을 돌려준다 (분석 결과 자체는 영향을 받지 않는다)."""
    import json
    import logging
    from pathlib import Path

    try:
        prompt_path = Path(__file__).resolve().parents[1] / "llm_prompt" / "analysis_engine_prompt.md"
        system_prompt = prompt_path.read_text(encoding="utf-8")
        keys = ("선택_상권_이름", "예측_매출_합계", "기준_분기_실제_매출", "서울_상위", "점수",
                "항목별_점수", "대체_상권", "추가_정보")
        payload = {k: result.get(k) for k in keys}
        from langchain_core.messages import HumanMessage, SystemMessage
        from app.infrastructure.llm import get_area_llm
        reply = get_area_llm().invoke([
            SystemMessage(content=system_prompt),
            HumanMessage(content=json.dumps(payload, ensure_ascii=False, default=str)),
        ])
        text = reply.content if isinstance(reply.content, str) else "".join(
            part.get("text", "") for part in reply.content if isinstance(part, dict))
        return text.strip() or None
    except Exception as e:
        logging.getLogger(__name__).warning("AI 해설 생성 실패: %s", e)
        return None


def _substitute_info(selected_code, chosen: dict) -> dict | None:
    """선택한 상권과 실제로 계산한 상권이 다를 때만 알려 준다 (이름 포함)"""
    if str(chosen["code"]) == str(selected_code):
        return None
    names = {a["code"]: a["name"] for a in load_trdar_list()}
    center = get_trdar_center(str(chosen["code"]))
    selected_center = get_trdar_center(str(selected_code))
    # 두 상권이 함께 보이도록 지도 범위 (남, 서, 북, 동). 여백 약 0.02도
    bounds = None
    points = [c for c in (center, selected_center) if c is not None]
    if points:
        lats = [p[0] for p in points]
        lngs = [p[1] for p in points]
        bounds = {"south": min(lats) - 0.02, "west": min(lngs) - 0.02,
                  "north": max(lats) + 0.02, "east": max(lngs) + 0.02}
    return {
        "선택_상권_코드": str(selected_code),
        "선택_상권_중심": None if selected_center is None else {"lat": selected_center[0], "lng": selected_center[1]},
        "계산_상권_코드": str(chosen["code"]),
        "계산_상권_이름": names.get(str(chosen["code"])),
        "계산_상권_중심": None if center is None else {"lat": center[0], "lng": center[1]},
        "지도_범위": bounds,
        "폴리곤_API": f"/analyses/areas/{chosen['code']}/polygon",
        "범위": chosen["label"],
        "거리_km": chosen["distance_km"],
        "설명": f"선택한 상권에는 이 업종 데이터가 없어 {chosen['label']} 상권({names.get(str(chosen['code'])) or chosen['code']}) 기준으로 계산했습니다.",
    }


def _model_features():
    from app.service.analysis_engine_service import load_model_features
    return load_model_features()


def _build_info_or_none(ctx, trdar_cd: int, industry_code: str):
    """정보판과 참고 매출. 실패하면 둘 다 None (화면에서 정보판을 숨긴다)."""
    from app.service.analysis_engine_service import build_info
    try:
        return build_info(ctx, trdar_cd, industry_code)
    except Exception:
        return None, None


class AnalysisService:
    def __init__(self, input_repo: AnalysisInputRepository):
        self.input_repo = input_repo

    # [분석 시작하기] 입력값(상권 코드·업종 소분류·조건)을 확인하고 분석 조건을 저장한다
    async def create_input(self, user_id: int, dto: AnalysisInputCreateDTO) -> int:
        if not exists_trdar(dto.trdar_cd):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "존재하지 않는 상권 코드입니다.")
        if group_of(dto.industry_code) is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "지원하지 않는 업종 소분류 코드입니다.")
        try:
            build_condition(dto.operating_days, dto.operating_times, dto.target_gender, dto.target_ages)
        except InvalidCondition as e:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e))

        values = to_input_values(dto)
        values["user_id"] = user_id
        return await self.input_repo.create_input(values)

    # [분석 실행] 저장된 조건으로 예측표 DB 를 조회해 예측 매출 합계와 주변 평균을 계산하고 결과를 저장한다
    async def run_analysis(self, user_id: int, input_id: int) -> dict:
        inp = await self._get_own_input(user_id, input_id)
        saved = await self.input_repo.get_analysis_by_input(input_id)
        if saved and saved.analysis_model_version == MODEL_VERSION and saved.analysis_result_detail:
            return dict(saved.analysis_result_detail)

        try:
            cond = build_condition(*_condition_args(inp))
        except InvalidCondition as e:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e))
        if group_of(inp.input_industry_small) is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "지원하지 않는 업종 소분류 코드입니다.")

        data = ForecastInput(trdar_cd=int(inp.input_trdar_cd), industry_code=inp.input_industry_small,
                             budget_max=inp.input_deposit_budget, store_size=inp.input_store_size)
        try:
            features = await asyncio.to_thread(_model_features)
            if not features:
                raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "상권 특성 데이터가 없습니다.")
            base_quarter = max(q for q, _, _ in features)
            quarter = next_quarter(base_quarter)
            ctx = await asyncio.to_thread(_load_context_or_none)
            model = await asyncio.to_thread(_load_model_or_none)
            if model is None:
                raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "예측 모델 파일이 없습니다.")
            # 선택한 상권에 데이터가 없으면 가까운 데이터 있는 상권으로 대신 계산한다
            chosen = await asyncio.to_thread(resolve_area, data.trdar_cd, data.industry_code, features, ctx)
            if chosen["code"] is None:
                raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "이 업종의 상권 데이터가 없습니다.")
            resolved_trdar = int(chosen["code"])
            data = ForecastInput(trdar_cd=resolved_trdar, industry_code=data.industry_code,
                                 budget_max=data.budget_max, store_size=data.store_size)
            try:
                result = await asyncio.to_thread(run_forecast, data, cond, ctx, model)
            except UnknownIndustry as e:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e))
            info_panel, reference_sales = await asyncio.to_thread(_build_info_or_none, ctx, data.trdar_cd, data.industry_code)
            result["info_panel"] = info_panel
            result["reference_sales"] = reference_sales
            result["analysis_result_detail"] = await asyncio.to_thread(
                insights.result_detail, str(data.trdar_cd), data.industry_code)
            result["대체_상권"] = _substitute_info(inp.input_trdar_cd, chosen)
            # 추가 정보 탭용: 분석 실행 때 같이 만들어 저장해 두면, 탭을 누를 때 따로 계산하지 않는다
            try:
                result["추가_정보"] = await asyncio.to_thread(self._build_insights, inp, data.industry_code)
            except Exception:
                result["추가_정보"] = None
            selected_names = {a["code"]: a["name"] for a in load_trdar_list()}
            result["선택_상권_코드"] = str(inp.input_trdar_cd)
            result["선택_상권_이름"] = selected_names.get(str(inp.input_trdar_cd))
        except FileNotFoundError as e:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(e))

        # AI 해설: 분석 결과를 바탕으로 미리 만들어 함께 저장한다. 실패하면 None (규칙 기반 문장은 그대로 나간다)
        result["AI_해설"] = await asyncio.to_thread(_build_ai_comment, result)

        await self.input_repo.create_analysis({
            "input_id": input_id,
            "analysis_total_score": None,  # 점수 기준 확정 전
            "analysis_grade": None,
            "analysis_predicted_sales": result["예측_매출_합계"],
            "analysis_predict_quarter": quarter,
            "analysis_model_version": MODEL_VERSION,
            "analysis_data_quarter": base_quarter,
            "analysis_result_detail": result,
        })
        return result

    # [내 분석 목록] 본인이 분석 조건을 입력한 목록 (저장 여부와 상관없음)
    async def list_my_analyses(self, user_id: int) -> list[MyAnalysisOptionDTO]:
        inputs = await self.input_repo.list_inputs(user_id, MY_ANALYSIS_LIMIT)
        options = []
        for item in inputs:
            label, summary = input_title(item)
            options.append(MyAnalysisOptionDTO(input_id=item.input_id, label=label, summary=summary))
        return options

    # ── 저장한 상권분석 (결과 화면 "분석결과 저장하기" / 마이페이지 목록·삭제) ──
    # [분석결과 저장하기 버튼] 본인의 분석 결과 1건을 저장 목록에 넣는다
    async def save_analysis(self, user_id: int, input_id: int) -> SaveStatusDTO:
        await self._get_own_input(user_id, input_id)
        analysis = await self.input_repo.get_analysis_by_input(input_id)
        if analysis is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "저장할 분석 결과가 없습니다.")
        if not analysis.analysis_is_saved:  # 이미 저장돼 있으면 그대로 성공 처리
            await self.input_repo.mark_saved(analysis)
        return SaveStatusDTO(input_id=input_id, is_saved=True)

    # [마이페이지 저장 목록] 저장한 분석을 화면에 보여줄 형태로 만든다
    async def list_saved_analyses(self, user_id: int) -> list[SavedAnalysisDTO]:
        items: dict[int, SavedAnalysisDTO] = {}
        for analysis, inp in await self.input_repo.list_saved(user_id):
            if inp.input_id in items:  # 같은 조건의 결과가 여러 개면 최근 것만
                continue
            label, summary = input_title(inp)
            items[inp.input_id] = SavedAnalysisDTO(
                input_id=inp.input_id,
                analysis_id=analysis.analysis_id,
                label=label,
                summary=summary,
                total_score=_num(analysis.analysis_total_score),
                predicted_sales=analysis.analysis_predicted_sales,
                predict_quarter=analysis.analysis_predict_quarter,
                analyzed_at=analysis.analysis_created_at,
            )
        return list(items.values())

    # [마이페이지 선택 삭제] 고른 분석들을 저장 목록에서 뺀다
    async def delete_saved_analyses(self, user_id: int, input_ids: list[int]) -> SavedAnalysisDeleteResultDTO:
        removed = await self.input_repo.unmark_saved(user_id, input_ids)
        if not removed:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "삭제할 저장 분석이 없습니다.")
        return SavedAnalysisDeleteResultDTO(deleted_input_ids=removed)

    # [상권 검색 자동완성] 검색어에 맞는 상권 목록을 돌려준다
    async def search_areas(self, keyword: str) -> list[AreaSearchResponseDTO]:
        if not load_trdar_list():
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "상권 데이터 파일(app/data/analysis_input/seoul_trdar.csv)이 없습니다.",
            )
        results = []
        for area in search_trdar(keyword, SEARCH_LIMIT):
            center = get_trdar_center(area["code"])
            results.append(AreaSearchResponseDTO(
                **area,
                center_lat=center[0] if center else None,
                center_lng=center[1] if center else None,
                has_sales_data=None,  # 예측 데이터 유무는 화면에 표시하지 않는다
            ))
        return results

    # [상권 목록] 예측 데이터가 있는 상권만 (상권 특성 표 area_industry_stat 의 상권 코드 + 상권 이름 파일)
    async def list_areas_with_data(self) -> list[dict]:
        codes = await asyncio.to_thread(area_codes_with_data)
        names = {a["code"]: a for a in load_trdar_list()}
        items = []
        for code in codes:
            area = names.get(code)
            if area is None:  # 이름 파일에 없는 상권은 목록에 넣지 않는다
                continue
            items.append({"code": code, "name": area["name"], "gu": area["gu"], "dong": area["dong"]})
        items.sort(key=lambda x: (x["gu"], x["name"]))
        return items

    # [지도 폴리곤] 좌표가 속한 상권(없으면 가까운 상권)을 찾는다
    def locate_areas(self, lat: float, lng: float, nearby_m: int) -> AreaLocateResponseDTO:
        if not is_geo_data_loaded():
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "상권 폴리곤 파일(app/data/geo/seoul_trdar.geojson)이 없습니다.",
            )
        return AreaLocateResponseDTO(**find_trdar_by_point(lat, lng, nearby_m))

    # [지도 미리 받기] 지도 화면 범위 안의 상권 폴리곤을 한 번에 준다
    def get_areas_in_bounds(self, south: float, west: float, north: float, east: float, limit: int) -> dict:
        if not is_geo_data_loaded():
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "상권 폴리곤 파일(app/data/geo/seoul_trdar.geojson)이 없습니다.",
            )
        if south >= north or west >= east:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "지도 범위가 올바르지 않습니다 (남 < 북, 서 < 동).")
        return areas_in_bounds(south, west, north, east, limit)

    # [지도 폴리곤] 상권 코드로 경계선을 가져온다
    def get_area_polygon(self, trdar_code: str) -> AreaPolygonResponseDTO:
        if not is_geo_data_loaded():
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "상권 폴리곤 파일(app/data/geo/seoul_trdar.geojson)이 없습니다.",
            )
        area = get_trdar_polygon(trdar_code)
        if area is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "존재하지 않는 상권 코드입니다.")
        return AreaPolygonResponseDTO(**area)

    # [프랜차이즈 브랜드 검색] 검색어에 맞는 가맹 브랜드를 돌려준다
    async def search_brands(self, keyword: str) -> list[BrandSearchResponseDTO]:
        try:
            brands = await load_brands()
        except BrandApiError as e:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, f"브랜드 목록을 불러오지 못했습니다. {e}")
        except Exception:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "브랜드 목록을 불러오지 못했습니다.")

        key = normalize(keyword)
        if not key:
            return []
        starts = [b for b in brands if normalize(b["name"]).startswith(key)]
        contains = [b for b in brands if key in normalize(b["name"]) and b not in starts]
        return [BrandSearchResponseDTO(**b) for b in (starts + contains)[:SEARCH_LIMIT]]

    # [입력 화면 업종 선택] 지원하는 업종 전체와, 이 상권에 예측 데이터가 있는지 (analyzed / noRecord)
    async def list_area_industries(self, trdar_code: str) -> list:
        if not exists_trdar(trdar_code):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "존재하지 않는 상권 코드입니다.")
        industries = await asyncio.to_thread(industries_for_area, trdar_code)
        front = front_industries_by_code()
        items = []
        for code in all_codes():
            status_value = "analyzed"  # 업종 구분은 화면에 표시하지 않는다 (모든 업종을 선택 가능하게)
            items.append({
                "industryCode": code,
                "industryName": label_by_code(code) or code,
                "status": status_value,
                "frontIndustries": front.get(code, []),
            })
        return items

    # [상권 안 현재 점포] 지도 점 표시 + 경쟁 현황 카드 (일반/프랜차이즈 분리)
    # [추가 정보] 예전 화면의 추가 정보 (업종 순위, 매출 추이, 구·서울 비교, 프랜차이즈 비중). 모델을 쓰지 않고 데이터로 계산한다
    async def get_insights(self, user_id: int, input_id: int) -> dict:
        inp = await self._get_own_input(user_id, input_id)
        industry_cd = inp.input_industry_small
        if industry_cd is None or insights.industry_name(industry_cd) is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "지원하지 않는 업종입니다.")
        return await asyncio.to_thread(self._build_insights, inp, industry_cd)

    def _build_insights(self, inp, industry_cd: str) -> dict:
        from app.service.analysis_engine_service import load_model_features, load_context
        ctx = _load_context_or_none()
        features = load_model_features()
        chosen = resolve_area(int(inp.input_trdar_cd), industry_cd, features, ctx) if features else {"code": None}
        trdar = str(chosen["code"] or inp.input_trdar_cd)
        areas = insights.area_industries(trdar, industry_cd)
        return {
            "area_code": trdar,
            "industry_code": industry_cd,
            "industry_name": insights.industry_name(industry_cd),
            "base_quarter": insights.latest_quarter(),
            "has_sales_data": areas is not None,
            "area_industries": areas,
            "sales_trend": insights.sales_trend(trdar, industry_cd),
            "area_compare": insights.area_compare(trdar, industry_cd),
            "franchise": insights.franchise_share(trdar, industry_cd),
            "notice": "추가 정보는 최근 분기 데이터 기준입니다.",
        }

    async def get_area_stores(self, trdar_code: str, industry_code: str | None, large: str | None,
                              mid: str | None, small: str | None, brand: str | None) -> dict:
        """상권 안 현재 점포: 선택 업종과 같은 점포(일반/프랜차이즈 분리) + 경쟁 현황 카드용 요약"""
        if industry_code is None and large and mid and small:
            industry_code = to_industry_code(large, mid, small)
        if industry_code is None or not has_rule(industry_code):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "업종을 확인할 수 없습니다. industry_code 또는 업종 대·중·소분류를 보내 주세요.")

        try:
            area = await get_area_stores(trdar_code)
            if area is None:
                raise HTTPException(status.HTTP_404_NOT_FOUND, "존재하지 않는 상권 코드입니다.")
            classified = await classify_stores(area["stores"], industry_code, brand)
        except StoreApiError as e:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(e))
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "점포 정보를 불러오지 못했습니다.")

        independent, franchise = classified["same_industry_stores"], classified["franchise_stores"]
        same_total = len(independent) + len(franchise)
        first_floor = sum(1 for x in independent + franchise if x["floor"] == "1")
        return {
            "area_code": trdar_code,
            "industry_code": industry_code,
            "industry_name": label_by_code(industry_code),
            "data_month": area["stdr_ym"],  # 상가정보 기준월 (YYYYMM)
            "same_industry_stores": independent,  # 선택 업종 일반 점포 (지도 점 1종류)
            "franchise_stores": franchise,  # 선택 업종 프랜차이즈 점포 (지도 점 다른 종류, is_my_brand 로 내 브랜드 강조)
            "summary": {
                "total_store_count": len(area["stores"]),  # 상권 안 모든 업종 점포
                "same_industry_count": same_total,
                "independent_count": len(independent),
                "franchise_count": len(franchise),
                "first_floor_count": first_floor,
                "first_floor_ratio": round(first_floor / same_total, 3) if same_total else None,
                "same_brand_count": sum(1 for x in franchise if x["is_my_brand"]) if brand else None,
            },
            "notice": "프랜차이즈 여부는 상호명과 공정위 브랜드 목록을 비교한 추정입니다.",
        }

    # [공통 본인 확인] 본인의 분석 조건이 아니면 404
    async def _get_own_input(self, user_id: int, input_id: int):
        inp = await self.input_repo.get_input(input_id, user_id)
        if inp is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "분석 조건을 찾을 수 없습니다.")
        return inp


# [공통 변환] DB 숫자(Decimal)를 float 로 바꾼다
def _num(v):
    return None if v is None else float(v)


def _condition_args(inp) -> tuple:
    """저장된 분석 조건 -> build_condition 의 인자 (요일, 시간대, 성별, 연령대)"""
    days = list(inp.input_operating_days or "")  # "월화수" -> ["월", "화", "수"]
    slots = [s for s in (inp.input_operating_slots or "").split(",") if s]
    ages_text = inp.input_target_ages or ""
    ages = None if not ages_text else (ANY if ages_text == ANY else ages_text.split(","))
    return days, slots, inp.input_target_gender, ages


# [목록 표시] 분석 조건으로 목록의 제목과 요약을 만든다
def input_title(inp) -> tuple[str, str]:
    """분석 조건 -> 목록에 보여줄 (제목, 요약)"""
    area = find_trdar(inp.input_trdar_cd)
    place = area["name"] if area else inp.input_trdar_cd
    gu = area["gu"] if area else ""
    industry = label_by_code(inp.input_industry_small) or inp.input_industry_small
    parts = [gu, industry, inp.input_use_purpose]
    return f"{place} · {industry}", " · ".join(p for p in parts if p)


# [입력 변환] 화면에서 받은 값을 DB 저장 형태로 바꾼다
def to_input_values(dto: AnalysisInputCreateDTO) -> dict:
    is_franchise = FRANCHISE_MAP.get(dto.is_franchise or "")
    if isinstance(dto.target_ages, str):
        ages_text = dto.target_ages or None  # "상관없음"
    else:
        ages_text = ",".join(dto.target_ages)[:50] or None  # 예: "청년,중년"

    return {
        "input_trdar_cd": dto.trdar_cd,
        "input_industry_small": dto.industry_code,
        "input_store_size": dto.store_size or None,
        "input_is_franchise": is_franchise,
        "input_franchise_brand": dto.franchise_brand if is_franchise else None,
        "input_opening_time": None,  # 운영 시간은 시간대 목록(input_operating_slots)으로 저장한다
        "input_closing_time": None,
        "input_operating_days": "".join(d for d in dto.operating_days if d in ALL_DAYS) or None,  # 예: "월화수"
        "input_operating_slots": ",".join(s for s in dto.operating_times if s in ALL_SLOTS) or None,  # 예: "오전,오후"
        "input_target_ages": ages_text,
        "input_target_gender": dto.target_gender or None,
        "input_extra_note": dto.extra_note or None,
        "input_use_purpose": dto.business_status or None,  # 분석 목적은 선택 항목
        "input_deposit_min": None if dto.deposit_min is None else dto.deposit_min * MANWON,
        "input_deposit_budget": dto.deposit_max * MANWON,
        "input_monthly_rent_max": dto.monthly_rent_max,
        "input_interior_budget_max": dto.interior_budget_max,
    }


# [의존성 주입] API 에서 쓸 AnalysisService 를 만든다
def get_analysis_service(
        input_repository: AnalysisInputRepository = Depends(get_analysis_input_repository)
    ):
    return AnalysisService(input_repository)
