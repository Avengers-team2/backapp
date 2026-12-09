"""문장 품질 테스트 (5단계). 실행: src 폴더에서 python -m unittest tests.test_report_wording"""
import re
import unittest

from app.util.report_model_feedback_util import build_item_strengths
from app.util.report_paragraph_util import split_report_paragraphs
from app.util.report_pdf_util import _readable_strength
from app.util.report_specificity_util import has_numeric_evidence, is_specific, numeric_tokens
from tests.fixture_util import load_fixture_text

LONG_LEAD = "이 상권은 직장인 점심 수요와 주말 방문객 수요가 모두 있어 두 시간대를 나눠 운영하는 것이 효율적이라고 판단했다. 평일 하루 130명이 방문한다."


class WordingTests(unittest.TestCase):
    def test_numeric_evidence_requires_digits_with_unit(self):
        self.assertTrue(has_numeric_evidence("하루 130명, 객단가 7,000원, 재료비 30%"))
        self.assertTrue(has_numeric_evidence("블렌드 2종과 싱글오리진 3종"))               # 종
        self.assertFalse(has_numeric_evidence("직접 로스팅한 원두를 판매한다"))              # 숫자 없음
        self.assertFalse(has_numeric_evidence("10대, 20대 학생이 주 고객이다"))            # 나이대는 수치가 아니다
        self.assertEqual(numeric_tokens("하루 130명, 객단가 7,000원"), ["130명", "7,000원"])

    def test_strength_quote_always_contains_a_number(self):
        # 숫자가 문단 뒤쪽에 있어 앞 60자만 자르면 숫자가 사라지던 경우
        got = build_item_strengths("market_customer", [LONG_LEAD], [LONG_LEAD])
        quote = next(g for g in got if g.startswith("수치 근거가 있습니다"))
        self.assertTrue(has_numeric_evidence(quote), quote)
        self.assertIn("130명", quote)

    def test_no_numeric_claim_without_number(self):
        # specific 으로 넘어왔지만 인용할 숫자 문장이 없으면 "수치 근거" 불릿을 만들지 않는다
        got = build_item_strengths("market_customer", ["숫자가 없는 문장이다."], ["숫자가 없는 문장이다."])
        self.assertFalse([g for g in got if g.startswith("수치 근거가 있습니다")])

    def test_readable_strength_omits_empty_or_numberless(self):
        self.assertEqual(_readable_strength("수치 근거가 있습니다: “평일 130명이 방문한다.”"), "수치 근거가 있습니다: “평일 130명이 방문한다.”")
        self.assertEqual(_readable_strength("수치 근거가 있습니다: “구분 하루 방문객 평일 130명 주말 160명”"), "표에 수치가 있습니다 (130명 · 160명)")
        self.assertIsNone(_readable_strength("수치 근거가 있습니다: “직접 볶은 원두를 판매한다.”"))     # 숫자 없는 인용
        self.assertIsNone(_readable_strength("수치 근거가 있습니다: “구분 메뉴 특징”"))               # 표 조각 + 숫자 없음
        self.assertIsNone(_readable_strength("표에 수치가 있습니다 ( )"))                            # 빈 괄호
        self.assertEqual(_readable_strength("다루고 있는 내용: 핵심 상품"), "다루고 있는 내용: 핵심 상품")

    def test_real_fixture_strengths_all_have_numbers(self):
        text = load_fixture_text()
        if text is None:
            self.skipTest("fixture 없음")
        paras = [p for _, _, p in split_report_paragraphs(text)]
        specific = [p for p in paras if is_specific(p)]
        strengths = build_item_strengths("business_model_profit", paras, specific)
        for s in strengths:
            if s.startswith("수치 근거가 있습니다"):
                self.assertTrue(has_numeric_evidence(s), s)
                shown = _readable_strength(s)
                self.assertTrue(shown is None or not re.search(r"\(\s*\)", shown), shown)


if __name__ == "__main__":
    unittest.main()
