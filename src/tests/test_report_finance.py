"""재무 검산 테스트 (1단계). 문래로스터스 사업계획서 fixture 가 없어서, 같은 수치(창업 비용 7항목 = 6,500만 원 등)를
DOCX 표를 읽은 글(행마다 빈 줄)과 같은 모양으로 만들어 쓴다. 실제 fixture 가 생기면 FIXTURE_ROWS 대신 파일을 읽게 바꾼다."""
import unittest

from app.schema.report_ai_schema import CostItem, FinanceRaw
from app.util.report_finance_extract_util import extract_finance, sanitize_finance
from app.util.report_finance_util import build_finance_checks
from app.util.report_paragraph_util import split_finance_paragraphs, split_report_paragraphs
from tests.fixture_util import load_fixture_text

FIXTURE_ROWS = [
    "5. 재무 계획",
    "5-1. 창업 비용",
    "항목 금액 비고",
    "보증금 및 임대차 계약금 2,000만 원 상가 보증금",
    "권리금 500만 원",
    "인테리어 공사 비용 1,500만 원 바닥·조명 포함",
    "주방 설비 및 집기 구입 1,600만 원 로스터기 포함",
    "간판 200만 원",
    "초기 원두 재고 100만 원",
    "운전 자금 600만 원",
    "합계 6,500만 원",
    "5-2. 자금 조달",
    "자기 자본 4,000만 원",
    "정책 자금 대출 3,000만 원",
    "합계 7,000만 원",
    "5-3. 월 운영 비용",
    "항목 금액 구분",
    "임대료 고정 280만 원",
    "재료비 변동 910만 원",
    "인건비 고정 400만 원",
    "공과금 고정 100만 원",
    "마케팅 고정 50만 원",
    "기타 고정 69만 원",
    "월 운영 비용 합계 1,809만 원",
    "5-4. 매출과 수익",
    "객단가 13,000원 × 하루 80명 × 25일 = 월 예상 매출 2,600만 원입니다.",
    "재료비는 매출의 35%입니다.",
    "월 예상 순이익은 791만 원입니다.",
    "투자금 회수 기간은 약 8.2개월입니다.",
    "손익분기 매출은 약 1,383만 원입니다.",
]


def _finance(rows):
    paras = split_finance_paragraphs("\n\n".join(rows))
    return extract_finance([(section, para) for _, section, para in paras])



class ReportFinanceTests(unittest.TestCase):
    def test_short_table_rows_are_not_dropped(self):
        # 분류 모델용 문단 분리는 20자 미만 행을 버리지만, 재무용 분리는 금액이 있는 짧은 행을 살린다
        text = "\n\n".join(FIXTURE_ROWS)
        assert not any("권리금 500만 원" in p for _, _, p in split_report_paragraphs(text))
        assert any("권리금 500만 원" in p for _, _, p in split_finance_paragraphs(text))


    def test_startup_total_sums_all_seven_items(self):
        f = _finance(FIXTURE_ROWS)
        assert [i.amount // 10_000 for i in f.startup_costs] == [2000, 500, 1500, 1600, 200, 100, 600]
        assert f.startup_cost_total == 65_000_000
        assert f.startup_row_count == 7
        check = build_finance_checks(f)[0]
        assert check.result == "일치"
        assert check.formula.startswith("7개 항목 합산: 2,000만 원 + 500만 원")
        assert check.formula.endswith("= 6,500만 원")


    def test_all_seven_checks_match(self):
        checks = build_finance_checks(_finance(FIXTURE_ROWS))
        assert [(c.label, c.result) for c in checks] == [
            ("창업 비용 합계", "일치"), ("자금 조달", "일치"), ("예상 매출", "일치"), ("운영 비용", "일치"),
            ("월 순이익", "일치"), ("투자금 회수 기간", "일치"), ("손익분기점", "일치")]


    def test_row_count_mismatch_is_not_a_mismatch(self):
        # 표는 7행인데 3개만 읽은 경우 → "불일치"가 아니라 "검산 불가" (감점·개선 제안 대상 아님)
        f = FinanceRaw(startup_costs=[CostItem(name="a", amount=20_000_000), CostItem(name="b", amount=15_000_000),
                                      CostItem(name="c", amount=16_000_000)],
                       startup_cost_total=65_000_000, startup_row_count=7)
        check = build_finance_checks(f)[0]
        assert check.result == "검산 불가"
        assert "표 7행 중 3개" in check.formula


    def test_real_mismatch_is_still_detected(self):
        f = FinanceRaw(startup_costs=[CostItem(name="a", amount=20_000_000), CostItem(name="b", amount=15_000_000)],
                       startup_cost_total=65_000_000, startup_row_count=2)
        assert build_finance_checks(f)[0].result == "불일치"


    def test_payback_uses_written_and_calculated_basis(self):
        f = _finance(FIXTURE_ROWS)
        payback = build_finance_checks(f)[5]
        assert payback.result == "일치"
        assert "6,500만 원 ÷ 791만 원 = 약 8.2개월" in payback.formula
        f.payback_months = 12.0   # 두 기준 모두 8.2개월이므로 불일치
        assert build_finance_checks(f)[5].result == "불일치"
        # 기재 순이익이 틀리면(검산값 기준은 맞아도) 일치가 아니다
        f2 = _finance(FIXTURE_ROWS)
        f2.monthly_profit = 650 * 10_000
        assert build_finance_checks(f2)[5].result == "불일치"


    def test_operating_days_not_truncated(self):
        f = _finance(FIXTURE_ROWS)
        assert f.operating_days == 25
        f2 = _finance(FIXTURE_ROWS[:3] + ["창업 예정일은 2027년 3월 2일입니다.", "객단가 13,000원 × 하루 80명 × 25일 = 월 예상 매출 2,600만 원입니다."])
        assert f2.operating_days == 25

    def test_real_fixture_all_seven_checks_match(self):
        text = load_fixture_text()
        if text is None:
            self.skipTest("docs/fixtures/문래로스터스 사업계획서.docx 없음")
        finance = extract_finance([(s, p) for _, s, p in split_finance_paragraphs(text)])
        checks = build_finance_checks(finance)
        self.assertEqual([c.result for c in checks], ["일치"] * 7, [(c.label, c.formula) for c in checks])
        self.assertEqual(finance.startup_cost_total, 65_000_000)
        self.assertEqual(len(finance.startup_costs), 7)

    def test_gemini_style_finance_gives_same_checks(self):
        """Gemini 경로: Gemini 가 FinanceRaw 로 돌려준 값(합계 행이 항목에 섞이고 startup_row_count 는 없음)도 sanitize_finance 를 거치면
        규칙 추출과 같은 7행 '일치'가 나와야 한다. (Gemini 호출 자체는 이 환경에서 확인할 수 없어, 응답 모양을 흉내 낸 입력으로 확인한다.)"""
        man = 10_000
        finance = FinanceRaw(
            startup_costs=[CostItem(name=n, amount=a * man) for n, a in
                           [("상가 보증금", 2000), ("권리금", 500), ("인테리어 · 철제 가구", 1500), ("설비", 1600),
                            ("초도 재료 · 소모품", 200), ("오픈 마케팅", 100), ("운전자금 (예비)", 600), ("합계", 6500)]],
            startup_cost_total=6500 * man,
            funding=[CostItem(name="자기자본", amount=3500 * man), CostItem(name="소상공인 정책자금 대출", amount=3000 * man)],
            unit_price=7000, daily_customers=140, operating_days=25, monthly_sales=2450 * man,
            monthly_costs=[CostItem(name=n, amount=a * man) for n, a in
                           [("재료비", 735), ("임대료", 230), ("인건비", 450), ("공과금", 70), ("컵 · 포장재 · 소모품", 40),
                            ("마케팅", 40), ("대출 원리금 상환", 54), ("기타", 40)]],
            monthly_cost_total=1659 * man, monthly_profit=791 * man, payback_months=8.2, break_even_sales=1320 * man, material_ratio=30.0)
        checks = build_finance_checks(sanitize_finance(finance, "객단가 7,000원 × 하루 평균 고객 140명 × 월 25일 = 2,450만 원"))
        self.assertEqual([c.result for c in checks], ["일치"] * 7, [(c.label, c.formula) for c in checks])
        self.assertTrue(checks[0].formula.startswith("7개 항목 합산"))


if __name__ == "__main__":
    unittest.main()
