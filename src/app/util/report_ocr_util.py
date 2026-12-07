import os

os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")   # easyocr·torch OpenMP 중복 로드 오류 우회 (llm 시험 때와 같음)

import math
import re

import numpy as np
from PIL import Image
from pypdf import PdfReader

# 기획서 PDF 속 이미지 글자 읽기 (상아 OCR 후처리 v3b를 llm/scripts에서 옮김)
# - 페이지 글자 레이어는 그대로 두고, 페이지 안 이미지만 EasyOCR로 읽어 원래 자리에 끼워 넣는다.
# - 긴 변 2000px 이하 이미지는 2배 확대해서 읽는다.
# - OCR 줄에만 정리 규칙(R1·R2·R3·R6·콜론 불릿)을 적용한다.
# - easyocr가 설치되어 있지 않으면 is_ocr_available()이 False → 기존 방식(글자만)으로 읽는다.

N_MIN_CHARS = 30            # 글자(공백 제외)가 이보다 적은 페이지는 글자 없는 페이지로 본다
MIN_IMAGE_SIDE = 100        # 이보다 작은 이미지는 OCR 하지 않는다
SMALL_IMAGE_SIDE = 300      # 글자가 충분한 페이지에서는 짧은 변이 이보다 작은 이미지(로고·아이콘 등)를 OCR 하지 않는다
                            #   (글자가 거의 없는 스캔본·캡처 페이지는 그대로 모두 읽는다)
UPSCALE_MAX_SIDE = 1200     # 긴 변이 이 값 이하인 이미지만 2배 확대 (기존 2000 → 1200: 큰 이미지는 확대 없이도 읽혀서 시간만 듦)
DEFAULT_CANVAS = 2560       # 확대하지 않는 이미지의 EasyOCR canvas_size (이보다 큰 이미지는 이 크기로 줄여서 읽음)
COLON_LABEL_MAX = 20
INDENT_RATIO = 0.5
SHORT_LEN = 20

BULLET_FIX = re.compile(r"^[·∙●◦▪°o]\s+(?=[가-힣])")
BULLET_START = re.compile(r"^\s*([◾•·▪■□○●◦※\-\*]|\d+(?:-\d+)*[.)]|[①-⑳])\s*")
TABLE_HEADER = re.compile(r"^(항목|구분|품목|분류|내용|단계|기간)\s+\S+(\s+\S+)?$")
HEADING_NO_PERIOD = re.compile(r"^(\d{1,2}(?:-\d{1,2})+)\s+(?=[가-힣A-Za-z])")
UNIT_AFTER = re.compile(r"^(월|일|주|시|분|명|인|개|회|년|세|원|만|천|억|평|%)")
AMOUNT_END = re.compile(r"\d[\d,]*(?:\.\d+)?\s?(?:만\s?원|천\s?원|원|억|%)$")
NUMBERED_HEADING = re.compile(r"^\d+(?:-\d+)*[.)]\s*\S")

_reader = None


def is_ocr_available() -> bool:
    try:
        import easyocr  # noqa: F401
    except ImportError:
        return False
    return True


def _get_reader():
    # 처음 한 번만 만든다 (처음 실행 때 한국어 OCR 모델 약 100MB를 내려받음)
    global _reader
    if _reader is None:
        import easyocr

        _reader = easyocr.Reader(["ko", "en"], gpu=False, verbose=False)
    return _reader


def _nospace_len(s: str) -> int:
    return len(re.sub(r"\s", "", s))


# ─────────────────────────────────────────
# OCR 상자 → 줄
# ─────────────────────────────────────────
def _build_lines(boxes) -> list[dict]:
    # 기울기 보정 후 y로 행을 묶고, 행마다 x 순서로 한 칸씩 띄어 한 줄로 만든다.
    items = []
    for pts, text, _conf in boxes:
        text = str(text).strip()
        if text:
            items.append({"text": text, "p": np.array(pts, dtype=float)})
    if not items:
        return []

    angles = []
    for it in items:
        p = it["p"]
        w, h = np.linalg.norm(p[1] - p[0]), np.linalg.norm(p[3] - p[0])
        if w > 2 * h:
            angles.append(math.atan2(p[1][1] - p[0][1], p[1][0] - p[0][0]))
    ang = float(np.median(angles)) if angles else 0.0
    c, s = math.cos(-ang), math.sin(-ang)
    for it in items:
        cx, cy = it["p"].mean(axis=0)
        it["x"], it["y"] = cx * c - cy * s, cx * s + cy * c
        px, py = it["p"][0]
        it["lx"] = px * c - py * s
        it["h"] = float(np.linalg.norm(it["p"][3] - it["p"][0]))

    tol = 0.6 * float(np.median([it["h"] for it in items]))
    items.sort(key=lambda it: it["y"])
    rows, cur = [], [items[0]]
    for it in items[1:]:
        if it["y"] - np.mean([x["y"] for x in cur]) > tol:
            rows.append(cur)
            cur = [it]
        else:
            cur.append(it)
    rows.append(cur)

    lines = []
    for r in rows:
        r.sort(key=lambda it: it["x"])
        text = BULLET_FIX.sub("• ", " ".join(it["text"] for it in r))
        lines.append({"text": text, "lx": min(it["lx"] for it in r),
                      "h": float(np.median([it["h"] for it in r])), "nbox": len(r)})
    return lines


def _colon_bullet(line: str) -> bool:
    # 줄이 '짧은 항목: 값' 모양이면 True (시각 11:00·이미 불릿/번호 제목인 줄 제외)
    if BULLET_START.match(line):
        return False
    m = re.search(r"[:：]", line)
    if not m:
        return False
    i = m.start()
    label, rest = line[:i].strip(), line[i + 1:].strip()
    if not label or len(label) > COLON_LABEL_MAX or not rest:
        return False
    if i > 0 and line[i - 1].isdigit() and i + 1 < len(line) and line[i + 1].isdigit():
        return False
    return True


def _is_table_block(lines: list[str]) -> bool:
    return any(TABLE_HEADER.match(ln.strip()) and len(ln.strip()) <= 15 for ln in lines)


def _is_amount_line(t: str) -> bool:
    t = t.strip()
    return (len(t) < SHORT_LEN and AMOUNT_END.search(t) is not None
            and not BULLET_START.match(t) and not NUMBERED_HEADING.match(t))


# ─────────────────────────────────────────
# 이미지 1장 → 줄 목록 (v3b process_block_b)
# ─────────────────────────────────────────
def ocr_image_lines(pil: Image.Image, page_has_text: bool) -> list[str]:
    im = pil.convert("RGB")
    scale = 2 if max(im.size) <= UPSCALE_MAX_SIDE else 1
    canvas = DEFAULT_CANVAS
    if scale == 2:
        im = im.resize((im.width * 2, im.height * 2), Image.LANCZOS)
        canvas = max(im.size)   # 확대한 이미지 크기에 맞춤 (다시 줄어들지 않게)

    boxes = _get_reader().readtext(np.array(im), detail=1, paragraph=False, canvas_size=canvas)
    if scale == 2:  # 좌표를 원본 이미지 기준으로 되돌린다
        boxes = [([[x / 2, y / 2] for x, y in b[0]], b[1], b[2]) for b in boxes]
    lines = _build_lines(boxes)

    for ln in lines:
        t = re.sub(r"^\.(?=[가-힣])", "• ", ln["text"])   # R6: 맨 앞 "." + 한글 → 불릿
        m = HEADING_NO_PERIOD.match(t)                     # R1: 번호 제목 마침표 복원
        if m and not UNIT_AFTER.match(t[m.end():]):
            t = m.group(1) + ". " + t[m.end():]
        ln["text"] = t

    if not _is_table_block([l["text"] for l in lines]):
        for ln in lines:  # 콜론 불릿
            if _colon_bullet(ln["text"]):
                ln["text"] = "• " + ln["text"]

        if page_has_text and lines:  # R3: 본문 속 작은 이미지에서만 들여쓰기 불릿
            min_lx = min(l["lx"] for l in lines)
            hmed = float(np.median([l["h"] for l in lines]))
            ind = [l for l in lines if l["lx"] - min_lx >= INDENT_RATIO * hmed and l["nbox"] == 1
                   and not BULLET_START.match(l["text"]) and not NUMBERED_HEADING.match(l["text"])]
            if len(ind) >= 2:
                for ln in ind:
                    ln["text"] = "• " + ln["text"]

        i = 0  # R2: "항목+금액" 짧은 줄이 2줄 이상 연속이면 불릿
        while i < len(lines):
            if _is_amount_line(lines[i]["text"]):
                j = i
                while j + 1 < len(lines) and _is_amount_line(lines[j + 1]["text"]):
                    j += 1
                if j - i + 1 >= 2:
                    for k in range(i, j + 1):
                        lines[k]["text"] = "• " + lines[k]["text"]
                i = j + 1
            else:
                i += 1

    return [l["text"] for l in lines]


# ─────────────────────────────────────────
# PDF 페이지 → 글자 + 이미지 OCR
# ─────────────────────────────────────────
def _page_events(page):
    # 콘텐츠 스트림 순서로 글자 조각과 이미지 그리기(Do)를 모은다.
    events = []

    def vt(text, cm, tm, font_dict, font_size):
        if text and text.strip():
            events.append(("text", text))

    def vob(op, args, cm, tm):
        if op == b"Do" and args:
            events.append(("do", str(args[0]).lstrip("/")))

    full = page.extract_text(visitor_text=vt, visitor_operand_before=vob) or ""
    return full, events


def _page_text_with_ocr(page) -> str:
    full, events = _page_events(page)
    n_chars = _nospace_len(full)
    try:
        imgs = list(page.images)
    except Exception:
        imgs = []
    if not imgs:
        return full.strip()

    # 이미지가 그려지기 전까지 나온 글자 수(공백 제외)로 위치를 잡는다. 못 찾으면 페이지 끝.
    by_name = {im.name.rsplit(".", 1)[0]: im for im in imgs}
    order, chars_before = [], 0
    for kind, val in events:
        if kind == "text":
            chars_before += _nospace_len(val)
        elif kind == "do" and val in by_name and val not in [o[0] for o in order]:
            order.append((val, chars_before))
    for key in by_name:
        if key not in [o[0] for o in order]:
            order.append((key, n_chars))

    page_has_text = n_chars >= N_MIN_CHARS
    blocks = []
    for name, before in order:
        try:
            pil = by_name[name].image
        except Exception:
            continue   # 꺼낼 수 없는 이미지 형식은 건너뜀
        if min(pil.size) < MIN_IMAGE_SIDE:
            continue
        if page_has_text and min(pil.size) < SMALL_IMAGE_SIDE:
            continue   # 글자 있는 페이지의 로고·아이콘 등 작은 이미지는 건너뜀
        lines = ocr_image_lines(pil, page_has_text)
        if lines:
            blocks.append((before, lines))

    # 글자 줄 사이에 OCR 블록 끼워 넣기 (앞뒤 빈 줄 → 문단 나누기에서 따로 문단)
    text_lines = full.splitlines()
    insert_after = {}
    for before, lines in blocks:
        acc, idx = 0, -1
        if before > 0:
            for i, ln in enumerate(text_lines):
                acc += _nospace_len(ln)
                idx = i
                if acc >= before:
                    break
        insert_after.setdefault(idx, []).append(lines)

    out = []
    for lines in insert_after.get(-1, []):
        out += [""] + lines + [""]
    for i, ln in enumerate(text_lines):
        out.append(ln)  # 글자 레이어 줄은 그대로
        for lines in insert_after.get(i, []):
            out += [""] + lines + [""]
    return "\n".join(out).strip()


def extract_pdf_text_with_ocr(path: str) -> str:
    # 기존 PyPDFLoader 결과와 같은 모양: 페이지마다 [p.숫자] 표시, 페이지 사이 빈 줄
    pages = []
    for pno, page in enumerate(PdfReader(path).pages, start=1):
        pages.append(f"[p.{pno}]\n{_page_text_with_ocr(page)}")
    return "\n\n".join(pages)
