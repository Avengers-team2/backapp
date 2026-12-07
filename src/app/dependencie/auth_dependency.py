import os
from dotenv import load_dotenv
from fastapi import Depends, Request, HTTPException, status

from app.repository.redis_repository import get_redis_repository, RedisRepository
from app.schema.user_schema import UserClaimDTO
from app.schema.auth_schema import JwtTokenDTO
from app.util.jwt_token_util import parse_token

load_dotenv()
TOKEN_BLACKLIST_PREFIX = os.getenv("TOKEN_BLACKLIST_PREFIX")


# 로그아웃한 access 토큰인지 (블랙리스트 = Redis 에 등록돼 있는지)
async def is_logged_out(redis_repo: RedisRepository, access_token: str) -> bool:
    return await redis_repo.exists(f"{TOKEN_BLACKLIST_PREFIX}{access_token}")


# 매 번 로그인이 필요한 페이지들은 토큰 가져와야한다.
# 토큰을 디코드해서 payload가 필요하다.
# 한 번에 처리하자!
# 1. request -> access_token -> decode -> user_claims (로그아웃된 토큰이면 거절)
async def get_current_user(
    request: Request,
    redis_repo: RedisRepository = Depends(get_redis_repository)
) -> UserClaimDTO:
    access_token = request.cookies.get("access_token")

    if not access_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="get_current_user 로그인 세션이 만료되었습니다."
        )

    try:
        claims = parse_token(access_token)
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="get_current_user parse_token 유효하지 않은 토큰입니다."
        )

    if await is_logged_out(redis_repo, access_token):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="로그아웃된 세션입니다. 다시 로그인해 주세요."
        )

    return claims


# 2. request -> access_token, refresh_token(JwtTokenDTO)
def get_tokens(request: Request) -> JwtTokenDTO:
    access_token = request.cookies.get("access_token")
    refresh_token = request.cookies.get("refresh_token")

    # access_token은 만료되면 쿠키에서 사라질 수 있으므로(재발급 요청 시)
    # Refresh Token이 없을 때만 오류 발생
    if not refresh_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh Token이 없습니다."
        )

    return JwtTokenDTO(
        access_token=access_token or "",
        refresh_token=refresh_token
    )


# 3. 로그인 선택 (로그인했으면 사용자 정보, 안 했으면 None)
#    게시글 상세처럼 비로그인도 볼 수 있는 페이지에서 사용. 로그아웃된 토큰은 None 취급
async def get_optional_user(
    request: Request,
    redis_repo: RedisRepository = Depends(get_redis_repository)
) -> UserClaimDTO | None:
    access_token = request.cookies.get("access_token")

    if not access_token:
        return None

    try:
        claims = parse_token(access_token)
    except Exception:
        return None

    if await is_logged_out(redis_repo, access_token):
        return None
    return claims
