"""5단계(100점) 검증 조건 테스트: 수익성·위험 관리. 실행: src 폴더에서 python -m unittest tests.test_report_verification_caps"""
import unittest
from typing import get_args
from unittest import mock

from app.schema.report_ai_schema import Evidence, FinanceCheck, ItemKey, ItemReview, ReportAiLlmOutput, ReportAiResult
from app.util.report_finance_extract_util import extract_finance
from app.util.report_finance_util import build_finance_checks, build_grades, calc_total_score, total_to_grade
from app.util.report_paragraph_util import split_finance_paragraphs
from app.util.report_score_util import apply_verification_caps, risk_items
from tests.fixture_util import load_fixture_text

RISK_OK = "\n\n".join(["6. 위험 관리", "위험 대비책",
                       "수요 감소 정기구독 80명 목표, 단체 주문 도입", "임대료 상승 임대차 3년 계약, 증액 연 5% 이내 조건 확인",
                       "생두 가격 상승 3개월분 분할 구매, 거래처 비교"])


def make_result(text: str, scores: dict | None = None, checks=None):
    finance = extract_finance([(s, p) for _, s, p in split_finance_paragraphs(text)])
    items = [ItemReview(item_key=k, score=(scores or {}).get(k, 5), evidence=Evidence(judgment="x"), strengths=[], gaps=[]) for k in get_args(ItemKey)]
    llm = ReportAiLlmOutput(status="OK", unavailable_reason="", guide="", business_item="", startup_type="", summary="",
                            key_strengths=[], items=items, finance=finance, suggestions=[], final_opinion="")
    total = calc_total_score(items)
    return ReportAiResult(llm=llm, grades=build_grades(items), total_score=total, total_grade=total_to_grade(total),
                          finance_checks=checks if checks is not None else build_finance_checks(finance))


def item(result, key):
    return next(i for i in result.llm.items if i.item_key == key)


class VerificationCapTests(unittest.TestCase):
    def test_risk_items_counts_rows_and_responses(self):
        self.assertEqual(risk_items(RISK_OK), (3, 3))
        self.assertEqual(risk_items("6. 위험 관리\n\n위험 대비책\n\n수요 감소 정기구독 80명 목표, 단체 주문 도입"), (1, 1))
        self.assertEqual(risk_items("6. 위험 관리\n\n위험 대비책\n\n임대료가 많이 오를 수 있는 점\n\n생두 값이 많이 오를 수 있는 점"), (2, 0))

    def test_fixture_profit_capped_by_leftover_content_review_and_risk_kept(self):
        text = load_fixture_text()
        if text is None:
            self.skipTest("fixture 없음")
        result = make_result(text)
        self.assertEqual(result.total_score, 100)
        apply_verification_caps(result, text)
        profit = item(result, "business_model_profit")
        self.assertEqual(profit.score, 4)                                   # 재무 7행은 일치하지만 내용 점검 보완 제안이 남아 있다
        self.assertTrue(any("내용 점검" in g for g in profit.gaps), profit.gaps)
        self.assertEqual(item(result, "risk_management").score, 5)          # 위험 6개, 모두 대응 있음 → 5단계 유지
        self.assertEqual(item(result, "marketing").score, 5)                # 다른 항목은 그대로
        self.assertEqual(result.total_score, 96)                            # 20×4/5 = 16 (−4점)
        self.assertEqual(result.total_grade, "우수")

    def test_profit_stays_five_when_no_content_issue_left(self):
        text = load_fixture_text()
        if text is None:
            self.skipTest("fixture 없음")
        result = make_result(text)
        with mock.patch("app.util.report_score_util.build_finance_fit", return_value=[{"label": "x", "fix": None}]):
            apply_verification_caps(result, text)
        self.assertEqual(item(result, "business_model_profit").score, 5)

    def test_profit_capped_when_checks_are_not_all_match(self):
        text = load_fixture_text()
        if text is None:
            self.skipTest("fixture 없음")
        checks = [FinanceCheck(label="창업 비용 합계", original="1", formula=None, result="근거 누락")]
        result = make_result(text, checks=checks)
        apply_verification_caps(result, text)
        profit = item(result, "business_model_profit")
        self.assertEqual(profit.score, 4)
        self.assertTrue(any("모두 일치하지 않아" in g for g in profit.gaps))

    def test_risk_capped_when_too_few_or_no_response(self):
        base = "객단가 7,000원 × 하루 140명 × 25일 = 2,450만 원\n\n"
        few = make_result(base + "6. 위험 관리\n\n위험 대비책\n\n수요 감소 정기구독 80명 목표, 단체 주문 도입")
        apply_verification_caps(few, base + "6. 위험 관리\n\n위험 대비책\n\n수요 감소 정기구독 80명 목표, 단체 주문 도입")
        self.assertEqual(item(few, "risk_management").score, 4)
        self.assertTrue(any("위험 요인이 1개뿐" in g for g in item(few, "risk_management").gaps))
        text = base + "6. 위험 관리\n\n위험 대비책\n\n임대료가 많이 오를 수 있는 점\n\n생두 값이 많이 오를 수 있는 점\n\n날씨가 나쁠 수 있는 점"
        no_resp = make_result(text)
        apply_verification_caps(no_resp, text)
        self.assertEqual(item(no_resp, "risk_management").score, 4)
        self.assertTrue(any("대응이 적혀 있지 않아" in g for g in item(no_resp, "risk_management").gaps))
        ok = base + RISK_OK
        good = make_result(ok)
        apply_verification_caps(good, ok)
        self.assertEqual(item(good, "risk_management").score, 5)

    def test_lower_scores_are_never_raised_or_touched(self):
        text = load_fixture_text()
        if text is None:
            self.skipTest("fixture 없음")
        result = make_result(text, scores={"business_model_profit": 3, "risk_management": 3})
        apply_verification_caps(result, text)
        self.assertEqual(item(result, "business_model_profit").score, 3)
        self.assertEqual(item(result, "risk_management").score, 3)
        self.assertEqual(item(result, "business_model_profit").gaps, [])


if __name__ == "__main__":
    unittest.main()
