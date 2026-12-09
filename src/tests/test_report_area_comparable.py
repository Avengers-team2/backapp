"""상권 비교 가능 여부(comparable) 테스트. 실행: src 폴더에서 python -m unittest tests.test_report_area_comparable"""
import unittest
from types import SimpleNamespace

from app.schema.report_job_schema import ReportAnalysisOptionDTO
from app.util.report_area_source_util import check_comparable, load_area_stat


def analysis(**kw):
    detail = {"store_count": 62, "sales_by_weekday": {"월": 100.0, "화": 200.0}}
    detail.update(kw.pop("detail", {}))
    return SimpleNamespace(analysis_data_quarter="20254", analysis_predict_quarter="20261", analysis_result_detail=detail, **kw)


class ComparableTests(unittest.TestCase):
    def test_comparable_when_required_values_exist(self):
        self.assertEqual(check_comparable(analysis(), "문래예술촌", "커피-음료"), (True, None))

    def test_no_sales_data_is_not_comparable_with_reason(self):
        for detail in ({"sales_by_weekday": {}}, {"store_count": None}):
            ok, reason = check_comparable(analysis(detail=detail), "a", "b")
            self.assertFalse(ok)
            self.assertEqual(reason, "이 업종의 매출 데이터 없음")

    def test_missing_name_is_not_comparable(self):
        ok, reason = check_comparable(analysis(), None, "b")
        self.assertFalse(ok)
        self.assertEqual(reason, "상권 정보가 부족해 비교할 수 없음")

    def test_same_criteria_as_load_area_stat(self):
        # 목록의 comparable 과 실제 보고서의 B 양식 가능 여부는 항상 같아야 한다
        cases = [analysis(), analysis(detail={"sales_by_weekday": {}}), analysis(detail={"store_count": None}),
                 analysis(detail={"sales_by_weekday": {}, "sales_by_hour": {"12": 5.0}})]
        for a in cases:
            for area in ("a", None):
                stat, _ = load_area_stat(a, area, "b")
                self.assertEqual(check_comparable(a, area, "b")[0], stat is not None)

    def test_option_dto_exposes_camel_case_fields(self):
        base = dict(analysis_id=1, title="t", region="r", industry_code="CS1", industry_name="n")
        d = ReportAnalysisOptionDTO(**base, comparable=False, not_comparable_reason="이 업종의 매출 데이터 없음").model_dump(by_alias=True)
        self.assertIs(d["comparable"], False)
        self.assertEqual(d["notComparableReason"], "이 업종의 매출 데이터 없음")
        d2 = ReportAnalysisOptionDTO(**base).model_dump(by_alias=True)
        self.assertIs(d2["comparable"], True)
        self.assertIsNone(d2["notComparableReason"])


if __name__ == "__main__":
    unittest.main()
