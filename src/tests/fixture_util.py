"""보고서 테스트용 실제 fixture (backend/docs/fixtures/문래로스터스 사업계획서.docx). 없으면 None."""
from pathlib import Path

FIXTURE_PATH = Path(__file__).resolve().parents[2] / "docs" / "fixtures" / "문래로스터스 사업계획서.docx"


def load_fixture_text() -> str | None:
    if not FIXTURE_PATH.is_file():
        return None
    from app.util.report_image_ocr_util import read_docx_with_tables   # 서비스가 docx 를 읽는 방식 그대로
    return read_docx_with_tables(str(FIXTURE_PATH))
