"""상권 매출 예측 테스트 (표준 unittest, 실행: src 폴더에서 python -m unittest discover -s tests -v)

실제 예측표 DB(src/app/data/analysis_result/prediction_combo.db)와 모델 파일(src/app/weights/final_model_07c.json)을 읽는다.
DB 값은 바꾸지 않는다 (읽기 전용).
"""
import unittest

from app.forecast import industry_group
from app.forecast.model import load_booster
from app.forecast.repository import SqlitePredictionRepository
from app.forecast.service import (
    ForecastInput,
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
EXPECTED_TOTAL = 992_066_780_496  # 약 9,920억 원 (지시문 기준값, 예측_매출_보정 합계)


class IndustryGroupTest(unittest.TestCase):
    def test_eleven_groups_and_63_codes(self):
        self.assertEqual(len(industry_group.GROUPS), 11)
        codes = industry_group.all_codes()
        self.assertEqual(len(codes), 63)
        self.assertEqual(len(set(codes)), 63, "같은 코드가 두 묶음에 들어 있으면 안 된다")

    def test_group_lookup(self):
        self.assertEqual(industry_group.group_of("CS300009"), "식료품편의점")
        self.assertEqual(industry_group.group_of("CS100001"), "음식")
        self.assertIsNone(industry_group.group_of("CS999999"))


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
        cls.repo = SqlitePredictionRepository()

    def test_total_matches_reference_value(self):
        cond = build_condition([], [], "상관없음", "상관없음")
        result = run_forecast(self.repo, ForecastInput(TEST_AREA, TEST_INDUSTRY), cond)
        self.assertEqual(result["상태"], "정상")
        self.assertEqual(result["예측_매출_합계"], EXPECTED_TOTAL)
        self.assertEqual(result["선택_조합_수"], 168)
        self.assertEqual(result["예측_분기"], "2026년 1분기")
        self.assertEqual(result["기준_데이터"], "2025년 4분기")
        self.assertIsNotNone(result["주변_평균"])
        self.assertTrue(0 <= result["점수"] <= 100)  # 점수 있는 항목의 가중 평균

    def test_no_data_area(self):
        cond = build_condition([], [], "상관없음", "상관없음")
        result = run_forecast(self.repo, ForecastInput(1, TEST_INDUSTRY), cond)
        self.assertEqual(result["상태"], "데이터 없음")
        self.assertIsNone(result["예측_매출_합계"])
        self.assertEqual(result["선택_조합_수"], 0)

    def test_unknown_industry_raises(self):
        cond = build_condition([], [], "상관없음", "상관없음")
        with self.assertRaises(UnknownIndustry):
            run_forecast(self.repo, ForecastInput(TEST_AREA, "CS999999"), cond)

    def test_filter_reduces_combinations(self):
        cond = build_condition(["월", "화"], ["오전"], "여성", ["청년"])
        result = run_forecast(self.repo, ForecastInput(TEST_AREA, TEST_INDUSTRY), cond)
        self.assertEqual(result["선택_조합_수"], 2)
        self.assertLess(result["예측_매출_합계"], EXPECTED_TOTAL)


class ModelTest(unittest.TestCase):
    def test_booster_loads_with_23_features(self):
        booster = load_booster()
        self.assertEqual(booster.num_features(), 23)

    def test_model_prediction_matches_prediction_table(self):
        """노량진역(3120153) 식료품편의점 묶음. 묶음 단위 합계 특성 + 2,649개 나무 = 예측표 값"""
        from app.forecast.model import predict_sales
        booster = load_booster()
        base = {"묶음_번호": 6, "총_유동인구": 1741658, "점포_수": 926,
                "개업률": 3 / 926, "폐업률": 9 / 926, "임대료": 125916, "상권_면적": 443826}
        cases = [("월", "새벽", "남성", "청년", 66749732), ("토", "오후", "남성", "중년", 27120066560)]
        for day, slot, gen, age, expected in cases:
            x = {c: 0.0 for c in booster.feature_names}
            x.update(base)
            x[f"요일_{day}"] = x[f"시간대_{slot}"] = x[f"성별_{gen}"] = x[f"연령대_{age}"] = 1.0
            self.assertEqual(round(predict_sales(booster, x)), expected)


class LiveModelTest(unittest.TestCase):
    """모델로 직접 계산한 합계가 예측표 합계와 같아야 한다 (음수 0 보정 포함)."""

    def test_live_model_total_equals_prediction_table(self):
        from app.forecast.context import load_model_features
        repo = SqlitePredictionRepository()
        model = (load_booster(), load_model_features())
        cond = build_condition([], [], "상관없음", "상관없음")
        live = run_forecast(repo, ForecastInput(TEST_AREA, TEST_INDUSTRY), cond, None, model)
        self.assertEqual(live["상태"], "정상")
        self.assertEqual(live["예측_매출_합계"], EXPECTED_TOTAL)
        self.assertEqual(live["선택_조합_수"], 168)

    def test_area_without_features_says_no_data(self):
        from app.forecast.context import load_model_features
        repo = SqlitePredictionRepository()
        model = (load_booster(), load_model_features())
        cond = build_condition([], [], "상관없음", "상관없음")
        self.assertEqual(run_forecast(repo, ForecastInput(1, TEST_INDUSTRY), cond, None, model)["상태"], "데이터 없음")


class ScoringTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repo = SqlitePredictionRepository()

    def _items(self, days=(), slots=(), gender="상관없음", ages="상관없음"):
        cond = build_condition(list(days), list(slots), gender, ages)
        from app.forecast.context import load_context
        result = run_forecast(self.repo, ForecastInput(TEST_AREA, TEST_INDUSTRY, budget_max=100_000_000, store_size="중"), cond, load_context())
        return {i["항목"]: i for i in result["항목별_점수"]}

    def test_six_items_in_table_order(self):
        items = self._items()
        self.assertEqual(list(items), ["매출 잠재력", "예산 대비 비용", "경쟁 환경", "고객층 적합성", "시간대 적합성", "상권 안정성"])

    def test_budget_scored_with_store_size(self):
        items = self._items(slots=["오전"], gender="여성")
        self.assertTrue(0 <= items["예산 대비 비용"]["점수"] <= 100)
        self.assertIn("중규모 53㎡", items["예산 대비 비용"]["근거"])

    def test_competition_and_stability_scored_with_basis(self):
        items = self._items()
        comp = items["경쟁 환경"]
        self.assertTrue(0 <= comp["점수"] <= 100)
        self.assertIn("같은 업종 행정동", comp["근거"])
        stab = items["상권 안정성"]
        self.assertTrue(0 <= stab["점수"] <= 100)
        self.assertIn("서울 평균", stab["근거"])

    def test_all_time_slots_selected_gives_no_score(self):
        items = self._items(slots=["새벽", "오전", "오후", "저녁"], gender="여성", ages=["청년"])
        self.assertTrue(0 <= items["시간대 적합성"]["점수"] <= 100)
        self.assertIn("하루 전체 평균 유동인구", items["시간대 적합성"]["근거"])

    def test_no_context_gives_reason_not_crash(self):
        from app.forecast.scoring import competition, stability, budget_fit
        self.assertIsNone(competition(None, TEST_AREA, "식료품편의점")["점수"])
        self.assertIsNone(stability(None, TEST_AREA, "식료품편의점")["점수"])
        self.assertIsNone(budget_fit(None, TEST_AREA, "식료품편의점", 1)["점수"])

    def test_budget_formula_when_unit_confirmed(self):
        from app.forecast import context as ctxmod
        from app.forecast.scoring import budget_fit
        rows = [{"trdar_cd": "1", "industry_code": "CS300009", "dong_code": "D1", "dong_rent": 100.0,
                 "area_m2": 10.0, "store_count": 1, "operate_months": 1, "close_months": 1,
                 "seoul_operate_months": 1, "seoul_close_months": 1}]
        rights = [{"year": 2025, "category": "도매 및 소매", "avg_manwon": 1.0}]
        data = ctxmod.build_context(rows, rights)
        # 보증금 100 × 30㎡ × 12 + 인테리어 30㎡ × 100만원 + 권리금 1만원(10,000원)
        cost = 100 * 30 * 12 + 30 * ctxmod.INTERIOR_WON_PER_M2 + 10_000
        item = budget_fit(data, 1, "식료품편의점", cost, store_size="소")
        self.assertAlmostEqual(item["점수"], 50.0)  # 예산 = 추정 비용 (1배) → 50점
        item = budget_fit(data, 1, "식료품편의점", int(cost * 1.5), store_size="소")
        self.assertAlmostEqual(item["점수"], 100.0)  # 1.5배 → 100점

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
        self.assertIn("여성 청년", items["고객층 적합성"]["근거"])
        self.assertIn("오전", items["시간대 적합성"]["근거"])

    def test_total_score_is_weighted_average(self):
        from app.forecast.scoring import TOTAL_WEIGHTS, total_score
        items = [{"항목": "매출 잠재력", "점수": 100.0}, {"항목": "상권 안정성", "점수": 0.0},
                 {"항목": "예산 대비 비용", "점수": None}]
        expected = (TOTAL_WEIGHTS["매출 잠재력"] * 100 + TOTAL_WEIGHTS["상권 안정성"] * 0) / (
            TOTAL_WEIGHTS["매출 잠재력"] + TOTAL_WEIGHTS["상권 안정성"])
        self.assertAlmostEqual(total_score(items=items), round(expected, 1))
        self.assertIsNone(total_score(items=[{"항목": "매출 잠재력", "점수": None}]))

    def test_percentile_math(self):
        from app.forecast.scoring import _percentile_below, _top_percent
        values = {1: 10.0, 2: 20.0, 3: 30.0}
        self.assertAlmostEqual(_percentile_below(values, 2), 100 / 3)
        self.assertAlmostEqual(_top_percent(values, 2), 200 / 3)  # 나보다 높은 상권 1곳 + 나 = 2/3
        self.assertAlmostEqual(_top_percent(values, 3), 100 / 3)  # 가장 높음 = 상위 1/3


if __name__ == "__main__":
    unittest.main()
