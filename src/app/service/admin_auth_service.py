from fastapi import Depends, HTTPException, status

from app.repository.admin_repository import AdminRepository, get_admin_repository
from app.schema.admin_schema import AdminLoginRequestDTO, AdminClaimDTO, AdminResponseDTO
from app.util.security_util import verify_password
from app.util.admin_jwt_util import generate_admin_access_token


# 예외처리, 트랜잭션 관리
class AdminAuthService:

    def __init__(self, admin_repo: AdminRepository):
        self.admin_repo = admin_repo

    # 1. 관리자 로그인 -> access_token 리턴
    async def login(self, login_data: AdminLoginRequestDTO) -> str:
        admin = await self.admin_repo.get_admin_by_login_id(login_data.admin_login_id)
        if admin is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="아이디 또는 비밀번호가 올바르지 않습니다."
                )
        
        if not verify_password(login_data.admin_password, admin.admin_password):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="아이디 또는 비밀번호가 올바르지 않습니다."
            )
        
        await self.admin_repo.update_last_login_at(admin.admin_id)
        await self.admin_repo.db.commit()

        admin_claim = AdminClaimDTO(
            admin_id=admin.admin_id,
            admin_login_id=admin.admin_login_id
        )
        return generate_admin_access_token(admin_claim)

    # 2. 현재 로그인한 관리자 정보 (화면 상단 "관리자님" 표시용)
    async def get_me(self, admin_id: int) -> AdminResponseDTO:
        admin = await self.admin_repo.get_admin_by_id(admin_id)
        if admin is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="관리자 정보가 없습니다."
                )
        
        return AdminResponseDTO.model_validate(admin)


def get_admin_auth_service(admin_repo: AdminRepository = Depends(get_admin_repository)):
    return AdminAuthService(admin_repo)
