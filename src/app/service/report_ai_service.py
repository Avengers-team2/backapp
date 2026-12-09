import asyncio
import os
import re
from pathlib import Path
from typing import get_args
from app.infrastructure.llm import get_llm
from app.schema.report_ai_schema import (Evidence, FinanceRaw, ItemKey, ItemReview, ReportAiLlmOutput,
    ReportAiResult, Suggestion)
from app.util.report_paragraph_util import split_finance_paragraphs, split_report_paragraphs
from app.util.report_plan_section_util import assign_items_by_section, header_context_by_item
from app.util.report_specificity_util import is_specific
from app.util.report_model_feedback_util import (build_final_opinion, build_item_gaps, build_item_strengths,
    build_item_summary, build_key_strengths, build_summary)
from app.util.report_finance_extract_util import extract_finance, sanitize_finance
from app.service.report_narrative_service import apply_narrative, build_narrative_context, write_narrative_with_llm
from app.util.report_finance_util import (build_finance_checks, build_finance_suggestions, build_grades,
    calc_total_score, cap_profit_score, total_to_grade, PROFIT_ITEM_KEY, PROFIT_MAX_SCORE_WHEN_MISMATCH)

PROMPT = "v3.3"
PROMPT_PATH = Path(__file__).resolve().parent.parent / "llm_prompt" / "startfit_review_prompt.md"
ITEM_KEY_ORDER = get_args(ItemKey)   # 스키마에 정의된 6개 항목 key 순서 (①~⑥)
PRIORITY_ORDER = {"높음": 0, "보통": 1, "낮음": 2}
FINANCE_PROMPT_PATH = Path(__file__).resolve().parent.parent / "llm_prompt" / "startfit_finance_prompt.md"

# 문단 분류 모델 모드 (.env REVIEW_MODE=model 일 때 Gemini 대신 사용)
# MODEL_VERSION = "model-exp2"   # 상아 RoBERTa
# MODEL_VERSION = "model-tfidf"   # 희수 TF-IDF
# MODEL_VERSION = "model-ensemble"   # RoBERTa + TF-IDF 평균 (점수 = 문단 개수)
# MODEL_VERSION = "model-ensemble-spec"   # RoBERTa + TF-IDF 평균, 점수 = 구체적 문단 기준
MODEL_VERSION = "model-roberta-exp4-spec"   # RoBERTa exp4 단독, 점수 = 구체적 문단 기준

ITEM_NAMES = {
    "item_differentiation": "사업 아이템 및 차별성",
    "market_customer": "시장성 및 고객 분석",
    "business_model_profit": "사업 모델 및 수익성",
    "marketing": "마케팅 전략",
    "operation_plan": "운영 및 실행 계획",
    "risk_management": "위험 관리",
}

# 목차 제목에 이 단어가 있으면 문단이 0개여도 누락으로 보지 않음 (거짓 누락 줄이기)
SECTION_KEYWORDS = {
    "item_differentiation": ["차별", "아이템", "경쟁력"],
    "market_customer": ["시장", "고객", "상권", "입지"],
    "business_model_profit": ["수익", "매출", "재무", "자금", "비용"],
    "marketing": ["마케팅", "홍보", "판촉"],
    "operation_plan": ["운영", "실행", "일정"],
    "risk_management": ["위험", "리스크", "대응"],
}

async def analyze_report(text: str) -> ReportAiResult:
    if os.getenv("REVIEW_MODE") == "model":
        return await analyze_report_with_model(text)

    system_prompt = PROMPT_PATH.read_text(encoding="utf-8")
    structured_llm = get_llm().with_structured_output(ReportAiLlmOutput)

    messages = [
        ("system", system_prompt),
        ("human", f"<document>\n{text}\n</document>"),
    ]

    llm_output = await structured_llm.ainvoke(messages)

    if llm_output.status == "UNAVAILABLE":
        return ReportAiResult(llm=llm_output, prompt_version=PROMPT)

    # LLM이 항목 key를 헷갈려도 프롬프트 순서(①~⑥)대로 다시 붙인다
    if len(llm_output.items) != len(ITEM_KEY_ORDER):
        raise ValueError(f"평가 항목이 {len(ITEM_KEY_ORDER)}개가 아닙니다 (받은 개수: {len(llm_output.items)})")
    for item, key in zip(llm_output.items, ITEM_KEY_ORDER):
        item.item_key = key

    llm_output.finance = sanitize_finance(llm_output.finance, text)   # 합계·결과 행 제외, 영업일 수는 원문으로 다시 확인
    finance_checks = build_finance_checks(llm_output.finance)

    # 재무 수치가 틀린 기획서는 수익성 항목을 최대 "보통"으로 (등급·종합 점수 계산 전에)
    cap_profit_score(llm_output.items, finance_checks)

    # 재무 수치 오류를 개선 제안에 합치고 (LLM은 계산을 안 해서 모름) 높음 → 보통 → 낮음 순서로 정렬
    merged = build_finance_suggestions(finance_checks) + llm_output.suggestions
    llm_output.suggestions = sorted(merged, key=lambda s: PRIORITY_ORDER[s.priority])
    grades = build_grades(llm_output.items)
    total_score = calc_total_score(llm_output.items)
    total_grade = total_to_grade(total_score)

    return ReportAiResult(llm=llm_output, grades=grades, total_score=total_score, total_grade=total_grade,
        finance_checks=finance_checks, prompt_version=PROMPT)


def count_to_score(count: int) -> int:
    if count == 0:
        return 1
    if count == 1:
        return 2
    if count <= 3:
        return 3
    return 4


# 항목 점수: 관련 문단 수(total)와 그중 구체적인 문단 수(specific_count)로 정한다
def specificity_to_score(total: int, specific_count: int) -> int:
    if total == 0:
        return 1
    if specific_count == 0:
        return 2
    if specific_count == 1:
        return 3
    if specific_count >= 3 and specific_count * 2 >= total:
        return 5
    return 4


# 모델 모드 전용: 재무 검산이 절반 이상 "근거 누락"이면 수익성 점수를 최대 3단계로 묶는다
# (문단에 숫자는 있어도 검산할 근거가 없는 기획서가 수익성 우수를 받지 않도록)
def cap_profit_score_when_missing(items: list[ItemReview], checks) -> None:
    targets = list(checks)
    missing = sum(1 for check in targets if check.result == "근거 누락")
    if not targets or missing * 2 < len(targets):
        return
    for item in items:
        if item.item_key == PROFIT_ITEM_KEY and item.score > PROFIT_MAX_SCORE_WHEN_MISMATCH:
            item.score = PROFIT_MAX_SCORE_WHEN_MISMATCH


# ─────────────────────────────────────────
# 사업계획서 여부 판단 (모델 모드용)
#  문단 분류 모델은 어떤 글이든 6개 항목 중 하나로 나눠 담기 때문에, 모델 결과만으로는 사업계획서가 아닌 문서를 거를 수 없다.
#  그래서 아래 기준 중 2개 이상에 해당하면 사업계획서가 아닌 것으로 보고 UNAVAILABLE 로 돌려보낸다. (Gemini 모드의 UNAVAILABLE 과 같은 처리)
#   1) 6개 항목 키워드(SECTION_KEYWORDS)가 글 전체에 나오는 항목이 PLAN_MIN_ITEM_WORDS 개 미만
#   2) 사업계획서 핵심어(PLAN_CORE_TERMS)가 PLAN_MIN_CORE_TERMS 종류 미만
#   3) 서로 다른 금액·비율 숫자(예: 1,200만 원, 35%)가 PLAN_MIN_NUMBERS 개 미만 (같은 값 반복은 1개로 센다)
#   4) 문서 형태가 회의록·대화 같음 (doc_form): 줄 맨 앞의 '참석자 N'·'00:01' 표기가 PLAN_MAX_MEETING_MARKS 번 이상이거나,
#      말투 문장(-거예요·-잖아요·-죠 등)이 PLAN_MIN_SPOKEN_SENTENCES 문장 이상이면서 전체의 PLAN_MAX_SPOKEN_RATIO 이상
#   5) 모델이 문단을 찾은 항목이 PLAN_MIN_MODEL_ITEMS 개 미만 (모델을 돌린 뒤에만 확인)
# ─────────────────────────────────────────
PLAN_MIN_ITEM_WORDS = 4   # 3→4. 확인한 정상 기획서는 모두 6개 항목이 나와 여유가 크다
PLAN_MIN_CORE_TERMS = 2
PLAN_MIN_NUMBERS = 3
PLAN_MIN_MODEL_ITEMS = 3
PLAN_MAX_MEETING_MARKS = 5      # 줄 맨 앞 '참석자 N'·'00:01' 표기가 이만큼 이상이면 회의록 (영업시간 같은 문장 속 시간은 세지 않음)
PLAN_MIN_SPOKEN_SENTENCES = 10  # 말투 비율은 문장이 이만큼 이상일 때만 본다 (짧은 글 오판 방지)
PLAN_MAX_SPOKEN_RATIO = 0.3     # 말투 문장이 전체의 이 비율 이상이면 대화체 (기획서는 -합니다·-함 체라 거의 0)
PLAN_FAIL_LIMIT = 2   # 위 기준 중 이만큼 이상 해당하면 사업계획서가 아닌 것으로 본다
# 사업계획서에만 나오는 말 (상권·업종·사업 계획 같은 흔한 말은 일부러 뺐다)
PLAN_CORE_TERMS = ["사업 개요", "사업개요", "사업 아이템", "사업아이템", "창업 동기", "창업동기", "목표 고객", "경쟁", "차별화",
                   "초기 투자", "초기투자", "자금 조달", "자금조달", "손익분기", "마케팅 전략", "운영 계획", "객단가"]
PLAN_NUMBER_PATTERN = re.compile(r"\d[\d,\.]*\s*(?:억\s*원|만\s*원|천\s*원|원|%|퍼센트)")
PLAN_MEETING_MARK_PATTERN = re.compile(r"^\s*\[?(?:참석자\s*\d+|\d{1,2}:\d{2}(?::\d{2})?)\]?", re.MULTILINE)
PLAN_SPOKEN_ENDING_PATTERN = re.compile(r"(?:거예요|잖아요|거든요|네요|는데요|죠|했어요|이에요|예요)[\s\.\?\!]*$")
PLAN_UNAVAILABLE_REASON = "올리신 문서에서 사업계획서의 주요 항목을 찾지 못했습니다."
PLAN_UNAVAILABLE_GUIDE = "사업 아이템, 고객, 매출·비용 계획이 담긴 사업계획서를 올려 주세요."


def plan_text_signals(text: str) -> dict[str, int | float]:
    body = "\n".join(line for line in text.splitlines() if not line.startswith("[p."))
    item_words = sum(1 for words in SECTION_KEYWORDS.values() if any(word in body for word in words))
    core_terms = sum(1 for term in PLAN_CORE_TERMS if term in body)
    numbers = len({re.sub(r"\s", "", m) for m in PLAN_NUMBER_PATTERN.findall(body)})   # 서로 다른 값만 센다
    meeting_marks = len(PLAN_MEETING_MARK_PATTERN.findall(body))
    sentences = [s.strip() for s in re.split(r"(?<=[\.\?\!])\s+|\n+", body) if s.strip()]
    spoken = sum(1 for s in sentences if PLAN_SPOKEN_ENDING_PATTERN.search(s))
    spoken_ratio = round(spoken / len(sentences), 2) if len(sentences) >= PLAN_MIN_SPOKEN_SENTENCES else 0.0
    return {"item_words": item_words, "core_terms": core_terms, "numbers": numbers,
            "meeting_marks": meeting_marks, "spoken_ratio": spoken_ratio}


def plan_failed_criteria(signals: dict, model_items: int | None = None) -> list[str]:
    failed = []
    if signals["item_words"] < PLAN_MIN_ITEM_WORDS:
        failed.append("item_words")
    if signals["core_terms"] < PLAN_MIN_CORE_TERMS:
        failed.append("core_terms")
    if signals["numbers"] < PLAN_MIN_NUMBERS:
        failed.append("numbers")
    if signals["meeting_marks"] >= PLAN_MAX_MEETING_MARKS or signals["spoken_ratio"] >= PLAN_MAX_SPOKEN_RATIO:
        failed.append("doc_form")
    if model_items is not None and model_items < PLAN_MIN_MODEL_ITEMS:
        failed.append("model_items")
    return failed


def looks_like_business_plan(text: str) -> bool:
    # 글자 신호(항목 키워드·핵심어·금액 숫자)만으로 본 간단한 판단. 모델·Gemini 를 부르지 않아서 빠르다.
    return len(plan_failed_criteria(plan_text_signals(text))) < PLAN_FAIL_LIMIT


def plan_unavailable_result() -> ReportAiResult:
    llm_output = ReportAiLlmOutput(status="UNAVAILABLE", unavailable_reason=PLAN_UNAVAILABLE_REASON,
                                   guide=PLAN_UNAVAILABLE_GUIDE)
    return ReportAiResult(llm=llm_output, prompt_version=MODEL_VERSION)


async def analyze_report_with_model(text: str) -> ReportAiResult:
    # torch·transformers가 없는 환경에서도 서버가 켜지도록 모델 모드일 때만 불러온다
    from app.infrastructure.paragraph_model import predict_paragraphs

    paragraphs = split_report_paragraphs(text)
    if not paragraphs:
        raise ValueError("문단을 찾지 못했습니다")

    # 사업계획서가 아닌 문서는 모델을 돌리기 전에 먼저 걸러낸다 (시간·Gemini 호출 절약)
    signals = plan_text_signals(text)
    failed = plan_failed_criteria(signals)
    if len(failed) >= PLAN_FAIL_LIMIT:
        print(f"[REPORT_NOT_PLAN] 사업계획서 아님(모델 호출 전) signals={signals} failed={failed}")
        return plan_unavailable_result()

    preds = await asyncio.to_thread(predict_paragraphs, [para for _, _, para in paragraphs])
    # 번호가 있는 장 제목("6. 위험 관리") 아래 문단·표 행은 그 장의 평가 항목으로 먼저 배정한다. 장 제목이 없거나 모호하면 모델 예측 그대로.
    preds, overridden = assign_items_by_section(text, paragraphs, preds)
    if overridden:
        print(f"[report_ai] 장 제목 기준으로 문단 {overridden}개의 항목을 모델 예측 대신 배정함")
    header_ctx = header_context_by_item(text)   # 문단 수에서 뺀 표 머리글 행 (항목 요소 확인의 문맥으로만 씀)

    # 모델 결과까지 합쳐 한 번 더 확인 (문단이 잡힌 항목 수)
    model_items = len({label for label, _ in preds if label in ITEM_KEY_ORDER})
    failed = plan_failed_criteria(signals, model_items)
    if len(failed) >= PLAN_FAIL_LIMIT:
        print(f"[REPORT_NOT_PLAN] 사업계획서 아님(모델 호출 후) signals={signals} model_items={model_items} failed={failed}")
        return plan_unavailable_result()
    sections = " ".join(section for _, section, _ in paragraphs)

    items = []
    suggestions = []
    specific_counts = {}   # 항목별 구체적 문단 수 (핵심 강점 문구용)
    total_paragraphs = 0   # 6개 항목으로 분류된 문단 수 (총평용)
    for key in ITEM_KEY_ORDER:
        matched = [(page, para, prob) for (page, _, para), (label, prob) in zip(paragraphs, preds) if label == key]
        specific = [m for m in matched if is_specific(m[1])]
        specific_counts[key] = len(specific)
        total_paragraphs += len(matched)
        count = len(matched)
        if count == 0 and any(word in sections for word in SECTION_KEYWORDS[key]):
            count = 1
        score = specificity_to_score(count, len(specific))
        matched_texts = [m[1] for m in matched]
        # 표의 '평가 의견': 갖춘 요소·빠진 요소를 짚은 한 문장 (규칙)
        item_summary = build_item_summary(key, ITEM_NAMES[key], matched_texts, len(specific), header_ctx.get(key))

        if matched:
            # 구체적인 문단이 있으면 그중에서, 없으면 전체에서 확률이 가장 높은 문단을 근거로 보여준다
            best = max(specific or matched, key=lambda m: m[2])
            evidence = Evidence(quote=best[1][:100], page=best[0],
                                judgment=item_summary)
            if not specific:
                suggestions.append(Suggestion(priority="보통",
                                              problem=f"{ITEM_NAMES[key]}에 구체적인 수치나 근거가 부족합니다.",
                                              action=f"{ITEM_NAMES[key]}에 금액·인원·기간 등 구체적인 수치를 추가해 주세요."))
        else:
            evidence = Evidence(quote=None, page=None, judgment=item_summary)

        # 잘된 점 / 보완할 점 (규칙으로 생성)
        strengths = build_item_strengths(key, matched_texts, [m[1] for m in specific],
                                         best[1] if matched else None, header_ctx.get(key))
        gaps = build_item_gaps(key, ITEM_NAMES[key], matched_texts, len(specific), header_ctx.get(key))

        if score == 1:
            suggestions.append(Suggestion(priority="보통",
                                          problem=f"{ITEM_NAMES[key]} 관련 내용을 찾지 못했습니다.",
                                          action=f"{ITEM_NAMES[key]} 내용을 추가해 주세요."))

        # 보통(3단계) 항목도 항목별 보완할 점(gaps) 중 첫 번째를 "낮음" 제안으로 올린다 (미흡 이하는 위에서 이미 제안함)
        if score == 3 and gaps:
            suggestions.append(Suggestion(priority="낮음",
                                          problem=f"{ITEM_NAMES[key]}: {gaps[0]}",
                                          action=f"{ITEM_NAMES[key]} 내용을 금액·인원·기간 등 구체적인 근거와 함께 더 채워 주세요."))

        items.append(ItemReview(item_key=key, score=score, evidence=evidence, strengths=strengths, gaps=gaps))

    finance, finance_source = await extract_finance_for_model(text, paragraphs)

    print(f"[report_ai] 재무 수치 추출 방식: {finance_source}")   # 내부 정보라 화면·PDF에는 싣지 않는다
    summary_head = "문단 분류 모델로 항목별 관련 문단을 확인한 간이 검토 결과입니다."
    llm_output = ReportAiLlmOutput(status="OK", summary=summary_head,
                                   items=items, finance=finance, suggestions=suggestions)

    # 재무 수치는 원문 값만 뽑았으므로 Gemini 모드와 같은 방식으로 검산한다
    finance_checks = build_finance_checks(llm_output.finance)
    profit = next(item for item in llm_output.items if item.item_key == PROFIT_ITEM_KEY)
    before = profit.score
    cap_profit_score(llm_output.items, finance_checks)
    after_mismatch = profit.score
    cap_profit_score_when_missing(llm_output.items, finance_checks)
    # 상한으로 수익성 점수가 깎였으면 그 이유를 보완할 점에 적는다
    if after_mismatch < before:
        profit.gaps.append("재무 검산에서 맞지 않는 수치가 있어 보통 등급까지만 인정됩니다 (재무 수치 검산 참고)")
    elif profit.score < before:
        profit.gaps.append("재무 수치 대부분의 근거(세부 금액·산출 방식)가 없어 보통 등급까지만 인정됩니다")
    merged = build_finance_suggestions(finance_checks) + llm_output.suggestions
    llm_output.suggestions = sorted(merged, key=lambda s: PRIORITY_ORDER[s.priority])

    # 총평·핵심 강점·최종 의견 (점수 상한까지 적용한 최종 점수 기준)
    total_specific = sum(specific_counts.values())
    llm_output.summary = build_summary(summary_head, llm_output.items, ITEM_NAMES, total_paragraphs,
                                       total_specific, llm_output.suggestions)
    llm_output.key_strengths = build_key_strengths(llm_output.items, ITEM_NAMES, specific_counts)
    has_mismatch = any(check.result == "불일치" for check in finance_checks)
    llm_output.final_opinion = build_final_opinion(llm_output.items, ITEM_NAMES, has_mismatch)

    # 문장 보강: 점수·검산은 그대로 두고 문장만 Gemini로 다시 쓴다 (실패하면 위 규칙 문장 그대로)
    context = build_narrative_context(text, paragraphs, preds, llm_output, finance_checks, ITEM_NAMES, header_ctx)
    applied = apply_narrative(llm_output, await write_narrative_with_llm(context))
    print(f"[report_ai] 문장 보강: {'Gemini 문장 적용' if applied else '규칙 문장 사용 (Gemini 미사용·실패)'}")

    grades = build_grades(llm_output.items)
    total_score = calc_total_score(llm_output.items)
    total_grade = total_to_grade(total_score)

    return ReportAiResult(llm=llm_output, grades=grades, total_score=total_score, total_grade=total_grade,
        finance_checks=finance_checks, prompt_version=MODEL_VERSION)


async def extract_finance_for_model(text: str, paragraphs: list[tuple[int | None, str, str]]) -> tuple[FinanceRaw, str]:
    # 1) Gemini에 재무 수치만 묻는다 (짧은 별도 프롬프트, 출력은 FinanceRaw)
    # 2) Gemini가 실패하면(503·429 등) 규칙 추출로 대신한다 → 모델 모드는 Gemini 없이도 끝까지 돈다
    try:
        system_prompt = FINANCE_PROMPT_PATH.read_text(encoding="utf-8")
        structured_llm = get_llm().with_structured_output(FinanceRaw)
        messages = [
            ("system", system_prompt),
            ("human", f"<document>\n{text}\n</document>"),
        ]
        finance = await structured_llm.ainvoke(messages)
        if finance is None:
            raise ValueError("Gemini 재무 응답이 비어 있음")
        # 응답은 왔지만 숫자가 하나도 없으면(모든 칸이 null·빈 목록) 실패로 보고 규칙 추출로 넘어간다
        if not any(value not in (None, []) for value in finance.model_dump().values()):
            raise ValueError("Gemini 재무 응답에 숫자가 하나도 없음")
        return sanitize_finance(finance, text), "Gemini 추출"   # 합계·결과 행 제외, 영업일 수는 원문으로 다시 확인
    except Exception as e:
        print(f"[재무 추출] Gemini 실패, 규칙 추출로 대신함: {type(e).__name__}: {e}")
        # 규칙 추출은 짧은 표 행도 읽도록 재무용 문단 분리를 쓴다 (분류 모델용 문단은 그대로)
        finance_paragraphs = split_finance_paragraphs(text) or paragraphs
        return extract_finance([(section, para) for _, section, para in finance_paragraphs]), "규칙 추출 (Gemini 응답 실패)"
