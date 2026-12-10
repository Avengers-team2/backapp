import io
import re

# 표·이미지 안의 글자를 못 읽었을 수 있는 문서인지 원본 파일에서 확인한다 (UNREADABLE_CONTENT 안내의 조건 중 문서 쪽 절반).
# 이 신호만으로는 안내를 만들지 않는다. 항목 안내(ITEM_MISSING·ITEM_TOO_SHORT)가 1건 이상 있을 때만 쓴다. (report_notice_util.build_notices)
#  PDF : 이미지는 있는데 글자 레이어에서 뽑힌 글자가 MIN_PAGE_CHARS 미만인 쪽이 1쪽 이상 / OCR 로 글자를 더 읽은 문서
#  DOCX: 본문에 그림이 1개 이상 / 표 안의 글자를 문단으로 가져오지 못한 표(글자 없는 표, 표 안의 표)가 1개 이상
MIN_PAGE_CHARS = 50
OCR_EXTRA_CHARS = 20   # OCR 포함 글자 수가 글자 레이어보다 이만큼 이상 많으면 "OCR 로 글자를 읽은 문서"


def _nospace_len(s: str) -> int:
    return len(re.sub(r"\s", "", s or ""))


def _pdf_unreadable(content: bytes, extracted_text: str) -> bool:
    from pypdf import PdfReader

    layer_chars = 0
    for page in PdfReader(io.BytesIO(content)).pages:
        page_chars = _nospace_len(page.extract_text() or "")
        layer_chars += page_chars
        try:
            has_image = len(list(page.images)) > 0
        except Exception:
            has_image = False
        if has_image and page_chars < MIN_PAGE_CHARS:
            return True
    body = "".join(line for line in (extracted_text or "").splitlines() if not line.startswith("[p."))
    return _nospace_len(body) - layer_chars >= OCR_EXTRA_CHARS


def _docx_unreadable(content: bytes) -> bool:
    import docx

    document = docx.Document(io.BytesIO(content))
    body = document.element.body
    if body.xpath(".//w:drawing | .//w:pict"):
        return True
    for tbl in body.xpath("./w:tbl"):
        if tbl.xpath(".//w:tbl[ancestor::w:tc]"):   # 표 안의 표: 바깥 표를 읽을 때 안쪽 글자가 빠진다
            return True
        if not "".join(tbl.xpath(".//w:t/text()")).strip():   # 글자가 하나도 없는 표 (그림만 들어 있는 표)
            return True
    return False


def has_unreadable_signal(content: bytes, file_type: str, extracted_text: str = "") -> bool:
    """읽지 못한 표·이미지가 있을 수 있으면 True. 파일을 열지 못하면 False (안내를 만들지 않는다)."""
    try:
        if file_type == "pdf":
            return _pdf_unreadable(content, extracted_text)
        if file_type == "docx":
            return _docx_unreadable(content)
    except Exception:
        return False
    return False
