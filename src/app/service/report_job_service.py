import asyncio
import hashlib
import io
import logging
import os
import re
import traceback
import unicodedata
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy.exc import DBAPIError, ProgrammingError
from fastapi import Depends, HTTPException, UploadFile, status

from app.enum.report_enum import ReportStatus
from app.enum.s3_enum import S3Folder
from app.infrastructure.postgresql import AsyncSessionLocal
from app.model.report_job_model import ReportJob
from app.repository.report_analysis_repository import ReportAnalysisRepository, get_report_analysis_repository
from app.repository.report_export_repository import ReportExportRepository
from app.repository.report_job_repository import ReportJobRepository, get_report_job_repository
from app.schema.common_schema import PageResponseDTO
from app.schema.report_compare_schema import AreaCompareRow, AreaComparison, AreaCompareHighlight, AreaCompareInsight
from app.schema.report_job_schema import AreaMismatchDTO, PlanInsufficientDTO, ReportAnalysisOptionDTO, ReportJobResponseDTO, ReportStartResponseDTO
from app.service.report_ai_service import MODEL_VERSION, PRIORITY_ORDER, analyze_report, looks_like_business_plan
from app.service.report_narrative_service import write_final_opinion
from app.service.s3_service import AWS_S3_BUCKET, S3Service, get_s3_service
from app.schema.report_ai_schema import Suggestion
from app.util.report_area_compare_util import build_area_suggestions, format_quarter
from app.util.report_area_rows_util import assemble_comparison, build_area_detail
from app.util.report_final_opinion_util import add_area_scope_to_opinion
from app.util.report_analysis_util import analysis_summary, screen_industry_name
from app.util.report_area_source_util import check_comparable
from app.util.report_area_util import ensure_log_output, judge_area
from app.util.report_pdf_util import build_report_pdf
from app.util.report_finance_fit_util import build_finance_fit
from app.util.report_score_util import apply_area_adjustment, apply_finance_cap, apply_verification_caps
from app.util.report_text_util import extract_report_text, has_enough_text
from app.util.report_unreadable_util import has_unreadable_signal
from app.util.trdar_util import find_trdar

log = ensure_log_output(logging.getLogger(__name__))

ALLOWED_FILE_TYPES = {"pdf", "docx", "png", "jpg", "jpeg"}   # 기획서 허용 형식 (이미지는 베타, hwp는 팀 결정 후 추가)
IMAGE_FILE_TYPES = {"png", "jpg", "jpeg"}
MAX_FILE_SIZE = 10 * 1024 * 1024            # 10MB (s3_api와 동일)
ANALYSIS_OPTION_LIMIT = 20                  # 연결할 상권 분석 목록 최대 개수
# 시작 전·실패·완료된 것만 삭제 가능 (진행 중인 검토는 백그라운드 작업이 돌고 있어서 막는다)
DELETABLE_STATUSES = {ReportStatus.PENDING, ReportStatus.FAILED, ReportStatus.COMPLETED}
# 검토 중 서버가 꺼지면 '처리 중'에 멈춰서 영원히 못 지우므로, 시작 후 이 시간이 지나도 처리 중이면 멈춘 것으로 보고 삭제를 허용한다
STUCK_AFTER = timedelta(minutes=10)


# 예외처리
# 트랜잭션 관리
class ReportJobService:

    def __init__(
        self,
        report_job_repo: ReportJobRepository,
        s3_service: S3Service,
        analysis_repo: ReportAnalysisRepository | None = None,
    ):
        self.report_job_repo = report_job_repo
        self.analysis_repo = analysis_repo
        self.s3_service = s3_service

    # 1. 기획서 업로드 → S3 저장 → report_job 생성 (status: PENDING)
    async def upload(self, user_id: int, file: UploadFile) -> ReportJobResponseDTO:
        # Mac에서 올린 한글 파일 이름(자모가 쪼개진 NFD)을 일반 형태(NFC)로 맞춘다.
        file_name = unicodedata.normalize("NFC", os.path.basename(file.filename or ""))
        file_type = os.path.splitext(file_name)[1].lower().lstrip(".")   # "카페.PDF" → "pdf"

        if file_type not in ALLOWED_FILE_TYPES:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "PDF, DOCX, PNG, JPG 파일만 업로드할 수 있습니다.")

        content = await file.read()
        if not content:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "빈 파일은 업로드할 수 없습니다.")
        if len(content) > MAX_FILE_SIZE:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "파일은 10MB 이하만 업로드할 수 있습니다.")

        file_hash = hashlib.sha256(content).hexdigest()
        page_count = count_pdf_pages(content) if file_type == "pdf" else (1 if file_type in IMAGE_FILE_TYPES else None)

        # 위에서 끝까지 읽었으니 처음으로 되돌린 뒤 S3에 올린다.
        await file.seek(0)
        uploaded = await self.s3_service.upload_file(file=file, folder=S3Folder.REPORT.value)

        report_job_id = await self.report_job_repo.create_job({
            "user_id": user_id,
            "report_job_file_name": file_name,
            "report_job_file_type": file_type,
            "report_job_file_size": len(content),
            "report_job_file_path": uploaded.file_key,
            "report_job_page_count": page_count,
            "report_job_file_hash": file_hash,
            "report_job_status": ReportStatus.PENDING,
        })

        job = await self.report_job_repo.get_by_id(report_job_id)
        return ReportJobResponseDTO.model_validate(job)

    # 2. 검토 시작 (PENDING → FILE_CHECK). 실제 검토는 api에서 백그라운드로 실행
    # analysis_id가 있으면 연결한 상권과 기획서의 지역·업종을 비교한다 (force=True면 비교 생략)
    async def start(
        self, user_id: int, report_job_id: int, analysis_id: int | None = None, force: bool = False
    ) -> ReportStartResponseDTO:
        job = await self._get_owned_job(user_id, report_job_id)

        if job.report_job_status != ReportStatus.PENDING:
            raise HTTPException(status.HTTP_409_CONFLICT, "이미 시작했거나 끝난 검토입니다.")

        log.info("[검토 시작] job=%s analysis_id=%s force=%s", report_job_id, analysis_id, force)
        notices: list[str] = []
        # 매출 데이터가 없는 상권은 비교(B 양식)를 만들 수 없다. 연결하지 않고 '기획서만 검토'와 같게 진행한다.
        # (지역·업종 불일치 확인도 연결을 전제로 하므로 건너뛴다. 없는 분석은 아래에서 그대로 404)
        if analysis_id is not None:
            linked = await self.analysis_repo.get_owned(analysis_id, user_id)
            if linked is not None:
                summary = analysis_summary(*linked)
                comparable, reason = check_comparable(linked[0], summary["region_detail"], summary["industry_name"])
                if not comparable:
                    log.info("[검토 시작] 비교할 수 없는 상권이라 연결 없이 진행 job=%s analysis_id=%s 사유=%s",
                             report_job_id, analysis_id, reason)
                    analysis_id = None

        # 같은 파일·같은 상권 연결로 이미 끝난 검토가 있으면 새로 검토하지 않고 그 결과를 돌려준다.
        # 방금 올린 요청은 지워서 마이페이지 목록에 같은 기록이 두 번 남지 않게 한다.
        if job.report_job_file_hash:
            done = await self.report_job_repo.find_completed_same(
                user_id, job.report_job_file_hash, analysis_id, report_job_id
            )
            if done is not None:
                log.info("[검토 시작] 같은 파일·상권으로 끝난 검토 재사용 job=%s → 기존 job=%s", report_job_id, done.report_job_id)
                await self.delete_job(user_id, report_job_id)
                response = ReportStartResponseDTO.model_validate(done)
                response.reused = True
                return response

        if analysis_id is not None:
            notices = await self._check_linked_analysis(user_id, job, analysis_id, force)
            # 불일치 검사를 통과했으니 어떤 상권 분석과 연결했는지 저장한다. (결과 화면의 상권 비교용)
            await self.report_job_repo.set_analysis_id(report_job_id, analysis_id)

        await self.report_job_repo.update_status(report_job_id, ReportStatus.FILE_CHECK)

        job = await self.report_job_repo.get_by_id(report_job_id)
        response = ReportStartResponseDTO.model_validate(job)
        response.area_notices = notices
        return response

    # 2-1. 다시 검토하기 (FAILED → FILE_CHECK). 오류 화면의 '다시 검토하기' 버튼
    async def retry(self, user_id: int, report_job_id: int) -> ReportJobResponseDTO:
        job = await self._get_owned_job(user_id, report_job_id)

        if job.report_job_status != ReportStatus.FAILED:
            raise HTTPException(status.HTTP_409_CONFLICT, "실패한 검토만 다시 시도할 수 있습니다.")

        await self.report_job_repo.reset_for_retry(report_job_id)

        job = await self.report_job_repo.get_by_id(report_job_id)
        return ReportJobResponseDTO.model_validate(job)

    # 2-2. 연결할 상권 분석 목록 (최신순)
    async def get_analysis_options(self, user_id: int) -> list[ReportAnalysisOptionDTO]:
        rows = await self.analysis_repo.list_by_user(user_id, ANALYSIS_OPTION_LIMIT)
        options = []
        for analysis, inp in rows:
            summary = analysis_summary(analysis, inp)
            # 상권 비교에 쓰는 이름은 검토 결과(build_area_comparison)와 같은 값으로 판정한다
            comparable, reason = check_comparable(analysis, summary["region_detail"], summary["industry_name"])
            options.append(ReportAnalysisOptionDTO(
                analysis_id=analysis.analysis_id,
                created_at=analysis.analysis_created_at,
                comparable=comparable,
                not_comparable_reason=reason,
                **summary,
            ))
        return options

    # 연결한 상권 분석이 본인 것인지 확인하고 기획서와 비교한다.
    # 막아야 하면 AreaMismatch, 아니면 화면에 알릴 안내 문구 목록을 돌려준다. (force면 막기 판단만 건너뜀)
    async def _check_linked_analysis(self, user_id: int, job: ReportJob, analysis_id: int, force: bool) -> list[str]:
        found = await self.analysis_repo.get_owned(analysis_id, user_id)
        if found is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "상권 분석을 찾을 수 없습니다.")

        _, inp = found
        area = find_trdar(inp.input_trdar_cd)

        obj = await self.s3_service.s3_client.get_object(Bucket=AWS_S3_BUCKET, Key=job.report_job_file_path)
        content = await obj["Body"].read()
        text = await asyncio.to_thread(extract_report_text, content, job.report_job_file_type)

        # 사업계획서인지 먼저 본다. 글자를 못 읽었거나 사업계획서가 아니면 상권 비교(지역·업종 안내)를 하지 않고,
        # 바로 이어지는 검토 단계에서 '사업계획서가 아님' 안내가 뜨게 한다.
        if not has_enough_text(text) or not looks_like_business_plan(text):
            log.info("[검토 시작] 사업계획서가 아니거나 글자를 읽지 못해 상권 비교를 건너뜀 job=%s", job.report_job_id)
            return []

        judgment = judge_area(
            text,
            analysis_gu=area["gu"] if area else "",
            analysis_dong=area["dong"] if area else "",
            analysis_place=area["name"] if area else "",
            analysis_industry=screen_industry_name(inp.input_industry_small),
            analysis_industry_code=inp.input_industry_small,   # DB 에는 업종 코드가 그대로 저장돼 있다
            file_name=job.report_job_file_name,
            force=force,
        )
        if judgment.mismatch:
            raise AreaMismatch(AreaMismatchDTO(**judgment.mismatch))
        return judgment.notices

    # 3. 검토 상태 조회 (진행 모달이 2~3초마다 호출)
    async def get_job(self, user_id: int, report_job_id: int) -> ReportJobResponseDTO:
        job = await self._get_owned_job(user_id, report_job_id)
        return ReportJobResponseDTO.model_validate(job)

    # 4. 내 검토 요청 목록 (마이페이지)
    async def get_my_jobs(self, user_id: int, page: int, size: int) -> PageResponseDTO[ReportJobResponseDTO]:
        offset = (page - 1) * size
        jobs = await self.report_job_repo.get_by_user(user_id, offset, size)
        total = await self.report_job_repo.count_by_user(user_id)

        return PageResponseDTO(
            total_count=total,
            total_pages=(total + size - 1) // size,
            offset=offset,
            limit=size,
            items=[ReportJobResponseDTO.model_validate(j) for j in jobs]
        )

    # 5. 검토 요청 삭제 (업로드 화면의 '삭제' 버튼)
    async def delete_job(self, user_id: int, report_job_id: int) -> None:
        job = await self._get_owned_job(user_id, report_job_id)

        is_stuck = datetime.now(timezone.utc) - job.report_job_created_at > STUCK_AFTER
        if job.report_job_status not in DELETABLE_STATUSES and not is_stuck:
            raise HTTPException(status.HTTP_409_CONFLICT, "검토가 진행 중인 요청은 삭제할 수 없습니다. 10분이 지나도 끝나지 않으면 삭제할 수 있어요.")

        # 원본 기획서 + 검토 보고서 PDF 파일을 S3에서 지운다 (완료된 검토는 보고서가 있음)
        file_paths = [job.report_job_file_path] + await self.report_job_repo.get_export_paths(report_job_id)
        for path in file_paths:
            try:
                await self.s3_service.delete_file(path)
            except Exception:
                pass   # S3에 파일이 없어도 DB 기록은 지운다.

        # 검토 결과(report_export) → 검토 요청(report_job) 순서로 완전 삭제
        await self.report_job_repo.delete_job(report_job_id)

    # 본인 요청인지 확인
    async def _get_owned_job(self, user_id: int, report_job_id: int) -> ReportJob:
        job = await self.report_job_repo.get_by_id(report_job_id)

        if job is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "검토 요청을 찾을 수 없습니다.")
        if job.user_id != user_id:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "본인의 검토 요청만 볼 수 있습니다.")

        return job


# PDF 쪽수 세기 (pypdf가 없거나 읽을 수 없는 파일이면 None)
def count_pdf_pages(content: bytes) -> int | None:
    try:
        from pypdf import PdfReader
        return len(PdfReader(io.BytesIO(content)).pages)
    except Exception:
        return None


# 백그라운드 검토 작업
# 응답을 보낸 뒤에 실행되므로 요청용 DB 세션을 쓰지 않고 새로 연다.
# 1단계 파일 확인 → 2단계 Gemini 검토 → 3단계 검토 보고서 PDF 생성·S3 저장 → 완료
async def run_report_review(report_job_id: int, s3_service: S3Service) -> None:
    async with AsyncSessionLocal() as db:
        repo = ReportJobRepository(db)
        export_repo = ReportExportRepository(db)
        try:
            job = await repo.get_by_id(report_job_id)

            # 1단계: 파일 확인 (FILE_CHECK는 start에서 이미 설정됨)
            # S3에서 원본을 받아 문서 로더로 텍스트를 뽑는다.
            obj = await s3_service.s3_client.get_object(Bucket=AWS_S3_BUCKET, Key=job.report_job_file_path)
            content = await obj["Body"].read()
            text = await asyncio.to_thread(extract_report_text, content, job.report_job_file_type)

            if not has_enough_text(text):
                if job.report_job_file_type in IMAGE_FILE_TYPES:
                    raise ReviewFailed("이미지에서 기획서 글자를 충분히 읽지 못했어요. 사업계획서 화면을 글씨가 잘 보이게 캡처해 다시 올리거나, PDF·DOCX로 올려 주세요.")
                raise ReviewFailed("글자를 읽을 수 없는 파일입니다. 스캔 이미지가 아닌, 글자가 들어 있는 PDF·DOCX로 다시 올려 주세요.")

            # 2단계: AI 검토 (Gemini)
            await repo.update_status(report_job_id, ReportStatus.AI_REVIEW)
            unreadable_source = await asyncio.to_thread(has_unreadable_signal, content, job.report_job_file_type, text)
            result = await analyze_with_retry(text, unreadable_source)

            if result.llm.status == "UNAVAILABLE":
                raise ReviewFailed(f"{result.llm.unavailable_reason}\n{result.llm.guide}".strip()   # 사유와 안내는 줄을 나눠 보여 준다
                                   or "사업계획서로 검토할 수 없는 문서입니다.")

            # 3단계: 검토 결과 정리 → 상권 비교·재무 적합성 계산 → 검토 보고서 PDF 만들기 → S3 저장 → report_export 기록
            #  (PDF 에 두 값이 들어가야 해서 PDF 보다 먼저 계산한다)
            await repo.update_status(report_job_id, ReportStatus.SUMMARIZING)
            result = apply_finance_cap(result)   # 재무 불일치 시 수익성 최대 '보통' (합의 기준)
            result = apply_verification_caps(result, text)   # 5단계(100점)는 수익성·위험 관리 검증을 통과해야 받는다
            result_json = result.model_dump(mode="json")
            # 연결한 상권 분석이 있으면 상권 비교를 같이 저장한다. (실패해도 검토는 계속, 없으면 None)
            area_comparison = await build_area_comparison(db, job, text, result.llm.finance)
            result_json["area_comparison"] = area_comparison
            # 상권 비교 결과를 항목 점수에 반영한 '상권 반영 점수' (완성도 점수·등급은 그대로). 감점 사유는 항목의 '보완할 점'에 더해진다.
            area_adjustment = None
            if area_comparison:
                try:
                    area_adjustment = apply_area_adjustment(result, area_comparison)
                    result_json["llm"]["items"] = [i.model_dump(mode="json") for i in result.llm.items]
                except Exception:
                    traceback.print_exc()
            result_json["area_adjustment"] = area_adjustment
            # 재무 점검의 내용 기준 적합성 (기획서 글이 필요해서 검토 때 계산해 둔다. 실패해도 검토는 계속, 값은 None)
            finance_fit = None
            try:
                finance_fit = build_finance_fit(result.llm.finance, result.finance_checks, text)
            except Exception:
                traceback.print_exc()
            result_json["finance_fit"] = finance_fit
            # 상권을 연결했으면 상권 비교의 보완점(우선순위 높은 2~3개)을 개선 제안에 '보통'으로 더한다 ([상권] 태그). 연결 안 했으면 그대로.
            if area_comparison:
                try:
                    extra = [Suggestion(**s) for s in build_area_suggestions(area_comparison.get("rows") or [], recalc=area_comparison.get("recalc"))]
                    if extra:
                        # 같은 우선순위 안에서는 [상권] 제안이 위로 오게 한다
                        result.llm.suggestions = sorted(result.llm.suggestions + extra,
                                                        key=lambda s: (PRIORITY_ORDER[s.priority], not s.problem.startswith("[상권]")))
                        result_json["llm"]["suggestions"] = [s.model_dump(mode="json") for s in result.llm.suggestions]
                except Exception:
                    traceback.print_exc()
            # 모델 모드: 2~5번(항목·재무·상권·개선 제안)을 모두 종합한 최종 의견으로 다시 쓴다.
            #  상권 비교·재무 내용 기준은 여기서 계산되므로 그 뒤에 만든다. PDF·DB·화면이 같은 문장을 쓰도록 result_json 도 맞춘다.
            #  실패해도 검토는 계속한다 (이전 문장 그대로).
            if result.prompt_version == MODEL_VERSION:
                try:
                    opinion = await write_final_opinion(result, text, area_comparison, finance_fit)
                    if opinion:
                        result.llm.final_opinion = opinion
                        result_json["llm"]["final_opinion"] = opinion
                except Exception:
                    traceback.print_exc()
            # 상권 연결 여부가 최종 의견에서도 드러나게 한 문장을 더한다 (연결 O: 맨 끝에 반영 문장 / 연결 X: 마지막 문단 앞에 미포함 안내)
            if result.llm.final_opinion:
                opinion = add_area_scope_to_opinion(result.llm.final_opinion, bool(area_comparison))
                result.llm.final_opinion = opinion
                result_json["llm"]["final_opinion"] = opinion
            # 한계 안내용 상권 자료 기준 분기 (상권을 연결하지 않았으면 None)
            data_quarter, predict_quarter = await area_quarters(db, job) if area_comparison else (None, None)
            export_key = await save_report_pdf(
                s3_service, result, job.report_job_file_name,
                finance_fit=finance_fit, area_comparison=area_comparison, area_adjustment=area_adjustment,
                data_source=AREA_DATA_SOURCE, data_quarter=data_quarter, predict_quarter=predict_quarter,
            )
            await export_repo.create_export(report_job_id, export_key, result_json)

            await repo.update_status(report_job_id, ReportStatus.COMPLETED)

        except ReviewFailed as e:
            await db.rollback()
            await repo.update_status(report_job_id, ReportStatus.FAILED, str(e))

        except Exception as e:
            print(f"[REPORT_FAIL] job={report_job_id} {type(e).__name__}: {e}")
            traceback.print_exc()   # 원인은 서버 터미널에서 확인
            await db.rollback()
            await repo.update_status(report_job_id, ReportStatus.FAILED, failure_message(e))


# 연결한 상권 분석과 기획서를 비교한 값 (areaComparison). 연결 안 했거나 실패하면 None
#  - 필수 조건(지역·업종) 2줄: 검토 시작 때 쓴 judge_area 판단을 다시 써서 만든다 (글자 비교만 해서 Gemini는 쓰지 않음)
#  - 상세 조건: util/report_area_compare_util.build_detail_comparison (팀장님 작성 예정, 지금은 빈 값)
async def build_area_comparison(db, job: ReportJob, text: str, finance=None) -> dict | None:
    if job.report_job_analysis_id is None:
        return None
    try:
        found = await ReportAnalysisRepository(db).get_owned(job.report_job_analysis_id, job.user_id)
        if found is None:
            return None
        analysis, inp = found

        area = find_trdar(inp.input_trdar_cd)
        judgment = judge_area(
            text,
            analysis_gu=area["gu"] if area else "",
            analysis_dong=area["dong"] if area else "",
            analysis_place=area["name"] if area else "",
            analysis_industry=screen_industry_name(inp.input_industry_small),
            analysis_industry_code=inp.input_industry_small,   # DB 에는 업종 코드가 그대로 저장돼 있다
            file_name=job.report_job_file_name,
            force=True,   # 막지 않고 일치 여부 플래그만 받는다
        )

        def required_row(key: str, label: str, analysis_value: str, note: str | None, plan_value: str, mismatch: bool,
                         plan_note: str | None = None):
            return AreaCompareRow(
                group="required", key=key, label=label,
                analysis_value=analysis_value, analysis_note=note,
                plan_value=plan_value or None, plan_note=plan_note or None,
                result="MISSING" if not plan_value else ("DIFF" if mismatch else "MATCH"),
            )

        rows = [
            required_row("region", "지역", _region_label(inp.input_trdar_cd),
                         area["name"] if area else None, judgment.plan_region, judgment.region_mismatch,
                         plan_note=judgment.region_note),
            required_row("industry", "업종", screen_industry_name(inp.input_industry_small), None,
                         judgment.plan_industry, judgment.industry_mismatch),
        ]

        built = build_area_detail(text, analysis, area["name"] if area else None, screen_industry_name(inp.input_industry_small), finance)
        if built["reason"]:
            # 필수 필드가 없으면 상권 기반 보고서(B)를 만들지 않고 미연결(A) 양식으로 둔다
            print(f"[REPORT_AREA] 상권 비교 생략(A 양식으로 폴백): {built['reason']}")
            return None
        comparison = assemble_comparison(rows, built)
        return comparison.model_dump(mode="json", by_alias=True)
    except Exception:
        traceback.print_exc()   # 상권 비교가 실패해도 검토 전체는 실패시키지 않는다
        return None


# 한계 안내에 쓸 상권 자료 출처 이름. 상권 수치(매출·점포 등)의 출처 이름이 코드·설정 어디에도 정해져 있지 않아서
# 추측하지 않고 None 으로 둔다 (None 이면 PDF 에서 '출처의 기준 분기 자료' 문장을 뺀다). 확정되면 여기에 넣는다.
AREA_DATA_SOURCE: str | None = None


# 연결한 상권 분석의 자료 기준 분기 (analysis_data_quarter, 예: "20253" → "2025년 3분기"). 없거나 못 읽으면 None
async def area_quarters(db, job: ReportJob) -> tuple[str | None, str | None]:
    """(자료 기준 분기, 예측 분기). 예: ("2025년 4분기", "2026년 1분기"). 없거나 못 읽으면 None"""
    if job.report_job_analysis_id is None:
        return None, None
    try:
        found = await ReportAnalysisRepository(db).get_owned(job.report_job_analysis_id, job.user_id)
        analysis = found[0] if found else None
        return (format_quarter(getattr(analysis, "analysis_data_quarter", None)),
                format_quarter(getattr(analysis, "analysis_predict_quarter", None)))
    except Exception:
        traceback.print_exc()
        return None, None


async def area_data_quarter(db, job: ReportJob) -> str | None:
    return (await area_quarters(db, job))[0]


# 검토 결과로 보고서 PDF를 만들어 S3에 올리고, 저장된 S3 경로(key)를 돌려준다.
#  finance_fit · area_comparison · data_source · data_quarter 는 보고서 PDF 의 재무 적합성·상권 비교·한계 안내용 (없으면 None)
async def save_report_pdf(s3_service: S3Service, result, source_file_name: str,
                          finance_fit=None, area_comparison=None, area_adjustment=None,
                          data_source: str | None = None, data_quarter: str | None = None,
                          predict_quarter: str | None = None) -> str:
    pdf_bytes = await asyncio.to_thread(
        build_report_pdf, result, source_file_name,
        finance_fit=finance_fit, area_comparison=area_comparison, area_adjustment=area_adjustment,
        data_source=data_source, data_quarter=data_quarter, predict_quarter=predict_quarter,
    )

    stem = os.path.splitext(source_file_name)[0]
    today = datetime.now().strftime("%Y/%m/%d")
    export_key = f"{S3Folder.REPORT.value}/{today}/export/{uuid.uuid4()}/검토보고서_{stem}.pdf"
    await s3_service.s3_client.put_object(
        Bucket=AWS_S3_BUCKET,
        Key=export_key,
        Body=pdf_bytes,
        ContentType="application/pdf",
    )
    return export_key


# 상권 코드 → "강남구 신사동" (with_place면 "강남구 신사동 · 신사역 이면 골목")
def _region_label(trdar_cd: str, with_place: bool = False) -> str:
    area = find_trdar(trdar_cd)
    if area is None:
        return trdar_cd
    label = " ".join(p for p in (area["gu"], area["dong"]) if p)
    return f"{label} · {area['name']}" if with_place else label


# 기획서와 연결한 상권이 다를 때 (api에서 409 + data로 변환)
class AreaMismatch(Exception):
    def __init__(self, data: AreaMismatchDTO):
        self.data = data


# 상권 연결 없이 시작하는데 기획서 내용이 부족할 때 (api에서 409 + data로 변환)
class PlanInsufficient(Exception):
    def __init__(self, data: PlanInsufficientDTO):
        self.data = data


# 화면에 그대로 보여 줄 실패 사유가 있는 경우
class ReviewFailed(Exception):
    pass


# Gemini가 붐빌 때(503) 기다리는 시간(초). 이 간격으로 최대 3번 더 시도한다.
GEMINI_BUSY_RETRY_DELAYS = [15, 30, 60]


def is_gemini_busy(e: Exception) -> bool:
    text = str(e)
    return "503" in text or "UNAVAILABLE" in text or "overloaded" in text


def is_gemini_quota(e: Exception) -> bool:
    text = str(e)
    return "429" in text or "RESOURCE_EXHAUSTED" in text


# Gemini 검토 호출 (503이면 15초 → 30초 → 60초 기다렸다가 다시 시도, 그 외 오류는 바로 실패)
async def analyze_with_retry(text: str, unreadable_source: bool = False):
    for delay in GEMINI_BUSY_RETRY_DELAYS:
        try:
            return await analyze_report(text, unreadable_source)
        except Exception as e:
            if not is_gemini_busy(e):
                raise
            print(f"[report] Gemini 혼잡(503) → {delay}초 뒤 다시 시도")
            await asyncio.sleep(delay)
    return await analyze_report(text, unreadable_source)   # 마지막 시도 (실패하면 그대로 오류)


# 실패 원인에 맞는 안내 문구 (오류 화면·상태 조회에 그대로 표시)
def failure_message(e: Exception) -> str:
    if is_gemini_quota(e):
        return "오늘 AI 검토 사용량을 모두 사용했어요. 내일 다시 시도해 주세요."
    if is_gemini_busy(e):
        return "지금 AI 서버에 요청이 몰려 있어요. 잠시 후 '다시 검토하기'를 눌러 주세요."
    if isinstance(e, (FileNotFoundError, OSError)) or (isinstance(e, RuntimeError) and "PARAGRAPH_MODEL_DIR" in str(e)):
        return "검토 모델을 불러오지 못했습니다. 관리자에게 문의해 주세요."
    if isinstance(e, (ProgrammingError, DBAPIError)):
        return "데이터 저장 중 오류가 발생했습니다. 잠시 후 다시 시도해 주세요."
    return "AI 응답을 받지 못했습니다. 잠시 후 다시 시도해 주세요."


# 레포지토리 주입 팩토리 함수
def get_report_job_service(
        report_job_repo: ReportJobRepository = Depends(get_report_job_repository),
        s3_service: S3Service = Depends(get_s3_service),
        analysis_repo: ReportAnalysisRepository = Depends(get_report_analysis_repository)
    ):
    return ReportJobService(report_job_repo, s3_service, analysis_repo)
