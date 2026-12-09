from pydantic import BaseModel, Field

from app.schema.report_ai_schema import ItemKey

# ─────────────────────────────────────────
# 모델 모드 문장 보강 (Gemini 출력 형식)
# - 점수·등급·재무 검산은 모델과 규칙이 정한다. Gemini는 그 결과를 설명하는 "문장"만 쓴다.
# - 그래서 이 스키마에는 점수(score) 칸이 없다.
# - 칸이 비어 오면(빈 문자열·빈 리스트) 규칙으로 만든 문장을 그대로 쓴다 (report_narrative_service.apply_narrative).
# ─────────────────────────────────────────


class NarrativeItem(BaseModel):
    item_key: ItemKey = Field(
        description="평가 항목 key. 입력으로 받은 6개 항목 각각 한 번씩만 사용",
    )
    judgment: str = Field(
        default="",
        description="이 항목의 평가 의견 1~2문장. 입력으로 받은 점수·등급과 문단 내용에 맞게 쓰고, 점수를 바꾸자고 하지 말 것",
    )
    strengths: list[str] = Field(
        default_factory=list,
        description="잘된 점 최대 3개. 입력으로 받은 문단에 실제로 있는 내용만",
    )
    gaps: list[str] = Field(
        default_factory=list,
        description="보완할 점 최대 3개. 무엇이 왜 부족한지 구체적으로. 부족한 점이 없으면 더 좋아질 수 있는 점 1개",
    )


class ReportNarrative(BaseModel):
    business_item: str = Field(
        default="",
        description="사업 아이템 한 줄 요약 (지역, 규모, 업종 포함)",
    )
    startup_type: str = Field(
        default="",
        description="창업 유형과 그렇게 판단한 이유 한 문장",
    )
    summary: str = Field(
        default="",
        description="총평 3~4문장. 강점, 가장 큰 문제, 가장 시급한 보완점 순서",
    )
    key_strengths: list[str] = Field(
        default_factory=list,
        description="핵심 강점 최대 3개. 입력으로 받은 문단에 근거한 내용만",
    )
    items: list[NarrativeItem] = Field(
        default_factory=list,
        description="6개 평가 항목 각각의 문장. 입력으로 받은 항목 순서대로",
    )
    final_opinion: str = Field(
        default="",
        description="최종 의견 2~3문장. 무엇부터 어떤 순서로 보완할지",
    )


# 최종 의견만 다듬을 때 쓰는 출력 형식 (report_narrative_service.write_final_opinion)
class FinalOpinionPolish(BaseModel):
    final_opinion: str = Field(
        default="",
        description="최종 의견 3~4개 문단, 문단 사이는 빈 줄. 전체 400~600자 안팎. 재료에 있는 숫자·판정·항목 이름만 사용",
    )
