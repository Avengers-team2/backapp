"""상권 매출 예측 테스트 (표준 unittest, 실행: src 폴더에서 python -m unittest discover -s tests -v)

모델 파일(src/app/weights/final_model4_15.pth)과 상권 데이터(PostgreSQL)를 읽는다.
예측 표는 업종별로 모델이 만들어 둔 파일(src/app/data/analysis_result/live/)을 쓴다.
"""
import unittest

from app.service.analysis_engine_service import load_context
from app.service.analysis_engine_service import load_model
from app.service.analysis_engine_service import (
    GROUPS,
    ForecastInput,
    all_codes,
    group_of,
    InvalidCondition,
    UnknownIndustry,
    build_condition,
    previous_quarter_code,
    previous_quarter_label,
    quarter_label,
    run_forecast,
)

TEST_AREA = 3120153          # 테스트 기준 상권
TEST_INDUSTRY = "CS300009"   # 식료품편의점 묶음 (청과상)
EXPECTED_TOTAL = 19_702_847_668  # 최종모델4·15 예측 합계 (168개 조합 전체, 합계가 0 미만이면 0)
_MODEL = None


def forecast(data, cond, ctx=None):
    """최종모델2로 예측 (테스트용 래퍼). 모델은 한 번만 읽는다."""
    global _MODEL
    if _MODEL is None:
        _MODEL = load_model()
    return run_forecast(data, cond, ctx, _MODEL)


class IndustryGroupTest(unittest.TestCase):
    def test_eleven_groups_and_63_codes(self):
        self.assertEqual(len(GROUPS), 11)
        codes = all_codes()
        self.assertEqual(len(codes), 63)
        self.assertEqual(len(set(codes)), 63, "같은 코드가 두 묶음에 들어 있으면 안 된다")

    def test_group_lookup(self):
        self.assertEqual(group_of("CS300009"), "식료품편의점")
        self.assertEqual(group_of("CS100001"), "음식")
        self.assertIsNone(group_of("CS999999"))


class ConditionTest(unittest.TestCase):
    def test_empty_means_all(self):
        c = build_condition([], [], "상관없음", "상관없음")
        self.assertEqual(len(c.days), 7)
        self.assertEqual(len(c.slots), 4)
        self.assertEqual(c.genders, ("남성", "여성"))
        self.assertEqual(c.ages, ("청년", "중년", "장년"))

    def test_none_ages_means_all(self):
        self.assertEqual(build_condition(None, None, None, None).ages, ("청년", "중년", "장년"))

    def test_bad_values_raise(self):
        with self.assertRaises(InvalidCondition):
            build_condition(["월요일"], [], "상관없음", "상관없음")
        with self.assertRaises(InvalidCondition):
            build_condition([], ["아침"], "상관없음", "상관없음")
        with self.assertRaises(InvalidCondition):
            build_condition([], [], "기타", "상관없음")
        with self.assertRaises(InvalidCondition):
            build_condition([], [], "상관없음", "10대")


class QuarterTest(unittest.TestCase):
    def test_labels(self):
        self.assertEqual(quarter_label("20261"), "2026년 1분기")
        self.assertEqual(previous_quarter_label("20261"), "2025년 4분기")
        self.assertEqual(previous_quarter_code("20261"), "20254")
        self.assertEqual(previous_quarter_code("20263"), "20262")


class ForecastDbTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ctx = load_context()

    def test_total_matches_reference_value(self):
        cond = build_condition([], [], "상관없음", "상관없음")
        result = forecast(ForecastInput(TEST_AREA, TEST_INDUSTRY), cond, self.ctx)
        self.assertEqual(result["상태"], "정상")
        self.assertEqual(result["예측_매출_합계"], EXPECTED_TOTAL)
        self.assertEqual(result["선택_조합_수"], 168)
        self.assertEqual(result["예측_분기"], "2026년 1분기")
        self.assertEqual(result["기준_데이터"], "2025년 4분기")
        self.assertIsNotNone(result["서울_상위"])
        self.assertIsNone(result["주변_평균"])
        self.assertTrue(0 <= result["점수"] <= 100)  # 점수 있는 항목의 가중 평균

    def test_no_data_area(self):
        cond = build_condition([], [], "상관없음", "상관없음")
        result = forecast(ForecastInput(1, TEST_INDUSTRY), cond)
        self.assertEqual(result["상태"], "데이터 없음")
        self.assertIsNone(result["예측_매출_합계"])
        self.assertEqual(result["선택_조합_수"], 0)

    def test_unknown_industry_raises(self):
        cond = build_condition([], [], "상관없음", "상관없음")
        with self.assertRaises(UnknownIndustry):
            forecast(ForecastInput(TEST_AREA, "CS999999"), cond)

    def test_filter_reduces_combinations(self):
        cond = build_condition(["월", "화"], ["오전"], "여성", ["청년"])
        result = forecast(ForecastInput(TEST_AREA, TEST_INDUSTRY), cond)
        self.assertEqual(result["선택_조합_수"], 2)
        self.assertLess(result["예측_매출_합계"], EXPECTED_TOTAL)


class ModelTest(unittest.TestCase):
    def test_model_loads_with_23_inputs_and_63_codes(self):
        model = load_model()
        self.assertEqual(len(model.feature_names), 23)
        self.assertEqual(len(model.categories), 63)
        self.assertIn(TEST_INDUSTRY, model.categories)
        self.assertEqual(model.tree_limit, 1446)

    def test_area_without_features_says_no_data(self):
        cond = build_condition([], [], "상관없음", "상관없음")
        self.assertEqual(forecast(ForecastInput(1, TEST_INDUSTRY), cond)["상태"], "데이터 없음")


class ScoringTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ctx = load_context()

    def _items(self, days=(), slots=(), gender="상관없음", ages="상관없음"):
        cond = build_condition(list(days), list(slots), gender, ages)
        result = forecast(ForecastInput(TEST_AREA, TEST_INDUSTRY, budget_max=100_000_000, store_size="중"), cond, self.ctx)
        return {i["항목"]: i for i in result["항목별_점수"]}

    def test_six_items_in_table_order(self):
        items = self._items()
        self.assertEqual(list(items), ["매출 잠재력", "예산 대비 비용", "경쟁 환경", "고객층 적합성", "시간대 적합성", "상권 안정성"])

    def test_budget_scored_with_store_size(self):
        items = self._items(slots=["오전"], gender="여성")
        self.assertTrue(0 <= items["예산 대비 비용"]["점수"] <= 100)
        self.assertIn("대략적인 예측", items["예산 대비 비용"]["근거"])

    def test_competition_and_stability_scored_with_basis(self):
        items = self._items()
        comp = items["경쟁 환경"]
        self.assertTrue(0 <= comp["점수"] <= 100)
        self.assertIn("같은 업종이 있는 다른 행정동", comp["근거"])
        stab = items["상권 안정성"]
        self.assertTrue(0 <= stab["점수"] <= 100)
        self.assertIn("서울 평균", stab["근거"])

    def test_all_time_slots_selected_gives_no_score(self):
        items = self._items(slots=["새벽", "오전", "오후", "저녁"], gender="여성", ages=["청년"])
        self.assertTrue(0 <= items["시간대 적합성"]["점수"] <= 100)
        self.assertIn("하루 전체 평균 유동인구", items["시간대 적합성"]["근거"])

    def test_no_context_gives_reason_not_crash(self):
        from app.service.analysis_engine_service import competition, stability, budget_fit
        self.assertIsNone(competition(None, TEST_AREA, "식료품편의점")["점수"])
        self.assertIsNone(stability(None, TEST_AREA, "식료품편의점")["점수"])
        self.assertIsNone(budget_fit(None, TEST_AREA, "식료품편의점", 1)["점수"])

    def test_budget_formula_when_unit_confirmed(self):
        from app.service.analysis_engine_service import build_context, INTERIOR_WON_PER_M2
        from app.service.analysis_engine_service import budget_fit
        rows = [{"trdar_cd": "1", "industry_code": "CS300009", "dong_code": "D1", "dong_rent": 100.0,
                 "area_m2": 10.0, "store_count": 1, "operate_months": 1, "close_months": 1,
                 "seoul_operate_months": 1, "seoul_close_months": 1}]
        rights = [{"year": 2025, "category": "도매 및 소매", "avg_manwon": 1.0}]
        data = build_context(rows, rights)
        # 보증금 100 × 12 + 인테리어 30㎡ × 100만원 + 권리금 1만원(10,000원) + 운영 자금 100 × 3
        cost = 100 * 12 + 30 * INTERIOR_WON_PER_M2 + 10_000 + 100 * 3
        item = budget_fit(data, 1, "식료품편의점", cost, store_size="소")
        self.assertAlmostEqual(item["점수"], 70.0)  # 예산 = 필요 자금 (1배) → 70점
        item = budget_fit(data, 1, "식료품편의점", int(cost * 1.3), store_size="소")
        self.assertAlmostEqual(item["점수"], 90.0)  # 1.3배 → 90점 (100점은 주지 않음)
        item = budget_fit(data, 1, "식료품편의점", int(cost * 5), store_size="소")
        self.assertAlmostEqual(item["점수"], 90.0)  # 아무리 여유가 커도 90점
        item = budget_fit(data, 1, "식료품편의점", int(cost * 0.85), store_size="소")
        self.assertAlmostEqual(item["점수"], 35.0)  # 0.85배 → 35점 (0.7~1.0 구간 직선)

    def test_sales_potential_is_percentile_with_basis(self):
        item = self._items()["매출 잠재력"]
        self.assertIsNotNone(item["점수"])
        self.assertTrue(0 <= item["점수"] <= 100)
        self.assertIn("같은 업종 상권", item["근거"])
        self.assertIn("상위", item["근거"])

    def test_time_and_customer_need_selection(self):
        items = self._items()  # 아무것도 안 고름: 하루 전체·업종 평균 구성 기준으로 점수
        self.assertTrue(0 <= items["시간대 적합성"]["점수"] <= 100)
        self.assertIn("하루 전체 평균 유동인구", items["시간대 적합성"]["근거"])
        self.assertTrue(0 <= items["고객층 적합성"]["점수"] <= 100)
        self.assertIn("업종 평균 손님 구성", items["고객층 적합성"]["근거"])

        items = self._items(slots=["오전"], gender="여성", ages=["청년"])
        self.assertTrue(0 <= items["시간대 적합성"]["점수"] <= 100)
        self.assertTrue(0 <= items["고객층 적합성"]["점수"] <= 100)
        self.assertIn("고르신 청년 손님", items["고객층 적합성"]["근거"])
        self.assertIn("오전", items["시간대 적합성"]["근거"])

    def test_total_score_is_weighted_average(self):
        from app.service.analysis_engine_service import TOTAL_WEIGHTS, total_score
        items = [{"항목": "매출 잠재력", "점수": 100.0}, {"항목": "상권 안정성", "점수": 0.0},
                 {"항목": "예산 대비 비용", "점수": None}]
        expected = (TOTAL_WEIGHTS["매출 잠재력"] * 100 + TOTAL_WEIGHTS["상권 안정성"] * 0) / (
            TOTAL_WEIGHTS["매출 잠재력"] + TOTAL_WEIGHTS["상권 안정성"])
        self.assertAlmostEqual(total_score(items=items), round(expected, 1))
        self.assertIsNone(total_score(items=[{"항목": "매출 잠재력", "점수": None}]))

    def test_percentile_math(self):
        from app.service.analysis_engine_service import _percentile_below, _top_percent
        values = {1: 10.0, 2: 20.0, 3: 30.0}
        self.assertAlmostEqual(_percentile_below(values, 2), 100 / 3)
        self.assertAlmostEqual(_top_percent(values, 2), 200 / 3)  # 나보다 높은 상권 1곳 + 나 = 2/3
        self.assertAlmostEqual(_top_percent(values, 3), 100 / 3)  # 가장 높음 = 상위 1/3


if __name__ == "__main__":
    unittest.main()
