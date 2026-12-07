import secrets

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.dependencie.auth_dependency import get_current_user
from app.repository.redis_repository import RedisRepository, get_redis_repository
from app.schema.common_schema import ApiResponseDTO
from app.schema.user_schema import UserClaimDTO
from app.service.user_service import UserService, get_user_service
from app.util.mail_util import send_mail

# 회원 탈퇴 이메일 인증 (소셜 로그인 회원은 비밀번호가 없어서 이메일 인증번호로 본인 확인)
# 1. POST /withdraw/code → 인증번호 6자리를 메일로 보내고 Redis에 5분 저장
# 2. POST /withdraw      → 인증번호가 맞으면 탈퇴 (탈퇴 처리는 기존 UserService.withdraw 사용)
router = APIRouter()

WITHDRAW_CODE_SECONDS = 300  # 인증번호 유효 시간 5분


def _code_key(user_id: int) -> str:
    return f"withdraw_code:{user_id}"


class WithdrawRequestDTO(BaseModel):
    code: str = Field(min_length=6, max_length=6)


@router.post("/code", summary="탈퇴 인증번호 메일 보내기", response_model=ApiResponseDTO[None])
async def send_withdraw_code(
    user_claims: UserClaimDTO = Depends(get_current_user),
    redis_repo: RedisRepository = Depends(get_redis_repository),
):
    code = f"{secrets.randbelow(1_000_000):06d}"
    await redis_repo.set(_code_key(user_claims.user_id), code, ex=WITHDRAW_CODE_SECONDS)

    try:
        await send_mail(
            to=user_claims.user_email,
            subject="[StartFit] 회원 탈퇴 인증번호",
            body=(
                "StartFit 회원 탈퇴 인증번호입니다.\n\n"
                f"인증번호: {code}\n\n"
                "5분 안에 입력해 주세요.\n"
                "본인이 요청하지 않았다면 이 메일을 무시해 주세요."
            ),
        )
    except Exception:
        await redis_repo.delete(_code_key(user_claims.user_id))
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "인증번호 메일을 보내지 못했어요. 잠시 후 다시 시도해 주세요.")

    return ApiResponseDTO(success=True, message="인증번호를 보냈어요")


@router.post("", summary="이메일 인증 후 회원 탈퇴", response_model=ApiResponseDTO[None])
async def withdraw_with_code(
    request: WithdrawRequestDTO,
    user_claims: UserClaimDTO = Depends(get_current_user),
    redis_repo: RedisRepository = Depends(get_redis_repository),
    user_service: UserService = Depends(get_user_service),
):
    saved = await redis_repo.get(_code_key(user_claims.user_id))
    if saved is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "인증번호가 만료됐어요. 인증번호를 다시 받아 주세요.")
    if not secrets.compare_digest(saved, request.code):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "인증번호가 맞지 않아요.")

    await user_service.withdraw(user_claims.user_id)
    await redis_repo.delete(_code_key(user_claims.user_id))

    return ApiResponseDTO(success=True, message="회원 탈퇴 완료")
