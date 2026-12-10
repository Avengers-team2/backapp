"""빠진 항목·재무 근거 누락 안내 테스트. (모델·Gemini 없이 돌아가는 규칙 부분만)
실행(src 폴더): python -m unittest tests.test_report_missing_items"""
import io
import unittest

import pypdf

from app.schema.report_ai_schema import (CostItem, Evidence, FinanceRaw, ItemReview, ReportAiLlmOutput, ReportAiResult)
from app.service.report_ai_service import (ITEM_NAMES, PLAN_MAX_MEETING_MARKS, looks_like_business_plan, plan_failed_criteria,
                                           plan_text_signals)
from app.util.report_finance_util import (FINANCE_CHECKLIST, build_finance_checks, finance_is_empty, finance_missing_summary)
from app.util.report_item_gap_util import build_item_notices
from app.util.report_notice_util import build_notices
from app.util.report_unreadable_util import has_unreadable_signal
from app.util.report_pdf_util import build_report_pdf

W = 10000  # 1만 원 단위 변환용


def full_finance() -> FinanceRaw:
    return FinanceRaw(
        startup_costs=[CostItem(name="보증금", amount=2000 * W), CostItem(name="인테리어", amount=1500 * W)], startup_cost_total=3500 * W,
        funding=[CostItem(name="자기자본", amount=3500 * W)],
        unit_price=7000, daily_customers=140, operating_days=25, monthly_sales=24_500_000,
        material_ratio=30.0, monthly_costs=[CostItem(name="임대료", amount=300 * W), CostItem(name="인건비", amount=400 * W)],
        monthly_cost_total=700 * W, monthly_profit=1750 * W, payback_months=2.0, break_even_sales=1000 * W)


def by_label(finance: FinanceRaw) -> dict:
    return {c.label: c for c in build_finance_checks(finance)}


class PlanGateTests(unittest.TestCase):
    SIG = {"item_words": 6, "core_terms": 5, "numbers": 10, "meeting_marks": 0, "spoken_ratio": 0.0}

    def test_normal_plan_passes(self):
        self.assertEqual(plan_failed_criteria(self.SIG), [])

    def test_missing_items_and_few_numbers_alone_do_not_block(self):
        # 이전에는 항목 키워드 부족 + 핵심어 부족 + 숫자 부족 중 2개면 차단이었다. 이제는 항목 키워드와 숫자가 '둘 다' 모자랄 때만 막는다.
        self.assertEqual(plan_failed_criteria({**self.SIG, "item_words": 3, "core_terms": 0}), [])
        self.assertEqual(plan_failed_criteria({**self.SIG, "item_words": 1, "numbers": 5}), [])
        self.assertEqual(plan_failed_criteria({**self.SIG, "numbers": 0, "core_terms": 0}), [])

    def test_meeting_notes_blocked(self):
        self.assertEqual(plan_failed_criteria({**self.SIG, "meeting_marks": PLAN_MAX_MEETING_MARKS}), ["doc_form"])
        self.assertEqual(plan_failed_criteria({**self.SIG, "spoken_ratio": 0.5}), ["doc_form"])
        minutes = "\n".join(f"참석자 {i % 3 + 1}\n오늘 어땠는지 얘기했잖아요. 그냥 해보는 거예요.\n00:{i:02d}" for i in range(30))
        self.assertFalse(looks_like_business_plan(minutes))

    def test_no_items_and_no_numbers_blocked(self):
        self.assertEqual(plan_failed_criteria({**self.SIG, "item_words": 1, "numbers": 2}), ["item_words+numbers"])
        self.assertFalse(looks_like_business_plan("오늘 날씨가 좋아서 산책을 했다. 공원에 사람이 많았다."))

    def test_plan_without_two_chapters_is_not_blocked(self):
        text = ("1. 사업 아이템 및 차별성\n커피 전문점으로 경쟁 업체와 다른 로스팅을 한다. 객단가 7,000원.\n"
                "2. 시장성 및 고객 분석\n목표 고객은 직장인이며 상권은 역세권이다. 하루 140명, 월 25일.\n"
                "3. 사업 모델 및 수익성\n월 매출 2,450만 원, 비용 1,000만 원.\n")
        self.assertGreaterEqual(plan_text_signals(text)["item_words"], 3)
        self.assertTrue(looks_like_business_plan(text))


class ItemNoticeTests(unittest.TestCase):
    @staticmethod
    def item(key: str, score: int) -> ItemReview:
        return ItemReview(item_key=key, score=score, evidence=Evidence(judgment="x"))

    def test_missing_and_weak_split_by_score(self):
        items = [self.item("item_differentiation", 5), self.item("marketing", 1), self.item("operation_plan", 2),
                 self.item("risk_management", 1)]
        missing, weak, short = build_item_notices(items, ITEM_NAMES)
        self.assertEqual(short, [])
        self.assertEqual([m.item_key for m in missing], ["marketing", "risk_management"])
        self.assertEqual([w.item_key for w in weak], ["operation_plan"])
        self.assertEqual(missing[1].label, "위험 관리")
        self.assertIn("위험 요인과 대응 방안을", missing[1].guide)   # ITEM_CHECKLIST 요소 이름을 그대로 쓴다
        self.assertIn("숫자·기간 근거를 더해 주세요", weak[0].guide)

    def test_full_score_has_no_notice(self):
        missing, weak, short = build_item_notices([self.item(k, 5) for k in ITEM_NAMES], ITEM_NAMES)
        self.assertEqual((missing, weak, short), ([], [], []))


    def test_keyword_in_text_makes_it_short_not_missing(self):
        items = [self.item("marketing", 1), self.item("risk_management", 1)]
        missing, weak, short = build_item_notices(items, ITEM_NAMES, {"marketing"})
        self.assertEqual([m.item_key for m in missing], ["risk_management"])
        self.assertEqual(short[0].guide, "마케팅 전략 관련 내용이 한두 문장뿐이에요. 별도 문단으로 나눠 구체적으로 적어 주세요.")


class SentenceSplitTests(unittest.TestCase):
    def test_short_sentences_are_attached_to_previous(self):
        from app.service.report_ai_service import split_sentences
        got = split_sentences("서촌에서 한옥 카페를 열어 디저트를 판매한다. 좋다. 객단가는 9,500원이고 하루 100명이 온다.")
        self.assertEqual(got, ["서촌에서 한옥 카페를 열어 디저트를 판매한다. 좋다.", "객단가는 9,500원이고 하루 100명이 온다."])

    def test_only_prose_without_chapters_is_split(self):
        from app.service.report_ai_service import split_mixed_prose
        prose = "서촌에서 한옥 카페를 열 계획이라 준비를 시작한다. 인스타그램과 블로그로 홍보할 계획이다. 월 임대료는 300만 원으로 잡았다."
        out, changed = split_mixed_prose(prose, [(None, "", prose)])
        self.assertTrue(changed)
        self.assertEqual(len(out), 3)
        chaptered = "1. 사업 아이템\n내용\n2. 시장\n내용\n3. 수익\n내용"
        _, changed = split_mixed_prose(chaptered, [(None, "", prose)])
        self.assertFalse(changed)


class FinanceMissingTests(unittest.TestCase):
    def test_complete_finance_has_no_missing_inputs(self):
        checks = build_finance_checks(full_finance())
        self.assertTrue(all(c.result == "일치" for c in checks), [(c.label, c.result) for c in checks])
        self.assertTrue(all(not c.missing_inputs and c.missing_note is None for c in checks))
        self.assertIsNone(finance_missing_summary(checks))

    def test_daily_customers_only_missing(self):
        f = full_finance()
        f.daily_customers = None
        c = by_label(f)["예상 매출"]
        self.assertEqual((c.result, c.missing_inputs), ("근거 누락", ["하루 고객 수"]))
        self.assertTrue(c.missing_note.startswith("하루 고객 수가 없어 예상 매출을 검산하지 못했습니다."))
        self.assertIn("'객단가 ○○원 × 하루 ○○명 × 월 ○○일 = ○○만 원'처럼 적어 주세요.", c.missing_note)

    def test_two_inputs_missing_use_and(self):
        f = full_finance()
        f.daily_customers = f.operating_days = None
        c = by_label(f)["예상 매출"]
        self.assertEqual(c.missing_inputs, ["하루 고객 수", "월 영업일"])
        self.assertTrue(c.missing_note.startswith("하루 고객 수와 월 영업일이 없어 예상 매출을 검산하지 못했습니다."))

    def test_each_check_names_only_what_is_missing(self):
        f = full_finance()
        f.startup_costs, f.funding, f.monthly_costs, f.material_ratio = [], [], [], None
        got = by_label(f)
        self.assertEqual(got["창업 비용 합계"].missing_inputs, ["창업 비용 세부 항목"])
        self.assertEqual(got["자금 조달"].missing_inputs, ["자금 조달 항목", "창업 비용 항목"])
        self.assertEqual(got["운영 비용"].missing_inputs, ["월 운영 비용 세부 항목"])
        self.assertEqual(got["손익분기점"].missing_inputs, ["고정비 항목", "재료비 비율(%)"])
        self.assertEqual(got["예상 매출"].result, "일치")   # 있는 값은 건드리지 않는다

    def test_payback_missing_inputs(self):
        f = full_finance()
        f.monthly_profit = None
        f.monthly_sales = None
        c = by_label(f)["투자금 회수 기간"]
        self.assertEqual((c.result, c.missing_inputs), ("근거 누락", ["월 순이익"]))

    def test_nonpositive_profit_is_not_a_missing_value(self):
        f = full_finance()
        f.monthly_profit = 0
        f.monthly_sales = 500 * W   # 검산값 기준도 0 이하
        f.monthly_cost_total = 700 * W
        f.monthly_costs = [CostItem(name="임대료", amount=700 * W)]
        checks = build_finance_checks(f)
        c = {x.label: x for x in checks}["투자금 회수 기간"]
        self.assertEqual(c.result, "근거 누락")
        self.assertEqual(c.missing_inputs, [])
        self.assertIn("월 순이익이 0 이하라 회수 기간을 계산할 수 없습니다", c.missing_note)
        n = sum(1 for x in checks if x.missing_inputs)
        self.assertNotIn(c.label, [x.label for x in checks if x.missing_inputs])
        if n:
            self.assertIn(f"{n}개는 기획서에 값이 없어", finance_missing_summary(checks))

    def test_summary_counts_only_missing_values(self):
        f = full_finance()
        f.daily_customers = None
        f.material_ratio = None
        self.assertEqual(finance_missing_summary(build_finance_checks(f)),
                         "재무 검산 7개 중 2개는 기획서에 값이 없어 확인하지 못했습니다.")

    def test_empty_finance(self):
        self.assertTrue(finance_is_empty(FinanceRaw()))
        self.assertFalse(finance_is_empty(full_finance()))
        self.assertFalse(finance_is_empty(FinanceRaw(unit_price=7000)))
        self.assertEqual(len(FINANCE_CHECKLIST), 7)


def pdf_text(pdf: bytes) -> str:
    return "\n".join(p.extract_text() for p in pypdf.PdfReader(io.BytesIO(pdf)).pages)


class PdfNoticeTests(unittest.TestCase):
    @staticmethod
    def result(scores: dict, finance: FinanceRaw, **extra) -> ReportAiResult:
        items = [ItemReview(item_key=k, score=s, evidence=Evidence(judgment="평가 의견"), gaps=["보완할 점 예시"]) for k, s in scores.items()]
        llm = ReportAiLlmOutput(status="OK", summary="총평", items=items, finance=finance)
        return ReportAiResult(llm=llm, finance_checks=build_finance_checks(finance), total_score=80, total_grade="우수", **extra)

    SCORES = {"item_differentiation": 4, "market_customer": 4, "business_model_profit": 3, "marketing": 1,
              "operation_plan": 4, "risk_management": 1}

    def test_pdf_shows_missing_box_badge_and_finance_summary(self):
        f = full_finance()
        f.daily_customers = None
        base = self.result(self.SCORES, f)
        missing, weak, _ = build_item_notices(base.llm.items, ITEM_NAMES)
        notices = build_notices(item_texts={k: ([] if k in ("marketing", "risk_management") else ["문단 하나. 문단 둘."] * 40) for k in ITEM_NAMES},
                                item_labels=ITEM_NAMES, mismatches=[], finance_checks=base.finance_checks)
        text = pdf_text(build_report_pdf(base.model_copy(update={"missing_items": missing, "weak_items": weak, "notices": notices}), "a.docx"))
        self.assertIn("빠진 항목 2개", text)
        self.assertIn("마케팅 전략", text)
        self.assertIn("위험 요인과 대응 방안을", text)
        self.assertIn("내용 없음", text)
        self.assertIn("재무 검산 7개 중 1개는 기획서에 값이 없어 확인하지 못했습니다.", text)
        self.assertIn("하루 고객 수가 없어 예상 매출을 검산하지 못했습니다", text.replace("\n", ""))

    def test_pdf_finance_empty_replaces_table_with_checklist(self):
        r = self.result(self.SCORES, FinanceRaw(), finance_empty=True, finance_checklist=FINANCE_CHECKLIST)
        text = pdf_text(build_report_pdf(r, "a.docx"))
        self.assertIn("기획서에서 재무 수치를 찾지 못했어요", text)
        self.assertIn("재료비 비율(%), 손익분기 매출", text)
        self.assertNotIn("정보 누락", text.split("3. 재무 수치 점검")[1].split("4. 개선 제안")[0])

    def test_old_result_without_new_fields_renders_without_notices(self):
        # 새 필드가 없는(예전) 저장 결과도 읽혀야 하고, 안내 박스·배지는 나오지 않는다
        r = self.result(self.SCORES, full_finance())
        old = ReportAiResult.model_validate({k: v for k, v in r.model_dump().items()
                                             if k not in ("missing_items", "weak_items", "finance_empty", "finance_checklist")})
        text = pdf_text(build_report_pdf(old, "a.docx"))
        for word in ("빠진 항목", "내용 없음", "근거를 더하면 좋은 항목", "기획서에서 재무 수치를 찾지 못했어요", "값이 없어 확인하지 못했습니다"):
            self.assertNotIn(word, text)


class HeadingMismatchTests(unittest.TestCase):
    TEXT = ("1. 사업 아이템 및 차별성\n내용 하나\n4. 마케팅 전략\n내용 둘\n5. 운영 및 실행 계획\n내용 셋\n6. 위험 관리\n내용 넷\n")

    def paras(self, sections):
        return [(None, sec, f"문단 {i}") for i, sec in enumerate(sections)]

    def test_majority_confident_other_item_is_mismatch_and_follows_model(self):
        from app.util.report_plan_section_util import assign_items_by_section, find_heading_mismatches
        paras = self.paras(["4. 마케팅 전략"] * 3 + ["5. 운영 및 실행 계획"])
        preds = [("operation_plan", 0.9), ("operation_plan", 0.8), ("marketing", 0.9), ("operation_plan", 0.9)]
        found = find_heading_mismatches(self.TEXT, paras, preds)
        self.assertEqual([(m["chapter"], m["title_item"], m["to_item"]) for m in found], [("4. 마케팅 전략", "marketing", "operation_plan")])
        fixed, _ = assign_items_by_section(self.TEXT, paras, preds, set(found[0]["indices"]))
        self.assertEqual([l for l, _ in fixed], ["operation_plan", "operation_plan", "marketing", "operation_plan"])   # 모델 예측 그대로

    def test_low_confidence_or_no_majority_keeps_heading(self):
        from app.util.report_plan_section_util import find_heading_mismatches
        paras = self.paras(["4. 마케팅 전략"] * 3)
        self.assertEqual(find_heading_mismatches(self.TEXT, paras, [("operation_plan", 0.6)] * 3), [])   # 확신 낮음
        mixed = [("operation_plan", 0.9), ("risk_management", 0.9), ("marketing", 0.9)]
        self.assertEqual(find_heading_mismatches(self.TEXT, paras, mixed), [])                         # 과반 없음
        self.assertEqual(find_heading_mismatches(self.TEXT, self.paras(["4. 마케팅 전략"]), [("operation_plan", 0.99)]), [])   # 문단 1개


LONG = "월 매출 2,400만 원을 목표로 하고 객단가 6,500원, 하루 130명을 기준으로 잡았어요. 임대료와 인건비는 월 700만 원으로 계획했어요. 재료비는 매출의 30%로 봤어요. 영업일은 월 25일이에요."
NO_NUM = "고객은 인근 직장인과 주민이에요. 점심과 저녁 시간대에 방문이 많을 것으로 봐요. 경쟁 매장보다 접근성이 좋은 편이에요. 단골 중심으로 운영할 계획이에요. 주말에는 가족 단위 손님도 올 거예요."


def texts(**over) -> dict:
    base = {key: [LONG] for key in ITEM_NAMES}
    base.update(over)
    return base


def make(item_texts=None, mismatches=(), checks=None, unreadable=False):
    return build_notices(item_texts=item_texts or texts(), item_labels=ITEM_NAMES, mismatches=list(mismatches),
                         finance_checks=checks if checks is not None else build_finance_checks(full_finance()), unreadable_source=unreadable)


class NoticeTests(unittest.TestCase):
    def test_item_missing_when_no_text(self):
        n = make(texts(risk_management=[]))
        self.assertEqual([(x.type, x.target, x.message) for x in n], [("ITEM_MISSING", "위험 관리", "위험 관리 항목이 보이지 않아요.")])
        self.assertIn("위험 요인", n[0].guide)

    def test_item_too_short_by_sentences_or_chars(self):
        one_sentence = ["월 매출 2,400만 원을 목표로 하고 객단가는 6,500원이며 하루 130명을 기준으로 해서 월 25일 영업하는 것으로 잡았어요 정말로 그래요"]
        short = ["시장 규모는 커요."]
        n = make(texts(market_customer=short, marketing=one_sentence))
        self.assertEqual([(x.type, x.target) for x in n], [("ITEM_TOO_SHORT", "시장성 및 고객 분석"), ("ITEM_TOO_SHORT", "마케팅 전략")])
        self.assertEqual(n[0].message, "시장성 및 고객 분석 내용이 너무 짧아요.")

    def test_no_numbers_only_for_number_items(self):
        n = make(texts(market_customer=[NO_NUM], marketing=[NO_NUM]))   # 마케팅은 숫자 근거가 필수인 항목이 아니다
        self.assertEqual([(x.type, x.target, x.message) for x in n], [("NO_NUMBERS", "시장성 및 고객 분석", "시장성 및 고객 분석에 숫자 근거가 없어요.")])

    def test_heading_mismatch(self):
        mism = [{"chapter": "4. 마케팅 전략", "title_item": "marketing", "to_item": "business_model_profit", "indices": [0]}]
        n = make(texts(marketing=[]), mism)   # 제목 쪽 항목은 내용 없음이지만 ITEM_MISSING 대신 이 안내만 낸다
        self.assertEqual([(x.type, x.target) for x in n], [("HEADING_MISMATCH", "마케팅 전략")])
        self.assertEqual(n[0].message, "'마케팅 전략' 제목 아래 내용이 사업 모델 및 수익성에 가까워요.")

    def test_finance_missing_names_the_missing_value(self):
        f = full_finance()
        f.daily_customers = None
        n = make(checks=build_finance_checks(f))
        self.assertEqual([(x.type, x.target, x.message) for x in n], [("FINANCE_MISSING", "예상 매출", "예상 매출 검산에 필요한 하루 고객 수가 없어요.")])

    def test_finance_missing_wording_for_stated_value_and_josa(self):
        from app.schema.report_ai_schema import FinanceCheck
        from app.util.report_finance_util import missing_check
        n = make(checks=[missing_check("창업 비용 합계", ["적힌 창업 비용 합계"]), missing_check("월 순이익", ["월 매출", "적힌 월 순이익"])])
        self.assertEqual([x.message for x in n], ["창업 비용 합계가 기획서에 적혀 있지 않아요.", "월 순이익 검산에 필요한 월 매출이 없어요."])
        mism = FinanceCheck(label="투자금 회수 기간", original="약 8.2개월", formula="1,000 ÷ 400 = 약 2.5개월", result="불일치")
        self.assertEqual(make(checks=[mism])[0].message, "투자금 회수 기간이 약 8.2개월로 적혀 있지만 계산하면 2.5개월이에요.")

    def test_finance_unverifiable_is_finance_missing(self):
        from app.schema.report_ai_schema import FinanceCheck
        n = make(checks=[FinanceCheck(label="창업 비용 합계", original="3,500만 원", formula=None, result="검산 불가")])
        self.assertEqual([(x.type, x.target) for x in n], [("FINANCE_MISSING", "창업 비용 합계")])

    def test_finance_mismatch_shows_written_and_calculated(self):
        f = full_finance()
        f.monthly_profit = 567 * W
        f.monthly_sales, f.monthly_cost_total = 1220 * W, 700 * W   # 계산하면 520만 원
        f.unit_price = f.daily_customers = f.operating_days = None
        n = [x for x in make(checks=build_finance_checks(f)) if x.type == "FINANCE_MISMATCH" and x.target == "월 순이익"]
        self.assertEqual(len(n), 1)
        self.assertEqual((n[0].target, n[0].message), ("월 순이익", "월 순이익이 567만 원으로 적혀 있지만 계산하면 520만 원이에요."))

    def test_unreadable_needs_item_notice_and_adds_guide_suffix(self):
        self.assertEqual(make(unreadable=True), [])   # 안내할 항목이 없으면 (로고·사진만 있는 정상 문서) 뜨지 않는다
        n = make(texts(risk_management=[], marketing=["짧아요."]), unreadable=True)
        self.assertEqual([x.type for x in n], ["ITEM_MISSING", "UNREADABLE_CONTENT", "ITEM_TOO_SHORT"])
        self.assertEqual((n[1].target, n[1].guide), ("표·이미지", "표나 이미지에 적은 내용은 글로도 한 번 더 적어 주세요."))
        self.assertTrue(n[0].guide.endswith("표나 이미지에만 적었다면 글로도 적어 주세요."))
        self.assertTrue(n[2].guide.endswith("표나 이미지에만 적었다면 글로도 적어 주세요."))
        self.assertEqual(sum(x.type == "UNREADABLE_CONTENT" for x in n), 1)

    def test_order_and_one_per_type_and_target(self):
        f = full_finance()
        f.startup_cost_total = 4000 * W
        f.daily_customers = None
        mism = [{"chapter": "5. 운영 및 실행 계획", "title_item": "operation_plan", "to_item": "marketing", "indices": [0]}]
        n = make(texts(risk_management=[], marketing=["짧아요."], market_customer=[NO_NUM], operation_plan=[]), mism, build_finance_checks(f))
        self.assertEqual([x.type for x in n], ["ITEM_MISSING", "FINANCE_MISSING", "FINANCE_MISMATCH", "ITEM_TOO_SHORT", "NO_NUMBERS", "HEADING_MISMATCH"])
        self.assertEqual(len({(x.type, x.target) for x in n}), len(n))

    def test_complete_plan_has_no_notice(self):
        self.assertEqual(make(), [])

    def test_old_saved_notice_with_label_is_readable(self):
        from app.schema.report_ai_schema import Notice
        self.assertEqual(Notice.model_validate({"type": "ITEM_MISSING", "label": "위험 관리", "message": "m"}).target, "위험 관리")


class UnreadableSignalTests(unittest.TestCase):
    @staticmethod
    def docx_bytes(build) -> bytes:
        import docx
        d = docx.Document()
        d.add_paragraph("본문 문단입니다.")
        build(d)
        buf = io.BytesIO()
        d.save(buf)
        return buf.getvalue()

    def test_docx_plain_text_and_text_table_are_readable(self):
        data = self.docx_bytes(lambda d: d.add_table(rows=1, cols=2).rows[0].cells[0].add_paragraph("항목 금액"))
        self.assertFalse(has_unreadable_signal(data, "docx"))

    def test_docx_with_picture_or_empty_table_or_nested_table(self):
        import struct, zlib
        def png():
            raw = b"\x00\xff\x00\x00"
            chunk = lambda t, b: struct.pack(">I", len(b)) + t + b + struct.pack(">I", zlib.crc32(t + b) & 0xffffffff)
            return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
                    + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
        picture = self.docx_bytes(lambda d: d.add_picture(io.BytesIO(png())))
        empty_table = self.docx_bytes(lambda d: d.add_table(rows=2, cols=2))
        nested = self.docx_bytes(lambda d: d.add_table(rows=1, cols=1).rows[0].cells[0].add_table(rows=1, cols=1))
        for data in (picture, empty_table, nested):
            self.assertTrue(has_unreadable_signal(data, "docx"))

    def test_unreadable_file_gives_no_signal(self):
        self.assertFalse(has_unreadable_signal(b"not a docx", "docx"))
        self.assertFalse(has_unreadable_signal(b"not a pdf", "pdf"))
        self.assertFalse(has_unreadable_signal(b"x", "png"))


def ItemNotice_item(key, score):
    return ItemReview(item_key=key, score=score, evidence=Evidence(judgment="x"))


class BreakEvenQuantityTests(unittest.TestCase):
    @staticmethod
    def finance(qty, fixed_total=750 * W):
        return FinanceRaw(break_even_quantity=qty, break_even_unit="잔", unit_price=6500, operating_days=26, material_ratio=30.0,
                          fixed_cost_total=fixed_total,
                          monthly_costs=[CostItem(name="임대료", amount=400 * W), CostItem(name="인건비", amount=350 * W), CostItem(name="재료비", amount=900 * W)])

    def test_mismatch_formula(self):
        c = by_label(self.finance(40))["손익분기점"]
        self.assertEqual(c.result, "불일치")
        self.assertEqual(c.original, "하루 40잔")
        self.assertEqual(c.formula, "750만 원 ÷ (1 - 30%) ÷ 26일 ÷ 6,500원 = 하루 약 64건 (기획서 40잔)")

    def test_match_with_tolerance_and_both_fixed_bases(self):
        self.assertEqual(by_label(self.finance(64))["손익분기점"].result, "일치")
        self.assertEqual(by_label(self.finance(62))["손익분기점"].result, "일치")        # ±2건
        self.assertEqual(by_label(self.finance(64, fixed_total=800 * W))["손익분기점"].result, "불일치")   # 기재 고정비 기준이 어긋남

    def test_missing_inputs_named(self):
        f = self.finance(64)
        f.material_ratio = None
        f.operating_days = None
        c = by_label(f)["손익분기점"]
        self.assertEqual((c.result, c.missing_inputs), ("근거 누락", ["재료비 비율(%)", "월 영업일"]))

    def test_sales_form_is_unchanged_when_amount_given(self):
        f = full_finance()
        f.break_even_quantity = 10   # 금액이 있으면 기존 매출 검산을 그대로 쓴다
        self.assertEqual(by_label(f)["손익분기점"].original, "1,000만 원")

    def test_extractor_reads_quantity_fixed_cost_and_ratio(self):
        from app.util.report_finance_extract_util import extract_finance
        r = extract_finance([("0-0. 3. 수익", "객단가 6,500원 × 하루 평균 고객 130명 × 월 26일 = 2,197만 원"),
                             ("0-0. 3. 수익", "재료비 비율 30%이고 월 고정비 750만 원이다."),
                             ("0-0. 3. 수익", "손익분기 하루 40잔 기준이다.")])
        self.assertEqual((r.daily_customers, r.material_ratio, r.fixed_cost_total, r.break_even_quantity, r.break_even_unit),
                         (130, 30.0, 7_500_000, 40, "잔"))


if __name__ == "__main__":
    unittest.main()
