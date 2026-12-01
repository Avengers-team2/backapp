from fastapi import Request, HTTPException, status
from app.schema.admin_schema import AdminClaimDTO
from app.util.admin_jwt_util import parse_admin_token

# 관리자 토큰 쿠키 이름 (회원 access_token과 따로 쓴다)
ADMIN_ACCESS_TOKEN_COOKIE = "admin_access_token"

# 관리자 API에 Depends(require_admin)으로 건다
# request -> admin_access_token -> decode -> admin_claims
def require_admin(request: Request) -> AdminClaimDTO:
    admin_access_token = request.cookies.get(ADMIN_ACCESS_TOKEN_COOKIE)
    
    if not admin_access_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="require_admin 로그인 세션이 만료되었습니다."
        )

    try:
        claims = parse_admin_token(admin_access_token)
        return claims

    except Exception:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="require_admin parse_admin_token 유효하지 않은 토큰입니다."
        )