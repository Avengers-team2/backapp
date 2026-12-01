from fastapi import APIRouter, Depends, Response

from app.schema.common_schema import ApiResponseDTO
from app.schema.admin_schema import AdminLoginRequestDTO, AdminClaimDTO, AdminResponseDTO
from app.service.admin_auth_service import AdminAuthService, get_admin_auth_service
from app.dependencie.admin_dependency import require_admin, ADMIN_ACCESS_TOKEN_COOKIE
from app.util.admin_jwt_util import ADMIN_ACCESS_TOKEN_HOURS

router = APIRouter()


# 1. 관리자 로그인 (POST /admin/login)
@router.post("/login", response_model=ApiResponseDTO[None])
async def admin_login(
    login_data: AdminLoginRequestDTO,
    response: Response,
    service: AdminAuthService = Depends(get_admin_auth_service)
):
    access_token = await service.login(login_data)
    response.set_cookie(
        key=ADMIN_ACCESS_TOKEN_COOKIE, value=access_token,
        httponly=True, secure=False, samesite="lax",
        max_age=60 * 60 * ADMIN_ACCESS_TOKEN_HOURS
    )
    return ApiResponseDTO(success=True, message="관리자 로그인 성공")


# 2. 관리자 로그아웃 (POST /admin/logout)
@router.post("/logout", response_model=ApiResponseDTO[None])
async def admin_logout(response: Response):
    response.delete_cookie(ADMIN_ACCESS_TOKEN_COOKIE)
    return ApiResponseDTO(success=True, message="관리자 로그아웃")


# 3. 로그인한 관리자 정보 (GET /admin/me)
@router.get("/me", response_model=ApiResponseDTO[AdminResponseDTO])
async def get_admin_me(
    admin: AdminClaimDTO = Depends(require_admin),
    service: AdminAuthService = Depends(get_admin_auth_service)
):
    data = await service.get_me(admin.admin_id)
    return ApiResponseDTO(success=True, message="관리자 정보 조회", data=data)
