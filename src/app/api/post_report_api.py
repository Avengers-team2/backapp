from fastapi import APIRouter, Depends

from app.schema.common_schema import ApiResponseDTO
from app.schema.user_schema import UserClaimDTO
from app.schema.post_report_schema import PostReportCreateDTO, PostReportResponseDTO
from app.service.post_report_service import PostReportService, get_post_report_service
from app.dependencie.auth_dependency import get_current_user

# 회원 게시글 신고 (main.py에서 prefix="/post"로 등록 -> POST /post/{post_id}/report)
router = APIRouter()


# 1. 게시글 신고 (POST /post/{post_id}/report)
@router.post("/{post_id}/report", summary="게시글 신고", response_model=ApiResponseDTO[PostReportResponseDTO])
async def report_post(
    post_id: int,
    report: PostReportCreateDTO,
    user: UserClaimDTO = Depends(get_current_user),
    service: PostReportService = Depends(get_post_report_service)
):
    data = await service.report_post(user.user_id, post_id, report)
    return ApiResponseDTO(
        success=True,
        message="게시글 신고 완료",
        data=data
    )
