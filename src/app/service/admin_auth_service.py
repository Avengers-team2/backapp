from fastapi import Depends, HTTPException, status

from app.repository.admin_repository import AdminRepository, get_admin_repository
from app.repository.redis_repository import RedisRepository, get_redis_repository
from app.schema.admin_schema import AdminLoginRequestDTO, AdminClaimDTO, AdminResponseDTO
from app.util.security_util import verify_password
from app.util.admin_jwt_util import generate_admin_access_token


# 관리자 로그인 시도 제한 (Redis 키: admin_login_fail:{아이디}, 값 = 실패 횟수)
ADMIN_LOGIN_MAX_FAIL = 5        # 이 횟수만큼 틀리면 잠금
ADMIN_LOGIN_LOCK_SECONDS = 600  # 잠금 시간 10분 (마지막 실패부터)

# 예외처리, 트랜잭션 관리
class AdminAuthService:

    def __init__(self, admin_repo: AdminRepository, redis_repo: RedisRepository):
        self.admin_repo = admin_repo
        self.redis_repo = redis_repo

    # 1. 관리자 로그인 -> access_token 리턴
    async def login(self, login_data: AdminLoginRequestDTO) -> str:
        # 실패 횟수가 한도 이상이면 비밀번호 확인 없이 막는다
        fail_key = f"admin_login_fail:{login_data.admin_login_id}"
        fail_count = int(await self.redis_repo.get(fail_key) or 0)
        if fail_count >= ADMIN_LOGIN_MAX_FAIL:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="로그인 5회 실패로 10분간 잠겼습니다. 잠시 후 다시 시도해 주세요."
            )

        admin = await self.admin_repo.get_admin_by_login_id(login_data.admin_login_id)
        if admin is None:
            # 아이디 없음·비밀번호 틀림 둘 다 똑같이 센다 (어떤 아이디가 있는지 안 드러나게)
            await self.redis_repo.set(fail_key, str(fail_count + 1), ex=ADMIN_LOGIN_LOCK_SECONDS)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="아이디 또는 비밀번호가 올바르지 않습니다."
                )
        
        if not verify_password(login_data.admin_password, admin.admin_password):
            # 아이디 없음·비밀번호 틀림 둘 다 똑같이 센다 (어떤 아이디가 있는지 안 드러나게)
            await self.redis_repo.set(fail_key, str(fail_count + 1), ex=ADMIN_LOGIN_LOCK_SECONDS)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="아이디 또는 비밀번호가 올바르지 않습니다."
            )
        
        # 로그인 성공 → 실패 횟수 초기화
        await self.redis_repo.delete(fail_key)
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


def get_admin_auth_service(
    admin_repo: AdminRepository = Depends(get_admin_repository),
    redis_repo: RedisRepository = Depends(get_redis_repository),
):
    return AdminAuthService(admin_repo, redis_repo)
