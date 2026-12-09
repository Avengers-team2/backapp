"""
기획서 검토에서 쓰는 상권 분석 표시값 (읽기 전용: 상권 분석 쪽 테이블·서비스는 수정하지 않는다)

상권 분석 화면과 같은 출처에서 읽는다.
- 종합 점수: analysis_result_detail["점수"] (분석 실행 때 저장된 값, 예: 63.4).
             analysis_total_score 컬럼은 분석 실행 시 아직 채우지 않아서(None) 값이 있을 때만 보조로 쓴다.
- 업종 이름: DB 에는 업종 소분류 코드(CS100004 등)만 저장된다 -> ML 업종 이름표(analysis_insights.industry_name)로 바꾼다.
- 제목/상권 이름: 상권 분석 저장 목록(analysis_service.input_title)과 같은 "상권 이름 · 업종 이름" 모양.
"""
from app.util.industry_map_util import label_by_code, screen_name_by_code
from app.util.trdar_util import find_trdar


# 종합 점수 (소수점 그대로). 없으면 None
def analysis_score(analysis) -> float | None:
    detail = getattr(analysis, "analysis_result_detail", None)
    value = detail.get("점수") if isinstance(detail, dict) else None
    if value is None:
        value = getattr(analysis, "analysis_total_score", None)
    try:
        return None if value is None else float(value)
    except (TypeError, ValueError):
        return None


# 업종 소분류 코드 -> 업종 이름 (예: CS100004 -> 양식음식점). 이름표에 없으면 분류표의 마지막 이름, 그것도 없으면 코드 그대로
def industry_name(code: str | None) -> str:
    if not code:
        return ""
    try:
        from app.service import analysis_insights   # 읽기 전용 재사용 (ML 업종 이름표)
        name = analysis_insights.industry_name(code)
        if name:
            return name
    except Exception:
        pass
    label = label_by_code(code)
    return label.split(" > ")[-1] if label else code


# 보고서(PDF·상권 비교)에 보여줄 업종 이름: 상권 분석 화면에서 쓰는 이름 (예: CS100010 → "커피 전문점"). 없으면 ML 업종 이름
def screen_industry_name(code: str | None) -> str:
    return screen_name_by_code(code) or industry_name(code)


# 목록·결과 화면에 보여줄 상권 분석 요약 (dict 키는 스키마 필드 이름과 같다)
def analysis_summary(analysis, inp) -> dict:
    area = find_trdar(inp.input_trdar_cd)
    code = inp.input_industry_small
    name = industry_name(code)
    place = area["name"] if area else inp.input_trdar_cd
    return {
        "title": f"{place} · {name}" if name else place,
        "region": " ".join(p for p in (area["gu"], area["dong"]) if p) if area else inp.input_trdar_cd,
        "region_detail": area["name"] if area else None,
        "industry_code": code,
        "industry_name": name,
        "score": analysis_score(analysis),
    }
