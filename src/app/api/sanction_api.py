from fastapi import APIRouter, Depends

from app.schema.common_schema import ApiResponseDTO
from app.schema.user_schema import UserClaimDTO
from app.schema.user_sanction_schema import MySanctionDTO
from app.service.user_sanction_service import UserSanctionService, get_user_sanction_service
from app.dependencie.auth_dependency import get_current_user

# 회원용 제재 조회 (로그인 필요). 관리자용은 admin_sanction_api
router = APIRouter()


# 1. 내 정지 상태 (GET /sanctions/me) - 게시판 글쓰기 버튼 누를 때 정지 안내 팝업용
@router.get("/me", summary="내 정지 상태", response_model=ApiResponseDTO[MySanctionDTO])
async def get_my_sanction(
    user_claims: UserClaimDTO = Depends(get_current_user),
    service: UserSanctionService = Depends(get_user_sanction_service)
):
    data = await service.get_my_sanction(user_claims.user_id)
    return ApiResponseDTO(success=True, message="내 정지 상태 조회 성공", data=data)
