from datetime import datetime, timedelta, timezone
from fastapi import Depends
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.postgresql import get_postgresql_db
from app.model.admin_model import Admin

KST = timezone(timedelta(hours=9))


class AdminRepository:

    # 생성자 주입
    def __init__(self, db: AsyncSession):
        self.db = db

    # 1. 로그인 아이디로 관리자 조회 (로그인할 때 사용)
    async def get_admin_by_login_id(self, admin_login_id: str) -> Admin | None:
        query = select(Admin).where(Admin.admin_login_id == admin_login_id)
        result = await self.db.execute(query)
        return result.scalar_one_or_none() 

    # 2. admin_id로 관리자 조회 (토큰 검사 후 관리자 정보가 필요할 때)
    async def get_admin_by_id(self, admin_id: int) -> Admin | None:
        query = select(Admin).where(Admin.admin_id == admin_id)
        result = await self.db.execute(query)
        return result.scalar_one_or_none()

    # 3. 마지막 로그인 일시 갱신 (로그인 성공 후)
    async def update_last_login_at(self, admin_id: int) -> None:
        query = update(Admin).where(Admin.admin_id == admin_id).values(admin_last_login_at=datetime.now(KST))
        await self.db.execute(query)

def get_admin_repository(db: AsyncSession = Depends(get_postgresql_db)):
    return AdminRepository(db)
