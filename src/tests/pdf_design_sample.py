"""PDF 디자인 확인용 샘플 생성기. fixture(문래로스터스)와 실제 비슷한 항목 점수·평가 의견으로 A·B 양식 PDF 를 만들고 쪽마다 PNG 로 렌더링한다.
실행(src 폴더): python -m tests.pdf_design_sample <저장 폴더> <파일 접두어>   예) python -m tests.pdf_design_sample ../out before
필요: pypdfium2 (pip install pypdfium2)"""
import sys
from pathlib import Path

from tests.area_e2e_util import distort, real_detail, run
from tests.fixture_util import load_fixture_text

# 실제 서비스의 평가 의견처럼 길이가 제각각이고, 하나는 3줄 이상이다
ITEM_SAMPLES = {
    "item_differentiation": (4, "핵심 상품·차별점·가격 구성을 수치와 함께 구체적으로 다뤘습니다."),
    "market_customer": (5, "타깃 고객·입지 범위·경쟁 점포·수요 근거를 수치와 함께 구체적으로 다뤘습니다."),
    "business_model_profit": (5, "객단가·매출 근거·비용 구성·손익분기를 수치와 함께 구체적으로 다뤘습니다. 다만 재무 내용 점검에서 보완할 점이 남아 있어 "
                                 "세부 근거를 더 적으면 좋고, 상권 평균 매출과 비교한 검토 결과도 함께 확인해 주세요."),
    "marketing": (4, "홍보 채널·실행 시기는 다뤘지만 혜택·예산이 부족합니다."),
    "operation_plan": (5, "인력·영업 방식·준비 일정·재료 공급처를 수치와 함께 구체적으로 다뤘습니다."),
    "risk_management": (3, "위험 요인은 다뤘지만 대응 방안과 수치가 보이지 않습니다."),
}


def build(out_dir: Path, prefix: str) -> list[Path]:
    import pypdfium2 as pdfium
    out_dir.mkdir(parents=True, exist_ok=True)
    no_area = real_detail()
    no_area["sales_by_weekday"], no_area["sales_by_hour"] = {}, {}
    cases = {"A": no_area, "B_real": None, "B_distorted": distort(real_detail())}
    images = []
    for name, detail in cases.items():
        pdf = run(detail, pdf=True, item_samples=ITEM_SAMPLES)["pdf"]
        path = out_dir / f"{prefix}_{name}.pdf"
        path.write_bytes(pdf)
        doc = pdfium.PdfDocument(str(path))
        for i in range(len(doc)):
            img = doc[i].render(scale=1.6).to_pil()
            target = out_dir / f"{prefix}_{name}_p{i + 1}.png"
            img.save(target)
            images.append(target)
    return images


if __name__ == "__main__":
    if load_fixture_text() is None:
        raise SystemExit("fixture 없음")
    done = build(Path(sys.argv[1]), sys.argv[2] if len(sys.argv) > 2 else "sample")
    print(f"{len(done)}개 이미지 저장")
