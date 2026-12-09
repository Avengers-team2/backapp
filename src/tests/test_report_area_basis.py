"""상권 비교 '근거 점검' 테스트 (2단계). 문래로스터스 fixture 가 없어서, 지시문에 적힌 4건의 내용을
DOCX 표를 읽은 글(행마다 빈 줄)과 같은 모양으로 만들어 쓴다. 실제 fixture 가 생기면 PLAN 대신 파일을 읽게 바꾼다."""
import unittest

from app.util.report_area_compare_util import _apply_basis
from app.util.report_plan_section_util import mapped_check, split_sections
from tests.fixture_util import load_fixture_text

PLAN = "\n\n".join([
    "2. 시장 분석",
    "2-3. 상권 분석",
    "유동인구 조사 평일 점심 시간당 1,400명, 저녁 900명",
    "인근 직장인 대상 설문 130명 응답",
    "3. 운영 계획",
    "3-2. 예상 방문객",
    "구분 하루 방문객",
    "평일 (화~금) 130명",
    "주말 (토·일) 160명",
    "6장 위험 관리",
    "위험 요인 대응 기준",
    "목표 매출 50% 시 월 적자 67만 원, 운전자금 600만 원으로 9개월 버팀",
])
NONE_PLAN = "\n\n".join(["1. 사업 개요", "동네 카페를 연다."])


def _row(key):
    return dict(key=key, label="x", verdict="MATCH", analysis_value="1", plan_value="1")


class ReportAreaBasisTests(unittest.TestCase):
    def test_sections_are_split_with_table_rows(self):
        nums = [s["num"] for s in split_sections(PLAN)]
        self.assertIn("3-2", nums)
        self.assertIn("2-3", nums)
        self.assertIn("6", nums)
        self.assertIn("주말 (토·일) 160명", next(s["body"] for s in split_sections(PLAN) if s["num"] == "3-2"))

    def test_four_cases_are_not_reported_missing(self):
        for name in ("평일·토요일 예상 방문객 구분", "토요일 예상 방문객", "직장 인구·수요 조사 수치", "조치 시작 기준 수치"):
            found, _ = mapped_check(name, PLAN)
            self.assertTrue(found, name)
        for key in ("avgMonthlySales", "topWeekday", "mainAge", "openCloseRate"):
            missing = _apply_basis(_row(key), PLAN).get("basis_missing", [])
            for name in ("평일·토요일 예상 방문객 구분", "토요일 예상 방문객", "직장 인구·수요 조사 수치", "조치 시작 기준 수치"):
                self.assertNotIn(name, missing)

    def test_really_missing_names_the_checked_sections(self):
        found, where = mapped_check("토요일 예상 방문객", NONE_PLAN)
        self.assertFalse(found)
        self.assertEqual(where, "기획서 전체")   # 방문객·매출 같은 섹션이 없으면 전체를 읽었다고 표시
        text = PLAN.replace("주말 (토·일) 160명", "주말은 비슷함")
        r = _apply_basis(_row("topWeekday"), text)
        self.assertIn("토요일 예상 방문객", r["basis_missing"])
        self.assertIn("확인 결과 없음", r["fix"])
        self.assertIn("3-2", r["fix"])   # 확인한 섹션이 같이 나온다

    def test_real_fixture_four_cases_found(self):
        text = load_fixture_text()
        if text is None:
            self.skipTest("docs/fixtures/문래로스터스 사업계획서.docx 없음")
        nums = [s["num"] for s in split_sections(text)]
        for expected in ("2-3", "3-2", "6", "7"):
            self.assertIn(expected, nums)
        for name in ("평일·토요일 예상 방문객 구분", "토요일 예상 방문객", "직장 인구·수요 조사 수치", "조치 시작 기준 수치"):
            self.assertTrue(mapped_check(name, text)[0], name)
        for key in ("avgMonthlySales", "topWeekday", "mainAge", "openCloseRate"):
            missing = _apply_basis(_row(key), text).get("basis_missing", [])
            self.assertFalse({"평일·토요일 예상 방문객 구분", "토요일 예상 방문객", "직장 인구·수요 조사 수치", "조치 시작 기준 수치"} & set(missing), key)


if __name__ == "__main__":
    unittest.main()
