"""검토 보고서 오판정 수정 테스트: 지역 추출 · 장 제목 기준 항목 배정 · 표시 문제.
실행: src 폴더에서 python -m unittest tests.test_report_review_fixes
특정 기획서·상권 이름에 기대지 않도록, 아래 문장은 모두 이 테스트 안에서 만든 일반 문장이다. (서촌 fixture 는 있을 때만 쓰는 회귀 확인)"""
import unittest
from pathlib import Path

from app.schema.report_ai_schema import ItemReview, Evidence
from app.util.industry_map_util import screen_name_by_code
from app.util.report_area_rows_util import _plan_weekend_share
from app.util.report_area_util import find_plan_region, judge_area
from app.util.report_final_opinion_util import _euro, dedupe_opinion_sentences
from app.util.report_model_feedback_util import short_problem
from app.util.report_paragraph_util import split_report_paragraphs, split_text
from app.util.report_plan_section_util import assign_items_by_section, item_for_title
from app.util.report_pdf_util import TABLE_CONTEXT, _readable_strength

FIXTURE = Path(__file__).resolve().parents[2] / "docs" / "fixtures" / "서촌 오후정원 사업계획서.docx"

FORM = """0. 사업 요약

이 사업은 작은 동네 가게로 하루 100명이 오는 것을 목표로 하는 계획이며 월 매출은 2,000만 원이다.

1. 사업 아이템 및 차별성

메뉴 가격 특징

대표 메뉴 아메리카노 4,500원 매일 아침 직접 로스팅한 원두 사용

4. 마케팅 전략

시기 방법 예산 목표

오픈 한 달 전 인스타그램 사전 홍보와 이벤트 30만 원 팔로워 1,000명

6. 위험 관리

위험 가능성 영향 대비책

평일 매출 부진 보통 큼 평일 오전 할인 1,000원 시행하고 3개월 연속 부진이면 휴무 검토

원두 가격 상승 보통 보통 연간 계약을 맺고 재료비 비율 33% 넘으면 가격 조정

경쟁 점포 증가 보통 보통 분기마다 점포 수 점검하고 개업 폐업 현황 확인

7. 자금 계획

창업 비용 합계는 6,500만 원이며 자기자본 3,500만 원과 대출 3,000만 원으로 마련한다.
"""

FREE = """우리 가게는 동네 주민을 위한 작은 카페입니다. 하루 평균 80명이 방문할 것으로 예상합니다.

1. 인스타그램 광고를 통해 오픈 소식을 알리고 이벤트를 진행할 예정입니다.

2. 대표 메뉴 아메리카노는 4,500원이며 원두는 직접 로스팅해서 사용합니다.

3. 매출이 부진하면 평일 오전 할인을 하고 연간 재료 계약으로 원가 상승에 대비합니다.
"""


class RegionTests(unittest.TestCase):
    def test_person_name_is_not_a_dong(self):
        self.assertEqual(find_plan_region("대표자 홍길동\n창업 예정지 서울 종로구 누하동"), "종로구 누하동")
        self.assertIsNone(find_plan_region("대표자 홍길동 (예비 창업자) · 바리스타"))
        for name in ("김수동", "이삼성동", "홍길동"):
            self.assertIsNone(find_plan_region(f"성명 {name}"), name)
            self.assertNotIn(name[1:], find_plan_region(f"{name} 대표가 서울 마포구 망원동에 창업한다") or "", name)

    def test_label_beats_other_mentions(self):
        text = "경력: 서울 강남구 역삼동 카페 6년\n창업 예정지 서울 마포구 망원동\n비교 상권 서초구 반포동"
        self.assertEqual(find_plan_region(text), "마포구 망원동")

    def test_gu_dong_beats_lone_dong_and_old_behavior_kept(self):
        self.assertEqual(find_plan_region("문래동 일대 상권을 본다. 영등포구 문래동에 연다."), "영등포구 문래동")
        self.assertEqual(find_plan_region("영등포구 문래동에 연다"), "영등포구 문래동")
        self.assertEqual(find_plan_region("서울 마포구 망원1동에 연다"), "마포구 망원1동")
        self.assertIsNone(find_plan_region("연구 활동을 한다"))

    def test_same_gu_with_place_name_is_match_and_other_gu_is_not(self):
        base = dict(analysis_gu="종로구", analysis_dong="사직동", analysis_place="서촌(경복궁역)",
                    analysis_industry="커피 전문점", analysis_industry_code="CS100010")
        text = "창업 예정지 서울 종로구 누하동(서촌), 경복궁역 도보 7분\n업종 커피 전문점"
        j = judge_area(text, **base)
        self.assertFalse(j.region_mismatch)
        self.assertIn("서촌", j.region_note)
        self.assertEqual(j.decision, "통과")
        # 같은 이름이 있어도 구가 다르면 일치로 보지 않는다
        other = judge_area(text.replace("종로구", "마포구"), **base)
        self.assertTrue(other.region_mismatch)
        # 상권·역 이름이 기획서에 없으면 일치로 보지 않는다
        none = judge_area("창업 예정지 서울 종로구 누하동\n업종 커피 전문점", **base)
        self.assertTrue(none.region_mismatch)
        self.assertEqual(none.decision, "막기")

    def test_other_area_and_industry_are_flagged(self):
        j = judge_area("창업 예정지 서울 종로구 누하동(서촌)\n업종 커피 전문점", analysis_gu="강남구", analysis_dong="역삼1동",
                       analysis_place="역삼역", analysis_industry="일식", analysis_industry_code="CS100003", force=True)
        self.assertTrue(j.region_mismatch and j.industry_mismatch)


class SectionAssignTests(unittest.TestCase):
    def test_chapter_titles_decide_item_and_headers_are_dropped(self):
        paras = split_report_paragraphs(FORM)
        sections = {s for _, s, _ in paras}
        self.assertIn("6. 위험 관리", sections)
        risk = [p for _, s, p in paras if s == "6. 위험 관리"]
        self.assertEqual(len(risk), 3)
        preds = [("other", 0.9)] * len(paras)
        fixed, changed = assign_items_by_section(FORM, paras, preds)
        labels = {p: l for (_, _, p), (l, _) in zip(paras, fixed)}
        self.assertTrue(all(labels[p] == "risk_management" for p in risk))
        self.assertEqual(labels[next(p for p in labels if "아메리카노" in p)], "item_differentiation")
        self.assertEqual(labels[next(p for p in labels if "인스타그램" in p)], "marketing")
        self.assertGreater(changed, 0)

    def test_model_label_is_kept_when_chapter_is_unmapped(self):
        paras = split_report_paragraphs(FORM)
        preds = [("business_model_profit", 0.9) if s.startswith("7.") else ("other", 0.9) for _, s, _ in paras]
        fixed, _ = assign_items_by_section(FORM, paras, preds)
        for (_, s, _), before, (after, _) in zip(paras, preds, fixed):
            if s.startswith(("0.", "7.")):   # 매핑 없는 장은 모델 예측 그대로
                self.assertEqual(after, before[0], s)

    def test_free_form_text_is_unchanged(self):
        paras = split_report_paragraphs(FREE)
        self.assertEqual([p for _, _, p in paras], split_text(FREE))          # 문단 그대로
        self.assertTrue(all(s == "" for _, s, _ in paras))                    # 번호 목록은 제목이 아니다
        preds = [("marketing", 0.8), ("item_differentiation", 0.7), ("risk_management", 0.6), ("other", 0.5)][:len(paras)]
        fixed, changed = assign_items_by_section(FREE, paras, preds)
        self.assertEqual((fixed, changed), (preds, 0))

    def test_ambiguous_or_unknown_titles_are_not_mapped(self):
        self.assertEqual(item_for_title("위험 관리"), "risk_management")
        self.assertIsNone(item_for_title("마케팅 및 위험 관리"))   # 두 항목에 걸치면 모델에 맡긴다
        self.assertIsNone(item_for_title("근거 자료"))

    @unittest.skipUnless(FIXTURE.is_file(), "서촌 fixture 없음")
    def test_seochon_fixture_has_five_risk_rows_and_no_menu_in_marketing(self):
        from app.util.report_image_ocr_util import read_docx_with_tables
        text = read_docx_with_tables(str(FIXTURE))
        paras = split_report_paragraphs(text)
        self.assertEqual(sum(1 for _, s, _ in paras if s.startswith("6.")), 5)
        fixed, _ = assign_items_by_section(text, paras, [("marketing", 0.9)] * len(paras))
        for (_, s, p), (label, _) in zip(paras, fixed):
            if s.startswith("1.") and "6,500원" in p:
                self.assertEqual(label, "item_differentiation")
            if s.startswith("6."):
                self.assertEqual(label, "risk_management")
        self.assertFalse(any(p.startswith(("위험 가능성", "상품 · 메뉴")) for _, _, p in paras))   # 표 머리글 행


class DisplayTests(unittest.TestCase):
    def test_short_problem_cuts_by_phrase_not_by_characters(self):
        self.assertEqual(short_problem("위험 관리: 관련 내용이 한 문단뿐이라 조금 더 자세히 쓰면 좋습니다"), "위험 관리")
        self.assertEqual(short_problem("[상권] 지역이 상권 분석과 다름 (기획서 a / 상권 b)"), "지역이 상권 분석과 다름")

    def test_euro_particle(self):
        self.assertEqual(_euro("길동"), "길동으로")
        self.assertEqual(_euro("서울"), "서울로")      # ㄹ 받침
        self.assertEqual(_euro("누하동 골목"), "누하동 골목으로")
        self.assertEqual(_euro("마포"), "마포로")

    def test_screen_industry_name(self):
        self.assertEqual(screen_name_by_code("CS100010"), "커피 전문점")
        self.assertEqual(screen_name_by_code("CS100008"), "분식")
        self.assertIsNone(screen_name_by_code(None))

    def test_opinion_has_no_repeated_sentence(self):
        text = "a가 달라요. b도 달라요.\n\nb도 달라요. c를 보세요."
        self.assertEqual(dedupe_opinion_sentences(text), "a가 달라요. b도 달라요.\n\nc를 보세요.")

    def test_table_strength_shows_item_context(self):
        s = "수치 근거가 있습니다: “서촌 크림라떼 6,500원 시그니처 설문 선호 1위”"
        self.assertEqual(_readable_strength(s, "item_differentiation"), "메뉴·가격·차별점을 표로 정리했습니다 (6,500원 등)")
        self.assertEqual(_readable_strength(s), "표에 수치가 있습니다 (6,500원 · 1위)")   # 항목을 모르면 이전 문장
        self.assertEqual(set(TABLE_CONTEXT), {"item_differentiation", "market_customer", "business_model_profit",
                                              "marketing", "operation_plan", "risk_management"})

    def test_weekend_share_reads_both_wordings(self):
        a = _plan_weekend_share("3-2. 매출 계산\n평일(화~금) 130명, 주말(토·일) 160명")
        b = _plan_weekend_share("3-2. 매출 계산\n평일 하루 85명(화~금)과 주말 하루 130명(토 · 일)을 합한")
        self.assertAlmostEqual(a[0], 320 / (520 + 320), places=3)
        self.assertAlmostEqual(b[0], 260 / (340 + 260), places=3)


class FocusTests(unittest.TestCase):
    def test_focus_skips_full_score_items(self):
        from types import SimpleNamespace
        from app.util.report_pdf_util import _focus_points
        mk = lambda key, score: ItemReview(item_key=key, score=score, evidence=Evidence(judgment="j"), strengths=[], gaps=["보완"])
        items = [mk("item_differentiation", 5), mk("market_customer", 5), mk("business_model_profit", 4),
                 mk("marketing", 5), mk("operation_plan", 5), mk("risk_management", 3)]
        result = SimpleNamespace(finance_checks=[], llm=SimpleNamespace(suggestions=[], items=items))
        points = _focus_points(result, None)
        self.assertEqual(len(points), 2)
        self.assertTrue(all("100점" not in reason.split("입니다")[0] for _, reason in points))


if __name__ == "__main__":
    unittest.main()
