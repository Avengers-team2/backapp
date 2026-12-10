from app.schema.report_ai_schema import ItemNotice, ItemReview
from app.util.report_finance_util import josa
from app.util.report_model_feedback_util import ITEM_CHECKLIST

# 평가 항목이 기획서에서 빠졌거나(1단계) 근거가 약할 때(2단계) 무엇을 적으면 되는지 안내한다 (규칙, 모든 기획서 공통).
#  - 1단계(관련 문단 0개)  → missing_items : "이런 내용을 적어 주세요" 한 문장 (ITEM_CHECKLIST 의 요소 이름을 그대로 쓴다)
#  - 2단계(문단은 있으나 구체적 문단 0개) → weak_items : "숫자·기간 근거를 더해 주세요"
MISSING_SCORE = 1
WEAK_SCORE = 2


def _join_names(names: list[str]) -> str:
    """["위험 요인", "대응 방안"] → "위험 요인과 대응 방안을" / 3개 이상은 "A, B, C를"."""
    if len(names) == 1:
        return josa(names[0], "을", "를")
    if len(names) == 2:
        return josa(names[0], "과", "와") + " " + josa(names[1], "을", "를")
    return ", ".join(names[:-1]) + ", " + josa(names[-1], "을", "를")


def missing_guide(item_key: str) -> str:
    names = [name for name, _ in ITEM_CHECKLIST.get(item_key, [])]
    if not names:
        return "이 항목의 내용을 금액·인원·기간 같은 숫자와 함께 적어 주세요."
    return f"{_join_names(names)} 금액·인원·기간 같은 숫자와 함께 적어 주세요."


def weak_guide(item_key: str) -> str:
    return "숫자·기간 근거를 더해 주세요. 금액·인원·기간 같은 수치로 구체적으로 적으면 좋습니다."


def short_guide(label: str) -> str:
    return f"{label} 관련 내용이 한두 문장뿐이에요. 별도 문단으로 나눠 구체적으로 적어 주세요."


def build_item_notices(items: list[ItemReview], names: dict[str, str],
                       short_keys: set[str] | None = None) -> tuple[list[ItemNotice], list[ItemNotice], list[ItemNotice]]:
    """(빠진 항목, 근거가 약한 항목, 내용이 짧아 평가하기 어려운 항목). 점수는 바꾸지 않고 안내만 만든다.
    short_keys: 1단계지만 항목 키워드가 글 전체에 있는 항목 → '빠졌다'고 단정하지 않고 short 로 구분한다."""
    missing, weak, short = [], [], []
    for item in items:
        label = names.get(item.item_key, item.item_key)
        if item.score == MISSING_SCORE and item.item_key in (short_keys or set()):
            short.append(ItemNotice(item_key=item.item_key, label=label, guide=short_guide(label)))
        elif item.score == MISSING_SCORE:
            missing.append(ItemNotice(item_key=item.item_key, label=label, guide=missing_guide(item.item_key)))
        elif item.score == WEAK_SCORE:
            weak.append(ItemNotice(item_key=item.item_key, label=label, guide=weak_guide(item.item_key)))
    return missing, weak, short
