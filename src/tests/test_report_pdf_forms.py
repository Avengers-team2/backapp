"""PDF 양식 분리 테스트 (4단계, T1·B 양식). 실제 fixture + 상권 데이터로 PDF 를 만들어 글자를 추출해 본다.
실행: src 폴더에서 python -m unittest tests.test_report_pdf_forms"""
import io
import re
import unittest

import pypdf

from tests.area_e2e_util import distort, real_detail, run
from tests.fixture_util import load_fixture_text

OUT_DIR = None   # 필요하면 경로를 넣어 PDF 를 저장해 눈으로 확인한다
BAN = ("연결하면", "연결 시", "연결하기", "연결을 ", "연결해 ")   # 상권 연결을 권하는 유도 문구


def pdf_text(pdf: bytes) -> str:
    return "\n".join(p.extract_text() for p in pypdf.PdfReader(io.BytesIO(pdf)).pages)


def headings(text: str) -> list[tuple[str, str]]:
    """섹션 제목은 Navy 세로 바 옆에 "1. 개요" 형태로 추출된다 → [("1", "개요"), ...] 로 돌려준다."""
    return re.findall(r"^(\d)\. ([^\n]+)$", text, flags=re.M)


def no_area_detail() -> dict:
    d = real_detail()
    d["sales_by_weekday"], d["sales_by_hour"] = {}, {}   # 분기 매출 합계 없음 → 필수 필드 부족 → A 양식
    return d


class PdfFormTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.have = load_fixture_text() is not None
        if cls.have:
            cls.a = run(no_area_detail(), pdf=True)
            cls.b = run(pdf=True)
            cls.b3 = run(distort(real_detail()), pdf=True)
            cls.ta, cls.tb, cls.tb3 = pdf_text(cls.a["pdf"]), pdf_text(cls.b["pdf"]), pdf_text(cls.b3["pdf"])

    def setUp(self):
        if not self.have:
            self.skipTest("docs/fixtures/문래로스터스 사업계획서.docx 없음")

    # ── T1: 미연결 → 양식 A ──
    def test_a_form_has_no_area_section_and_numbers_are_contiguous(self):
        self.assertIsNone(self.a["area"])
        names = [(n, t) for n, t in headings(self.ta)]
        self.assertEqual([n for n, _ in names], ["1", "2", "3", "4", "5"])
        self.assertEqual([t.strip() for _, t in names], ["개요", "항목별 평가", "재무 수치 점검", "개선 제안", "최종 의견"])
        self.assertNotIn("상권 분석 비교", self.ta)
        self.assertNotIn("상권 대비", self.ta)

    def test_a_form_badge_and_limits_are_neutral(self):
        self.assertIn("검토 범위: 기획서 내용", self.ta)
        self.assertIn("기획서 완성도 검토", self.ta)
        self.assertIn("이 보고서는 기획서 내용을 기준으로 검토했습니다.", self.ta)
        self.assertIn("기획서 논리 기준", self.ta)

    def test_no_connect_prompts_anywhere(self):
        for label, text in (("A", self.ta), ("A 의견", self.a["opinion"]), ("B", self.tb), ("B 의견", self.b["opinion"])):
            for word in BAN:
                self.assertNotIn(word, text, f"{label}: {word}")
        self.assertNotIn("상권 연결 시", self.ta)

    def test_a_form_finance_all_match_and_focus_has_no_false_positive(self):
        self.assertEqual([c.result for c in self.a["result"].finance_checks], ["일치"] * 7)
        focus = self.ta[self.ta.index("먼저 확인할 3가지"):self.ta.index("1. 개요")]
        self.assertNotIn("재무 ·", focus)
        self.assertNotIn("불일치", focus)
        self.assertEqual(self.ta.count("계산 일치"), 7)

    # ── B 양식 ──
    def test_b_form_sections_in_order(self):
        names = headings(self.tb)
        self.assertEqual([n for n, _ in names], ["1", "2", "3", "4", "5", "6"])
        self.assertEqual([t.strip() for _, t in names], ["개요", "상권 대비 핵심 가정 점검", "재무 수치 점검", "항목별 평가", "개선 제안", "최종 의견"])

    def test_b_form_cover(self):
        cover = self.tb[:self.tb.index("1. 개요")]
        self.assertIn("상권 기반 사업성 검토", cover)
        self.assertIn("검토 기준: 문래예술촌(문래창작촌) · 커피-음료 · 2025년 4분기", cover)
        self.assertIn("상권 적합도 52점", cover)
        for tile in ("매출 배수", "주 고객 일치", "피크·휴무 일치"):
            self.assertIn(tile, cover)
        self.assertIn("3.8배", cover)
        self.assertIn("겹침 49%", cover)
        self.assertIn("2/2 일치", cover)          # 피크 포함 · 휴무 겹침 없음
        self.assertIn("상권 · 동일 업종 평균 월매출", cover)

    def test_b_form_finance_has_recalc_column_and_overview_has_conclusion(self):
        finance = self.tb[self.tb.index("3. 재무 수치 점검"):self.tb.index("4. 항목별 평가")]
        self.assertIn("상권 평균 기준 재산정", finance)
        self.assertIn("회수 불가", finance)
        self.assertIn("-475만 원", finance)
        overview = self.tb[self.tb.index("1. 개요"):self.tb.index("2. 상권 대비")]
        self.assertIn("연결한 상권", overview)
        self.assertIn("상권 값은 2025년 4분기 실제 매출 기준", overview)
        self.assertNotIn("예측 분기", overview)
        self.assertIn("가장 큰 괴리는 동일 업종 평균 월매출", overview)

    def test_b_form_items_show_area_deduction_and_limits(self):
        items = self.tb[self.tb.index("4. 항목별 평가"):self.tb.index("5. 개선 제안")]
        self.assertIn("상권 반영 40점", items)
        self.assertIn("[상권]", items)
        self.assertIn("지역과 업종의 평균값이며 개별 점포의 실적을 뜻하지 않습니다.", self.tb)
        self.assertNotIn("예측 매출은 모델의 추정치", self.tb)   # 예측값은 쓰지 않는다

    def test_b_form_opinion_order_area_first(self):
        opinion = self.tb[self.tb.index("6. 최종 의견"):]
        self.assertTrue(opinion.split("\n", 1)[1].startswith("상권 기준으로 보면"))

    def test_b_distorted_tiles_show_review_grades(self):
        cover = self.tb3[:self.tb3.index("1. 개요")]
        self.assertIn("0/2 일치", cover)          # 피크 미포함 · 휴무 겹침 → 두 비교 모두 일치하지 않음
        self.assertIn("검토 필요", cover)

    def test_pdf_files_are_valid(self):
        for out in (self.a, self.b, self.b3):
            self.assertTrue(out["pdf"].startswith(b"%PDF"))


if __name__ == "__main__":
    unittest.main()
