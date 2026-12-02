# 기획서 이미지(PNG/JPG) 읽기, DOCX 표 읽기.
# PDF 속 이미지 OCR은 팀원의 report_ocr_util.py 를 그대로 쓰고, 이 파일은 그 위에 얹는 작은 함수만 둔다.
# (report_ocr_util.py 는 수정하지 않는다)

IMAGE_FILE_TYPES = {"png", "jpg", "jpeg"}


# 이미지 파일 → OCR 로 읽은 글자 줄 목록
# 휴대폰 사진은 EXIF 회전 정보가 있어서 먼저 바로 세운 뒤 읽는다.
def read_image_lines(path: str) -> list[str]:
    from PIL import Image, ImageOps

    from app.util.report_ocr_util import ocr_image_lines

    with Image.open(path) as img:
        pil = ImageOps.exif_transpose(img).convert("RGB")
    return ocr_image_lines(pil, False)


# DOCX의 문단과 표를 문서 순서대로 읽는다. 표는 행 하나를 한 줄로, 병합 셀 중복은 제거.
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
