import re

from app.schema.report_ai_schema import FinanceCheck, Notice
from app.util.report_finance_util import MISSING_GUIDE, _subject, josa
from app.util.report_model_feedback_util import ITEM_CHECKLIST

# 기획서 내용 부족·불일치 안내(notices) 목록을 만든다 (규칙). 점수는 바꾸지 않는다. 유형 순서가 곧 화면 순서다.
#  ITEM_MISSING        항목으로 분류된 문단이 0개 (장 제목 아래 짧은 글도 없음)
#  UNREADABLE_CONTENT  표·이미지 안의 글자를 못 읽었을 수 있음 (문서 전체 1건, 항목 안내가 있을 때만)
#  FINANCE_MISSING     재무 검산이 "근거 누락"·"검산 불가"
#  FINANCE_MISMATCH    재무 검산이 "불일치"
#  ITEM_TOO_SHORT      항목은 있으나 문장 2개 미만이거나 80자 미만
#  NO_NUMBERS          숫자 근거가 필요한 항목에 숫자가 하나도 없음
#  HEADING_MISMATCH    장 제목과 그 아래 내용이 다른 항목
TYPE_ORDER = ["ITEM_MISSING", "UNREADABLE_CONTENT", "FINANCE_MISSING", "FINANCE_MISMATCH", "ITEM_TOO_SHORT", "NO_NUMBERS", "HEADING_MISMATCH"]
TYPE_TITLES = {
    "ITEM_MISSING": "빠진 항목", "UNREADABLE_CONTENT": "읽지 못한 내용", "FINANCE_MISSING": "재무 값 누락", "FINANCE_MISMATCH": "재무 계산 불일치",
    "ITEM_TOO_SHORT": "분량 부족", "NO_NUMBERS": "숫자 근거 없음", "HEADING_MISMATCH": "제목과 내용 불일치",
}

MIN_SENTENCES = 2          # 항목 글이 이보다 적은 문장이면 ITEM_TOO_SHORT
MIN_CHARS = 80             # 공백 뺀 글자 수가 이보다 적으면 ITEM_TOO_SHORT
NUMBER_ITEMS = ("market_customer", "business_model_profit", "operation_plan")   # 숫자 근거가 필요한 항목 (시장·재무·실행 계획)
UNREADABLE_TARGET = "표·이미지"
UNREADABLE_SUFFIX = " 표나 이미지에만 적었다면 글로도 적어 주세요."


def _names(item_key: str) -> list[str]:
    return [name for name, _ in ITEM_CHECKLIST.get(item_key, [])]


def _calc_text(formula: str | None) -> str | None:
    """검산식에서 계산 결과만 ("… = 9,300만 원" → "9,300만 원")."""
    if not formula or "=" not in formula:
        return None
    tail = formula.split(" / ")[0].rsplit("= ", 1)[-1]
    return re.sub(r"\s*\(.*\)$", "", tail).replace("약 ", "", 1).strip() or None


def _euro(word: str) -> str:
    """"567만 원" → "567만 원으로", "8.2개월" → "8.2개월로" (받침 없음·ㄹ받침은 "로")."""
    last = word.strip()[-1:]
    if "가" <= last <= "힣" and (ord(last) - 0xAC00) % 28 not in (0, 8):
        return word + "으로"
    return word + "로"


def _missing_message(label: str, missing: list[str]) -> str:
    """missing 의 "적힌 ○○"은 기획서에 적은 ○○ 값이 없다는 뜻이라 접두어를 뗀다. 검산 대상 값 자체뿐이면 그 값이 없다고 쓴다."""
    names = [n.removeprefix("적힌 ") for n in missing]
    others = [n for n in names if n not in label]
    if not others:
        return f"{josa(label, '이', '가')} 기획서에 적혀 있지 않아요."
    return f"{label} 검산에 필요한 {_subject(others)} 없어요."


def count_sentences(texts: list[str]) -> int:
    """문단마다 문장 수를 센다 (문장부호·줄바꿈 기준, 문단 하나는 최소 1문장)."""
    total = 0
    for text in texts:
        parts = [p for p in re.split(r"(?<=[.!?])\s+|\n+", text.strip()) if p.strip()]
        total += max(len(parts), 1 if text.strip() else 0)
    return total


def finance_notices(checks: list[FinanceCheck]) -> list[Notice]:
    out: list[Notice] = []
    for c in checks:
        if c.result == "근거 누락":
            if c.missing_inputs:
                message = _missing_message(c.label, c.missing_inputs)
                guide = MISSING_GUIDE.get(c.label, "필요한 값을 기획서에 적어 주세요.")
            elif c.missing_note:   # 예: 월 순이익이 0 이하라 회수 기간을 계산할 수 없는 경우
                head, _, tail = c.missing_note.partition("습니다. ")
                message, guide = f"{head}어요.", tail
            else:
                message = f"{c.label} 검산에 필요한 값이 없어요."
                guide = MISSING_GUIDE.get(c.label, "필요한 값을 기획서에 적어 주세요.")
            out.append(Notice(type="FINANCE_MISSING", target=c.label, message=message, guide=guide))
        elif c.result == "검산 불가":
            out.append(Notice(type="FINANCE_MISSING", target=c.label, message=f"{c.label} 검산에 필요한 표를 다 읽지 못했어요.",
                              guide="표에 적은 항목과 금액을 글로도 적어 주세요."))
        elif c.result == "불일치":
            calc = _calc_text(c.formula)
            if calc and c.original:
                message = f"{josa(c.label, '이', '가')} {_euro(c.original)} 적혀 있지만 계산하면 {josa(calc, '이에요', '예요')}."
            else:
                message = f"{josa(c.label, '이', '가')} 적힌 값과 검산 결과가 달라요."
            out.append(Notice(type="FINANCE_MISMATCH", target=c.label, message=message, guide="원문 수치를 다시 계산해 고쳐 적어 주세요."))
    return out


def item_notices(item_texts: dict[str, list[str]], item_labels: dict[str, str], mismatch_items: set[str] | None = None) -> list[Notice]:
    """item_texts: {항목 key: 그 항목 글(분류된 문단들, 없으면 장 제목 아래 본문 줄들)}. 6개 항목 key 가 모두 들어 있어야 한다."""
    out: list[Notice] = []
    skip = mismatch_items or set()   # 장 제목과 내용이 다른 항목은 HEADING_MISMATCH 로만 알린다
    for key, label in item_labels.items():
        texts = [t for t in item_texts.get(key, []) if t.strip()]
        if not texts:
            if key not in skip:
                names = _names(key)
                guide = f"{' · '.join(names)}을(를) 적어 주세요." if names else "이 항목의 내용을 적어 주세요."
                out.append(Notice(type="ITEM_MISSING", item_key=key, target=label, message=f"{label} 항목이 보이지 않아요.", guide=guide))
            continue
        if key in skip:
            continue
        chars = len(re.sub(r"\s", "", " ".join(texts)))
        if count_sentences(texts) < MIN_SENTENCES or chars < MIN_CHARS:
            out.append(Notice(type="ITEM_TOO_SHORT", item_key=key, target=label, message=f"{label} 내용이 너무 짧아요.",
                              guide=f"{' · '.join(_names(key))}을(를) 나눠 구체적으로 적어 주세요." if _names(key) else "내용을 나눠 구체적으로 적어 주세요."))
        elif key in NUMBER_ITEMS and not re.search(r"\d", " ".join(texts)):
            out.append(Notice(type="NO_NUMBERS", item_key=key, target=label, message=f"{label}에 숫자 근거가 없어요.",
                              guide="금액·인원·기간을 숫자로 적어 주세요."))
    return out


def heading_notices(mismatches: list[dict], item_labels: dict[str, str]) -> list[Notice]:
    out: list[Notice] = []
    for m in mismatches:
        title_label, to_label = item_labels.get(m["title_item"], m["title_item"]), item_labels.get(m["to_item"], m["to_item"])
        heading = re.sub(r"^\d+(?:-\d+)*[.)]\s*", "", m["chapter"]).strip() or m["chapter"]
        names = _names(m["title_item"])
        guide = (" · ".join(names) + "을(를) 적어 주세요.") if names else f"{title_label} 내용을 적어 주세요."
        out.append(Notice(type="HEADING_MISMATCH", item_key=m["title_item"], target=title_label,
                          message=f"'{heading}' 제목 아래 내용이 {to_label}에 가까워요.", guide=guide))
    return out


def build_notices(*, item_texts: dict[str, list[str]], item_labels: dict[str, str], mismatches: list[dict],
                  finance_checks: list[FinanceCheck], unreadable_source: bool = False) -> list[Notice]:
    items = item_notices(item_texts, item_labels, {m["title_item"] for m in mismatches})
    if unreadable_source and items_need_text(items):
        for n in items:
            if n.type in ("ITEM_MISSING", "ITEM_TOO_SHORT"):
                n.guide += UNREADABLE_SUFFIX
        items.append(Notice(type="UNREADABLE_CONTENT", target=UNREADABLE_TARGET, message="표나 이미지 안의 글자를 읽지 못했을 수 있어요.",
                            guide="표나 이미지에 적은 내용은 글로도 한 번 더 적어 주세요."))
    notices = items + finance_notices(finance_checks) + heading_notices(mismatches, item_labels)
    seen: set[tuple[str, str]] = set()
    unique = []
    for n in notices:   # 같은 유형 + 같은 대상은 한 건만
        if (n.type, n.target) not in seen:
            seen.add((n.type, n.target))
            unique.append(n)
    return sorted(unique, key=lambda n: TYPE_ORDER.index(n.type))   # 안정 정렬: 같은 유형은 만든 순서 그대로


def items_need_text(items: list[Notice]) -> bool:
    return any(n.type in ("ITEM_MISSING", "ITEM_TOO_SHORT") for n in items)
