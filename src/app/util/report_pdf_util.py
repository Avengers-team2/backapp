import io
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from functools import lru_cache
from reportlab.lib.utils import simpleSplit
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.graphics import renderPDF
from reportlab.graphics.shapes import Drawing, Rect
from reportlab.pdfgen import canvas as rl_canvas
from reportlab.platypus import CondPageBreak, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.schema.report_ai_schema import Notice, ReportAiResult
from app.util.report_notice_util import TYPE_ORDER, TYPE_TITLES
from app.util.report_finance_util import finance_missing_summary
from app.util.report_score_util import item_score, total_grade
from app.util.report_specificity_util import numeric_tokens

# 한글 폰트
# data/report_ai/fonts 의 나눔고딕(Regular/Bold)을 PDF 안에 넣어서(임베드) 어느 컴퓨터에서나 똑같이 보이게 한다.
# 파일이 없으면 reportlab 내장 한글 글꼴을 쓴다 (PDF 뷰어에 따라 글자가 다르게 보이거나 안 보일 수 있음).
FONT_DIR = Path(__file__).resolve().parent.parent / "data" / "report_ai" / "fonts"
FONT_REGULAR_PATH = FONT_DIR / "NanumGothic-Regular.ttf"
FONT_BOLD_PATH = FONT_DIR / "NanumGothic-Bold.ttf"

if FONT_REGULAR_PATH.exists():
    FONT = "NanumGothic"
    pdfmetrics.registerFont(TTFont(FONT, str(FONT_REGULAR_PATH)))
    if FONT_BOLD_PATH.exists():
        FONT_BOLD = "NanumGothic-Bold"
        pdfmetrics.registerFont(TTFont(FONT_BOLD, str(FONT_BOLD_PATH)))
    else:
        FONT_BOLD = FONT
else:
    FONT = FONT_BOLD = "HYGothic-Medium"
    pdfmetrics.registerFont(UnicodeCIDFont(FONT))

KST = timezone(timedelta(hours=9))

DOC_NAME = "StartFit 기획서 AI 검토 보고서"

# ══════════════════════════════════════════════
# 디자인 토큰 (2026-12 PDF 디자인 정리). 간격·글자·색은 여기에서만 정하고, 아래 스타일과 조각 함수는 이 값을 쓴다.
# ══════════════════════════════════════════════
# 간격 (pt): 4 단위만 쓴다
S4, S8, S12, S16, S24, S32 = 4, 8, 12, 16, 24, 32

# 글자 (size, leading)
T_SECTION = (15, 21)    # 섹션 제목
T_SUB = (12, 17)        # 소제목
T_BODY = (10, 15.5)     # 본문 (1.55배)
T_TABLE = (9.5, 14)     # 표 본문
T_CAPTION = (8.5, 12)   # 보조 · 캡션
T_TILE = (20, 24)       # 타일 큰 숫자 · 게이지 숫자

# 색 (서비스 디자인 시스템과 동일)
NAVY_HEX, INK_HEX, GRAY_HEX, LINE_HEX = "#13284A", "#111111", "#6B6B6B", "#E8EDF4"
MINT_HEX, MINT_TINT_HEX, AMBER_HEX, RED_HEX = "#2BB3A3", "#F0F8F7", "#F5A524", "#C2410C"
TEAL_DEEP_HEX, TRACK_HEX = "#1D5466", "#F1F3F5"
TEAL_HEX = "#1D8A7D"                      # 이전 디자인의 청록 (검토 범위 배지)
GRAY_LIGHT_HEX = "#F1F3F5"
NAVY, TEXT, GRAY, LINE = (colors.HexColor(h) for h in (NAVY_HEX, INK_HEX, GRAY_HEX, LINE_HEX))
MINT, MINT_TINT, AMBER, ORANGE = (colors.HexColor(h) for h in (MINT_HEX, MINT_TINT_HEX, AMBER_HEX, RED_HEX))
TEAL_DEEP, TRACK = colors.HexColor(TEAL_DEEP_HEX), colors.HexColor(TRACK_HEX)
MINT_LIGHT = MINT_TINT                   # (예전 이름)
GRAY_LIGHT = colors.HexColor(GRAY_LIGHT_HEX)   # 카드 배경 (이전 디자인: 연한 회색 + 얇은 테두리)
ORANGE_LIGHT = colors.HexColor("#FFF3E6")
NUMBER_COLOR = "#1D8A7D"                 # 본문 속 금액·비율·기간 강조색
ACCENT_ORANGE = RED_HEX
ROW_REVIEW_BG = "#FFF8F0"                # 검토 필요 행 배경

PAGE_MARGIN = 18 * mm
CONTENT_W = A4[0] - 2 * PAGE_MARGIN

# 등급 색 (글자·막대) / 연한 배경
GRADE_COLORS = {"우수": "#1D8A7D", "보통": NAVY_HEX, "미흡": RED_HEX, "매우 미흡": "#B91C1C"}
GRADE_BG = {"우수": "#E6F6F3", "보통": "#EEF2F8", "미흡": "#FFF3E6", "매우 미흡": "#FDECEC"}
# 개선 제안 우선순위 색
PRIORITY_COLORS = {"높음": "#B91C1C", "보통": NAVY_HEX, "낮음": GRAY_HEX}
ROW_HIGHLIGHT = {"높음": "#FDECEC"}

# 판정 배지: (글자색, 배경색, 화면 표시). 테두리 없이 배경만 쓴다
FIT_STYLE = {
    "FIT": ("#1D8A7D", "#E6F6F3", "적합"),
    "SUPPLEMENT": ("#B9770E", "#FFF4DF", "보완"),
    "REVIEW": (RED_HEX, "#FFF3E6", "검토 필요"),
    "CRITICAL": ("#B42318", "#FDECEC", "최우선"),
    "UNKNOWN": (GRAY_HEX, TRACK_HEX, "확인 불가"),
}
# 재무 검산 result → 적합성 (fit 값이 없을 때 대신 쓴다)
RESULT_TO_FIT = {"일치": "FIT", "불일치": "REVIEW", "근거 누락": "UNKNOWN", "검산 불가": "UNKNOWN"}
# 상권 비교 verdict / result → 적합성
VERDICT_TO_FIT = {"MATCH": "FIT", "SUPPLEMENT": "SUPPLEMENT", "DIFF": "REVIEW", "BIG_DIFF": "CRITICAL", "MISSING_IN_PLAN": "UNKNOWN", "NO_DATA": "UNKNOWN"}
AREA_RESULT_TO_FIT = {"MATCH": "FIT", "DIFF": "REVIEW", "MISSING": "UNKNOWN"}

ITEM_LABELS = {
    "item_differentiation": "사업 아이템 및 차별성",
    "market_customer": "시장성 및 고객 분석",
    "business_model_profit": "사업 모델 및 수익성",
    "marketing": "마케팅 전략",
    "operation_plan": "운영 및 실행 계획",
    "risk_management": "위험 관리",
}


def _style(name, size_leading, font=None, color=TEXT, **kw):
    size, leading = size_leading
    return ParagraphStyle(name, fontName=font or FONT, fontSize=size, leading=leading, textColor=color, **kw)


FOCUS_NAME_T, FOCUS_REASON_T = (9.5, 13), (8.5, 11.5)   # 먼저 확인할 N가지: 항목 제목 · 설명 (size, leading). 글자 크기는 그대로, 행간만 14→13 · 12→11.5

STYLES = {
    "title": _style("title", (22, 30), FONT_BOLD, NAVY),
    "meta": _style("meta", T_CAPTION, FONT, GRAY),
    "h2": _style("h2", T_SECTION, FONT_BOLD, NAVY),
    "h3": _style("h3", T_SUB, FONT_BOLD, NAVY),
    "label": _style("label", T_TABLE, FONT_BOLD, NAVY, spaceBefore=S4),
    "body": _style("body", T_BODY, FONT, TEXT, alignment=TA_LEFT),
    "small": _style("small", T_CAPTION, FONT, GRAY),
    "cell": _style("cell", T_TABLE, FONT, TEXT),
    "cell_right": _style("cell_right", T_TABLE, FONT, TEXT, alignment=TA_RIGHT),
    "cell_center": _style("cell_center", T_TABLE, FONT_BOLD, TEXT, alignment=TA_CENTER),
    "cell_bold": _style("cell_bold", T_TABLE, FONT_BOLD, TEXT),
    "cell_small": _style("cell_small", T_CAPTION, FONT, GRAY),
    "cell_small_right": _style("cell_small_right", T_CAPTION, FONT, ORANGE, alignment=TA_RIGHT),
    "cell_fix": _style("cell_fix", T_CAPTION, FONT, NAVY),
    "cell_head": _style("cell_head", T_CAPTION, FONT_BOLD, colors.white),
    "cell_head_right": _style("cell_head_right", T_CAPTION, FONT_BOLD, colors.white, alignment=TA_RIGHT),
    "cell_head_center": _style("cell_head_center", T_CAPTION, FONT_BOLD, colors.white, alignment=TA_CENTER),
    "total_label": _style("total_label", (9, 12), FONT, GRAY, alignment=TA_LEFT),
    "total_value": _style("total_value", (34, 40), FONT_BOLD, NAVY),
    "gauge_note": _style("gauge_note", (9, 12), FONT, GRAY, alignment=TA_LEFT),
    "gauge_note_value": _style("gauge_note_value", (11, 14), FONT_BOLD, NAVY, alignment=TA_RIGHT),
    "badge": _style("badge", T_SUB, FONT_BOLD, colors.white, alignment=TA_CENTER),
    "badge_small": _style("badge_small", T_CAPTION, FONT_BOLD, colors.white, alignment=TA_CENTER),
    "bar_name": _style("bar_name", T_CAPTION, FONT, TEXT),
    "bar_value": _style("bar_value", T_CAPTION, FONT_BOLD, TEXT, alignment=TA_RIGHT),
    "focus_name": _style("focus_name", FOCUS_NAME_T, FONT_BOLD, NAVY),
    "focus_reason": _style("focus_reason", FOCUS_REASON_T, FONT, TEXT),
    "scope": _style("scope", T_CAPTION, FONT_BOLD, colors.white),
    "tag_small": _style("tag_small", (7.5, 10), FONT_BOLD, GRAY, alignment=TA_CENTER),
    "opinion": _style("opinion", T_BODY, FONT, TEXT, alignment=TA_LEFT, spaceAfter=S8),
    "lead": _style("lead", T_TABLE, FONT_BOLD, NAVY),
    "focus_no": _style("focus_no", (12, 16), FONT_BOLD, ORANGE, alignment=TA_CENTER),
    "tile_value": _style("tile_value", T_TILE, FONT_BOLD, NAVY),
    "tile_value_small": _style("tile_value_small", T_SUB, FONT_BOLD, NAVY),
    "chip": _style("chip", (9, 12), FONT_BOLD, colors.white, alignment=TA_CENTER),
}


def _nfc(text) -> str:
    # Mac 파일 이름처럼 자모가 쪼개진 한글(NFD)은 폰트에 글자 모양이 없어 빈칸이 되므로 NFC로 합친다.
    return unicodedata.normalize("NFC", str(text or ""))


def _p(text, style="body"):
    return Paragraph(escape(_nfc(text)).replace("\n", "<br/>"), STYLES[style])


def _colored(text, color_hex, style="cell_bold"):
    return Paragraph(f'<font color="{color_hex}">{escape(_nfc(text))}</font>', STYLES[style])


# 문장 속 금액·비율·기간·인원 (예: 1,797만 원, 35%, 약 9.3개월, 하루 58명)
NUMBER_PATTERN = re.compile(r"(?:약\s?)?\d[\d,]*(?:\.\d+)?\s?(?:억\s?\d*\s?)?(?:만\s?원|천\s?원|원|%|개월|명|배|점)")


# 숫자를 굵은 포인트 색으로 강조한 문단 (본문·표 안 문장에 사용)
def _ph(text, style="body"):
    safe = escape(_nfc(text))
    marked = NUMBER_PATTERN.sub(lambda m: f'<font name="{FONT_BOLD}" color="{NUMBER_COLOR}">{m.group(0)}</font>', safe)
    return Paragraph(marked.replace("\n", "<br/>"), STYLES[style])


def _grade_color(grade) -> str:
    return GRADE_COLORS.get(grade or "", NAVY_HEX)


def _short(text, limit: int) -> str:
    text = re.sub(r"\s+", " ", _nfc(text)).strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


# 등급 배지: 등급 색 연한 바탕 + 같은 계열 진한 글자 (알약 모양, 글자 폭에 맞춘다)
def _badge(grade, style="badge", width=None):
    badge = Table([[_p(grade or "-", style)]], colWidths=[width] if width else None)
    badge.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(_grade_color(grade))),
        ("ROUNDEDCORNERS", [5, 5, 5, 5]),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
    ]))
    badge.hAlign = "LEFT"
    return badge


# 우선순위 배지 (알약, 우선순위 색 바탕 + 흰 글자)
def _priority_badge(priority, width):
    return _pill(priority, "#FFFFFF", PRIORITY_COLORS.get(priority, GRAY_HEX), size=T_CAPTION[0])


# 판정 배지: 글자 폭에 맞춘 알약 (좌우 8pt, 높이 18pt, 9pt 굵게), 테두리 없이 배경만. width 는 예전 호출 호환용이라 쓰지 않는다.
PILL_H, PILL_PAD, PILL_SIZE = 18, S8, 9


def _pill(label, fg_hex, bg_hex, size=PILL_SIZE):
    text = _nfc(label)
    width = pdfmetrics.stringWidth(text, FONT_BOLD, size) + 2 * PILL_PAD + 2
    style = ParagraphStyle(f"pill_{fg_hex}_{size}", fontName=FONT_BOLD, fontSize=size, leading=size + 3,
                           textColor=colors.HexColor(fg_hex), alignment=TA_CENTER)
    badge = Table([[Paragraph(escape(text), style)]], colWidths=[width], rowHeights=[max(PILL_H, size + 9)])
    badge.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(bg_hex)),
        ("ROUNDEDCORNERS", [PILL_H / 2] * 4),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
    ]))
    badge.hAlign = "LEFT"
    return badge


def _fit_badge(fit, width=None, label=None):
    fg, bg, default_label = FIT_STYLE.get(fit, FIT_STYLE["UNKNOWN"])
    return _pill(label or default_label, fg, bg)


# 섹션 제목: 왼쪽 Navy 세로 바(3pt) + 제목, 아래 16pt 여백. 제목만 쪽 아래에 남지 않게 다음 내용과 붙인다.
SECTION_BAR_W = 3


def _section(title: str, with_break: bool = True) -> list:
    t = Table([["", _p(title, "h2")]], colWidths=[SECTION_BAR_W, CONTENT_W - SECTION_BAR_W])
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, 0), NAVY),
        ("LEFTPADDING", (0, 0), (0, 0), 0), ("RIGHTPADDING", (0, 0), (0, 0), 0),
        ("LEFTPADDING", (1, 0), (1, 0), S8), ("RIGHTPADDING", (1, 0), (1, 0), 0),
        ("TOPPADDING", (0, 0), (-1, -1), S4 / 2), ("BOTTOMPADDING", (0, 0), (-1, -1), S4),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    t.keepWithNext = True   # 제목과 아래 첫 내용을 한 쪽에 묶는다
    gap = Spacer(1, S16)
    gap.keepWithNext = True
    return ([CondPageBreak(40 * mm)] if with_break else []) + [Spacer(1, S24), t, gap]


# 카드: 연한 회색 배경 + 6pt 둥근 모서리 + 얇은 테두리 (bar 를 주면 왼쪽에 색 막대)
def _card(content: list, bg=GRAY_LIGHT, border=LINE, bar=None, width=CONTENT_W, height=None, pad_v=S12, pad_h=S16):
    card = Table([[content]], colWidths=[width], rowHeights=[height] if height else None)
    style = [
        ("BACKGROUND", (0, 0), (-1, -1), bg),
        ("ROUNDEDCORNERS", [6, 6, 6, 6]),
        ("LEFTPADDING", (0, 0), (-1, -1), pad_h),
        ("RIGHTPADDING", (0, 0), (-1, -1), pad_h),
        ("TOPPADDING", (0, 0), (-1, -1), pad_v),
        ("BOTTOMPADDING", (0, 0), (-1, -1), pad_v),
    ]
    if border is not None:
        style.append(("BOX", (0, 0), (-1, -1), 0.5, border))
    if bar is not None:
        style.append(("LINEBEFORE", (0, 0), (0, -1), 3, bar))
    card.setStyle(TableStyle(style))
    return card


# 검토 범위·기준 배지 (표지): 연결 O 는 청록, 연결 X 는 회색. 글자 폭에 맞춘 알약
def _scope_badge(text: str, connected: bool):
    return _pill(text, "#FFFFFF", TEAL_HEX if connected else "#8A94A6", size=T_CAPTION[0])


# 작은 태그 글자 ([상권] [재무])를 앞에 붙인 문단. 본문 속 금액은 _ph 와 같이 강조한다
def _tagged(tag: str | None, text: str, style="cell_bold", tag_color: str = NUMBER_COLOR):
    safe = escape(_nfc(text))
    marked = NUMBER_PATTERN.sub(lambda m: f'<font name="{FONT_BOLD}" color="{NUMBER_COLOR}">{m.group(0)}</font>', safe)
    head = f'<font name="{FONT_BOLD}" color="{tag_color}">[{escape(tag)}]</font> ' if tag else ""
    return Paragraph(head + marked.replace("\n", "<br/>"), STYLES[style])


def _sentences(text: str) -> list[str]:
    """문단을 문장 단위로 나눈다 (개요처럼 길게 이어진 글을 짧게 끊어 보여 주려고)."""
    parts = re.split(r"(?<=[.!?])\s+(?=[^\s])", _nfc(text).strip())
    return [p for p in parts if p.strip()]


# 검산식에 항목이 3개를 넘으면 "a + b + c 외 N개 항목 = 합계"로 줄인다 (세로로 깨지는 것 방지)
def _short_formula(formula: str | None) -> str:
    if not formula:
        return "-"
    if "개 항목 합산" in formula:   # "7개 항목 합산: a + b + … = 합계"는 항목 목록을 줄이지 않고 다 보여 준다
        return formula
    if " = " not in formula or " + " not in formula.rsplit(" = ", 1)[0]:
        return formula
    left, right = formula.rsplit(" = ", 1)
    parts = left.split(" + ")
    if len(parts) <= 3:
        return formula
    return f"{' + '.join(parts[:3])} 외 {len(parts) - 3}개 항목 = {right}"


def _bullets(lines, style="body"):
    return [_ph(f"· {line}", style) for line in lines if line]


# 표: 머리 Gray 8.5pt + 아래 0.8pt Navy 선, 행 구분선 0.5pt Line 색, 세로선 없음.
#  min_row_h 를 주면 모든 행이 같은 최소 높이를 가진다 (칸 안 글 높이를 재서 행 높이를 정한다). 쪽 사이에서 행은 잘리지 않고 머리는 쪽마다 반복한다.
def _flow_height(cell, width: float) -> float:
    total = 0.0
    for f in (cell if isinstance(cell, list) else [cell]):
        total += f.wrap(width, 10000)[1]
    return total


def _table(header, rows, col_widths, highlight_rows=None, right_cols=(), center_cols=(), min_row_h=None, valign="TOP"):
    head_style = lambda i: "cell_head_right" if i in right_cols else ("cell_head_center" if i in center_cols else "cell_head")
    cell_style = lambda i: "cell_right" if i in right_cols else ("cell_center" if i in center_cols else "cell")
    data = [[_p(h, head_style(i)) for i, h in enumerate(header)]]
    data += [[c if isinstance(c, (Paragraph, Table, list, Drawing)) else _ph(c, cell_style(i))
              for i, c in enumerate(row)] for row in rows]
    heights = None
    if min_row_h:
        heights = [None] + [max(min_row_h, max(_flow_height(c, col_widths[i] - 2 * S8) for i, c in enumerate(row)) + 2 * S8) for row in data[1:]]
    table = Table(data, colWidths=col_widths, rowHeights=heights, repeatRows=1, splitByRow=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("LINEBELOW", (0, 1), (-1, -1), 0.5, LINE),
        ("VALIGN", (0, 0), (-1, 0), "MIDDLE"),
        ("VALIGN", (0, 1), (-1, -1), valign),
        ("LEFTPADDING", (0, 0), (-1, -1), S8),
        ("RIGHTPADDING", (0, 0), (-1, -1), S8),
        ("TOPPADDING", (0, 0), (-1, 0), S8),
        ("BOTTOMPADDING", (0, 0), (-1, 0), S8),
        ("TOPPADDING", (0, 1), (-1, -1), S8),
        ("BOTTOMPADDING", (0, 1), (-1, -1), S8),
    ]))
    for i, color in (highlight_rows or {}).items():
        table.setStyle(TableStyle([("BACKGROUND", (0, i + 1), (-1, i + 1), colors.HexColor(color))]))
    return table


# 얇은 가로 막대 (높이 4pt, 라운드, 트랙 #EEF1F5, 채움은 등급색)
def _hbar(score: int, color_hex: str, width: float, height: float = S4, track=TRACK) -> Drawing:
    d = Drawing(width, height)
    d.add(Rect(0, 0, width, height, rx=height / 2, ry=height / 2, fillColor=track, strokeColor=None))
    filled = max(0.0, min(1.0, score / 100)) * width
    if filled > 0:
        d.add(Rect(0, 0, max(filled, height), height, rx=height / 2, ry=height / 2,
                   fillColor=colors.HexColor(color_hex), strokeColor=None))
    return d


# 종합 점수 카드(이전 디자인): 등급색 연한 배경 + 왼쪽 4pt 강조선 안에 [라벨 → 큰 숫자(Navy) → Mint 게이지 막대 → 등급 배지] → (B 양식만) 상권 적합도 보조 지표 행
SCORE_PAD, SCORE_GAP = 14, S8
FIT_REVIEW_BELOW = 60   # 상권 적합도가 이 점수 미만이면 Orange 막대


def _score_card(result: ReportAiResult, width: float, fit_score=None, height=None, reference: bool = False):
    total = result.total_score
    t_grade = result.total_grade or total_grade(total)
    color = _grade_color(t_grade)
    inner_w = width - SCORE_PAD - S16
    score_text = (f'<font color="{NAVY_HEX}">{total}</font><font size="13" color="{NAVY_HEX}"> 점</font>'
                  if total is not None else "-")
    inner = [_p("종합 점수", "total_label"), Paragraph(score_text, STYLES["total_value"]),
             Spacer(1, S4), _hbar(total or 0, MINT_HEX, inner_w, S4, track=LINE),
             Spacer(1, SCORE_GAP), _badge(t_grade, "badge", 26 * mm)]
    if fit_score is not None:   # 상권을 연결했을 때만: 완성도 점수와 별개인 상권 적합도 보조 지표
        bar_color = RED_HEX if fit_score < FIT_REVIEW_BELOW else MINT_HEX
        note = Table([[_p("상권 적합도", "gauge_note"), _p(f"{fit_score}점", "gauge_note_value")]], colWidths=[inner_w / 2, inner_w / 2])
        note.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "BOTTOM"),
            ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
        ]))
        inner += [Spacer(1, S12), note, Spacer(1, S4), _hbar(fit_score, GRAY_HEX if reference else bar_color, inner_w, S4, track=LINE)]
        if reference:
            inner += [Spacer(1, S4), _p(REFERENCE_NOTE, "gauge_note")]
    card = Table([[inner]], colWidths=[width], rowHeights=[height] if height else None)
    card.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(GRADE_BG.get(t_grade or "", GRAY_LIGHT_HEX))),
        ("ROUNDEDCORNERS", [8, 8, 8, 8]),
        ("LINEBEFORE", (0, 0), (0, -1), 4, colors.HexColor(color)),
        ("LEFTPADDING", (0, 0), (-1, -1), SCORE_PAD), ("RIGHTPADDING", (0, 0), (-1, -1), S16),
        ("TOPPADDING", (0, 0), (-1, -1), S12), ("BOTTOMPADDING", (0, 0), (-1, -1), S12),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    return card


def _item_bars(result: ReportAiResult, width: float):
    grades = {g.item_key: g.grade for g in result.grades}
    name_w, val_w = width * 0.38, width * 0.27
    bar_w = width - name_w - val_w - S16
    rows = []
    for item in result.llm.items:
        grade = grades.get(item.item_key, "-")
        color = _grade_color(grade)
        score = item_score(item.score)
        rows.append([_p(ITEM_LABELS.get(item.item_key, item.item_key), "bar_name"),
                     _hbar(score, color, bar_w, 7, track=LINE),
                     _colored(f"{grade} · {score}점", color, "bar_value")])
    t = Table(rows, colWidths=[name_w, bar_w + S16, val_w])
    t.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("LEFTPADDING", (1, 0), (1, -1), S8), ("RIGHTPADDING", (1, 0), (1, -1), S8),
        ("TOPPADDING", (0, 0), (-1, -1), S4), ("BOTTOMPADDING", (0, 0), (-1, -1), S4),
        ("LINEBELOW", (0, 0), (-1, -2), 0.5, LINE),
    ]))
    return t


# 먼저 확인할 N가지(최대 3): 상권 '검토 필요' 이상(괴리 큰 순) → 재무 불일치 → 근거 누락 → 우선순위 '높음' 제안 → 점수가 낮은 항목 순.
# 100점 항목은 확인할 것이 없으므로 넣지 않고, 채울 것이 3개 미만이면 있는 만큼만 보여 준다.
_AREA_GRADE_RANK = {"검토 필요": 2, "최우선": 3}


def _area_focus_points(area_comparison) -> list[tuple[str, str]]:
    rows = [r for r in _area_rows(area_comparison) if _get(r, "grade") in _AREA_GRADE_RANK]
    def size(r):
        try:
            return abs(float(_get(r, "diffRate", "diff_rate") or 0))
        except (TypeError, ValueError):
            return 0.0
    rows.sort(key=lambda r: (-_AREA_GRADE_RANK[_get(r, "grade")], -size(r)))
    return [(f"상권 · {_get(r, 'label')}",
             f"기획서 {_get(r, 'planValue', 'plan_value') or '-'} / 상권 {_get(r, 'analysisValue', 'analysis_value') or '-'}"
             + (f" · {_get(r, 'gapText', 'gap_text')}" if _get(r, "gapText", "gap_text") else "") + f" · {_get(r, 'grade')}")
            for r in rows]


def _focus_points(result: ReportAiResult, area_comparison=None) -> list[tuple[str, str]]:
    points: list[tuple[str, str]] = _area_focus_points(area_comparison)
    for c in result.finance_checks:
        if c.result == "불일치":
            points.append((f"재무 · {c.label}", f"기획서 수치 {c.original or '-'}이 검산 결과와 맞지 않습니다."))
    for c in result.finance_checks:
        if c.result == "근거 누락" and c.original:
            points.append((f"재무 · {c.label}", f"기획서 수치 {c.original}을 검산할 근거가 없습니다."))
    finance_labels = [name.split(" · ", 1)[-1] for name, _ in points]
    missing_labels = [m.label for m in getattr(result, "missing_items", [])]   # 위쪽 '빠진 항목' 박스에서 이미 보여 준 항목은 여기서 반복하지 않는다
    for s in result.llm.suggestions:
        # 재무 줄과 같은 내용, 그리고 위에서 이미 보여 준 상권 줄과 같은 [상권] 제안은 건너뜀
        if (s.priority == "높음" and not s.problem.startswith(AREA_TAG_PREFIX) and not any(lb in s.problem for lb in finance_labels)
                and not any(lb in s.problem for lb in missing_labels)):
            points.append((_short(s.problem, 34), _short(re.split(r"(?<=[.다요])\s", s.action.strip())[0], 400)))
    missing_keys = {m.item_key for m in getattr(result, "missing_items", [])}
    for item in sorted(result.llm.items, key=lambda i: i.score):
        if item_score(item.score) >= 100 or item.item_key in missing_keys:
            continue
        gap = item.gaps[0] if item.gaps else item.evidence.judgment
        points.append((ITEM_LABELS.get(item.item_key, item.item_key),
                       f"평가 {item_score(item.score)}점입니다. {_short(gap, 400)}"))
    seen, out = set(), []
    for name, reason in points:
        if name not in seen:
            seen.add(name)
            out.append((name, reason))
    return out[:3]


# 설명 줄이기: 최대 2줄. 넘치면 괄호가 열린 채로 끊기지 않게, 마침표·쉼표·가운뎃점 앞(구 단위)에서 자르고 "…"를 붙인다.
FOCUS_MAX_LINES = 2
_CLIP_MARK = re.compile(r"[.,·;/]|\s")


def _balanced(text: str) -> bool:
    return all(text.count(o) == text.count(c) for o, c in ("()", "[]", "「」", "“”"))


def _fits(text: str, width: float, size: float) -> bool:
    return len(simpleSplit(text, FONT, size, width)) <= FOCUS_MAX_LINES


def _clip_phrase(text: str, width: float, size: float = FOCUS_REASON_T[0]) -> str:
    text = re.sub(r"\s+", " ", _nfc(text)).strip()
    if _fits(text, width, size):
        return text
    # 구분 후보(마침표·쉼표·가운뎃점·슬래시·공백) 앞 위치 중 "…"까지 2줄에 들어가고 괄호가 닫힌 가장 긴 지점
    cuts = [m.start() for m in _CLIP_MARK.finditer(text)]
    for strict in (True, False):   # 먼저 문장 부호에서만, 안 되면 공백에서도
        for pos in reversed(cuts):
            if strict and text[pos].isspace():
                continue
            head = text[:pos].rstrip(" ,;/·")
            if len(head) >= 8 and _balanced(head) and _fits(head + "…", width, size):
                return head + "…"
    head = text
    while len(head) > 1 and not (_balanced(head) and _fits(head + "…", width, size)):
        head = head[:-1]
    return head.rstrip(" ,;/·") + "…"


# 박스: 안쪽 상하 16pt · 좌우 20pt, 제목→첫 항목 10pt, 항목 사이 12pt, 번호는 제목 첫 줄과 같은 기준선, 번호↔제목 10pt
FOCUS_PAD_V, FOCUS_PAD_H, FOCUS_TITLE_GAP, FOCUS_ITEM_GAP, FOCUS_NO_GAP, FOCUS_NAME_GAP = S16, 20, 10, S12, 10, 3


def _focus_box(result: ReportAiResult, area_comparison=None):
    points = _focus_points(result, area_comparison)
    if not points:
        return None
    no_w = 8 * mm
    text_w = CONTENT_W - 2 * FOCUS_PAD_H - no_w - 3   # 3 = 왼쪽 강조선
    rows = [[_p(str(i), "focus_no"), [_p(name, "focus_name"), Spacer(1, FOCUS_NAME_GAP), _ph(_clip_phrase(reason, text_w), "focus_reason")]]
            for i, (name, reason) in enumerate(points, 1)]
    inner = Table(rows, colWidths=[no_w, text_w])
    style = [
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
    ]
    style += [("BOTTOMPADDING", (0, r), (-1, r), FOCUS_ITEM_GAP) for r in range(len(rows) - 1)]
    inner.setStyle(TableStyle(style))
    return KeepTogether([_card([_colored(f"먼저 확인할 {len(points)}가지", ACCENT_ORANGE, "label"), Spacer(1, FOCUS_TITLE_GAP), inner],
                               bg=ORANGE_LIGHT, border=colors.HexColor("#F5D5B8"), bar=ORANGE, pad_v=FOCUS_PAD_V, pad_h=FOCUS_PAD_H)])


# 안내 박스 (있을 때만): result.notices 를 유형별로 묶어 보여 준다. 유형마다 최대 NOTICE_PER_TYPE 건, 나머지는 "외 N건".
# 근거가 약한 항목(weak_items)은 아래에 따로 적는다.
MISSING_HEX = "#B42318"   # 빠진 항목 강조색 (최우선 판정색과 같은 붉은색)
NOTICE_PER_TYPE = 3


def _missing_box(result: ReportAiResult):
    notices = getattr(result, "notices", [])
    if not notices and getattr(result, "missing_items", []):   # notices 가 없는 예전 결과는 빠진 항목 목록으로 대신
        notices = [Notice(type="ITEM_MISSING", item_key=m.item_key, label=m.label, message=f"{m.label} 내용을 찾지 못했어요.", guide=m.guide)
                   for m in result.missing_items]
    weak_items = getattr(result, "weak_items", [])
    if not notices and not weak_items:
        return None
    body = []
    for type_ in TYPE_ORDER:
        if type_ == "UNREADABLE_CONTENT":   # 읽지 못한 내용 안내는 화면에서만 보여 준다
            continue
        group = [n for n in notices if n.type == type_]
        if not group:
            continue
        title = f"{TYPE_TITLES[type_]} {len(group)}개" if type_ == "ITEM_MISSING" else TYPE_TITLES[type_]
        body += [_colored(title, MISSING_HEX if type_ == "ITEM_MISSING" else ACCENT_ORANGE, "label"), Spacer(1, FOCUS_TITLE_GAP)]
        for n in group[:NOTICE_PER_TYPE]:
            body += [_p(n.message, "focus_name")]
            if n.guide:
                body += [Spacer(1, FOCUS_NAME_GAP), _p(n.guide, "focus_reason")]
            body += [Spacer(1, FOCUS_ITEM_GAP)]
        if len(group) > NOTICE_PER_TYPE:
            body += [_p(f"외 {len(group) - NOTICE_PER_TYPE}건", "small"), Spacer(1, FOCUS_ITEM_GAP)]
    if weak_items:
        body += [_colored(f"근거를 더하면 좋은 항목 {len(weak_items)}개", ACCENT_ORANGE, "label"), Spacer(1, FOCUS_TITLE_GAP)]
        for w in weak_items:
            body += [_p(w.label, "focus_name"), Spacer(1, FOCUS_NAME_GAP), _p(w.guide, "focus_reason"), Spacer(1, FOCUS_ITEM_GAP)]
    body = body[:-1]   # 마지막 간격은 카드 안쪽 여백이 대신한다
    has_missing = any(n.type == "ITEM_MISSING" for n in notices)
    tone = (colors.HexColor("#FDECEC"), colors.HexColor("#F3C9C9"), colors.HexColor(MISSING_HEX)) if has_missing else (ORANGE_LIGHT, colors.HexColor("#F5D5B8"), ORANGE)
    return _card(body, bg=tone[0], border=tone[1], bar=tone[2], pad_v=FOCUS_PAD_V, pad_h=FOCUS_PAD_H)


def _summary_block(result: ReportAiResult, area_comparison=None, tiles=None) -> list:
    left_w = CONTENT_W * 0.30
    gap = S16
    right_w = CONTENT_W - left_w - gap
    fit_score = _get(_get(area_comparison, "fit") or {}, "score")
    bars_inner = [_colored("항목별 등급", NAVY_HEX, "label"), Spacer(1, S8), _item_bars(result, right_w - 2 * S16)]
    # 왼쪽 점수 카드와 오른쪽 항목별 등급 카드는 키가 같아야 해서, 둘의 높이를 재서 큰 쪽에 맞춘다
    reference = _area_mismatch(area_comparison)
    height = max(_flow_height(_score_card(result, left_w, fit_score, reference=reference), left_w), _flow_height(_card(bars_inner, width=right_w), right_w))
    bars = _card(bars_inner, bg=colors.white, border=LINE, width=right_w, height=height)
    top = Table([[_score_card(result, left_w, fit_score, height, reference), "", bars]], colWidths=[left_w, gap, right_w])
    top.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
    ]))
    parts: list = [top]
    if tiles:
        parts += [Spacer(1, S24), tiles]
    missing = _missing_box(result)   # '먼저 확인할 N가지' 위에
    if missing:
        parts += [Spacer(1, S24), missing]
    focus = _focus_box(result, area_comparison)
    if focus:
        parts += [Spacer(1, S24), focus]
    return parts


# ── 본문 ──
# 개요: 첫 문장에 검토 범위(상권 연결 여부)를 밝히고, 이어지는 총평은 문장마다 줄을 나눠 짧게 보여 준다
SCOPE_ON = "기획서와 연결한 상권 분석 데이터(지역·업종)를 함께 비교한 검토 결과입니다."
SCOPE_OFF = "기획서에 적힌 내용을 기준으로 완성도를 검토한 결과입니다."


def _overview(llm, connected: bool, area_comparison=None, data_quarter=None, predict_quarter=None) -> list:
    lines = [_p(SCOPE_ON if connected else SCOPE_OFF, "lead"), Spacer(1, S8)]
    if connected:   # 양식 B: 연결 상권·업종·기준 분기와 한 줄 결론
        region, place, industry = _area_names(_area_rows(area_comparison))
        where = " · ".join(x for x in (region, place, industry) if x)
        quarter = _get(area_comparison, "baseQuarterLabel", "base_quarter_label") or data_quarter
        if where:
            lines.append(_p(f"연결한 상권: {where}", "cell_bold"))
        if quarter:   # 예측값은 쓰지 않는다. 상권 값은 기준 분기의 실제 매출이다.
            lines.append(_p(f"상권 값은 {quarter} 실제 매출 기준", "small"))
        lines += [Spacer(1, S4), _ph(_area_conclusion(area_comparison)), Spacer(1, S4)]
    if llm.business_item:
        lines.append(_p(f"사업 아이템: {llm.business_item}"))
    if llm.startup_type:
        lines.append(_p(f"창업 유형: {llm.startup_type}"))
    if llm.summary:
        lines.append(Spacer(1, S4))
        lines += [_ph(sentence) for sentence in _sentences(llm.summary)]
    out = [_card(lines)]
    if llm.key_strengths:
        out += [Spacer(1, S8), _colored("핵심 강점", NUMBER_COLOR, "label")] + _bullets(llm.key_strengths)
    return out


# "수치 근거가 있습니다: “…”" 의 인용이 표 칸을 이어 붙인 조각이면 읽기 어려우므로 "표에 수치가 있습니다 (금액 …)"로 줄인다.
# 문장으로 끝나는 인용은 그대로 둔다.
_SENTENCE_END = re.compile(r"[.!?]\s*$|(?:다|요|니다)\s*$")
_STRENGTH_QUOTE = re.compile(r"^수치 근거가 있습니다: “(.+)”$", re.S)


# 항목 맥락이 보이는 표 문장: "표에 수치가 있습니다 (6,500원 · 1위)" 대신 어떤 내용을 표로 정리했는지 밝힌다
TABLE_CONTEXT = {
    "item_differentiation": "메뉴·가격·차별점을 표로 정리했습니다",
    "market_customer": "고객·상권·경쟁 현황을 표로 정리했습니다",
    "business_model_profit": "매출·비용 항목을 표로 정리했습니다",
    "marketing": "홍보 방법·예산을 표로 정리했습니다",
    "operation_plan": "인력·일정을 표로 정리했습니다",
    "risk_management": "위험 요인과 대비책을 표로 정리했습니다",
}
_RANK_TOKEN = re.compile(r"^\d+\s*위$")   # "1위" 같은 순위는 보여 줄 수치로 쓰지 않는다


def _readable_strength(text: str, item_key: str | None = None) -> str | None:
    """잘된 점 한 줄을 읽기 좋게. 보여 줄 수 없으면 None (그 불릿은 뺀다).
    - "수치 근거가 있습니다"는 인용에 숫자 + 단위가 있을 때만 쓴다 (없으면 불릿 생략)
    - 표 칸을 이어 붙인 조각은 "표에 수치가 있습니다 (금액 …)"로 줄이고, 괄호 속에 보여 줄 수치가 없으면 불릿 생략
    - "( )"처럼 빈 괄호가 남는 문장도 생략"""
    if re.search(r"[(（]\s*[)）]", text):
        return None
    m = _STRENGTH_QUOTE.match(text.strip())
    if not m:
        return text
    quote = m.group(1).strip()
    numbers = numeric_tokens(quote)
    if not numbers:
        return None
    if _SENTENCE_END.search(quote):
        return text
    if item_key in TABLE_CONTEXT:
        shown = [n for n in numbers if not _RANK_TOKEN.match(n)]
        return f"{TABLE_CONTEXT[item_key]} ({' · '.join(shown[:2])} 등)" if shown else None
    return f"표에 수치가 있습니다 ({' · '.join(numbers[:3])})"


def _norm_key(text: str) -> str:
    return re.sub(r"[\s“”\"'…·\-—]", "", _nfc(text))[:24]


# 항목별 상세 카드 (이름·등급·점수 머리 + 원문 근거 + 잘된 점 + 보완할 점). 쪽 중간에서 끊기지 않게 묶는다.
def _item_detail(item, grade, missing_guide=None):
    color = _grade_color(grade)
    head = Paragraph(
        f'{escape(ITEM_LABELS.get(item.item_key, item.item_key))}  '
        f'<font color="{color}">{escape(grade or "-")} · {item_score(item.score)}점</font>', STYLES["h3"])
    block = [head]
    quote_key = _norm_key(item.evidence.quote) if item.evidence.quote else None
    if missing_guide:   # 빠진 항목: 무엇을 적으면 되는지
        block += [Spacer(1, S4), _colored("기획서에서 이 항목의 내용을 찾지 못했어요.", MISSING_HEX, "small"), _p(missing_guide, "small")]
    if item.evidence.quote:
        page = f" (p.{item.evidence.page})" if item.evidence.page else ""
        block += [Spacer(1, S4), _p(f"원문 근거{page}: “{item.evidence.quote}”", "small")]
    # 원문 근거로 이미 보여 준 문단은 잘된 점에서 다시 인용하지 않는다
    strengths = []
    for text in item.strengths:
        m = _STRENGTH_QUOTE.match(text.strip())
        if m and quote_key and _norm_key(m.group(1)) == quote_key:
            continue
        shown = _readable_strength(text, item.item_key)
        if shown:
            strengths.append(shown)
    if strengths:
        block += [_colored("잘된 점", NUMBER_COLOR, "label")] + _bullets(strengths)
    if item.gaps:
        block += [_colored("보완할 점", ACCENT_ORANGE, "label")] + _bullets(item.gaps)
    return KeepTogether([_card(block, bg=GRAY_LIGHT, bar=colors.HexColor(color)), Spacer(1, S8)])


def _fit_cell(fit, reason, width, note=None, label=None, note_color=None) -> list:
    cell = [_fit_badge(fit, width, label)]
    if reason:
        cell += [Spacer(1, S4), _p(reason, "cell_small")]
    if note:
        cell += [Spacer(1, S4), Paragraph(escape(note), ParagraphStyle(
            "fit_note", fontName=FONT_BOLD, fontSize=T_CAPTION[0], leading=T_CAPTION[1], textColor=colors.HexColor(note_color or ACCENT_ORANGE)))]
    return cell


# 재무 판정 칸: 계산이 맞으면 "계산 일치"(보완할 점이 있으면 별도 "보완 제안 있음" 표시), 틀리면 "검토 필요", 값이 없으면 "확인 불가"
def _finance_verdict(fit, has_fix: bool, width, check=None) -> list:
    if check is not None and check.result == "근거 누락" and check.missing_note and not check.missing_inputs:
        return _fit_cell("UNKNOWN", "월 순이익 0 이하", width, label="계산 불가")   # 값이 없는 게 아니라 계산할 수 없는 경우
    if fit == "FIT":
        return _fit_cell("FIT", None, width, "보완 제안 있음" if has_fix else None, label="계산 일치", note_color="#B9770E")
    if fit == "REVIEW":
        return _fit_cell("REVIEW", "계산 불일치", width)
    return _fit_cell("UNKNOWN", "정보 누락", width)


# 재무 수치 점검: fit 이 저장돼 있으면 그대로, 없으면 result(일치/불일치/근거 누락)로 대신 계산
def _recalc_cell(label: str, recalc) -> list:
    """재무 점검 한 줄에 대응하는 '상권 평균 기준 재산정' 값 (모두 계산된 문자열을 그대로 보여 준다)."""
    pick = {"예상 매출": ("salesText", "salesFormula"), "월 순이익": ("profitText", "profitFormula"),
            "투자금 회수 기간": ("paybackText", "paybackFormula"), "손익분기점": ("breakEvenGapText", None)}.get(label)
    if not pick:
        return [_p("-", "cell")]
    value = _get(recalc, pick[0], "".join("_" + c.lower() if c.isupper() else c for c in pick[0]))
    formula = _get(recalc, pick[1], "".join("_" + c.lower() if c.isupper() else c for c in pick[1])) if pick[1] else None
    cell = [_p(value or "-", "cell_bold")]
    if formula:
        cell += [Spacer(1, S4), _p(formula, "cell_small")]
    return cell


def _finance_section(result: ReportAiResult, finance_fit, title: str = "3. 재무 수치 점검", recalc=None) -> list:
    by_label = {f.get("label"): f for f in (finance_fit or []) if isinstance(f, dict)}
    w = CONTENT_W
    with_recalc = isinstance(recalc, dict) and bool(recalc)
    cols = [w * 0.13, w * 0.15, w * 0.26, w * 0.26, w * 0.20] if with_recalc else [w * 0.15, w * 0.15, w * 0.43, w * 0.27]
    rows, highlight = [], {}
    for i, c in enumerate(result.finance_checks):
        saved = by_label.get(c.label, {})
        fit = saved.get("fit") or RESULT_TO_FIT.get(c.result, "UNKNOWN")
        fix = saved.get("fix") or (c.missing_note if c.result == "근거 누락" else None)   # 예전 저장본에 fix 가 없어도 안내 문장은 보여 준다
        original = c.original or "-"
        if " + " in original:   # 예전 형식(구성 항목이 줄줄이 적힌 값)이면 합계만
            original = original.rsplit("= ", 1)[-1] if "=" in original else original
        middle = [_p(_short_formula(c.formula), "cell")]
        if fix:
            if fit == "FIT":
                fix = "보완하면 좋은 점: " + re.sub(r"^계산은 맞아요\.\s*", "", fix)
            middle += [Spacer(1, S4), _p(fix, "cell_fix")]
        verdict = (_fit_cell("UNKNOWN", "검산 불가", cols[-1] - 16) if c.result == "검산 불가"
                   else _finance_verdict(fit, bool(fix) and fit == "FIT", cols[-1] - 16, c))
        row = [_p(c.label, "cell_bold"), _p(original, "cell_right"), middle]
        if with_recalc:
            row.append(_recalc_cell(c.label, recalc))
        rows.append(row + [verdict])
        if fit == "REVIEW":
            highlight[i] = ROW_REVIEW_BG
    header = ["구분", "원문 수치", "검산 · 수정 방법"] + (["상권 평균 기준 재산정"] if with_recalc else []) + ["판정"]
    note = "기획서에 적힌 수치를 다시 계산하고, 계산에 필요한 내용이 기획서에 있는지 함께 확인한 결과입니다."
    if with_recalc:
        note += " 오른쪽 열은 매출만 상권 점포당 월평균으로 바꾸고 기획서의 비용 구조는 그대로 둔 재산정입니다."
    summary = finance_missing_summary(result.finance_checks)   # 값이 없어 검산하지 못한 개수 (없으면 줄 자체가 없다)
    summary_flow = [_colored(summary, ACCENT_ORANGE, "cell_bold"), Spacer(1, S4)] if summary else []
    return _section(title) + summary_flow + [_p(note, "small"), Spacer(1, S8),
                              _table(header, rows, cols, highlight_rows=highlight, right_cols=(1,))]


def _get(d, *keys):
    for k in keys:
        if isinstance(d, dict) and d.get(k) not in (None, ""):
            return d[k]
    return None


# ── 상권 연결 정보 ──
def _area_rows(area_comparison) -> list:
    rows = (_get(area_comparison, "rows") or []) if isinstance(area_comparison, dict) else []
    return [r for r in rows if isinstance(r, dict)]


REFERENCE_NOTE = "지역·업종 불일치 — 참고용"


def _area_mismatch(area_comparison) -> bool:
    """연결한 상권과 기획서의 지역 또는 업종이 '검토 필요'(불일치)인지. 맞으면 상권 비교 점수는 참고용으로만 본다."""
    return any(_get(r, "group") == "required" and _get(r, "key") in ("region", "industry") and _get(r, "result") == "DIFF"
               for r in _area_rows(area_comparison))


def _area_names(rows: list) -> tuple[str | None, str | None, str | None]:
    """(지역, 상권 이름, 업종). 지역·업종 행의 상권 분석 값을 쓴다."""
    by_key = {r.get("key"): r for r in rows}
    region = by_key.get("region") or {}
    industry = by_key.get("industry") or {}
    return (_get(region, "analysisValue", "analysis_value"), _get(region, "analysisNote", "analysis_note"),
            _get(industry, "analysisValue", "analysis_value"))


def _area_section(area_comparison, title: str = "2. 상권 대비 핵심 가정 점검") -> list:
    rows_in = _area_rows(area_comparison)
    if not rows_in:
        return []
    w = CONTENT_W
    cols = [w * 0.14, w * 0.25, w * 0.39, w * 0.22]
    rows, highlight = [], {}
    for i, r in enumerate(rows_in):
        fit = VERDICT_TO_FIT.get(_get(r, "verdict") or "") or AREA_RESULT_TO_FIT.get(_get(r, "result") or "", "UNKNOWN")
        missing = _get(r, "basisMissing", "basis_missing") or []
        note = "근거 보완" if (fit in ("REVIEW", "FIT", "SUPPLEMENT", "CRITICAL") and missing) else None
        section = _get(r, "planSection", "plan_section")
        plan_value = _get(r, "planValue", "plan_value") or "기획서에 없음"
        plan = [_p(plan_value + (f" ({section})" if section and _get(r, "planValue", "plan_value") else ""), "cell")]
        plan_note = _get(r, "planNote", "plan_note")
        if plan_note:   # 판단 근거 (예: 행정동과 법정동이 달라도 같은 구에서 상권명이 기획서에 있음)
            plan += [Spacer(1, S4), _p(plan_note, "cell_small")]
        quote = _get(r, "planQuote", "plan_quote")
        if quote:   # 원문은 여기 한 번만 보여 준다 (보완 문장에서는 다시 인용하지 않는다)
            plan += [Spacer(1, S4), _p(f"원문: {quote}", "cell_small")]
        fix = _get(r, "fix")
        if fix:
            if fit == "FIT":
                fix = "보완하면 좋은 점: " + fix
            plan += [Spacer(1, S4), _p(fix, "cell_fix")]
        basis, formula = _get(r, "basis"), _get(r, "formula")
        analysis = [_p(_get(r, "analysisValue", "analysis_value") or "-", "cell")]
        small = _get(r, "analysisNote", "analysis_note")
        if small:
            analysis += [_p(small, "cell_small")]
        if basis and basis not in (small or ""):
            analysis += [_p(basis, "cell_small")]
        if formula:
            analysis += [Spacer(1, S4), _p(f"계산: {formula}", "cell_small")]
        gap = _get(r, "gapText", "gap_text")
        rows.append([_p(_get(r, "label") or "-", "cell_bold"), analysis, plan,
                     _fit_cell(fit, gap, cols[3] - 16, note, label=_get(r, "grade"),
                               note_color="#B9770E" if fit in ("FIT", "SUPPLEMENT") else None)])
        if fit in ("REVIEW", "CRITICAL"):
            highlight[i] = ROW_REVIEW_BG
    fit_info = _get(area_comparison, "fit") or {}
    fit_line = [_p(f"상권 적합도 {_get(fit_info, 'score')}점" + (f" ({REFERENCE_NOTE})" if _area_mismatch(area_comparison) else "") + f" · 산식 {_get(fit_info, 'formula')}", "small"), Spacer(1, S8)] if _get(fit_info, "score") is not None else []
    return _section(title) + [
        _p("연결한 상권 분석 값과 기획서의 핵심 가정을 대조한 결과입니다. 판정은 적합 · 보완 · 검토 필요 · 최우선 순으로 심각합니다.", "small"),
        Spacer(1, S4), *fit_line, Spacer(1, S4),
        _table(["항목", "상권 분석", "기획서 · 수정 방법", "판정"], rows, cols, highlight_rows=highlight)]


# 표지의 '상권 대비 위치' 타일 3개: 매출 배수 / 주 고객 일치 / 피크·휴무 일치. 계산된 값만 옮기고, 값이 없는 타일은 생략한다.
_GRADE_TO_FIT = {"적합": "FIT", "보완": "SUPPLEMENT", "검토 필요": "REVIEW", "최우선": "CRITICAL"}
_GRADE_RANK = {"적합": 0, "보완": 1, "검토 필요": 2, "최우선": 3}


def _tile(label: str, value: str, grade: str, width: float, value_h: float, tile_h: float, reference: bool = False):
    fit = _GRADE_TO_FIT.get(grade, "UNKNOWN")
    if reference and fit == "FIT":   # 지역·업종이 다르면 '적합'을 믿을 수 없으므로 회색 '참고'로
        fit, grade = "UNKNOWN", "참고"
    accent = colors.HexColor(FIT_STYLE[fit][0])
    inner_w = width - 2 * S16
    bar = Drawing(inner_w, 3)
    bar.add(Rect(0, 0, inner_w * 0.24, 3, rx=1.5, ry=1.5, fillColor=accent, strokeColor=None))
    value_p = Paragraph(escape(_nfc(value)), STYLES["tile_value"])
    value_box = Table([[value_p]], colWidths=[inner_w], rowHeights=[value_h])
    value_box.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                   ("RIGHTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0)]))
    inner = [bar, Spacer(1, S12), _p(label, "cell_small"), Spacer(1, S8), value_box, Spacer(1, S8), _fit_badge(fit, None, grade)]
    card = Table([[inner]], colWidths=[width], rowHeights=[tile_h])
    card.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.white),
        ("BOX", (0, 0), (-1, -1), 0.5, LINE),
        ("ROUNDEDCORNERS", [6, 6, 6, 6]),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), S16), ("RIGHTPADDING", (0, 0), (-1, -1), S16),
        ("TOPPADDING", (0, 0), (-1, -1), S16), ("BOTTOMPADDING", (0, 0), (-1, -1), S16),
    ]))
    return card


def _area_tiles(area_comparison):
    reference = _area_mismatch(area_comparison)
    by = {_get(r, "key"): r for r in _area_rows(area_comparison)}
    tiles = []
    sales = by.get("avgMonthlySales")
    if sales and _get(sales, "grade") and _get(sales, "gapText", "gap_text"):
        tiles.append(("매출 배수 (기획서 ÷ 상권)", _get(sales, "gapText", "gap_text").split(" (")[0], _get(sales, "grade")))
    age = by.get("mainAge")
    if age and _get(age, "grade") and _get(age, "gapText", "gap_text"):
        tiles.append(("주 고객 일치", "겹침 " + _get(age, "gapText", "gap_text").replace("겹침 ", ""), _get(age, "grade")))
    peak, day = by.get("peakTime"), by.get("topWeekday")
    grades = [_get(r, "grade") for r in (peak, day) if r and _get(r, "grade")]
    if grades:   # 피크 시간대·휴무일 두 비교 중 '적합'인 개수. 타일 값은 모두 한 줄이라 값과 배지 사이 간격이 같다
        ok = sum(1 for g in grades if g == "적합")
        tiles.append(("피크·휴무 일치", f"{ok}/{len(grades)} 일치", max(grades, key=lambda g: _GRADE_RANK.get(g, 0))))
    if not tiles:
        return None
    gap = S12
    width = (CONTENT_W - 2 * gap) / 3
    inner_w = width - 2 * S16

    value_h = T_TILE[1]                                                    # 값은 모두 한 줄(20/24)
    tile_h = S16 + 3 + S12 + T_CAPTION[1] + S8 + value_h + S8 + PILL_H + S16   # 위 패딩 + 포인트 바 + 간격 + 라벨 + 간격 + 값 + 간격 + 배지 + 아래 패딩
    cells, widths = [], []
    for i in range(3):
        cells.append(_tile(*tiles[i], width, value_h, tile_h, reference) if i < len(tiles) else "")
        widths.append(width)
        if i < 2:
            cells.append("")
            widths.append(gap)
    row = Table([cells], colWidths=widths)
    row.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                             ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0)]))
    return KeepTogether([_colored("상권 대비 위치", NAVY_HEX, "label"), Spacer(1, S8), row])


# 개요 한 줄 결론 (양식 B): 괴리가 가장 큰 비교 결과 하나와 상권 적합도 점수를 계산된 값 그대로 옮긴다
def _area_conclusion(area_comparison) -> str:
    rows = [r for r in _area_rows(area_comparison) if _get(r, "grade")]
    fit = _get(_get(area_comparison, "fit") or {}, "score")
    head = f"상권 적합도는 {fit}점이에요{' (' + REFERENCE_NOTE + ')' if _area_mismatch(area_comparison) else ''}. " if fit is not None else ""
    worst = max(rows, key=lambda r: (_GRADE_RANK.get(_get(r, "grade"), 0), abs(float(_get(r, "diffRate", "diff_rate") or 0))), default=None)
    if not worst or _GRADE_RANK.get(_get(worst, "grade"), 0) == 0:
        return head + "기획서의 핵심 가정이 상권 값과 크게 어긋나지 않아요."
    gap = _get(worst, "gapText", "gap_text")
    recalc = _get(area_comparison, "recalc")
    tail = f" 상권 평균으로 다시 계산하면 {_get(recalc, 'summary')}예요." if recalc and _get(worst, "key") == "avgMonthlySales" else ""
    return (f"{head}가장 큰 괴리는 {_get(worst, 'label')}이에요 (기획서 {_get(worst, 'planValue', 'plan_value') or '-'} / "
            f"상권 {_get(worst, 'analysisValue', 'analysis_value') or '-'}{' · ' + gap if gap else ''}).{tail}")


# 한계 안내 (고정 문구). 출처·기준 분기를 모르면 그 문장은 뺀다. 상권을 연결하지 않았으면 상권 문장 대신 미비교 안내를 쓴다.
def _limits_text(has_area: bool, data_source, data_quarter) -> str:
    parts = []
    if has_area:
        if data_source and data_quarter:
            parts.append(f"이 보고서의 상권 수치는 {data_source}의 {data_quarter} 자료입니다.")
        parts.append("지역과 업종의 평균값이며 개별 점포의 실적을 뜻하지 않습니다.")
    else:
        parts.append("이 보고서는 기획서 내용을 기준으로 검토했습니다.")
    parts.append("기획서에 없는 정보와 보유 데이터로 확인할 수 없는 항목은 '정보 누락'과 '검증 불가'로 표시했습니다.")
    return " ".join(parts)


# 개선 제안의 출처 태그: 상권에서 온 것은 [상권], 재무 검산에서 온 것은 [재무] (상권을 연결한 보고서에서만 붙인다)
AREA_TAG_PREFIX = "[상권]"


def _suggestion_tag(problem: str, finance_labels: list[str]) -> tuple[str | None, str]:
    text = (problem or "").strip()
    if text.startswith(AREA_TAG_PREFIX):
        return "상권", text[len(AREA_TAG_PREFIX):].strip()
    if any(text.startswith(label) for label in finance_labels):
        return "재무", text
    return None, text


# 모든 쪽: 위쪽 남색 띠, 아래쪽에 문서 이름·상권 연결 여부와 "n / 전체"
# ── 로고 · 헤더 띠 · 푸터 ──
# StartFit 로고(SVG)는 data/report_ai/brand 에 둔다. svglib 로 그리고, svglib 가 없거나 파일이 없으면 "Start"+"Fit" 글자 로고로 대신한다.
BRAND_DIR = Path(__file__).resolve().parent.parent / "data" / "report_ai" / "brand"
LOGO_DARK, LOGO_LIGHT = "logo.svg", "logo-w.svg"   # 어두운 글자용(밝은 바탕) / 흰 글자용(어두운 바탕)
HEADER_COVER_H, HEADER_INNER_H, HEADER_LINE_H = 56, 28, 2   # 표지 · 안쪽 쪽의 헤더 띠 높이, 아래 Mint 선 두께 (pt)
LOGO_COVER_H, LOGO_INNER_H, LOGO_FOOTER_H = 20, 14, 10      # 로고 높이 (pt)


@lru_cache(maxsize=None)
def _load_logo(name: str):
    """SVG 로고를 Drawing 으로. 읽지 못하면 None."""
    try:
        from svglib.svglib import svg2rlg
        path = BRAND_DIR / name
        return svg2rlg(str(path)) if path.is_file() else None
    except Exception:
        return None


def _draw_logo(cv, light: bool, x: float, y: float, height: float) -> float:
    """(x, y)에서 시작해 높이 height 로 로고를 그리고, 그려진 폭을 돌려준다. SVG 를 못 쓰면 글자 로고."""
    drawing = _load_logo(LOGO_LIGHT if light else LOGO_DARK)
    if drawing is not None and drawing.height:
        scale = height / drawing.height
        cv.saveState()
        cv.translate(x, y)
        cv.scale(scale, scale)
        renderPDF.draw(drawing, cv, 0, 0)
        cv.restoreState()
        return drawing.width * scale
    size = height * 0.9
    start_color, fit_color = (colors.white, MINT) if light else (NAVY, MINT)
    cv.setFont(FONT_BOLD, size)
    cv.setFillColor(start_color)
    cv.drawString(x, y + height * 0.18, "Start")
    w = pdfmetrics.stringWidth("Start", FONT_BOLD, size)
    cv.setFillColor(fit_color)
    cv.drawString(x + w, y + height * 0.18, "Fit")
    return w + pdfmetrics.stringWidth("Fit", FONT_BOLD, size)


def _numbered_canvas(created: str):
    class _Canvas(rl_canvas.Canvas):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._saved_pages = []

        def showPage(self):
            self._saved_pages.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            total = len(self._saved_pages)
            for state in self._saved_pages:
                self.__dict__.update(state)
                self._draw_decor(total)
                super().showPage()
            super().save()

        def _draw_decor(self, total: int):
            page_w, page_h = A4
            # 헤더 띠: Navy 면은 이 띠 하나뿐 (표지는 높이 56pt, 안쪽 쪽은 28pt). 아래에 2pt Mint 선
            cover = self._pageNumber == 1
            band_h = HEADER_COVER_H if cover else HEADER_INNER_H
            top = page_h - band_h
            self.setFillColor(NAVY)
            self.rect(0, top, page_w, band_h, stroke=0, fill=1)
            self.setFillColor(MINT)
            self.rect(0, top - HEADER_LINE_H, page_w, HEADER_LINE_H, stroke=0, fill=1)
            logo_h = LOGO_COVER_H if cover else LOGO_INNER_H
            _draw_logo(self, True, PAGE_MARGIN, top + (band_h - logo_h) / 2, logo_h)
            self.setFont(FONT, 9 if cover else 8)
            self.setFillColor(colors.white)
            self.drawRightString(page_w - PAGE_MARGIN, top + band_h / 2 - 3, f"기획서 AI 검토 보고서 · 검토일 {created}")
            # 푸터: 위 0.5pt 선, 왼쪽 로고(어두운 버전) + 문서 이름, 오른쪽 "n / N" (8pt Gray)
            y = 10 * mm
            self.setStrokeColor(LINE)
            self.setLineWidth(0.5)
            self.line(PAGE_MARGIN, y + S12, page_w - PAGE_MARGIN, y + S12)
            logo_w = _draw_logo(self, False, PAGE_MARGIN, y - 2, LOGO_FOOTER_H)
            self.setFont(FONT, 8)
            self.setFillColor(GRAY)
            self.drawString(PAGE_MARGIN + logo_w + S8, y, "기획서 AI 검토 보고서")
            self.drawRightString(page_w - PAGE_MARGIN, y, f"{self._pageNumber} / {total}")
    return _Canvas


# 본문 위 여백: 안쪽 쪽 헤더 띠(28pt + 선 2pt) 아래 16pt. 표지는 띠가 28pt 더 커서 첫 줄 앞에 그만큼 띄운다
TOP_MARGIN = HEADER_INNER_H + HEADER_LINE_H + S16
COVER_EXTRA_TOP = (HEADER_COVER_H - HEADER_INNER_H) + S4

# 양식 이름: A = 상권 미연결, B = 상권 연결 (area_comparison 의 비교 행이 있는지로 가른다)
FORM_A = "기획서 완성도 검토"
FORM_B = "상권 기반 사업성 검토"


# ── A·B 공통 섹션 ──
ITEM_TABLE_COLS = (0.24, 0.11, 0.18, 0.47)   # 항목명 / 등급 / 점수 / 평가 의견
ITEM_ROW_MIN_H = 42                           # 점수 2줄(상권 반영 줄 포함)이 들어가는 높이. 보조 줄이 없는 행도 같은 높이로 맞춘다


def _items_section(title: str, result: ReportAiResult, area_adjustment=None) -> list:
    llm = result.llm
    if not llm.items:
        return []
    grades = {g.item_key: g.grade for g in result.grades}
    adjusted = {a.get("item_key"): a for a in ((area_adjustment or {}).get("items") or [])}

    def score_cell(i):
        # 점수 칸: 1줄 "80점"(모든 행 같은 스타일), 감점된 행에만 2줄 "상권 반영 60점"(보조 8.5pt, Red, 오른쪽). 없으면 2줄은 비운다.
        cell = [_p(f"{item_score(i.score)}점", "cell_right")]
        a = adjusted.get(i.item_key)
        if a and a.get("deduction_steps"):
            cell.append(_p(f"상권 반영 {a['adjusted_score']}점", "cell_small_right"))
        return cell
    missing_keys = {m.item_key for m in getattr(result, "missing_items", [])}

    def grade_cell(i):
        grade = _colored(grades.get(i.item_key, "-"), _grade_color(grades.get(i.item_key)), "cell_center")
        if i.item_key not in missing_keys:
            return grade
        badge = _fit_badge("UNKNOWN", None, "내용 없음")   # 관련 문단이 하나도 없는 항목
        badge.hAlign = "CENTER"
        return [grade, Spacer(1, S4), badge]
    rows = [[_p(ITEM_LABELS.get(i.item_key, i.item_key), "cell_bold"),
             grade_cell(i),
             score_cell(i), _ph(i.evidence.judgment, "cell")] for i in llm.items]
    cols = [CONTENT_W * r for r in ITEM_TABLE_COLS]
    guide_for = {m.item_key: m.guide for m in result.missing_items}
    return _section(title) + [
        _table(["평가 항목", "등급", "점수", "평가 의견"], rows, cols, right_cols=(2,), center_cols=(1,),
               min_row_h=ITEM_ROW_MIN_H, valign="MIDDLE"),
        Spacer(1, S24)] + [_item_detail(i, grades.get(i.item_key), guide_for.get(i.item_key)) for i in llm.items]


def _finance_or_empty(title: str, result: ReportAiResult, finance_fit, recalc=None) -> list:
    if result.finance_empty and result.finance_checklist:
        # 재무 값이 하나도 없으면 7행을 모두 '정보 누락'으로 채우지 않고, 안내 박스 하나와 필요한 값 목록으로 대신한다
        box = [_colored("기획서에서 재무 수치를 찾지 못했어요", ACCENT_ORANGE, "label"), Spacer(1, S4),
               _p("창업 비용·매출·운영 비용 같은 숫자가 없어 재무 검산 7개를 하지 못했습니다. 아래 값을 기획서에 적으면 검산할 수 있어요.", "body"),
               Spacer(1, S8)] + _bullets(result.finance_checklist)
        return _section(title) + [_card(box, bg=ORANGE_LIGHT, border=colors.HexColor("#F5D5B8"), bar=ORANGE)]
    if result.finance_checks:
        return _finance_section(result, finance_fit, title, recalc)
    return _section(title) + [_card([_p("재무 수치를 읽지 못해 점검하지 못했어요.", "body")], bg=GRAY_LIGHT)]


def _suggestions_section(title: str, result: ReportAiResult, connected: bool) -> list:
    suggestions = result.llm.suggestions
    out = _section(title)
    if suggestions:
        finance_labels = [c.label for c in result.finance_checks]
        rows = []
        for s in suggestions:
            tag, problem = _suggestion_tag(s.problem, finance_labels)
            tag = tag if connected else None   # 출처 태그는 상권 기반 보고서(B)에서만
            rows.append([_priority_badge(s.priority, CONTENT_W * 0.08),
                         _tagged(tag, problem, "cell_bold", NUMBER_COLOR if tag == "상권" else NAVY_HEX),
                         _ph(s.action, "cell")])
        out += [_table(["우선순위", "문제", "개선 방법"], rows, [CONTENT_W * 0.14, CONTENT_W * 0.34, CONTENT_W * 0.52],
                       highlight_rows={i: ROW_HIGHLIGHT["높음"] for i, s in enumerate(suggestions) if s.priority == "높음"})]
    else:
        out += [_card([_p("추가로 제안할 개선 사항이 없어요.", "body")], bg=GRAY_LIGHT)]
    return out


def _opinion_section(title: str, llm, basis_note: str | None = None) -> list:
    """최종 의견: 문단을 간격을 두고 보여 준다. 제목은 내용과 한 쪽에 묶는다. (A: 기획서 논리 기준 / B: 상권 → 재무 → 강점 순 문단)"""
    if not llm.final_opinion:
        return []
    paragraphs = [p for p in re.split(r"\n\s*\n", llm.final_opinion.strip()) if p.strip()]
    body = ([_p(basis_note, "small"), Spacer(1, S4)] if basis_note else []) + [_ph(p.replace("\n", " "), "opinion") for p in paragraphs]
    return [KeepTogether(_section(title, with_break=False) + [_card(body, bar=NAVY)])]


def _limits_card(connected: bool, data_source, data_quarter) -> list:
    limits = [_colored("한계 안내", NAVY_HEX, "label"), Spacer(1, S4),
              _p("이 보고서는 기획서의 완성도를 점검한 참고 자료이며, 창업 성공이나 지원사업 선정 결과를 보장하지 않습니다.", "small"),
              Spacer(1, S4),
              _p(_limits_text(connected, data_source, data_quarter), "small")]
    return [Spacer(1, S24), KeepTogether([_card(limits, bg=colors.white)])]


# ── 양식 A: 기획서 완성도 검토 (상권 미연결) ──
#  1 개요 / 2 항목별 평가 / 3 재무 수치 점검 / 4 개선 제안 / 5 최종 의견 (상권 섹션 없음, 번호 당김)
def _build_form_a(result: ReportAiResult, finance_fit) -> list:
    story = _section("1. 개요") + _overview(result.llm, False)
    story += _items_section("2. 항목별 평가", result)
    story += _finance_or_empty("3. 재무 수치 점검", result, finance_fit)
    story += _suggestions_section("4. 개선 제안", result, False)
    story += _opinion_section("5. 최종 의견", result.llm, "기획서 논리 기준으로 정리한 의견이에요.")
    return story


# ── 양식 B: 상권 기반 사업성 검토 (상권 연결) ──
#  1 개요 / 2 상권 대비 핵심 가정 점검 / 3 재무 수치 점검(+상권 평균 기준 재산정) / 4 항목별 평가 / 5 개선 제안 / 6 최종 의견
def _build_form_b(result: ReportAiResult, finance_fit, area_comparison, area_adjustment, data_quarter, predict_quarter) -> list:
    story = _section("1. 개요") + _overview(result.llm, True, area_comparison, data_quarter, predict_quarter)
    story += _area_section(area_comparison, "2. 상권 대비 핵심 가정 점검")
    story += _finance_or_empty("3. 재무 수치 점검", result, finance_fit, _get(area_comparison, "recalc"))
    story += _items_section("4. 항목별 평가", result, area_adjustment)
    story += _suggestions_section("5. 개선 제안", result, True)
    story += _opinion_section("6. 최종 의견", result.llm)
    return story


# Gemini 검토 결과 → 검토 보고서 PDF (bytes)
#  finance_fit      : 검토 때 저장한 재무 점검 적합성 목록 [{label, fit, fit_reason, fix}] (없으면 result 로 대신 계산)
#  area_comparison  : 저장된 상권 비교 dict. 비교 행이 있으면 양식 B(상권 기반 사업성 검토), 없으면 양식 A(기획서 완성도 검토)
#  area_adjustment  : 항목별 상권 반영 점수 (양식 B 의 항목별 평가에 표시)
#  data_source, data_quarter : 한계 안내에 쓸 상권 자료 출처·기준 분기 (모르면 None → 그 문장 생략)
#  predict_quarter  : 쓰지 않는다 (예측값은 보고서에 싣지 않음. 호출부 호환용으로만 남김)
def build_report_pdf(result: ReportAiResult, source_file_name: str, finance_fit=None, area_comparison=None, area_adjustment=None,
                     data_source: str | None = None, data_quarter: str | None = None,
                     predict_quarter: str | None = None) -> bytes:
    llm = result.llm
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=A4,
        leftMargin=PAGE_MARGIN, rightMargin=PAGE_MARGIN, topMargin=TOP_MARGIN, bottomMargin=22 * mm,
        title=DOC_NAME,
    )
    created = datetime.now(KST).strftime("%Y.%m.%d")

    area_rows = _area_rows(area_comparison)
    connected = bool(area_rows)
    region, place, industry = _area_names(area_rows)
    quarter = _get(area_comparison, "baseQuarterLabel", "base_quarter_label") or data_quarter
    if connected:   # 배지: 검토 기준 = 상권 · 업종 · 기준 분기
        badge_text = "검토 기준: " + " · ".join(x for x in (place or region, industry, quarter) if x)
    else:
        badge_text = "검토 범위: 기획서 내용"

    story = [
        Spacer(1, COVER_EXTRA_TOP),   # 표지 헤더 띠(56pt + 선)가 안쪽 쪽보다 큰 만큼
        _p("기획서 AI 검토 보고서", "title"),
        _p(FORM_B if connected else FORM_A, "lead"),
        _p(f"파일명: {source_file_name}  ·  검토일: {created}", "meta"),
        Spacer(1, S4),
        _scope_badge(badge_text, connected),
        Spacer(1, S16),
    ]
    if llm.items:
        story += _summary_block(result, area_comparison if connected else None, _area_tiles(area_comparison) if connected else None)
    if connected:
        story += _build_form_b(result, finance_fit, area_comparison, area_adjustment, data_quarter, predict_quarter)
    else:
        story += _build_form_a(result, finance_fit)
    story += _limits_card(connected, data_source, data_quarter)

    doc.build(story, canvasmaker=_numbered_canvas(created))
    return buffer.getvalue()
