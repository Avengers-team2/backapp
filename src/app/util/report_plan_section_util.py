import json
import re
from functools import lru_cache
from pathlib import Path

# 기획서 글을 번호 제목("3-2. 방문객 추정", "6장 위험 관리")별 섹션으로 나누고,
# 설정 파일(data/report_ai/basis_section_map.json)에 적힌 항목별 섹션·패턴으로 '있음/없음'을 판정한다.
#  - "없음" 판정 전에 매핑된 섹션의 전문(표 행 포함)을 먼저 읽고, 그다음 기획서 전체를 읽는다.
#  - 판정 결과에는 확인한 섹션 이름을 함께 돌려줘서 "3-2, 2-3 확인 결과 없음"처럼 보여 줄 수 있다.

MAP_PATH = Path(__file__).resolve().parent.parent / "data" / "report_ai" / "basis_section_map.json"
HEADING_RE = re.compile(r"^(\d+(?:-\d+)*)[.)]\s*(\S.{0,38})$|^(\d+)\s*장[.\s]\s*(\S.{0,30})$")


@lru_cache(maxsize=1)
def load_section_map() -> dict:
    try:
        data = json.loads(MAP_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in data.items() if isinstance(v, dict)}


def split_sections(text: str) -> list[dict]:
    """[{num, title, body}] 번호 제목 기준. 제목 줄 다음부터 다음 번호 제목 전까지가 body (표 행 포함)."""
    sections: list[dict] = []
    for raw in (text or "").replace("\r\n", "\n").split("\n"):
        line = raw.strip()
        m = HEADING_RE.match(line) if line and not line.endswith(("다.", "다")) else None
        if m:
            num = m.group(1) or m.group(3)
            sections.append({"num": num, "title": (m.group(2) or m.group(4)).strip(), "body": []})
        elif sections and line:
            sections[-1]["body"].append(line)
    return [{**s, "body": "\n".join(s["body"])} for s in sections]


def _mapped_sections(text: str, keywords: list[str]) -> list[dict]:
    pattern = "|".join(keywords) if keywords else None
    if not pattern:
        return []
    return [s for s in split_sections(text) if re.search(pattern, s["title"])]


def _passes(rule: dict, body: str) -> bool:
    all_of, any_of = rule.get("all_of") or [], rule.get("any_of") or []
    if all_of and not all(re.search(p, body) for p in all_of):
        return False
    if any_of and not any(re.search(p, body) for p in any_of):
        return False
    return bool(all_of or any_of)


def mapped_check(name: str, text: str) -> tuple[bool | None, str]:
    """(있음 여부, 확인한 곳). 매핑이 없는 항목은 (None, "")  → 기존 규칙만 쓴다.
    확인한 곳: 매핑된 섹션 번호("3-2, 2-3"), 해당 섹션이 없으면 "기획서 전체"."""
    rule = load_section_map().get(name)
    if not rule:
        return None, ""
    sections = _mapped_sections(text, rule.get("section_keywords") or [])
    for s in sections:
        if _passes(rule, s["body"]):
            return True, ""
    if _passes(rule, text):   # 섹션 제목이 달라도 기획서 어디엔가 있으면 있음
        return True, ""
    nums = list(dict.fromkeys(s["num"] for s in sections))
    nums = [n for n in nums if not any(o.startswith(n + "-") for o in nums)]   # 하위 섹션(3-2)이 있으면 상위(3)는 따로 보여 주지 않는다
    return False, ", ".join(nums) if nums else "기획서 전체"


def find_sections(text: str, title_pattern: str) -> list[dict]:
    """제목이 title_pattern 에 맞는 섹션 목록 (하위 섹션이 있으면 상위는 뺀다). [{num, title, body}]"""
    found = [s for s in split_sections(text) if re.search(title_pattern, s["title"]) and s["body"].strip()]
    nums = [s["num"] for s in found]
    return [s for s in found if not any(o.startswith(s["num"] + "-") for o in nums)]


def sections_text(sections: list[dict]) -> str:
    return "\n".join(s["body"] for s in sections)


def sections_label(sections: list[dict]) -> str | None:
    nums = list(dict.fromkeys(s["num"] for s in sections))
    return ", ".join(nums) if nums else None


# ─────────────────────────────────────────
# 장 제목 → 평가 항목 배정 (문단 분류 모델 모드)
#  번호가 있는 장 제목("6. 위험 관리") 아래의 문단·표 행은 그 장의 평가 항목으로 먼저 배정한다.
#  장 제목이 없거나(양식 없는 기획서) 어느 항목에도 안 맞거나 둘 이상에 맞으면(모호) 모델 예측을 그대로 쓴다.
#  매핑은 data/report_ai/section_item_map.json (코드에는 특정 양식·제목을 두지 않는다)
# ─────────────────────────────────────────
ITEM_MAP_PATH = Path(__file__).resolve().parent.parent / "data" / "report_ai" / "section_item_map.json"
# 번호 뒤에 공백이 있는 제목만 ("1.5배 증가" 같은 숫자 줄은 제목이 아니다)
NUMBERED_HEADING_RE = re.compile(r"^(\d+(?:-\d+)*)[.)]\s+(\S.{0,38})$")
OVERRIDE_PROB = 0.5   # 모델과 다른 항목으로 배정한 문단의 확률 값 (근거 문단 고를 때 모델이 확신한 문단보다 앞서지 않게)


@lru_cache(maxsize=1)
def load_item_map() -> dict[str, list[str]]:
    try:
        data = json.loads(ITEM_MAP_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in data.items() if isinstance(v, list) and not k.startswith("_")}


def parse_numbered_heading(line: str) -> tuple[str, str] | None:
    """"6. 위험 관리" → ("6", "위험 관리"). 문장(…다.)이거나 번호 제목이 아니면 None."""
    line = (line or "").strip()
    m = NUMBERED_HEADING_RE.match(line)
    if not m or line.endswith(("다.", "다", ".")):
        return None
    return m.group(1), m.group(2).strip()


def item_for_title(title: str) -> str | None:
    """장 제목 → 평가 항목 key. 어느 항목에도 안 맞거나 둘 이상에 맞으면 None."""
    hits = [key for key, patterns in load_item_map().items() if any(re.search(p, title) for p in patterns)]
    return hits[0] if len(hits) == 1 else None


def next_chapter_state(parsed: tuple[str, str] | None, last_top: int) -> int | None:
    """번호 제목이 장 구조에 맞는 제목인지 확인하고, 맞으면 새 '현재 장 번호'를 돌려준다 (아니면 None).
    최상위 번호는 앞서 나온 장보다 커야 하고("4." 뒤의 "1. 인스타그램 홍보" 같은 목록 번호는 제목이 아니다), 하위 번호("6-1")는 현재 장의 것이어야 한다."""
    if not parsed:
        return None
    parts = parsed[0].split("-")
    top = int(parts[0])
    if len(parts) == 1:
        return top if top > last_top else None
    return last_top if top == last_top else None


def chapter_titles(text: str) -> dict[str, str]:
    """기획서 글에서 최상위 장 번호 → 제목 ("6" → "위험 관리"). 장 구조에 맞는 제목만 본다."""
    chapters: dict[str, str] = {}
    last_top = -1
    for line in (text or "").replace("\r\n", "\n").split("\n"):
        parsed = parse_numbered_heading(line)
        state = next_chapter_state(parsed, last_top)
        if state is not None and "-" not in parsed[0]:
            chapters[parsed[0]] = parsed[1]
            last_top = state
    return chapters


def is_chapter_form(text: str) -> bool:
    """장 제목으로 평가 항목을 정할 수 있는 양식인지: 매핑되는 최상위 장 제목이 둘 이상.
    아니면(양식 없는 자유 형식) 문단 분류는 지금처럼 모델 예측만 쓰고 번호 줄도 문단으로 둔다."""
    return sum(1 for title in chapter_titles(text).values() if item_for_title(title)) >= 2


def items_for_sections(text: str, sections: list[str]) -> list[str | None]:
    """문단 앞 제목 줄(section) 목록 → 평가 항목 key (장 제목이 없거나 매핑이 없거나 모호하면 None).
    section 은 문단 바로 앞에 나온 번호 제목 줄 ("6. 위험 관리" 또는 "6-1. …")."""
    chapters = chapter_titles(text)
    out: list[str | None] = []
    for section in sections:
        parsed = parse_numbered_heading(section)
        top = parsed[0].split("-")[0] if parsed else None
        # 최상위 제목은 장 구조의 제목과 같아야 한다 (장 안의 "1. …" 목록 번호가 1장으로 오인되지 않게)
        title = chapters.get(top) if parsed and ("-" in parsed[0] or chapters.get(top) == parsed[1]) else None
        out.append(item_for_title(title) if title else None)
    return out


# 장 제목과 내용이 다른 항목인지 (HEADING_MISMATCH) 판단하는 기준
#  장 제목으로 배정한 항목과 모델 예측이 다르고, 그 장 문단의 과반이 '같은 다른 항목'으로 예측되면 장 제목보다 내용을 믿는다.
#  모델 확신이 낮은 문단은 세지 않는다 (softmax 최고 확률이 기준 미만이면 제목 배정 유지).
HEADING_MISMATCH_MIN_PROB = 0.7    # 이 확률 이상으로 예측한 문단만 '내용이 다른 항목'으로 센다
HEADING_MISMATCH_MIN_PARAS = 2     # 장에 문단이 이만큼 이상일 때만 판단 (문단 하나로 장 전체를 뒤집지 않는다)
ITEM_KEYS = ("item_differentiation", "market_customer", "business_model_profit", "marketing", "operation_plan", "risk_management")


def find_heading_mismatches(text: str, paragraphs: list[tuple[int | None, str, str]],
                            preds: list[tuple[str, float]]) -> list[dict]:
    """[{chapter: "4. 마케팅 전략", title_item, to_item, indices}] — 최상위 장 단위. indices 는 장 제목 대신 모델 예측을 따르는 문단 번호(그 장의 문단 전부)."""
    sections = [section for _, section, _ in paragraphs]
    items = items_for_sections(text, sections)
    titles = chapter_titles(text)
    by_chapter: dict[str, list[int]] = {}
    for i, (section, item) in enumerate(zip(sections, items)):
        parsed = parse_numbered_heading(section)
        if item and parsed:
            by_chapter.setdefault(parsed[0].split("-")[0], []).append(i)
    found = []
    for top, idxs in by_chapter.items():
        title_item = items[idxs[0]]
        if len(idxs) < HEADING_MISMATCH_MIN_PARAS:
            continue
        votes: dict[str, list[int]] = {}
        for i in idxs:
            label, prob = preds[i]
            if label in ITEM_KEYS and label != title_item and prob >= HEADING_MISMATCH_MIN_PROB:
                votes.setdefault(label, []).append(i)
        if not votes:
            continue
        to_item, moved = max(votes.items(), key=lambda kv: len(kv[1]))
        if len(moved) * 2 > len(idxs):
            # 제목 쪽 항목은 내용 없음으로 보므로 그 장의 문단은 모두 모델 예측을 따른다 (확신이 낮은 문단 포함)
            found.append({"chapter": f"{top}. {titles.get(top, '')}".strip(), "title_item": title_item, "to_item": to_item, "indices": idxs})
    return found


def chapter_bodies_by_item(text: str) -> dict[str, str]:
    """최상위 장 제목이 항목에 매핑되는 장의 본문(제목 줄 제외, 하위 장 포함, 길이와 상관없이 전부). 장 양식이 아니면 빈 dict."""
    if not is_chapter_form(text):
        return {}
    bodies: dict[str, list[str]] = {}
    current, last_top, chapters = None, -1, chapter_titles(text)
    for raw in (text or "").replace("\r\n", "\n").split("\n"):
        parsed = parse_numbered_heading(raw)
        state = next_chapter_state(parsed, last_top)
        if state is not None:
            last_top = state
            if "-" not in parsed[0]:
                current = item_for_title(chapters.get(parsed[0], parsed[1]))
            continue
        if current and raw.strip():
            bodies.setdefault(current, []).append(raw.strip())
    return {k: "\n".join(v) for k, v in bodies.items()}


def assign_items_by_section(text: str, paragraphs: list[tuple[int | None, str, str]],
                            preds: list[tuple[str, float]], keep_model: set[int] | None = None) -> tuple[list[tuple[str, float]], int]:
    """모델 예측(preds)을 장 제목 기준으로 바로잡는다. (바뀐 예측 목록, 바뀐 문단 수)
    keep_model: 장 제목과 내용이 다르다고 본 문단 번호 — 이 문단은 모델 예측을 그대로 둔다."""
    items = items_for_sections(text, [section for _, section, _ in paragraphs])
    fixed, changed = [], 0
    for i, (item, (label, prob)) in enumerate(zip(items, preds)):
        if keep_model and i in keep_model:
            fixed.append((label, prob))
        elif item and item != label:
            fixed.append((item, min(prob, OVERRIDE_PROB)))
            changed += 1
        else:
            fixed.append((label, prob))
    return fixed, changed


def header_context_by_item(text: str) -> dict[str, list[str]]:
    """문단 수에서 뺀 표 머리글 행을 항목별로 모은다 {항목 key: [머리글 행]}. 항목의 요소 확인(문맥)에만 쓴다."""
    from app.util.report_paragraph_util import split_header_rows

    rows = split_header_rows(text, getattr(text, "table_header_rows", frozenset()))
    context: dict[str, list[str]] = {}
    for (_, row), item in zip(rows, items_for_sections(text, [section for section, _ in rows])):
        if item:
            context.setdefault(item, []).append(row)
    return context
