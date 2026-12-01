import os
from dotenv import load_dotenv
from datetime import timedelta, datetime, timezone
from jose import jwt, JWTError

from app.schema.admin_schema import AdminClaimDTO

load_dotenv()

# 회원 토큰과 같은 키를 쓴다
SECRET_KEY = os.getenv("SECRET_KEY")
ALGORITHM = os.getenv("ALGORITHM")

# 회원 토큰과 구분하는 값 (payload에 token_type으로 넣는다)
ADMIN_TOKEN_TYPE = "admin"
ADMIN_ACCESS_TOKEN_HOURS = 12


# 1. 관리자 access_token 생성
def generate_admin_access_token(admin_claim: AdminClaimDTO) -> str:
    claims = admin_claim.model_dump()
    expire = datetime.now(timezone.utc) + timedelta(hours=ADMIN_ACCESS_TOKEN_HOURS)
    return jwt.encode(
        {**claims, "token_type": ADMIN_TOKEN_TYPE, "exp": expire},
        SECRET_KEY, algorithm=ALGORITHM
    )


# 2. 관리자 토큰 파싱 (token -> AdminClaimDTO)
def parse_admin_token(token: str) -> AdminClaimDTO:
    payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    
    if payload.get("token_type") != ADMIN_TOKEN_TYPE:
        raise JWTError("관리자 토큰이 아닙니다.")
    
    return AdminClaimDTO(
        admin_id=payload["admin_id"],
        admin_login_id=payload["admin_login_id"]
    )