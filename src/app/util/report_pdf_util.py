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
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.graphics.shapes import Drawing, Rect
from reportlab.pdfgen import canvas as rl_canvas
from reportlab.platypus import CondPageBreak, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.schema.report_ai_schema import ReportAiResult
from app.util.report_score_util import item_score, total_grade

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

# ── 색 (웹 결과 화면과 맞춘다) ──
NAVY = colors.HexColor("#13284A")        # 제목 · 표 머리
MINT = colors.HexColor("#1D8A7D")        # 적합 · 포인트
MINT_LIGHT = colors.HexColor("#E6F6F3")
ORANGE = colors.HexColor("#C2410C")      # 검토 필요
ORANGE_LIGHT = colors.HexColor("#FFF3E6")
GRAY = colors.HexColor("#6B6B6B")        # 보조 글자 · 확인 불가
GRAY_LIGHT = colors.HexColor("#F1F3F5")
TEXT = colors.HexColor("#111111")
LINE = colors.HexColor("#E8EDF4")        # 구분선
NUMBER_COLOR = "#1D8A7D"                 # 본문 속 금액·비율·기간 강조색
ACCENT_ORANGE = "#C2410C"

PAGE_MARGIN = 18 * mm
CONTENT_W = A4[0] - 2 * PAGE_MARGIN

# 등급 색 (글자·막대) / 연한 배경
GRADE_COLORS = {"우수": "#1D8A7D", "보통": "#13284A", "미흡": "#C2410C", "매우 미흡": "#B91C1C"}
GRADE_BG = {"우수": "#E6F6F3", "보통": "#EEF2F8", "미흡": "#FFF3E6", "매우 미흡": "#FDECEC"}
# 개선 제안 우선순위 색
PRIORITY_COLORS = {"높음": "#B91C1C", "보통": "#13284A", "낮음": "#6B6B6B"}
ROW_HIGHLIGHT = {"높음": "#FDECEC"}

# 적합성 3단계: 글자색 / 연한 배경 / 화면 표시
FIT_STYLE = {
    "FIT": ("#1D8A7D", "#E6F6F3", "적합"),
    "REVIEW": ("#C2410C", "#FFF3E6", "검토 필요"),
    "UNKNOWN": ("#6B6B6B", "#F1F3F5", "확인 불가"),
}
# 재무 검산 result → 적합성 (fit 값이 없을 때 대신 쓴다)
RESULT_TO_FIT = {"일치": "FIT", "불일치": "REVIEW", "근거 누락": "UNKNOWN"}
# 상권 비교 verdict / result → 적합성
VERDICT_TO_FIT = {"MATCH": "FIT", "DIFF": "REVIEW", "BIG_DIFF": "REVIEW", "MISSING_IN_PLAN": "UNKNOWN", "NO_DATA": "UNKNOWN"}
AREA_RESULT_TO_FIT = {"MATCH": "FIT", "DIFF": "REVIEW", "MISSING": "UNKNOWN"}

ITEM_LABELS = {
    "item_differentiation": "사업 아이템 및 차별성",
    "market_customer": "시장성 및 고객 분석",
    "business_model_profit": "사업 모델 및 수익성",
    "marketing": "마케팅 전략",
    "operation_plan": "운영 및 실행 계획",
    "risk_management": "위험 관리",
}

STYLES = {
    "brand": ParagraphStyle("brand", fontName=FONT_BOLD, fontSize=10, leading=14, textColor=MINT),
    "title": ParagraphStyle("title", fontName=FONT_BOLD, fontSize=22, leading=30, textColor=NAVY),
    "meta": ParagraphStyle("meta", fontName=FONT, fontSize=9, leading=14, textColor=GRAY),
    "h2": ParagraphStyle("h2", fontName=FONT_BOLD, fontSize=13, leading=18, textColor=NAVY),
    "h3": ParagraphStyle("h3", fontName=FONT_BOLD, fontSize=10.5, leading=15, textColor=NAVY),
    "label": ParagraphStyle("label", fontName=FONT_BOLD, fontSize=9, leading=14, textColor=NAVY, spaceBefore=3),
    "body": ParagraphStyle("body", fontName=FONT, fontSize=9.5, leading=15, textColor=TEXT, alignment=TA_LEFT),
    "small": ParagraphStyle("small", fontName=FONT, fontSize=8.5, leading=13, textColor=GRAY),
    "cell": ParagraphStyle("cell", fontName=FONT, fontSize=8.5, leading=12.5, textColor=TEXT),
    "cell_right": ParagraphStyle("cell_right", fontName=FONT, fontSize=8.5, leading=12.5, textColor=TEXT, alignment=TA_RIGHT),
    "cell_bold": ParagraphStyle("cell_bold", fontName=FONT_BOLD, fontSize=8.5, leading=12.5, textColor=TEXT),
    "cell_small": ParagraphStyle("cell_small", fontName=FONT, fontSize=8, leading=11.5, textColor=GRAY),
    "cell_fix": ParagraphStyle("cell_fix", fontName=FONT, fontSize=8, leading=12, textColor=NAVY),
    "cell_head": ParagraphStyle("cell_head", fontName=FONT_BOLD, fontSize=8.5, leading=12.5, textColor=colors.white),
    "cell_head_right": ParagraphStyle("cell_head_right", fontName=FONT_BOLD, fontSize=8.5, leading=12.5, textColor=colors.white, alignment=TA_RIGHT),
    "total_label": ParagraphStyle("total_label", fontName=FONT, fontSize=9, leading=13, textColor=GRAY),
    "total_value": ParagraphStyle("total_value", fontName=FONT_BOLD, fontSize=34, leading=40, textColor=NAVY),
    "badge": ParagraphStyle("badge", fontName=FONT_BOLD, fontSize=13, leading=18, textColor=colors.white, alignment=TA_CENTER),
    "badge_small": ParagraphStyle("badge_small", fontName=FONT_BOLD, fontSize=8.5, leading=12, textColor=colors.white, alignment=TA_CENTER),
    "bar_name": ParagraphStyle("bar_name", fontName=FONT, fontSize=8.5, leading=12, textColor=TEXT),
    "bar_value": ParagraphStyle("bar_value", fontName=FONT_BOLD, fontSize=8.5, leading=12, alignment=TA_RIGHT),
    "focus_name": ParagraphStyle("focus_name", fontName=FONT_BOLD, fontSize=9.5, leading=14, textColor=NAVY),
    "focus_reason": ParagraphStyle("focus_reason", fontName=FONT, fontSize=8.5, leading=13, textColor=TEXT),
    "focus_no": ParagraphStyle("focus_no", fontName=FONT_BOLD, fontSize=12, leading=16, textColor=ORANGE, alignment=TA_CENTER),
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
    return GRADE_COLORS.get(grade or "", "#13284A")


def _short(text, limit: int) -> str:
    text = re.sub(r"\s+", " ", _nfc(text)).strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


# ── 공통 조각 ──
# 등급 배지: 등급 색 바탕 + 흰 글자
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


# 우선순위 배지
def _priority_badge(priority, width):
    badge = Table([[_p(priority, "badge_small")]], colWidths=[width])
    badge.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(PRIORITY_COLORS.get(priority, "#6B6B6B"))),
        ("ROUNDEDCORNERS", [4, 4, 4, 4]),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    badge.hAlign = "LEFT"
    return badge


# 적합성 배지: 적합(민트) / 검토 필요(주황) / 확인 불가(회색), 연한 배경 + 진한 글자
def _fit_badge(fit, width):
    fg, bg, label = FIT_STYLE.get(fit, FIT_STYLE["UNKNOWN"])
    style = ParagraphStyle(f"fit_{fit}", fontName=FONT_BOLD, fontSize=8.5, leading=12, textColor=colors.HexColor(fg), alignment=TA_CENTER)
    badge = Table([[Paragraph(label, style)]], colWidths=[width])
    badge.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(bg)),
        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor(fg)),
        ("ROUNDEDCORNERS", [8, 8, 8, 8]),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("LEFTPADDING", (0, 0), (-1, -1), 2),
        ("RIGHTPADDING", (0, 0), (-1, -1), 2),
    ]))
    badge.hAlign = "LEFT"
    return badge


# 섹션 제목: 왼쪽 민트 막대 + 제목. 다음 내용과 쪽이 갈리지 않게 붙인다.
def _section(title: str) -> list:
    t = Table([["", _p(title, "h2")]], colWidths=[1.8 * mm, CONTENT_W - 1.8 * mm])
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, 0), MINT),
        ("LEFTPADDING", (1, 0), (1, 0), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 1),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    return [CondPageBreak(40 * mm), Spacer(1, 6 * mm), t]   # 남은 자리가 좁으면 제목만 쪽 아래에 남지 않게 새 쪽으로


# 카드: 연한 배경 + 둥근 모서리 + 얇은 테두리 (bar 를 주면 왼쪽에 색 막대)
def _card(content: list, bg=GRAY_LIGHT, border=LINE, bar=None, width=CONTENT_W):
    card = Table([[content]], colWidths=[width])
    style = [
        ("BACKGROUND", (0, 0), (-1, -1), bg),
        ("BOX", (0, 0), (-1, -1), 0.5, border),
        ("ROUNDEDCORNERS", [6, 6, 6, 6]),
        ("LEFTPADDING", (0, 0), (-1, -1), 12),
        ("RIGHTPADDING", (0, 0), (-1, -1), 12),
        ("TOPPADDING", (0, 0), (-1, -1), 9),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 9),
    ]
    if bar is not None:
        style.append(("LINEBEFORE", (0, 0), (0, -1), 3, bar))
    card.setStyle(TableStyle(style))
    return card


def _bullets(lines, style="body"):
    return [_ph(f"· {line}", style) for line in lines if line]


# 표: 머리 남색 + 흰 글자, 줄 사이 연한 구분선, 행은 쪽 사이에서 잘리지 않고 머리는 쪽마다 반복
def _table(header, rows, col_widths, highlight_rows=None, right_cols=()):
    data = [[_p(h, "cell_head_right" if i in right_cols else "cell_head") for i, h in enumerate(header)]]
    data += [[c if isinstance(c, (Paragraph, Table, list)) else _ph(c, "cell_right" if i in right_cols else "cell")
              for i, c in enumerate(row)] for row in rows]
    table = Table(data, colWidths=col_widths, repeatRows=1, splitByRow=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("LINEBELOW", (0, 1), (-1, -1), 0.5, LINE),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 7),
        ("RIGHTPADDING", (0, 0), (-1, -1), 7),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    for i, color in (highlight_rows or {}).items():
        table.setStyle(TableStyle([("BACKGROUND", (0, i + 1), (-1, i + 1), colors.HexColor(color))]))
    return table


# ── 1쪽: 요약 ──
def _hbar(score: int, color_hex: str, width: float, height: float = 7) -> Drawing:
    d = Drawing(width, height)
    d.add(Rect(0, 0, width, height, rx=height / 2, ry=height / 2, fillColor=LINE, strokeColor=None))
    filled = max(0.0, min(1.0, score / 100)) * width
    if filled > 0:
        d.add(Rect(0, 0, max(filled, height), height, rx=height / 2, ry=height / 2,
                   fillColor=colors.HexColor(color_hex), strokeColor=None))
    return d


def _score_card(result: ReportAiResult, width: float):
    total = result.total_score
    t_grade = result.total_grade or total_grade(total)
    color = _grade_color(t_grade)
    score_text = (f'<font color="{color}">{total}</font><font size="13" color="{color}"> 점</font>'
                  if total is not None else "-")
    inner = [_p("종합 점수", "total_label"), Paragraph(score_text, STYLES["total_value"]),
             Spacer(1, 2 * mm), _badge(t_grade, "badge", 26 * mm)]
    card = Table([[inner]], colWidths=[width])
    card.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(GRADE_BG.get(t_grade or "", "#F1F3F5"))),
        ("ROUNDEDCORNERS", [8, 8, 8, 8]),
        ("LINEBEFORE", (0, 0), (0, -1), 4, colors.HexColor(color)),
        ("LEFTPADDING", (0, 0), (-1, -1), 14),
        ("TOPPADDING", (0, 0), (-1, -1), 12),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 12),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    return card


def _item_bars(result: ReportAiResult, width: float):
    grades = {g.item_key: g.grade for g in result.grades}
    name_w, val_w = width * 0.38, width * 0.27
    bar_w = width - name_w - val_w - 14
    rows = []
    for item in result.llm.items:
        grade = grades.get(item.item_key, "-")
        color = _grade_color(grade)
        score = item_score(item.score)
        rows.append([_p(ITEM_LABELS.get(item.item_key, item.item_key), "bar_name"),
                     _hbar(score, color, bar_w),
                     _colored(f"{grade} · {score}점", color, "bar_value")])
    t = Table(rows, colWidths=[name_w, bar_w + 14, val_w])
    t.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (1, 0), (1, -1), 7),
        ("RIGHTPADDING", (1, 0), (1, -1), 7),
        ("TOPPADDING", (0, 0), (-1, -1), 3.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
        ("LINEBELOW", (0, 0), (-1, -2), 0.5, LINE),
    ]))
    return t


# 먼저 확인할 3가지: 재무 불일치·근거 누락 → 우선순위 '높음' 제안 → 점수가 낮은 항목 순으로 3개
def _focus_points(result: ReportAiResult) -> list[tuple[str, str]]:
    points: list[tuple[str, str]] = []
    for c in result.finance_checks:
        if c.result == "불일치":
            points.append((f"재무 · {c.label}", f"기획서 수치 {c.original or '-'}이 검산 결과와 맞지 않습니다."))
    for c in result.finance_checks:
        if c.result == "근거 누락" and c.original:
            points.append((f"재무 · {c.label}", f"기획서 수치 {c.original}을 검산할 근거가 없습니다."))
    finance_labels = [name.split(" · ", 1)[-1] for name, _ in points]
    for s in result.llm.suggestions:
        if s.priority == "높음" and not any(lb in s.problem for lb in finance_labels):   # 재무 줄과 같은 내용은 건너뜀
            points.append((_short(s.problem, 34), _short(re.split(r"(?<=[.다요])\s", s.action.strip())[0], 70)))
    for item in sorted(result.llm.items, key=lambda i: i.score):
        gap = item.gaps[0] if item.gaps else item.evidence.judgment
        points.append((ITEM_LABELS.get(item.item_key, item.item_key),
                       f"평가 {item_score(item.score)}점입니다. {_short(gap, 40)}"))
    seen, out = set(), []
    for name, reason in points:
        if name not in seen:
            seen.add(name)
            out.append((name, reason))
    return out[:3]


def _focus_box(result: ReportAiResult):
    points = _focus_points(result)
    if not points:
        return None
    rows = [[_p(str(i), "focus_no"), [_p(name, "focus_name"), _ph(reason, "focus_reason")]]
            for i, (name, reason) in enumerate(points, 1)]
    inner = Table(rows, colWidths=[8 * mm, CONTENT_W - 8 * mm - 28])
    inner.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    return KeepTogether([_card([_colored("먼저 확인할 3가지", ACCENT_ORANGE, "label"), Spacer(1, 1.5 * mm), inner],
                               bg=ORANGE_LIGHT, border=colors.HexColor("#F5D5B8"), bar=ORANGE)])


def _summary_block(result: ReportAiResult) -> list:
    left_w = CONTENT_W * 0.31
    gap = 5 * mm
    right_w = CONTENT_W - left_w - gap
    bars = _card([_colored("항목별 등급", "#13284A", "label"), Spacer(1, 1 * mm), _item_bars(result, right_w - 24)],
                 bg=colors.white, width=right_w)
    top = Table([[_score_card(result, left_w), "", bars]], colWidths=[left_w, gap, right_w])
    top.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
    ]))
    parts: list = [top]
    focus = _focus_box(result)
    if focus:
        parts += [Spacer(1, 5 * mm), focus]
    return parts


# ── 본문 ──
def _overview(llm) -> list:
    lines = []
    if llm.business_item:
        lines.append(_p(f"사업 아이템: {llm.business_item}"))
    if llm.startup_type:
        lines.append(_p(f"창업 유형: {llm.startup_type}"))
    if llm.summary:
        lines += [Spacer(1, 1.5 * mm), _ph(llm.summary)]
    out = [_card(lines)] if lines else []
    if llm.key_strengths:
        out += [Spacer(1, 3 * mm), _colored("핵심 강점", "#1D8A7D", "label")] + _bullets(llm.key_strengths)
    return out


# 항목별 상세 카드 (이름·등급·점수 머리 + 원문 근거 + 잘된 점 + 보완할 점). 쪽 중간에서 끊기지 않게 묶는다.
def _item_detail(item, grade):
    color = _grade_color(grade)
    head = Paragraph(
        f'{escape(ITEM_LABELS.get(item.item_key, item.item_key))}  '
        f'<font color="{color}">{escape(grade or "-")} · {item_score(item.score)}점</font>', STYLES["h3"])
    block = [head]
    if item.evidence.quote:
        page = f" (p.{item.evidence.page})" if item.evidence.page else ""
        block += [Spacer(1, 1 * mm), _p(f"원문 근거{page}: “{item.evidence.quote}”", "small")]
    if item.strengths:
        block += [_colored("잘된 점", "#1D8A7D", "label")] + _bullets(item.strengths)
    if item.gaps:
        block += [_colored("보완할 점", ACCENT_ORANGE, "label")] + _bullets(item.gaps)
    return KeepTogether([_card(block, bg=GRAY_LIGHT, bar=colors.HexColor(color)), Spacer(1, 3 * mm)])


def _fit_cell(fit, reason, width, note=None) -> list:
    cell = [_fit_badge(fit, width)]
    for t in (reason, note):
        if t:
            cell += [Spacer(1, 1 * mm), _p(t, "cell_small")]
    return cell


# 재무 수치 점검: fit 이 저장돼 있으면 그대로, 없으면 result(일치/불일치/근거 누락)로 대신 계산
def _finance_section(result: ReportAiResult, finance_fit) -> list:
    by_label = {f.get("label"): f for f in (finance_fit or []) if isinstance(f, dict)}
    w = CONTENT_W
    cols = [w * 0.17, w * 0.17, w * 0.42, w * 0.24]
    rows, highlight = [], {}
    for i, c in enumerate(result.finance_checks):
        saved = by_label.get(c.label, {})
        fit = saved.get("fit") or RESULT_TO_FIT.get(c.result, "UNKNOWN")
        reason = saved.get("fit_reason") or {"일치": "계산 일치", "불일치": "계산 불일치", "근거 누락": "정보 누락"}.get(c.result)
        fix = saved.get("fix")
        middle = [_p(c.formula or "-", "cell")]
        if fix:
            if fit == "FIT":
                fix = "보완하면 좋은 점: " + fix
            middle += [Spacer(1, 1.5 * mm), _p(fix, "cell_fix")]
        rows.append([_p(c.label, "cell_bold"), _p(c.original or "-", "cell_right"), middle,
                     _fit_cell(fit, reason, cols[3] - 16)])
        if fit == "REVIEW":
            highlight[i] = "#FFF8F0"
    return _section("3. 재무 수치 점검") + [
        _p("기획서에 적힌 수치를 다시 계산하고, 계산에 필요한 내용이 기획서에 있는지 함께 확인한 결과입니다.", "small"),
        Spacer(1, 2 * mm),
        _table(["구분", "원문 수치", "검산 · 수정 방법", "판정"], rows, cols, highlight_rows=highlight, right_cols=(1,))]


def _get(d, *keys):
    for k in keys:
        if isinstance(d, dict) and d.get(k) not in (None, ""):
            return d[k]
    return None


# 상권 비교: area_comparison(저장된 값, camelCase 또는 snake_case dict)의 rows 를 표로
def _area_section(area_comparison, number: int) -> list:
    rows_in = (_get(area_comparison, "rows") or []) if isinstance(area_comparison, dict) else []
    if not rows_in:
        return []
    w = CONTENT_W
    cols = [w * 0.15, w * 0.2, w * 0.41, w * 0.24]
    rows, highlight = [], {}
    for i, r in enumerate(rows_in):
        fit = VERDICT_TO_FIT.get(_get(r, "verdict") or "") or AREA_RESULT_TO_FIT.get(_get(r, "result") or "", "UNKNOWN")
        missing = _get(r, "basisMissing", "basis_missing") or []
        note = "근거 보완" if (fit == "REVIEW" and missing) else None
        plan = [_p(_get(r, "planValue", "plan_value") or "기획서에 없음", "cell")]
        quote = _get(r, "planQuote", "plan_quote")
        if quote:
            plan += [Spacer(1, 1 * mm), _p(f"원문: {quote}", "cell_small")]
        fix = _get(r, "fix")
        if fix:
            if fit == "FIT":
                fix = "보완하면 좋은 점: " + fix
            plan += [Spacer(1, 1.5 * mm), _p(fix, "cell_fix")]
        rows.append([_p(_get(r, "label") or "-", "cell_bold"),
                     [_p(_get(r, "analysisValue", "analysis_value") or "-", "cell"),
                      *([_p(_get(r, "analysisNote", "analysis_note"), "cell_small")] if _get(r, "analysisNote", "analysis_note") else [])],
                     plan, _fit_cell(fit, None, cols[3] - 16, note)])
        if fit == "REVIEW":
            highlight[i] = "#FFF8F0"
    return _section(f"{number}. 상권 분석 비교") + [
        _p("연결한 상권 분석 값과 기획서 내용을 대조한 결과입니다.", "small"), Spacer(1, 2 * mm),
        _table(["항목", "상권 분석", "기획서 · 수정 방법", "판정"], rows, cols, highlight_rows=highlight)]


# 한계 안내 (고정 문구). 출처·기준 분기를 모르면 그 문장은 뺀다. 상권 수치가 없으면 상권 문장도 뺀다.
def _limits_text(has_area: bool, data_source, data_quarter) -> str:
    parts = []
    if has_area:
        if data_source and data_quarter:
            parts.append(f"이 보고서의 상권 수치는 {data_source}의 {data_quarter} 자료입니다.")
        parts.append("지역과 업종의 평균값이며 개별 점포의 실적을 뜻하지 않습니다.")
        parts.append("예측 매출은 모델의 추정치로 실제와 다를 수 있습니다.")
    parts.append("기획서에 없는 정보와 보유 데이터로 확인할 수 없는 항목은 '정보 누락'과 '검증 불가'로 표시했습니다.")
    return " ".join(parts)


# 모든 쪽: 위쪽 남색 띠, 아래쪽에 문서 이름과 "n / 전체"
class _NumberedCanvas(rl_canvas.Canvas):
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
        self.setFillColor(NAVY)
        self.rect(0, page_h - 4 * mm, page_w, 4 * mm, stroke=0, fill=1)
        self.setFillColor(MINT)
        self.rect(0, page_h - 4 * mm, 28 * mm, 4 * mm, stroke=0, fill=1)
        y = 10 * mm
        self.setStrokeColor(LINE)
        self.setLineWidth(0.5)
        self.line(PAGE_MARGIN, y + 4 * mm, page_w - PAGE_MARGIN, y + 4 * mm)
        self.setFont(FONT, 8)
        self.setFillColor(GRAY)
        self.drawString(PAGE_MARGIN, y, DOC_NAME)
        self.drawRightString(page_w - PAGE_MARGIN, y, f"{self._pageNumber} / {total}")


# Gemini 검토 결과 → 검토 보고서 PDF (bytes)
#  finance_fit      : 검토 때 저장한 재무 점검 적합성 목록 [{label, fit, fit_reason, fix}] (없으면 result 로 대신 계산)
#  area_comparison  : 저장된 상권 비교 dict (연결 안 했으면 None → 상권 비교 쪽은 그리지 않음)
#  data_source, data_quarter : 한계 안내에 쓸 상권 자료 출처·기준 분기 (모르면 None → 그 문장 생략)
def build_report_pdf(result: ReportAiResult, source_file_name: str, finance_fit=None, area_comparison=None,
                     data_source: str | None = None, data_quarter: str | None = None) -> bytes:
    llm = result.llm
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=A4,
        leftMargin=PAGE_MARGIN, rightMargin=PAGE_MARGIN, topMargin=16 * mm, bottomMargin=22 * mm,
        title=DOC_NAME,
    )
    grades = {g.item_key: g.grade for g in result.grades}
    created = datetime.now(KST).strftime("%Y.%m.%d")

    story = [
        _p("StartFit", "brand"),
        _p("기획서 AI 검토 보고서", "title"),
        _p(f"파일명: {source_file_name}  ·  검토일: {created}", "meta"),
        Spacer(1, 6 * mm),
    ]
    if llm.items:
        story += _summary_block(result)

    # 1. 개요
    story += _section("1. 개요") + _overview(llm)

    # 2. 항목별 평가
    if llm.items:
        rows = [[ITEM_LABELS.get(i.item_key, i.item_key),
                 _colored(grades.get(i.item_key, "-"), _grade_color(grades.get(i.item_key))),
                 f"{item_score(i.score)}점", i.evidence.judgment] for i in llm.items]
        story += _section("2. 항목별 평가") + [
            _table(["평가 항목", "등급", "점수", "평가 의견"], rows,
                   [CONTENT_W * 0.24, CONTENT_W * 0.12, CONTENT_W * 0.1, CONTENT_W * 0.54], right_cols=(2,)),
            Spacer(1, 4 * mm)]
        story += [_item_detail(i, grades.get(i.item_key)) for i in llm.items]

    number = 3
    if result.finance_checks:
        story += _finance_section(result, finance_fit)
        number += 1
    area = _area_section(area_comparison, number)
    if area:
        story += area
        number += 1

    if llm.suggestions:
        rows = [[_priority_badge(s.priority, CONTENT_W * 0.08), _ph(s.problem, "cell_bold"), _ph(s.action, "cell")]
                for s in llm.suggestions]
        story += _section(f"{number}. 개선 제안") + [
            _table(["우선순위", "문제", "개선 방법"], rows, [CONTENT_W * 0.14, CONTENT_W * 0.34, CONTENT_W * 0.52],
                   highlight_rows={i: ROW_HIGHLIGHT["높음"] for i, s in enumerate(llm.suggestions) if s.priority == "높음"})]
        number += 1

    if llm.final_opinion:
        story += _section(f"{number}. 최종 의견") + [_card([_ph(llm.final_opinion)])]

    # 맨 끝: 한계 안내 (고정 문구)
    limits = [_colored("한계 안내", "#13284A", "label"), Spacer(1, 1 * mm),
              _p("이 보고서는 기획서의 완성도를 점검한 참고 자료이며, 창업 성공이나 지원사업 선정 결과를 보장하지 않습니다.", "small"),
              Spacer(1, 1 * mm),
              _p(_limits_text(bool(area), data_source, data_quarter), "small")]
    story += [Spacer(1, 8 * mm), KeepTogether([_card(limits, bg=colors.white)])]

    doc.build(story, canvasmaker=_NumberedCanvas)
    return buffer.getvalue()
