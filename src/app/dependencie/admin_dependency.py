from fastapi import Request, HTTPException, status, Depends
from app.schema.admin_schema import AdminClaimDTO
from app.util.admin_jwt_util import parse_admin_token
from app.repository.admin_repository import AdminRepository, get_admin_repository

ADMIN_ACCESS_TOKEN_COOKIE = "admin_access_token"


async def require_admin(request: Request, admin_repo: AdminRepository = Depends(get_admin_repository)) -> AdminClaimDTO:
    admin_access_token = request.cookies.get(ADMIN_ACCESS_TOKEN_COOKIE)

    if not admin_access_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="require_admin 로그인 세션이 만료되었습니다."
        )

    try:
        claims = parse_admin_token(admin_access_token)

    except Exception:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="require_admin parse_admin_token 유효하지 않은 토큰입니다."
        )

    admin = await admin_repo.get_admin_by_id(claims.admin_id)
    if admin is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="require_admin 존재하지 않는 관리자입니다."
        )

    return claims