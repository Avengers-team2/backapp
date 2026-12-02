# 출처: 상아 님 ocr_extract(v1) / ocr_extract_v2 / ocr_extract_v3 / ocr_extract_v3b
# 로더(통합 텍스트 로더)가 실제로 쓰는 함수·상수만 복사했다. 함수 안의 로직(전처리·신뢰도 기준 등)은 바꾸지 않았다.
# 노트북 전용 부분(경로, 파일 저장, print, v3.process_block 바꿔치기)만 정리했다.
#   - v3b 는 v3.process_block 을 process_block_b 로 바꿔치기해서 썼으므로,
#     여기서는 process_page 가 process_block_b 를 바로 부른다.
# 원본(llm/scripts)은 건드리지 않는다.

import os

os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")

import math
import re
import time

import numpy as np
from PIL import Image, ImageOps

# ---------------------------------------------------------------- 상수
# [v1 ocr_extract]
N_MIN_CHARS = 30       # 글자(공백 제외)가 이보다 적은 페이지는 글자 없는 페이지로 본다
MIN_IMAGE_SIDE = 100   # 이보다 작은 이미지는 OCR 하지 않는다
BULLET_FIX = re.compile(r"^[·∙●◦▪°o]\s+(?=[가-힣])")

# [v2 ocr_extract_v2]
UPSCALE_MAX_SIDE = 2000   # 긴 변이 이 값 이하인 이미지만 2배 확대
UPSCALE_CANVAS = 5200     # 2배 확대한 이미지가 다시 줄어들지 않게 EasyOCR canvas_size 를 키움
LOW_CONF = 0.5            # 이보다 낮은 신뢰도 상자의 숫자를 목록으로 표시
COLON_LABEL_MAX = 20
BULLET_START = re.compile(r"^\s*([◾•·▪■□○●◦※\-\*]|\d+(?:-\d+)*[.)]|[①-⑳])\s*")
TABLE_HEADER = re.compile(r"^(항목|구분|품목|분류|내용|단계|기간)\s+\S+(\s+\S+)?$")
NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?(?:\s?(?:만\s?원|원|%|개월|개|년|월|일|주|명|인|시간|분|평|㎡|kg|g))?(?:~\d+(?:월|일|년)?)?")

# [v3 ocr_extract_v3]
INDENT_RATIO = 0.5
SHORT_LEN = 20
HEADING_NO_PERIOD = re.compile(r"^(\d{1,2}(?:-\d{1,2})+)\s+(?=[가-힣A-Za-z])")
UNIT_AFTER = re.compile(r"^(월|일|주|시|분|명|인|개|회|년|세|원|만|천|억|평|%)")
AMOUNT_END = re.compile(r"\d[\d,]*(?:\.\d+)?\s?(?:만\s?원|천\s?원|원|억|%)$")
NUMBERED_HEADING = re.compile(r"^\d+(?:-\d+)*[.)]\s*\S")

# ---------------------------------------------------------------- EasyOCR (한 번만 만들어 재사용)
_reader = None


# [v1 get_reader] 처음 한 번만 만든다. 모델 다운로드도 이때 한 번만 일어난다.
def get_reader():
    global _reader
    if _reader is None:
        import easyocr

        _reader = easyocr.Reader(["ko", "en"], gpu=False, verbose=False)
    return _reader


# ---------------------------------------------------------------- v1 에서 온 함수
# [v1 page_events] 콘텐츠 스트림 순서로 글자 조각과 이미지 그리기(Do) 이벤트를 모은다.
def page_events(page):
    events = []

    def vt(text, cm, tm, font_dict, font_size):
        if text and text.strip():
            events.append(("text", text))

    def vob(op, args, cm, tm):
        if op == b"Do" and args:
            events.append(("do", str(args[0]).lstrip("/")))

    full = page.extract_text(visitor_text=vt, visitor_operand_before=vob) or ""
    return full, events


# [v1 nospace_len]
def nospace_len(s: str) -> int:
    return len(re.sub(r"\s", "", s))


# ---------------------------------------------------------------- v2 에서 온 함수
# [v2 colon_bullet] 줄이 '짧은 항목: 값' 모양이면 True (보호 규칙 포함)
def colon_bullet(line: str) -> bool:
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
        return False  # 11:00 같은 시각
    return True


# [v2 is_table_block]
def is_table_block(lines: list[str]) -> bool:
    return any(TABLE_HEADER.match(ln.strip()) and len(ln.strip()) <= 15 for ln in lines)


# ---------------------------------------------------------------- v3 에서 온 함수
# [v3 weighted_conf]
def weighted_conf(boxes) -> float:
    tot = sum(len(str(b[1]).strip()) for b in boxes) or 1
    return sum(float(b[2]) * len(str(b[1]).strip()) for b in boxes) / tot


# [v3 build_lines] EasyOCR 상자 → 줄 목록(dict)
def build_lines(boxes) -> list[dict]:
    items = []
    for pts, text, conf in boxes:
        text = str(text).strip()
        if text:
            items.append({"text": text, "conf": float(conf), "p": np.array(pts, dtype=float), "box": (pts, text, conf)})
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
        boxes_ = [it["box"] for it in r]
        lines.append({"text": text, "boxes": boxes_, "conf": weighted_conf(boxes_), "lx": min(it["lx"] for it in r),
                      "h": float(np.median([it["h"] for it in r])), "nbox": len(r),
                      "pts": np.concatenate([it["p"] for it in r])})
    return lines


# ---------------------------------------------------------------- v3b 에서 온 함수
# [v3b process_block_b] 한 이미지(OCR 블록) → (줄 문자열 목록, 원본 상자 덤프, 낮은 신뢰도 숫자 행, 걸린 초)
def process_block_b(pil: Image.Image, pno: int, image_name: str, page_has_text: bool, log: list):
    reader = get_reader()
    t0 = time.perf_counter()
    im = pil.convert("RGB")
    scale = 2 if max(im.size) <= UPSCALE_MAX_SIDE else 1
    canvas = 2560
    if scale == 2:
        im = im.resize((im.width * 2, im.height * 2), Image.LANCZOS)
        canvas = UPSCALE_CANVAS
    boxes = reader.readtext(np.array(im), detail=1, paragraph=False, canvas_size=canvas)
    if scale == 2:  # 좌표를 원본 이미지 기준으로 되돌린다
        boxes = [([[x / 2, y / 2] for x, y in b[0]], b[1], b[2]) for b in boxes]
    lines = build_lines(boxes)

    for ln in lines:
        t = ln["text"]
        # R6: 맨 앞 "." + 한글 → 불릿
        t2 = re.sub(r"^\.(?=[가-힣])", "• ", t)
        if t2 != t:
            log.append({"page": pno, "image": image_name[:20], "rule": "R6 앞 '.' → 불릿", "before": t, "after": t2, "detail": ""})
            t = t2
        # R1: 번호 제목 마침표 복원
        m = HEADING_NO_PERIOD.match(t)
        if m and not UNIT_AFTER.match(t[m.end():]):
            t2 = m.group(1) + ". " + t[m.end():]
            log.append({"page": pno, "image": image_name[:20], "rule": "R1 제목 마침표 복원", "before": t, "after": t2, "detail": ""})
            t = t2
        ln["text"] = t

    table = is_table_block([l["text"] for l in lines])
    if not table:
        for ln in lines:  # 콜론 규칙 (v2 와 같음)
            if colon_bullet(ln["text"]):
                log.append({"page": pno, "image": image_name[:20], "rule": "콜론 불릿(v2 규칙)", "before": ln["text"], "after": "• " + ln["text"], "detail": ""})
                ln["text"] = "• " + ln["text"]
        if page_has_text and lines:  # R3: 본문 속 작은 이미지에서만
            min_lx = min(l["lx"] for l in lines)
            hmed = float(np.median([l["h"] for l in lines]))
            ind = [l for l in lines if l["lx"] - min_lx >= INDENT_RATIO * hmed and l["nbox"] == 1
                   and not BULLET_START.match(l["text"]) and not NUMBERED_HEADING.match(l["text"])]
            if len(ind) >= 2:
                for ln in ind:
                    log.append({"page": pno, "image": image_name[:20], "rule": "R3 들여쓰기 불릿", "before": ln["text"], "after": "• " + ln["text"],
                                "detail": f"들여쓰기 {ln['lx'] - min_lx:.0f}px (글자 높이 {hmed:.0f}px)"})
                    ln["text"] = "• " + ln["text"]

        def qualifies(l):  # R2
            t = l["text"]
            return (len(t.strip()) < SHORT_LEN and AMOUNT_END.search(t.strip()) is not None
                    and not BULLET_START.match(t) and not NUMBERED_HEADING.match(t))

        i = 0
        while i < len(lines):
            if qualifies(lines[i]):
                j = i
                while j + 1 < len(lines) and qualifies(lines[j + 1]):
                    j += 1
                if j - i + 1 >= 2:
                    for k in range(i, j + 1):
                        log.append({"page": pno, "image": image_name[:20], "rule": "R2 항목+금액 짧은 줄 불릿", "before": lines[k]["text"],
                                    "after": "• " + lines[k]["text"], "detail": f"연속 {j - i + 1}줄"})
                        lines[k]["text"] = "• " + lines[k]["text"]
                    i = j + 1
                    continue
            i += 1

    sec = time.perf_counter() - t0
    low_rows = []
    for ln in lines:  # C: 신뢰도 0.5 미만 숫자 목록 (값은 바꾸지 않음)
        for b in ln["boxes"]:
            txt, conf = str(b[1]), float(b[2])
            if conf < LOW_CONF and re.search(r"\d", txt):
                low_rows.append({"page": pno, "image": image_name[:20], "box_text": txt, "confidence": round(conf, 2),
                                 "numbers": " | ".join(m.group(0).strip() for m in NUMBER.finditer(txt))})
    dump = {"page": pno, "image": image_name, "size": list(pil.size), "scale": scale, "seconds": round(sec, 2)}
    return [l["text"] for l in lines], dump, low_rows, sec


# [v3 process_page] PDF 한 페이지 → (페이지 글자, 정보, 상자 덤프, 낮은 신뢰도 숫자 행)
# 글자 레이어는 그대로 두고, 이미지가 있으면 그 이미지만 OCR 해서 원래 자리에 끼워 넣는다.
# (v3b 설정대로 이미지는 process_block_b 로 읽는다)
def process_page(page, pno: int, log: list):
    t_page = time.perf_counter()
    full, events = page_events(page)
    n_chars = nospace_len(full)
    try:
        imgs = list(page.images)
    except Exception:
        imgs = []
    by_name = {im.name.rsplit(".", 1)[0]: im for im in imgs}
    order, chars_before = [], 0
    for kind, val in events:
        if kind == "text":
            chars_before += nospace_len(val)
        elif kind == "do" and val in by_name and val not in [o[0] for o in order]:
            order.append((val, chars_before))
    placement_note = "스트림 순서"
    for im in imgs:
        key = im.name.rsplit(".", 1)[0]
        if key not in [o[0] for o in order]:
            order.append((key, nospace_len(full)))
            placement_note = "일부 이미지 위치 못 찾음(페이지 끝에 넣음)"

    page_has_text = n_chars >= N_MIN_CHARS
    blocks, dumps, lows, ocr_sec, n_ocr = [], [], [], 0.0, 0
    for name, before in order:
        pil = by_name[name].image
        if min(pil.size) < MIN_IMAGE_SIDE:
            continue
        lines, dump, low, sec = process_block_b(pil, pno, name, page_has_text, log)
        ocr_sec += sec
        n_ocr += 1
        blocks.append((before, lines))
        dumps.append(dump)
        lows += low

    text_lines = full.splitlines()
    insert_after = {}
    for before, lines in blocks:
        acc, idx = 0, -1
        if before > 0:
            for i, ln in enumerate(text_lines):
                acc += nospace_len(ln)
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
    page_text = "\n".join(out).strip()
    if n_chars >= N_MIN_CHARS and n_ocr == 0:
        method = "글자"
    elif n_chars >= N_MIN_CHARS:
        method = "글자 + 이미지 OCR"
    elif n_ocr > 0:
        method = "이미지 OCR(글자 없는 페이지)"
    else:
        method = "글자 없음, 이미지도 없음(렌더링 필요 - pypdf 로는 불가)"
    info = {"page": pno, "method": method, "text_chars": n_chars, "images_in_page": len(imgs), "images_ocr": n_ocr,
            "ocr_seconds": round(ocr_sec, 2), "page_seconds": round(time.perf_counter() - t_page, 2),
            "placement": placement_note if imgs else ""}
    return page_text, info, dumps, lows


# ---------------------------------------------------------------- 백엔드용 새 함수 (원본에 없음)
# 이미지 1장(파일 경로) → (OCR 줄 목록, 낮은 신뢰도 숫자 목록). 휴대폰 사진 회전(exif) 반영.
def ocr_image(path) -> tuple[list[str], list[dict]]:
    pil = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
    lines, _dump, low_rows, _sec = process_block_b(pil, 1, os.path.basename(str(path)), False, [])
    return lines, low_rows
