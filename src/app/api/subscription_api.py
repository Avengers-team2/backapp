import secrets

from fastapi import APIRouter, Depends, HTTPException, status
from app.dependencie.auth_dependency import get_current_user
from app.enum.user_enum import UserProvider
from app.repository.redis_repository import RedisRepository, get_redis_repository
from app.repository.user_repository import UserRepository, get_user_repository
from app.schema.common_schema import ApiResponseDTO
from app.schema.subscription_schema import SubscriptionCancelRequestDTO
from app.schema.user_schema import UserClaimDTO
from app.util.mail_util import send_mail
from app.util.security_util import verify_password
from app.service.subscription_service import SubscriptionService, get_subscription_service

router = APIRouter()


# 1. 구독하기 (가짜 결제 바로 성공)
@router.post(
    "",
    summary="구독하기",
    response_model=ApiResponseDTO,
    status_code=status.HTTP_201_CREATED
)
async def subscribe(
    user_claims = Depends(get_current_user),
    subscription_service = Depends(get_subscription_service)):
    result = await subscription_service.subscribe(user_claims.user_id)
    return ApiResponseDTO(success=True, message="구독 완료", data=result)


# 2. 내 구독 조회 (구독한 적 없으면 data=None)
@router.get(
    "/me",
    summary="내 구독 조회",
    response_model=ApiResponseDTO
)
async def get_my_subscription(
    user_claims = Depends(get_current_user),
    subscription_service = Depends(get_subscription_service)):
    result = await subscription_service.get_my_subscription(user_claims.user_id)
    return ApiResponseDTO(success=True, message="구독 조회 성공", data=result)


# ===== 구독 해지 (본인 확인 후, 회원 탈퇴와 같은 방식) =====
#  - 일반 회원(LOCAL): 비밀번호 확인
#  - 소셜 회원: 비밀번호가 없어서 이메일 인증번호로 확인
# 3. POST /subscriptions/me/cancel/code → (소셜) 인증번호 6자리를 메일로 보내고 Redis에 5분 저장
# 4. POST /subscriptions/me/cancel      → 비밀번호 또는 인증번호가 맞으면 해지 신청 (종료일까지는 이용 가능)
CANCEL_CODE_SECONDS = 300  # 인증번호 유효 시간 5분


def _cancel_code_key(user_id: int) -> str:
    return f"subscription_cancel_code:{user_id}"


@router.post(
    "/me/cancel/code",
    summary="구독 해지 인증번호 메일 보내기",
    response_model=ApiResponseDTO
)
async def send_cancel_code(
    current_user: UserClaimDTO = Depends(get_current_user),
    redis_repo: RedisRepository = Depends(get_redis_repository),
):
    code = f"{secrets.randbelow(1_000_000):06d}"
    await redis_repo.set(_cancel_code_key(current_user.user_id), code, ex=CANCEL_CODE_SECONDS)

    try:
        await send_mail(
            to=current_user.user_email,
            subject="[StartFit] 구독 해지 인증번호",
            body=(
                "StartFit 구독 해지 인증번호입니다.\n\n"
                f"인증번호: {code}\n\n"
                "5분 안에 입력해 주세요.\n"
                "본인이 요청하지 않았다면 이 메일을 무시해 주세요."
            ),
        )
    except Exception:
        await redis_repo.delete(_cancel_code_key(current_user.user_id))
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "인증번호 메일을 보내지 못했어요. 잠시 후 다시 시도해 주세요.")

    return ApiResponseDTO(success=True, message="인증번호를 보냈어요")


@router.post(
    "/me/cancel",
    summary="구독 해지 신청 (비밀번호·이메일 인증번호 확인)",
    response_model=ApiResponseDTO
)
async def cancel_subscription(
    request: SubscriptionCancelRequestDTO,
    current_user: UserClaimDTO = Depends(get_current_user),
    redis_repo: RedisRepository = Depends(get_redis_repository),
    user_repo: UserRepository = Depends(get_user_repository),
    subscription_service: SubscriptionService = Depends(get_subscription_service),
):
    if current_user.user_provider == UserProvider.LOCAL:
        # 일반 회원: DB에 저장된 비밀번호(해시)와 비교
        if not request.password:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "비밀번호를 입력해 주세요.")
        user = await user_repo.find_user_by_id(current_user.user_id)
        if user is None or not user.user_password or not verify_password(request.password, user.user_password):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "비밀번호가 맞지 않아요.")
    else:
        # 소셜 회원: 메일로 보낸 인증번호와 비교
        if not request.code:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "인증번호를 입력해 주세요.")
        saved = await redis_repo.get(_cancel_code_key(current_user.user_id))
        if saved is None:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "인증번호가 만료됐어요. 인증번호를 다시 받아 주세요.")
        if not secrets.compare_digest(saved, request.code):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "인증번호가 맞지 않아요.")

    result = await subscription_service.cancel(current_user.user_id)
    await redis_repo.delete(_cancel_code_key(current_user.user_id))
    return ApiResponseDTO(success=True, message="해지 신청 완료", data=result)
