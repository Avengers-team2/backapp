"""상권 계산 함수 테스트 (T5). 실행: src 폴더에서 python -m unittest tests.test_report_area_metrics"""
import unittest
from types import SimpleNamespace

from app.util.report_area_metrics_util import (
    age_overlap, avg_monthly_sales_per_store, expand_ages, grade_age_overlap, grade_sales_multiple,
    normalize_shares, rate, recalc, sales_multiple, time_bands, top_keys,
)
from app.util.report_area_source_util import load_area_stat


class MetricsTests(unittest.TestCase):
    def test_avg_monthly_sales_per_store_is_quarter_over_3_over_stores(self):
        self.assertAlmostEqual(avg_monthly_sales_per_store(1_193_038_262, 62), 6_414_184.2, 1)   # 641만 원
        self.assertIsNone(avg_monthly_sales_per_store(1_193_038_262, 0))   # 점포 0 → 매출 비교 생략
        self.assertIsNone(avg_monthly_sales_per_store(1_193_038_262, None))
        self.assertIsNone(avg_monthly_sales_per_store(None, 62))

    def test_sales_multiple_and_grade(self):
        m = sales_multiple(24_500_000, 6_414_184.2)
        self.assertEqual(round(m, 1), 3.8)
        self.assertEqual(grade_sales_multiple(m), "최우선")
        self.assertEqual(grade_sales_multiple(1.2), "적합")      # ≤1.2 적합
        self.assertEqual(grade_sales_multiple(1.21), "보완")
        self.assertEqual(grade_sales_multiple(1.5), "검토 필요")  # ≥1.5 검토 필요
        self.assertEqual(grade_sales_multiple(1.99), "검토 필요")
        self.assertEqual(grade_sales_multiple(2.0), "최우선")     # ≥2.0 최우선
        self.assertEqual(grade_sales_multiple(0.5), "적합")      # 보수적으로 잡은 것은 적합
        self.assertIsNone(sales_multiple(24_500_000, 0))

    def test_rates(self):
        self.assertAlmostEqual(rate(1, 62), 1 / 62)
        self.assertEqual(rate(0, 62), 0)
        self.assertIsNone(rate(1, 0))

    def test_recalc_negative_profit_is_not_recoverable(self):
        r = recalc(6_414_184.2, 24_500_000, 7_350_000, 9_240_000, 65_000_000)
        self.assertAlmostEqual(r["variable_cost_ratio"], 0.3)
        self.assertAlmostEqual(r["profit"], 6_414_184.2 * 0.7 - 9_240_000, 1)   # −475만 원
        self.assertLess(r["profit"], 0)
        self.assertIsNone(r["payback_months"])
        self.assertFalse(r["payback_possible"])
        self.assertAlmostEqual(r["break_even_sales"], 13_200_000, 0)             # 기획서 손익분기 1,320만 원과 일치
        self.assertAlmostEqual(r["break_even_gap"], 6_414_184.2 / 13_200_000, 4)  # 1 미만 → 손익분기 미달

    def test_recalc_positive_profit_gives_payback(self):
        r = recalc(20_000_000, 24_500_000, 7_350_000, 9_240_000, 65_000_000)
        profit = 20_000_000 * 0.7 - 9_240_000
        self.assertAlmostEqual(r["profit"], profit)
        self.assertAlmostEqual(r["payback_months"], 65_000_000 / profit)
        self.assertGreater(r["break_even_gap"], 1)

    def test_recalc_zero_profit_is_not_recoverable(self):
        r = recalc(9_240_000 / 0.7, 24_500_000, 7_350_000, 9_240_000, 65_000_000)
        self.assertIsNone(r["payback_months"])

    def test_recalc_missing_inputs(self):
        self.assertIsNone(recalc(None, 24_500_000, 7_350_000, 9_240_000, 65_000_000))
        self.assertIsNone(recalc(6_000_000, 24_500_000, 30_000_000, 9_240_000, 65_000_000))   # 변동비율 ≥ 100%

    def test_expand_ages(self):
        self.assertEqual(expand_ages("직장인 (30~50대)"), [30, 40, 50])
        self.assertEqual(expand_ages("방문객 (10~30대)"), [10, 20, 30])
        self.assertEqual(expand_ages("20대와 40대"), [20, 40])
        self.assertEqual(expand_ages("주민 산책"), [])

    def test_time_keywords(self):
        self.assertEqual(time_bands("평일 점심 후 · 오후 커피"), ["14~17"])
        self.assertEqual(time_bands("점심 시간 직장인"), ["11~14"])
        self.assertEqual(time_bands("저녁 · 주말 방문"), ["17~21"])
        self.assertEqual(time_bands("출근길"), ["06~11"])
        self.assertEqual(time_bands("평일 오전~오후 반복 방문"), ["06~11", "14~17"])
        self.assertEqual(time_bands("원두 구매"), [])

    def test_age_overlap(self):
        # 직장인 30~50대 40%, 방문객 10~30대 35%, 상권 상위 20·30대 → (40×1/3 + 35×2/3) ÷ 75
        o, total = age_overlap([([30, 40, 50], 40), ([10, 20, 30], 35), ([], 15)], [20, 30])
        self.assertAlmostEqual(total, 75)
        self.assertAlmostEqual(o, (40 / 3 + 35 * 2 / 3) / 75)
        self.assertEqual(grade_age_overlap(o), "보완")
        self.assertEqual(grade_age_overlap(0.5), "적합")
        self.assertEqual(grade_age_overlap(0.29), "검토 필요")
        self.assertIsNone(age_overlap([([], 50)], [20, 30]))

    def test_normalize_shares(self):
        full = normalize_shares({"a": 60, "b": 40}, 100, "요일")
        self.assertEqual(full[0], {"a": 0.6, "b": 0.4})
        self.assertIsNone(full[2])
        # 연령 미상 약 6% → 분류된 합계 기준 정규화 + 안내
        shares, unknown, note = normalize_shares({"20": 419.8, "30": 372.5, "40": 148.5, "50": 120.3, "60": 48.7, "10": 9.1}, 1193.0, "연령")
        self.assertAlmostEqual(sum(shares.values()), 1.0)
        self.assertAlmostEqual(unknown, 1 - 1118.9 / 1193.0, 3)
        self.assertIn("미상", note)
        self.assertEqual(top_keys(shares), ["20", "30"])
        self.assertIsNone(normalize_shares({"a": 50}, 100, "x"))          # 미분류 50% > 10% → 생략
        self.assertIsNone(normalize_shares({"a": 120}, 100, "x"))         # 합이 상한(1.02) 초과 → 생략
        self.assertIsNone(normalize_shares({}, 100, "x"))


class SourceTests(unittest.TestCase):
    def _analysis(self, **kw):
        detail = {"store_count": 62, "sales_by_weekday": {"월": 100.0, "화": 200.0}, "open_close_trend": [{"quarter": "20254", "open": 1, "close": 0}]}
        detail.update(kw.pop("detail", {}))
        return SimpleNamespace(analysis_data_quarter="20254", analysis_predict_quarter="20261", analysis_result_detail=detail, **kw)

    def test_loads_required_and_optional(self):
        stat, why = load_area_stat(self._analysis(), "문래예술촌", "커피-음료")
        self.assertIsNone(why)
        self.assertEqual(stat.quarter_sales_total, 300.0)
        self.assertEqual((stat.open_count, stat.close_count), (1, 0))
        self.assertEqual(stat.sales_by_age, {})   # 선택 필드 없음 → 빈 값 (행 생략)

    def test_missing_required_falls_back(self):
        for kw, word in ((dict(detail={"store_count": None}), "점포 수"), (dict(detail={"sales_by_weekday": {}}), "분기 매출 합계")):
            stat, why = load_area_stat(self._analysis(**kw), "a", "b")
            self.assertIsNone(stat)
            self.assertIn(word, why)
        stat, why = load_area_stat(self._analysis(), None, "b")
        self.assertIn("상권명", why)
        a = self._analysis()
        a.analysis_predict_quarter = None
        self.assertIn("예측 분기", load_area_stat(a, "a", "b")[1])


if __name__ == "__main__":
    unittest.main()
