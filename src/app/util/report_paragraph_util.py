import re

MIN_TEXT_LEN = 20  # make_split.py 와 같은 기준

# 목록 기호로 시작하는 줄은 각각 따로 한 문단으로 본다
BULLET_PATTERN = re.compile(r"^\s*([◾•·▪■□○●◦※\-\*]|\d+[.)]|[①-⑳])\s*")


def _block_paragraphs(block: str) -> list[str]:
    lines = [line.strip() for line in block.split("\n") if line.strip()]
    if not lines:
        return []
    # 5) 덩어리 안에 목록 기호로 시작하는 줄이 있으면 줄마다 따로 문단으로 나눈다
    if sum(bool(BULLET_PATTERN.match(line)) for line in lines) >= 2:
        paragraphs = []
        current = ""
        for line in lines:
            if BULLET_PATTERN.match(line) and current:
                paragraphs.append(current)
                current = line
            else:
                current = f"{current} {line}".strip()
        if current:
            paragraphs.append(current)
        return paragraphs
    # 6) 아니면 덩어리 안의 줄을 한 칸 띄어 이어서 한 문단으로 만든다
    return [" ".join(lines)]


def _blocks(text: str) -> list[str]:
    # 4) 줄바꿈을 \n 으로 통일하고, 빈 줄(공백만 있는 줄 포함) 기준으로 덩어리를 나눈다
    return re.split(r"\n\s*\n", text.replace("\r\n", "\n").replace("\r", "\n"))


def split_text(text: str) -> list[str]:
    paragraphs = [p for block in _blocks(text) for p in _block_paragraphs(block)]
    # 7) 앞뒤 공백을 지우고 MIN_TEXT_LEN 미만인 문단(제목 등)은 뺀다
    return [p.strip() for p in paragraphs if len(p.strip()) >= MIN_TEXT_LEN]


def _scan_sections(text: str, header_rows):
    """(section, 문단, 머리글 행 여부)를 차례로 내보낸다. 머리글 행 구분은 장 구조가 있는 양식에서만 한다."""
    from app.util.report_plan_section_util import is_chapter_form, next_chapter_state, parse_numbered_heading

    use_sections = is_chapter_form(text)
    section, last_top = "", -1
    for block in _blocks(text):
        stripped = block.strip()
        if use_sections and stripped and "\n" not in stripped:
            parsed = parse_numbered_heading(stripped)
            state = next_chapter_state(parsed, last_top)
            if state is not None:
                section, last_top = stripped, state
                continue
        for para in _block_paragraphs(block):
            para = para.strip()
            if len(para) >= MIN_TEXT_LEN:
                yield section, para, use_sections and para in header_rows


def split_text_sections(text: str, header_rows=frozenset()) -> list[tuple[str, str]]:
    """쪽 표시가 없는 글(DOCX 등)을 (section, 문단) 목록으로 자른다.
    장 구조가 있는 양식(번호 제목 "6. 위험 관리" 등)이면 번호 제목 줄은 문단에 넣지 않고 그 뒤 문단들의 section 으로 붙이고,
    표의 머리글 행(header_rows)은 문단 수에서 뺀다.
    그런 양식이 아니면 section 은 비우고 문단은 split_text 와 같다 (양식 없는 기획서는 지금처럼)."""
    return [(section, para) for section, para, is_header in _scan_sections(text, header_rows) if not is_header]


def split_header_rows(text: str, header_rows=frozenset()) -> list[tuple[str, str]]:
    """split_text_sections 가 문단 수에서 뺀 표 머리글 행 [(section, 행)]. 항목의 요소(차별점·위험 요인 등) 확인의 문맥으로만 쓴다."""
    return [(section, para) for section, para, is_header in _scan_sections(text, header_rows) if is_header]


MIN_PDF_ITEM_LEN = 5  # PDF 의 불릿·표 행은 이 글자 수 미만이면 제외
# "1. 사업 개요", "3-1. 목표 고객" 같은 번호 제목 (짧은 줄만, 문장은 제외)
# + 이미지 OCR이 번호 뒤 마침표를 못 읽은 "2 시장 분석" (숫자 1~2자리 + 공백 + 한글만 짧게)
HEADING_PATTERN = re.compile(r"^\d+(?:-\d+)*[.)]\s*\S.{0,38}$|^\d{1,2}\s+[가-힣][가-힣\s·/]{1,15}$")
# 숫자+단위가 있는 줄은 짧아도 내용이 있는 줄로 본다 (OCR이 앞의 "-" 불릿을 못 읽은 "월 비용 3,400만원" 등)
NUM_UNIT_PATTERN = re.compile(r"\d[\d,]*(?:\.\d+)?\s*(?:만\s*원|천\s*원|원|억|%|개월|명|일|평|석|개)")
# 표 머리글 줄: "항목 내용", "구분 금액" 처럼 짧고 첫 낱말이 열 이름인 줄
TABLE_HEADER_PATTERN = re.compile(r"^(항목|구분|품목|분류|내용|단계|기간)\s+\S+(\s+\S+)?$")
FULL_LINE_RATIO = 0.75  # 이 비율 이상 긴 줄은 "줄바꿈으로 잘린 줄"로 본다


def is_heading(line: str) -> bool:
    return bool(HEADING_PATTERN.match(line)) and not line.endswith(("다.", "."))


def split_pdf_text(text: str) -> list[tuple[str, str]]:
    """PDF 글자를 (section, 문단) 목록으로 자른다. 제목 줄은 문단에 넣지 않고 section 으로만 쓴다."""
    lines = [ln.strip() for ln in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    max_len = max((len(ln) for ln in lines), default=0)
    full_len = max_len * FULL_LINE_RATIO

    result: list[tuple[str, str]] = []
    section = ""
    current = ""      # 이어 붙이는 중인 문단
    cur_kind = ""     # "bullet" 또는 "prose"
    prev_full = False  # 직전 줄이 꽉 찬 줄이었는지
    in_table = False

    def flush() -> None:
        nonlocal current, cur_kind
        short_ok = cur_kind == "bullet" or NUM_UNIT_PATTERN.search(current)
        min_len = MIN_PDF_ITEM_LEN if short_ok else MIN_TEXT_LEN
        if current and len(current) >= min_len:
            result.append((section, current))
        current, cur_kind = "", ""

    for line in lines:
        if not line:  # 빈 줄(쪽 바뀜 등): 문단은 끝내되 표 상태는 유지
            flush()
            prev_full = False
            continue
        if is_heading(line):
            flush()
            section = line
            in_table = False
            prev_full = False
            continue
        if TABLE_HEADER_PATTERN.match(line) and len(line) <= 15:
            flush()
            in_table = True
            prev_full = False
            continue
        if in_table:
            if line.endswith(("다.", ".")) or BULLET_PATTERN.match(line):
                in_table = False  # 표가 끝나고 일반 문장이 시작됨
            else:
                flush()
                if len(line) >= MIN_PDF_ITEM_LEN:
                    result.append((section, line))
                continue
        if BULLET_PATTERN.match(line):
            flush()
            current, cur_kind = line, "bullet"
        elif current and prev_full:
            current = f"{current} {line}"  # 줄바꿈으로 잘린 문장 이어 붙이기
        else:
            flush()
            current, cur_kind = line, "prose"
        # 괄호로 닫힌 줄 "(재료비 1,500 / 인건비 1,200)"은 완결된 줄이라 다음 줄을 이어 붙이지 않는다
        prev_full = len(line) >= full_len and not line.endswith(("다.", ".", ")"))
    flush()
    return result


PAGE_PATTERN = re.compile(r"\[p\.(\d+)\]\n?")

def split_report_paragraphs(text: str) -> list[tuple[int | None, str, str]]:
    if not text.startswith("[p."):
        header_rows = getattr(text, "table_header_rows", frozenset())   # DOCX 표의 머리글 행 (read_docx_with_tables 가 기억해 둔 것)
        return [(None, section, p) for section, p in split_text_sections(text, header_rows)]

    parts = PAGE_PATTERN.split(text)
    pages = []

    for i, p in zip(parts[1::2], parts[2::2]):
        pages.append((int(i), p))

    clean = "\n\n".join(p for _, p in pages)
    pairs = split_pdf_text(clean)

    page_keys = []
    for num, page_text in pages:
        page_keys.append((num, re.sub(r"\s", "", page_text)))

    result = []
    for section, para in pairs:
        key = re.sub(r"\s", "", para)[:15]

        page = None
        for num, flat in page_keys:
            if key in flat:
                page = num
                break

        result.append((page, section, para))

    return result


def split_finance_paragraphs(text: str) -> list[tuple[int | None, str, str]]:
    """재무 규칙 추출용 문단 목록 (split_report_paragraphs 와 같은 모양).
    쪽 표시가 있는 PDF 는 기존 방식 그대로. DOCX·이미지처럼 쪽 표시가 없는 글은 PDF 와 같은 방식(split_pdf_text)으로 잘라서
    "권리금 500만 원" 같은 20자 미만 표 행이 버려지지 않게 하고, "5-1. 창업 비용" 같은 제목을 구역(section)으로 쓴다.
    (문단 분류 모델 입력은 바꾸지 않는다. 재무 추출에서만 쓴다.)"""
    from app.util.report_finance_extract_util import mark_finance_subtables   # 표 제목("창업 비용 항목 금액")을 구역 제목으로

    text = mark_finance_subtables(text)
    if text.startswith("[p."):
        return split_report_paragraphs(text)
    return [(None, section, para) for section, para in split_pdf_text(text)]
