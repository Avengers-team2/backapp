import os

from fastapi import Depends, HTTPException, status

from app.enum.report_enum import ReportStatus
from app.model.report_job_model import ReportJob
from app.repository.report_export_repository import ReportExportRepository, get_report_export_repository
from app.repository.report_job_repository import ReportJobRepository, get_report_job_repository
from app.repository.report_analysis_repository import ReportAnalysisRepository, get_report_analysis_repository
from app.schema.report_compare_schema import AreaComparison
from app.schema.report_export_schema import (
    KeyIndicatorDTO,
    LinkedAnalysisDTO,
    LinkedAnalysisInputsDTO,
    LinkedAnalysisSubScoresDTO,
    ReportExportDownloadDTO,
    ReportResultDTO,
    ReportResultFinanceDTO,
    ReportResultItemDTO,
    ReportResultItemNoticeDTO,
    ReportResultNoticeDTO,
    ReportResultSuggestionDTO,
)
from app.schema.report_ai_schema import ReportAiResult
from app.service.s3_service import AWS_S3_BUCKET, S3Service, get_s3_service
from app.service.report_job_service import IMAGE_FILE_TYPES, _region_label
from app.util.report_analysis_util import analysis_score, industry_name
from app.util.report_area_indicator_util import build_key_indicators
from app.util.report_finance_util import finance_missing_summary
from app.util.report_pdf_util import ITEM_LABELS
from app.util.trdar_util import find_trdar
from app.util.report_score_util import item_score, total_grade

DOWNLOAD_URL_EXPIRES_IN = 3600   # 다운로드 링크 유효 시간(초), s3_service.get_download_url과 동일

# 결과 화면 점수 카드용 짧은 항목 이름 (카드 6개가 한 줄에 들어가도록)
ITEM_SHORT_LABELS = {
    "item_differentiation": "아이템·차별성",
    "market_customer": "시장·고객",
    "business_model_profit": "사업모델·수익성",
    "marketing": "마케팅",
    "operation_plan": "운영·실행",
    "risk_management": "위험 관리",
}


# 예외처리
# 트랜잭션 관리
class ReportExportService:

    def __init__(
        self,
        report_export_repo: ReportExportRepository,
        report_job_repo: ReportJobRepository,
        s3_service: S3Service,
        analysis_repo: ReportAnalysisRepository | None = None
    ):
        self.analysis_repo = analysis_repo
        self.report_export_repo = report_export_repo
        self.report_job_repo = report_job_repo
        self.s3_service = s3_service

    # 1. 검토 보고서 PDF 다운로드 링크 발급 (결과 화면의 'PDF 내려받기' 버튼)
    async def get_download_url(self, user_id: int, report_job_id: int) -> ReportExportDownloadDTO:
        await self._get_completed_job(
            user_id, report_job_id,
            forbidden_message="본인의 검토 보고서만 내려받을 수 있습니다.",
            conflict_message="검토가 끝난 기획서만 보고서를 내려받을 수 있습니다."
        )

        export = await self.report_export_repo.get_latest_by_job(report_job_id)
        if export is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "검토 보고서 PDF가 아직 만들어지지 않았습니다.")

        url = await self.s3_service.get_download_url(export.export_file_path)

        return ReportExportDownloadDTO(
            download_url=url,
            file_name=os.path.basename(export.export_file_path),
            expires_in=DOWNLOAD_URL_EXPIRES_IN
        )

    # 2. 검토 결과 조회 (결과 화면: 종합 점수, 항목별 점수, 보완할 점, 보고서 미리보기)
    async def get_result(self, user_id: int, report_job_id: int) -> ReportResultDTO:
        job = await self._get_completed_job(
            user_id, report_job_id,
            forbidden_message="본인의 검토 결과만 볼 수 있습니다.",
            conflict_message="검토가 끝난 기획서만 결과를 볼 수 있습니다."
        )

        export = await self.report_export_repo.get_latest_by_job(report_job_id)
        if export is None or not export.export_result_json:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "검토 결과가 아직 저장되지 않았습니다.")

        result = ReportAiResult.model_validate(export.export_result_json)
        llm = result.llm
        grades = {g.item_key: g.grade for g in result.grades}

        items = [
            ReportResultItemDTO(
                item_key=item.item_key,
                label=ITEM_LABELS.get(item.item_key, item.item_key),
                short_label=ITEM_SHORT_LABELS.get(item.item_key, item.item_key),
                score=item_score(item.score),
                grade=grades.get(item.item_key, ""),
                judgment=item.evidence.judgment,
                strengths=item.strengths,
                gaps=item.gaps,
            )
            for item in llm.items
        ]

        # 보고서 PDF 용량 (화면의 "PDF · 2.4MB" 표시용, 못 읽어도 결과는 보여 줌)
        pdf_size = None
        try:
            head = await self.s3_service.s3_client.head_object(Bucket=AWS_S3_BUCKET, Key=export.export_file_path)
            pdf_size = head.get("ContentLength")
        except Exception:
            pass

        # 원본 미리보기 주소: PDF·이미지(PNG/JPG)만 브라우저에서 바로 볼 수 있음 (DOCX는 None)
        original_url = None
        file_type = job.report_job_file_type
        if file_type == "pdf" or file_type in IMAGE_FILE_TYPES:
            params = {"Bucket": AWS_S3_BUCKET, "Key": job.report_job_file_path}   # PDF는 기존과 같음
            if file_type in IMAGE_FILE_TYPES:
                # 이미지는 저장된 Content-Type 에 기대지 않고, 열 때 image/png|jpeg + inline 으로 고정
                params["ResponseContentType"] = "image/png" if file_type == "png" else "image/jpeg"
                params["ResponseContentDisposition"] = "inline"
            try:
                original_url = await self.s3_service.s3_client.generate_presigned_url(
                    "get_object",
                    Params=params,
                    ExpiresIn=DOWNLOAD_URL_EXPIRES_IN,
                )
            except Exception:
                pass

        # 검토 보고서 PDF 미리보기 주소: 결과 화면에서 내려받는 PDF와 똑같이 보여 주기용 (inline, 못 만들면 null)
        pdf_preview_url = None
        try:
            pdf_preview_url = await self.s3_service.s3_client.generate_presigned_url(
                "get_object",
                Params={
                    "Bucket": AWS_S3_BUCKET,
                    "Key": export.export_file_path,
                    "ResponseContentType": "application/pdf",
                    "ResponseContentDisposition": "inline",
                },
                ExpiresIn=DOWNLOAD_URL_EXPIRES_IN,
            )
        except Exception:
            pass

        # 연결한 상권 분석 (없거나 못 읽으면 null, 결과 화면은 그대로 보여 준다)
        linked_analysis = await self._get_linked_analysis(job)

        # 검토 때 저장해 둔 상권 비교 (연결 안 했거나 예전 결과면 null)
        area_comparison = None
        raw_comparison = export.export_result_json.get("area_comparison")
        if raw_comparison:
            try:
                area_comparison = AreaComparison.model_validate(raw_comparison)
            except Exception:
                pass

        # 검토 때 저장해 둔 재무 점검 적합성 (예전 결과면 없음 → fit 은 null)
        fit_by_label = {
            f["label"]: {k: f.get(k) for k in ("fit", "fit_reason", "fix")}
            for f in (export.export_result_json.get("finance_fit") or []) if isinstance(f, dict) and "label" in f
        }

        return ReportResultDTO(
            report_job_id=report_job_id,
            file_name=job.report_job_file_name,
            file_type=job.report_job_file_type,
            business_item=llm.business_item,
            reviewed_at=job.report_job_completed_at,
            total_score=result.total_score,
            total_grade=total_grade(result.total_score),
            summary=llm.summary,
            key_strengths=llm.key_strengths,
            items=items,
            suggestions=[ReportResultSuggestionDTO(**s.model_dump()) for s in llm.suggestions],
            finance_checks=[
                ReportResultFinanceDTO(**c.model_dump(), **fit_by_label.get(c.label, {}))
                for c in result.finance_checks
            ],
            notices=[ReportResultNoticeDTO(**n.model_dump()) for n in result.notices],
            missing_items=[ReportResultItemNoticeDTO(**m.model_dump()) for m in result.missing_items],
            short_items=[ReportResultItemNoticeDTO(**w.model_dump()) for w in result.short_items],
            weak_items=[ReportResultItemNoticeDTO(**w.model_dump()) for w in result.weak_items],
            finance_empty=result.finance_empty,
            finance_checklist=result.finance_checklist,
            finance_missing_summary=finance_missing_summary(result.finance_checks),
            final_opinion=llm.final_opinion,
            pdf_file_name=os.path.basename(export.export_file_path),
            pdf_size=pdf_size,
            original_url=original_url,
            pdf_preview_url=pdf_preview_url,
            linked_analysis=linked_analysis,
            area_comparison=area_comparison,
        )

    # 검토 시작 때 연결한 상권 분석 요약 (연결 안 했으면 None)
    async def _get_linked_analysis(self, job: ReportJob) -> LinkedAnalysisDTO | None:
        if job.report_job_analysis_id is None or self.analysis_repo is None:
            return None
        try:
            found = await self.analysis_repo.get_owned(job.report_job_analysis_id, job.user_id)
            if found is None:
                return None
            a, inp = found

            def num(v):
                return float(v) if v is not None else None

            def hhmm(t):
                return t.strftime("%H:%M") if t else None

            return LinkedAnalysisDTO(
                analysis_id=a.analysis_id,
                input_id=inp.input_id,
                area_code=inp.input_trdar_cd,
                area_name=(find_trdar(inp.input_trdar_cd) or {}).get("name"),
                region=_region_label(inp.input_trdar_cd),
                industry=industry_name(inp.input_industry_small),
                industry_code=inp.input_industry_small,
                saved_at=a.analysis_created_at,
                score=analysis_score(a),
                grade=a.analysis_grade,
                sub_scores=LinkedAnalysisSubScoresDTO(
                    sales=num(a.analysis_sales_score),
                    competition=num(a.analysis_competition_score),
                    customer=num(a.analysis_customer_score),
                    time=num(a.analysis_time_score),
                    closure=num(a.analysis_closure_score),
                    stability=num(a.analysis_stability_score),
                ),
                predicted_sales=a.analysis_predicted_sales,
                predict_quarter=a.analysis_predict_quarter,
                key_indicators=[KeyIndicatorDTO(**i) for i in build_key_indicators(a)],
                inputs=LinkedAnalysisInputsDTO(
                    target_ages=inp.input_target_ages,
                    target_gender=inp.input_target_gender,
                    opening_time=hhmm(inp.input_opening_time),
                    closing_time=hhmm(inp.input_closing_time),
                    operating_days=inp.input_operating_days,
                    is_franchise=inp.input_is_franchise,
                    franchise_brand=inp.input_franchise_brand,
                    store_size=inp.input_store_size,
                    deposit_budget=inp.input_deposit_budget,
                    monthly_rent_max=inp.input_monthly_rent_max,
                    interior_budget_max=inp.input_interior_budget_max,
                ),
            )
        except Exception:
            return None

    # 원본 파일 바이트 (본인 확인만, COMPLETED 여부는 따지지 않음). 브라우저 DOCX 미리보기용
    async def get_original_file(self, user_id: int, report_job_id: int) -> tuple[bytes, str]:
        job = await self.report_job_repo.get_by_id(report_job_id)

        if job is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "검토 요청을 찾을 수 없습니다.")
        if job.user_id != user_id:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "본인의 검토 요청만 볼 수 있습니다.")

        try:
            obj = await self.s3_service.s3_client.get_object(Bucket=AWS_S3_BUCKET, Key=job.report_job_file_path)
            content = await obj["Body"].read()
        except Exception:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "원본 파일을 찾을 수 없습니다.")

        return content, job.report_job_file_type

    # 본인 요청인지, 검토가 끝났는지 확인 (다운로드·결과 조회에서 같이 사용, 안내 문구만 다름)
    async def _get_completed_job(
        self,
        user_id: int,
        report_job_id: int,
        forbidden_message: str,
        conflict_message: str
    ) -> ReportJob:
        job = await self.report_job_repo.get_by_id(report_job_id)

        if job is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "검토 요청을 찾을 수 없습니다.")
        if job.user_id != user_id:
            raise HTTPException(status.HTTP_403_FORBIDDEN, forbidden_message)
        if job.report_job_status != ReportStatus.COMPLETED:
            raise HTTPException(status.HTTP_409_CONFLICT, conflict_message)

        return job


# 레포지토리 주입 팩토리 함수
def get_report_export_service(
        report_export_repo: ReportExportRepository = Depends(get_report_export_repository),
        report_job_repo: ReportJobRepository = Depends(get_report_job_repository),
        s3_service: S3Service = Depends(get_s3_service),
        analysis_repo: ReportAnalysisRepository = Depends(get_report_analysis_repository)
    ):
    return ReportExportService(report_export_repo, report_job_repo, s3_service, analysis_repo)
