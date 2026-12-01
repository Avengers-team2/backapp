"""
관리자 계정 생성 스크립트 (처음 한 번만 실행)

.env 에 아래 값을 넣고 backapp 폴더에서 실행한다.
    ADMIN_LOGIN_ID=admin
    ADMIN_PASSWORD=비밀번호
    ADMIN_NAME=관리자

실행:
    python scripts/create_admin.py

- 서버를 한 번 켜서 admins 테이블이 만들어진 뒤에 실행해야 한다.
- 같은 로그인 아이디가 이미 있으면 새로 만들지 않는다.
- 비밀번호는 회원가입과 같은 함수(get_password_hash)로 해시해서 저장한다.
"""
import asyncio
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]  # backapp 폴더
sys.path.insert(0, str(ROOT / "src"))        # app 패키지를 import 하기 위해
load_dotenv(ROOT / ".env")

from sqlalchemy import select  # noqa: E402

import app.model  # noqa: E402,F401  (모델 전체 등록: 관계 설정에 필요)
from app.infrastructure.postgresql import AsyncSessionLocal, engine  # noqa: E402
from app.model.admin_model import Admin  # noqa: E402
from app.util.security_util import get_password_hash  # noqa: E402


async def create_admin() -> None:
    login_id = os.getenv("ADMIN_LOGIN_ID")
    password = os.getenv("ADMIN_PASSWORD")
    name = os.getenv("ADMIN_NAME", "관리자")

    if not login_id or not password:
        print("[오류] .env 에 ADMIN_LOGIN_ID, ADMIN_PASSWORD 를 넣어 주세요.")
        return

    async with AsyncSessionLocal() as db:
        result = await db.execute(select(Admin).where(Admin.admin_login_id == login_id))
        if result.scalar_one_or_none():
            print(f"[건너뜀] 이미 있는 관리자 아이디예요: {login_id}")
            return

        admin = Admin(
            admin_login_id=login_id,
            admin_password=get_password_hash(password),
            admin_name=name,
        )
        db.add(admin)
        await db.commit()
        await db.refresh(admin)
        print(f"[완료] 관리자 계정을 만들었어요: {login_id} (admin_id={admin.admin_id})")

    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(create_admin())
