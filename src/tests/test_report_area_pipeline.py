"""상권 연결 보고서 검증 (T2·T3·T4). 실제 fixture(문래로스터스)와 CSV 상권 데이터(문래예술촌 · 커피-음료)를 쓴다.
실행: src 폴더에서 python -m unittest tests.test_report_area_pipeline"""
import unittest

from tests.area_e2e_util import distort, real_detail, remove_optional, run
from tests.fixture_util import load_fixture_text

NEED = "docs/fixtures/문래로스터스 사업계획서.docx 없음"


def detail_rows(out):
    return [r for r in out["area"]["rows"] if r["group"] == "detail"]   # 지역·업종(required) 행은 제외


def rows_by_key(out):
    return {r["key"]: r for r in detail_rows(out)}


class AreaPipelineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.have = load_fixture_text() is not None
        if cls.have:
            cls.t2 = run(pdf=True)
            cls.t3 = run(distort(real_detail()), pdf=True)
            cls.t4 = run(remove_optional(real_detail()))

    def setUp(self):
        if not self.have:
            self.skipTest(NEED)

    # T2: 실제 상권 데이터 → B 양식 값
    def test_t2_rows_have_formula_basis_and_no_unknown(self):
        rows = detail_rows(self.t2)
        self.assertEqual({r["key"] for r in rows}, {"avgMonthlySales", "mainAge", "peakTime", "topWeekday", "sameStoreCount"})
        for r in rows:
            self.assertTrue(r["formula"], r["key"])                       # 모든 행에 수식·입력값
            self.assertIn(r["basis"] or "", ("매출 기준", "유동인구 기준", ""))
            self.assertNotEqual(r["verdict"], "MISSING_IN_PLAN", r["key"])  # 확인 불가 행 없음
            self.assertNotEqual(r["verdict"], "NO_DATA", r["key"])

    def test_t2_values_match_hand_calculation(self):
        rows = rows_by_key(self.t2)
        self.assertEqual(rows["avgMonthlySales"]["analysisValue"], "641만 원")             # 1,193,038,262 ÷ 3 ÷ 62
        self.assertEqual(rows["avgMonthlySales"]["gapText"], "3.8배 (+282%)")
        self.assertEqual(rows["avgMonthlySales"]["grade"], "최우선")
        self.assertEqual(rows["mainAge"]["gapText"], "겹침 49%")                           # (40×1/3 + 35×2/3) ÷ 75
        self.assertEqual(rows["peakTime"]["grade"], "적합")
        self.assertEqual(rows["topWeekday"]["grade"], "적합")
        self.assertEqual(rows["sameStoreCount"]["gapText"], "인용값 일치")
        recalc = self.t2["area"]["recalc"]
        self.assertEqual(recalc["profitText"], "-475만 원")                                # 641.4×0.7−924
        self.assertEqual(recalc["paybackText"], "회수 불가")
        self.assertIn("일치", recalc["breakEvenFormula"])                                  # 기획서 손익분기 1,320만 원과 일치
        self.assertEqual(self.t2["area"]["fit"]["score"], 52)

    def test_t2_age_uses_sales_basis_and_notes_unknown(self):
        age = rows_by_key(self.t2)["mainAge"]
        self.assertEqual(age["basis"], "매출 기준")
        self.assertIn("연령 미상", age["analysisNote"])

    def test_t2_quarters_are_labelled(self):
        self.assertEqual(self.t2["area"]["baseQuarterLabel"], "2025년 4분기")
        self.assertEqual(self.t2["area"]["forecastQuarterLabel"], "2026년 1분기")
        for text in (self.t2["opinion"], str(detail_rows(self.t2))):
            self.assertNotRegex(text, r"\b2025[1-4]\b|\b2026[1-4]\b")

    def test_t2_score_adjustment_keeps_completeness_score(self):
        adj = self.t2["adjustment"]
        by_key = {i["item_key"]: i for i in adj["items"]}
        self.assertEqual(self.t2["result"].total_score, self.t2["base_total"])   # 완성도 점수는 그대로
        self.assertEqual(by_key["business_model_profit"]["deduction_steps"], 2)   # 최우선 → −2단계
        self.assertEqual(by_key["market_customer"]["deduction_steps"], 0)         # 연령 보완·피크 적합 → 감점 없음
        gaps = " ".join(next(i for i in self.t2["result"].llm.items if i.item_key == "business_model_profit").gaps)
        self.assertIn("[상권]", gaps)

    def test_t2_finance_has_no_false_positive_in_focus(self):
        self.assertTrue(all(c.result == "일치" for c in self.t2["result"].finance_checks))
        self.assertFalse([s for s in self.t2["result"].llm.suggestions if "수치 오류" in s.problem])

    def test_t2_suggestion_and_opinion_start_from_area_gap(self):
        first = self.t2["result"].llm.suggestions[0]
        self.assertTrue(first.problem.startswith("[상권]"))
        self.assertEqual(first.priority, "높음")
        self.assertIn("재산정", first.action)
        self.assertIn("회수 불가", first.action)
        self.assertTrue(self.t2["opinion"].startswith("상권 기준으로 보면 상권 적합도는 52점이에요."))
        self.assertIn("641만 원", self.t2["opinion"])

    # T3: 왜곡 → 적합도 하락
    def test_t3_distortion_lowers_fit_and_surfaces_area_first(self):
        rows = rows_by_key(self.t3)
        self.assertEqual(rows["topWeekday"]["grade"], "검토 필요")                  # 매출 1위 요일이 휴무일(월요일)
        self.assertEqual(rows["peakTime"]["grade"], "보완")                         # 피크 06~11시, 기획서 고객은 14~17시
        self.assertLess(self.t3["area"]["fit"]["score"], self.t2["area"]["fit"]["score"])
        self.assertTrue(self.t3["result"].llm.suggestions[0].problem.startswith("[상권]"))
        self.assertTrue(self.t3["opinion"].startswith("상권 기준으로 보면"))
        self.assertIn("쉬는 요일", self.t3["opinion"])
        self.assertTrue(self.t3["pdf"].startswith(b"%PDF"))

    def test_t3_operation_item_is_deducted_for_closed_top_day(self):
        by_key = {i["item_key"]: i for i in self.t3["adjustment"]["items"]}
        self.assertEqual(by_key["operation_plan"]["deduction_steps"], 1)
        self.assertEqual(by_key["market_customer"]["deduction_steps"], 1)

    # T4: 선택 필드 제거 → 그 행만 생략
    def test_t4_missing_optional_rows_are_omitted(self):
        keys = {r["key"] for r in detail_rows(self.t4)}
        self.assertNotIn("mainAge", keys)
        self.assertNotIn("topWeekday", keys)
        self.assertTrue({"avgMonthlySales", "peakTime", "sameStoreCount"} <= keys)
        self.assertEqual(detail_rows(self.t4)[0]["analysisValue"], "641만 원")
        self.assertIsNotNone(self.t4["area"]["fit"])

    def test_required_field_missing_falls_back_to_plain_report(self):
        d = real_detail()
        d["store_count"] = 0   # 점포 0 → 매출 비교 행 생략 (필수 필드는 있으므로 B 는 만들되 매출 행만 빠진다)
        out = run(d)
        self.assertNotIn("avgMonthlySales", {r["key"] for r in out["area"]["rows"]})
        d2 = real_detail()
        d2["sales_by_weekday"], d2["sales_by_hour"] = {}, {}
        out2 = run(d2)
        self.assertIsNone(out2["area"])                  # 분기 매출 합계 없음 → A 양식 폴백
        self.assertIn("분기 매출 합계", out2["built"]["reason"])


if __name__ == "__main__":
    unittest.main()
