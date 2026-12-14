from fastapi import APIRouter, BackgroundTasks, Body, Depends, File, Query, UploadFile, status
from fastapi.responses import JSONResponse, StreamingResponse

from app.schema.common_schema import ApiResponseDTO
from app.schema.report_job_schema import ReportStartRequestDTO
from app.schema.user_schema import UserClaimDTO
from app.dependencie.auth_dependency import get_current_user
from app.dependencie.subscription_dependency import require_subscription
from app.service.report_export_service import ReportExportService, get_report_export_service
from app.service.report_job_service import (
    AreaMismatch, PlanInsufficient, ReportJobService, get_report_job_service, run_report_review
)

router = APIRouter()

ORIGINAL_CONTENT_TYPES = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
}


# 1. 기획서 업로드 (검토 요청 생성, status: PENDING)
@router.post(
    "/jobs",
    summary="기획서 업로드",
    response_model=ApiResponseDTO,
    status_code=status.HTTP_201_CREATED
)
async def upload_report_file(
    file: UploadFile = File(...),
    user_claims: UserClaimDTO = Depends(get_current_user),
    report_job_service: ReportJobService = Depends(get_report_job_service)
):
    job = await report_job_service.upload(user_claims.user_id, file)

    return ApiResponseDTO(
        success=True,
        message="기획서 업로드 성공",
        data=job
    )


# 2. 내 검토 요청 목록 (마이페이지, "/jobs/{report_job_id}"보다 위에 있어야 함)
@router.get(
    "/jobs",
    summary="내 검토 요청 목록 조회",
    response_model=ApiResponseDTO
)
async def get_my_report_jobs(
    page: int = Query(1, ge=1, description="페이지 번호"),
    size: int = Query(10, ge=1, le=50, description="페이지당 개수"),
    user_claims: UserClaimDTO = Depends(get_current_user),
    report_job_service: ReportJobService = Depends(get_report_job_service)
):
    paged_jobs = await report_job_service.get_my_jobs(user_claims.user_id, page, size)

    return ApiResponseDTO(
        success=True,
        message="검토 요청 목록 조회 성공",
        data=paged_jobs
    )


# 3. 검토 시작 (분석 시작하기 버튼, 검토는 백그라운드에서 진행)
@router.post(
    "/jobs/{report_job_id}/start",
    summary="기획서 검토 시작",
    response_model=ApiResponseDTO,
    status_code=status.HTTP_202_ACCEPTED
)
async def start_report_job(
    report_job_id: int,
    background_tasks: BackgroundTasks,
    body: ReportStartRequestDTO | None = Body(None),
    user_claims: UserClaimDTO = Depends(require_subscription),
    report_job_service: ReportJobService = Depends(get_report_job_service)
):
    body = body or ReportStartRequestDTO()
    try:
        job = await report_job_service.start(user_claims.user_id, report_job_id, body.analysis_id, body.force)
    except AreaMismatch as e:
        # HTTPException은 detail로만 나가서 data를 못 실으므로 ApiResponseDTO로 직접 409 응답
        mismatch = ApiResponseDTO(
            success=False,
            message="기획서와 연결한 상권이 달라요",
            data=e.data.model_dump(by_alias=True)
        )
        return JSONResponse(status_code=status.HTTP_409_CONFLICT, content=mismatch.model_dump())
    except PlanInsufficient as e:
        insufficient = ApiResponseDTO(
            success=False,
            message="기획서에 검토할 내용이 부족해요",
            data=e.data.model_dump()
        )
        return JSONResponse(status_code=status.HTTP_409_CONFLICT, content=insufficient.model_dump())
    # 이미 끝난 검토를 재사용한 경우는 백그라운드 검토를 돌리지 않는다
    if not job.reused:
        background_tasks.add_task(run_report_review, report_job_id, report_job_service.s3_service)

    return ApiResponseDTO(
        success=True,
        message="기획서 검토 시작",
        data=job
    )


# 4. 검토 상태 조회 (진행 모달이 2~3초마다 호출)
@router.get(
    "/jobs/{report_job_id}",
    summary="검토 상태 조회",
    response_model=ApiResponseDTO
)
async def get_report_job(
    report_job_id: int,
    user_claims: UserClaimDTO = Depends(get_current_user),
    report_job_service: ReportJobService = Depends(get_report_job_service)
):
    job = await report_job_service.get_job(user_claims.user_id, report_job_id)

    return ApiResponseDTO(
        success=True,
        message="검토 상태 조회 성공",
        data=job
    )


# 5. 검토 요청 삭제 (업로드 화면의 '삭제' 버튼)
@router.delete(
    "/jobs/{report_job_id}",
    summary="검토 요청 삭제",
    response_model=ApiResponseDTO
)
async def delete_report_job(
    report_job_id: int,
    user_claims: UserClaimDTO = Depends(get_current_user),
    report_job_service: ReportJobService = Depends(get_report_job_service)
):
    await report_job_service.delete_job(user_claims.user_id, report_job_id)

    return ApiResponseDTO(
        success=True,
        message="검토 요청 삭제 성공"
    )


# 6. 다시 검토하기 (오류 화면의 '다시 검토하기' 버튼, FAILED인 요청만 가능)
@router.post(
    "/jobs/{report_job_id}/retry",
    summary="기획서 다시 검토하기",
    response_model=ApiResponseDTO,
    status_code=status.HTTP_202_ACCEPTED
)
async def retry_report_job(
    report_job_id: int,
    background_tasks: BackgroundTasks,
    user_claims: UserClaimDTO = Depends(require_subscription),
    report_job_service: ReportJobService = Depends(get_report_job_service)
):
    job = await report_job_service.retry(user_claims.user_id, report_job_id)
    background_tasks.add_task(run_report_review, report_job_id, report_job_service.s3_service)

    return ApiResponseDTO(
        success=True,
        message="기획서 다시 검토 시작",
        data=job
    )


# 7. 검토 보고서 PDF 다운로드 링크 발급 (결과 화면의 'PDF 내려받기' 버튼, COMPLETED인 요청만 가능)
@router.get(
    "/jobs/{report_job_id}/export",
    summary="검토 보고서 PDF 다운로드 링크 발급",
    response_model=ApiResponseDTO
)
async def get_report_export_url(
    report_job_id: int,
    user_claims: UserClaimDTO = Depends(require_subscription),
    report_export_service: ReportExportService = Depends(get_report_export_service)
):
    download = await report_export_service.get_download_url(user_claims.user_id, report_job_id)

    return ApiResponseDTO(
        success=True,
        message="검토 보고서 다운로드 링크 발급 성공",
        data=download
    )


# 8. 검토 결과 조회 (결과 화면, COMPLETED인 요청만 가능)
@router.get(
    "/jobs/{report_job_id}/result",
    summary="검토 결과 조회",
    response_model=ApiResponseDTO
)
async def get_report_result_data(
    report_job_id: int,
    user_claims: UserClaimDTO = Depends(get_current_user),
    report_export_service: ReportExportService = Depends(get_report_export_service)
):
    result = await report_export_service.get_result(user_claims.user_id, report_job_id)

    return ApiResponseDTO(
        success=True,
        message="검토 결과 조회 성공",
        data=result
    )


# 9. 연결할 상권 분석 목록 (검토 시작 전 '상권 분석 연결' 선택용, 최신순)
@router.get(
    "/analyses",
    summary="연결할 상권 분석 목록 조회",
    response_model=ApiResponseDTO
)
async def get_report_analysis_options(
    user_claims: UserClaimDTO = Depends(get_current_user),
    report_job_service: ReportJobService = Depends(get_report_job_service)
):
    options = await report_job_service.get_analysis_options(user_claims.user_id)

    return ApiResponseDTO(
        success=True,
        message="상권 분석 목록 조회 성공",
        data=[o.model_dump(by_alias=True) for o in options]
    )


# 10. 원본 기획서 파일 (결과 화면 DOCX 미리보기용, 본인 요청이면 COMPLETED 여부와 상관없이 가능)
@router.get(
    "/jobs/{report_job_id}/original",
    summary="원본 기획서 파일 조회"
)
async def get_report_original_file(
    report_job_id: int,
    user_claims: UserClaimDTO = Depends(get_current_user),
    report_export_service: ReportExportService = Depends(get_report_export_service)
):
    content, file_type = await report_export_service.get_original_file(user_claims.user_id, report_job_id)

    return StreamingResponse(
        iter([content]),
        media_type=ORIGINAL_CONTENT_TYPES.get(file_type, "application/octet-stream"),
        headers={"Content-Disposition": "inline", "Content-Length": str(len(content))}
    )
