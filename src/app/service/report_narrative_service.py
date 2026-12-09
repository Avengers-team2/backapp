import os
import re
from pathlib import Path

from app.infrastructure.llm import get_llm
from app.schema.report_ai_schema import FinanceCheck, ReportAiLlmOutput
from app.schema.report_narrative_schema import FinalOpinionPolish, ReportNarrative
from app.util.report_finance_util import score_to_grade
from app.util.report_final_opinion_util import build_opinion_draft, build_opinion_materials
from app.util.report_model_feedback_util import check_elements
from app.util.report_score_util import item_score
from app.util.report_specificity_util import is_specific

# ─────────────────────────────────────────
# 모델 모드 문장 보강 (REVIEW_MODE=model)
# 흐름: ① 입력 만들기 → ② Gemini 호출 → ③ 규칙 결과에 합치기
# - 점수·등급·재무 검산은 모델과 규칙이 정한다. Gemini는 문장만 쓴다.
# - Gemini가 실패하면 규칙으로 만든 문장을 그대로 쓴다.
# 출력 형식: schema/report_narrative_schema.py / 지시문: llm_prompt/startfit_narrative_prompt.md
# ─────────────────────────────────────────

NARRATIVE_PROMPT_PATH = Path(__file__).resolve().parent.parent / "llm_prompt" / "startfit_narrative_prompt.md"

DOC_HEAD_LEN = 600         # [문서 앞부분]으로 넘길 글자 수 (사업명·지역·업종 파악용)
PARAGRAPHS_PER_ITEM = 3    # 항목마다 넘길 대표 문단 수
PARAGRAPH_LEN = 300        # 대표 문단 하나의 최대 글자 수 (너무 길면 자른다)


def _cut(text: str, limit: int) -> str:
    text = " ".join(text.split())   # 줄바꿈·여러 칸 공백을 한 칸으로
    return text if len(text) <= limit else text[:limit] + "…"


# ① 입력 만들기: Gemini에 보낼 <review> 자료
# - paragraphs: split_report_paragraphs 결과 [(쪽 번호, 목차 제목, 문단), ...]
# - preds: predict_paragraphs 결과 [(항목 key, 확률), ...] (paragraphs와 같은 순서)
# - llm_output: 규칙으로 완성된 결과 (점수 상한까지 적용된 최종 점수)
# - item_names: 항목 key → 한국어 이름 (report_ai_service.ITEM_NAMES)
def build_narrative_context(
    text: str,
    paragraphs: list[tuple[int | None, str, str]],
    preds: list[tuple[str, float]],
    llm_output: ReportAiLlmOutput,
    finance_checks: list[FinanceCheck],
    item_names: dict[str, str],
    header_context: dict[str, list[str]] | None = None,
) -> str:
    head = re.sub(r"\[p\.\d+\]\s*", "", text)   # PDF 쪽 표시([p.1])는 빼고 앞부분만
    lines = ["<review>", "[문서 앞부분]", _cut(head, DOC_HEAD_LEN), ""]

    lines.append("[항목]")
    for item in llm_output.items:
        key = item.item_key
        # 이 항목으로 분류된 문단: 구체적인 문단(숫자·근거가 있는 문단) 먼저, 그다음 확률이 높은 순서
        matched = [(page, para, prob) for (page, _, para), (label, prob) in zip(paragraphs, preds) if label == key]
        matched.sort(key=lambda m: (not is_specific(m[1]), -m[2]))
        present, missing = check_elements(key, [m[1] for m in matched], (header_context or {}).get(key))

        lines.append(f"- 항목 key: {key} / 이름: {item_names.get(key, key)} / "
                     f"점수: {item_score(item.score)}점 / 등급: {score_to_grade(item.score)}")
        if matched:
            lines.append("  대표 문단:")
            for page, para, _ in matched[:PARAGRAPHS_PER_ITEM]:
                where = f"p.{page} " if page else ""
                lines.append(f"    · {where}{_cut(para, PARAGRAPH_LEN)}")
        else:
            lines.append("  대표 문단: 없음 (이 항목으로 분류된 문단을 찾지 못함)")
        lines.append(f"  있는 요소: {', '.join(present) or '없음'}")
        lines.append(f"  빠진 요소: {', '.join(missing) or '없음'}")
    lines.append("")

    lines.append("[재무 검산]")
    for check in finance_checks:
        detail = " / ".join(part for part in (check.original and f"원문 {check.original}",
                                              check.formula and f"검산 {check.formula}") if part)
        lines.append(f"- {check.label}: {check.result}" + (f" ({detail})" if detail else ""))
    lines.append("")

    lines.append("[개선 제안]")
    for s in llm_output.suggestions:
        lines.append(f"- [{s.priority}] {s.problem} → {s.action}")
    if not llm_output.suggestions:
        lines.append("- 없음")

    lines.append("</review>")
    return "\n".join(lines)


# ② Gemini 호출: <review> 자료를 보내고 ReportNarrative 형식으로 문장을 받는다
# - .env의 REVIEW_NARRATIVE가 "rule"이면 Gemini를 부르지 않는다 (하루 한도 아끼기·테스트용, 없으면 "llm")
# - 실패하면(503·429·형식 오류 등) None → 규칙 문장을 그대로 쓴다 (재무 추출과 같은 방식)
async def write_narrative_with_llm(context: str) -> ReportNarrative | None:
    if os.getenv("REVIEW_NARRATIVE", "llm") == "rule":
        print("[문장 보강] REVIEW_NARRATIVE=rule 이라 Gemini를 부르지 않고 규칙 문장을 씀")
        return None

    try:
        system_prompt = NARRATIVE_PROMPT_PATH.read_text(encoding="utf-8")
        structured_llm = get_llm().with_structured_output(ReportNarrative)
        messages = [
            ("system", system_prompt),
            ("human", context),
        ]
        narrative = await structured_llm.ainvoke(messages)
        if narrative is None:
            # 구조화 출력 파싱 실패 시 LangChain 은 예외 대신 None 을 돌려주기도 한다
            raise ValueError("Gemini 문장 응답이 비어 있음 (응답 형식 파싱 실패 가능)")
        return narrative
    except Exception as e:
        print(f"[문장 보강] Gemini 실패({narrative_failure_kind(e)}), 규칙 문장을 그대로 씀: {type(e).__name__}: {str(e)[:300]}")
        return None


def narrative_failure_kind(e: Exception) -> str:
    """로그에 남길 실패 종류: 한도 초과(429) / 서버 혼잡(503) / 응답 형식 오류 / 그 밖."""
    text = f"{type(e).__name__} {e}"
    if re.search(r"429|RESOURCE_EXHAUSTED|quota|rate", text, re.I):
        return "한도 초과 429"
    if re.search(r"503|UNAVAILABLE|overloaded|high demand", text, re.I):
        return "서버 혼잡 503"
    if re.search(r"parse|validation|pydantic|json|비어 있음", text, re.I):
        return "응답 형식 오류"
    return "원인 미상"


MAX_LIST = 3   # 잘된 점·보완할 점·핵심 강점 최대 개수

# 규칙이 붙인 "점수 상한 이유" 문장 (report_ai_service가 수익성 gaps에 추가). Gemini 문장으로 바꿔도 꼭 남긴다.
KEEP_GAP_MARK = "등급까지만 인정"


def _text(value: str) -> str | None:
    value = (value or "").strip()
    return value or None


def _items(values: list[str]) -> list[str]:
    return [v.strip() for v in values if v and v.strip()][:MAX_LIST]


# ③ 합치기: Gemini 문장 중 비어 있지 않은 것만 규칙 결과(llm_output)에 덮어쓴다
# - 바꾸는 것: 사업 아이템, 창업 유형, 총평, 핵심 강점, 최종 의견, 항목별 잘된 점·보완할 점
# - 바꾸지 않는 것: 점수, 원문 근거(인용·쪽 번호), 항목별 평가 의견(규칙 문장), 개선 제안, 재무 수치·검산
def apply_narrative(llm_output: ReportAiLlmOutput, narrative: ReportNarrative | None) -> bool:
    if narrative is None:
        return False   # Gemini 실패 → 규칙 문장 그대로

    # 규칙 총평 앞에 붙어 있던 "(재무 수치: Gemini 추출 / 규칙 추출 …)" 표시는 새 총평 뒤에 남긴다
    source = re.search(r"\(재무 수치: (?:[^()]|\([^()]*\))*\)", llm_output.summary or "")   # 괄호 안 괄호까지

    for field in ("business_item", "startup_type", "summary", "final_opinion"):
        value = _text(getattr(narrative, field))
        if value:
            setattr(llm_output, field, value)

    if source and source.group(0) not in llm_output.summary:
        llm_output.summary = f"{llm_output.summary} {source.group(0)}"

    if _items(narrative.key_strengths):
        llm_output.key_strengths = _items(narrative.key_strengths)

    written = {n.item_key: n for n in narrative.items}
    for item in llm_output.items:
        n = written.get(item.item_key)
        if n is None:
            continue   # Gemini가 빠뜨린 항목은 규칙 문장 그대로
        # 평가 의견(evidence.judgment)은 규칙 문장(build_item_summary)을 그대로 둔다.
        # 갖춘 요소/빠진 요소를 정확히 짚은 문장이라 Gemini 가 다시 쓰면 뜻이 달라지거나 매번 문장이 바뀔 수 있다.
        if _items(n.strengths):
            item.strengths = _items(n.strengths)
        if _items(n.gaps):
            kept = [g for g in item.gaps if KEEP_GAP_MARK in g]   # 점수 상한 이유는 남긴다
            item.gaps = _items(n.gaps) + kept

    return True


# ─────────────────────────────────────────
# 최종 의견 (REVIEW_MODE=model)
# 상권 비교·재무 내용 기준은 report_job_service.run_report_review 3단계에서 계산되므로 그 뒤에 부른다.
# ① 2~5번 결과로 규칙 초안을 만들고 ② Gemini 로 다듬는다. 실패하거나 재료에 없는 숫자가 나오면 규칙 초안을 쓴다.
# ─────────────────────────────────────────
FINAL_OPINION_PROMPT_PATH = Path(__file__).resolve().parent.parent / "llm_prompt" / "startfit_final_opinion_prompt.md"
FINAL_OPINION_MIN_LEN = 200    # 이보다 짧거나 길면 다듬은 결과를 쓰지 않는다
FINAL_OPINION_MAX_LEN = 1100
EXCERPT_LEN = 800              # [기획서 원문 앞부분]으로 넘길 글자 수
NUMBER_TOKEN = re.compile(r"\d[\d,]*(?:\.\d+)?")


def _numbers(text: str) -> set[str]:
    return {m.rstrip(",").replace(",", "") for m in NUMBER_TOKEN.findall(text or "")}


def final_opinion_is_valid(polished: str, allowed_text: str) -> bool:
    """다듬은 최종 의견을 써도 되는지: 문단이 나뉘어 있고, 길이가 알맞고, 재료에 없는 숫자가 없어야 한다."""
    if not polished or "\n\n" not in polished:
        return False
    if not FINAL_OPINION_MIN_LEN <= len(polished) <= FINAL_OPINION_MAX_LEN:
        return False
    return _numbers(polished) <= _numbers(allowed_text)


async def polish_final_opinion(draft: str, materials: str, plan_text: str) -> str | None:
    if os.getenv("REVIEW_NARRATIVE", "llm") == "rule":
        return None
    try:
        head = _cut(re.sub(r"\[p\.\d+\]\s*", "", plan_text or ""), EXCERPT_LEN)
        context = f"{materials}\n\n<plan_excerpt>\n{head}\n</plan_excerpt>\n\n<draft>\n{draft}\n</draft>"
        structured_llm = get_llm().with_structured_output(FinalOpinionPolish)
        out = await structured_llm.ainvoke([("system", FINAL_OPINION_PROMPT_PATH.read_text(encoding="utf-8")),
                                            ("human", context)])
        polished = _text(getattr(out, "final_opinion", "")) if out else None
        polished = re.sub(r"\n{3,}", "\n\n", polished.replace("\r\n", "\n")) if polished else None
        # 숫자는 재료(사용 가능한 수치 포함)와 초안에 있는 것만 허용한다. 기획서 원문 일부의 숫자는 허용하지 않는다.
        if polished and final_opinion_is_valid(polished, f"{materials}\n\n{draft}"):
            return polished
        print("[최종 의견] Gemini 결과가 형식·숫자 기준에 맞지 않아 규칙 초안을 씀")
        return None
    except Exception as e:
        print(f"[최종 의견] Gemini 실패, 규칙 초안을 그대로 씀: {type(e).__name__}: {e}")
        return None


async def write_final_opinion(result, plan_text: str, area_comparison, finance_fit) -> str | None:
    """2~5번을 모두 종합한 최종 의견. 어떤 이유로든 실패하면 None (호출한 쪽이 기존 문장을 그대로 둔다)."""
    try:
        draft = build_opinion_draft(result, plan_text, area_comparison, finance_fit)
        materials = build_opinion_materials(result, plan_text, area_comparison, finance_fit)
    except Exception as e:
        print(f"[최종 의견] 규칙 초안 생성 실패: {type(e).__name__}: {e}")
        return None
    return await polish_final_opinion(draft, materials, plan_text) or draft
