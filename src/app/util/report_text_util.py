import os
import tempfile
import time

from langchain_community.document_loaders import Docx2txtLoader, PyPDFLoader

MIN_TEXT_LENGTH = 200   # 이보다 글자가 적으면 스캔 이미지 PDF 등으로 보고 검토하지 않음


IMAGE_FILE_TYPES = {"png", "jpg", "jpeg"}


# [예전 방식] 글자만 읽는 로더. 새 로더와 결과를 비교하는 검증(scripts/check_text_loader.py)용으로 남겨 둔다.
# 업로드한 기획서(pdf/docx) 내용 → AI에 넘길 텍스트
# 프롬프트 규칙에 맞춰 PDF는 페이지마다 [p.숫자] 표시를 붙인다.
def extract_report_text_legacy(content: bytes, file_type: str) -> str:
    suffix = f".{file_type}"

    # LangChain 문서 로더는 파일 경로를 받으므로 임시 파일에 저장해서 읽는다.
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp.write(content)
        tmp_path = tmp.name

    try:
        if file_type == "pdf":
            docs = PyPDFLoader(tmp_path).load()
            pages = [
                f"[p.{doc.metadata.get('page', i) + 1}]\n{doc.page_content.strip()}"
                for i, doc in enumerate(docs)
            ]
            return "\n\n".join(pages)

        if file_type == "docx":
            docs = Docx2txtLoader(tmp_path).load()
            return "\n\n".join(doc.page_content.strip() for doc in docs)

        raise ValueError(f"지원하지 않는 파일 형식입니다: {file_type}")

    finally:
        os.remove(tmp_path)


# DOCX의 문단과 표를 문서 순서대로 읽는다. 표는 행 하나를 한 줄로, 병합 셀 중복은 제거.
# (노트북 06_image_loader 의 read_docx_with_tables)
def read_docx_with_tables(path: str) -> str:
    import docx
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    document = docx.Document(path)
    parts = []
    for child in document.element.body.iterchildren():
        tag = child.tag.split("}")[-1]
        if tag == "p":
            parts.append(Paragraph(child, document).text)
        elif tag == "tbl":
            for row in Table(child, document).rows:
                cells = []
                for cell in row.cells:
                    t = " ".join(cell.text.split())
                    if t and (not cells or cells[-1] != t):   # 병합된 셀이 두 번 읽히는 것 방지
                        cells.append(t)
                if cells:
                    parts.append(" ".join(cells))
    return "\n\n".join(parts)


# 업로드한 기획서 → {text, method, low_conf_numbers, seconds}
#   pdf  : 글자 + (이미지가 있는 페이지만) 이미지 OCR, 페이지마다 [p.숫자]
#   docx : 문단 + 표
#   png/jpg/jpeg : OCR, [p.1] 표시
# low_conf_numbers: OCR 에서 신뢰도가 낮게 읽힌 숫자 (값은 바꾸지 않고 기록만)
def extract_report_text_detail(content: bytes, file_type: str) -> dict:
    if file_type not in {"pdf", "docx"} | IMAGE_FILE_TYPES:
        raise ValueError(f"지원하지 않는 파일 형식입니다: {file_type}")

    t0 = time.perf_counter()
    low_rows: list[dict] = []

    with tempfile.NamedTemporaryFile(suffix=f".{file_type}", delete=False) as tmp:
        tmp.write(content)
        tmp_path = tmp.name

    try:
        if file_type == "pdf":
            from pypdf import PdfReader

            from app.util.report_ocr_util import process_page

            pages, methods = [], []
            for pno, page in enumerate(PdfReader(tmp_path).pages, 1):
                page_text, info, _dumps, lows = process_page(page, pno, [])
                pages.append(f"[p.{pno}]\n{page_text.strip()}")
                methods.append(info["method"])
                low_rows += lows
            text = "\n\n".join(pages)
            method = "PDF: " + ", ".join(dict.fromkeys(methods))

        elif file_type == "docx":
            text = read_docx_with_tables(tmp_path)
            method = "DOCX: 문단 + 표"

        else:
            from app.util.report_ocr_util import ocr_image

            lines, low_rows = ocr_image(tmp_path)
            text = "[p.1]\n" + "\n".join(lines).strip()
            method = "이미지 OCR"
    finally:
        os.remove(tmp_path)

    return {
        "text": text,
        "method": method,
        "low_conf_numbers": low_rows,
        "seconds": round(time.perf_counter() - t0, 1),
    }


# 업로드한 기획서(pdf/docx/png/jpg/jpeg) 내용 → AI에 넘길 텍스트 (부르는 쪽 코드는 그대로)
def extract_report_text(content: bytes, file_type: str) -> str:
    return extract_report_text_detail(content, file_type)["text"]


# 페이지 표시를 뺀 실제 글자 수가 충분한지
def has_enough_text(text: str) -> bool:
    body = "".join(line for line in text.splitlines() if not line.startswith("[p."))
    return len(body.strip()) >= MIN_TEXT_LENGTH
