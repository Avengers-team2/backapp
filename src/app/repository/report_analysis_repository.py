from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.postgresql import get_postgresql_db
from app.model.analysis_input import AnalysisInput
from app.model.analysis_model import Analysis


# 기획서 검토에서 쓰는 상권 분석 조회 (읽기 전용, analysis 쪽 테이블은 수정하지 않는다)
class ReportAnalysisRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    # 본인의 분석 1건 (남의 것이거나 없으면 None) -> (Analysis, AnalysisInput)
    async def get_owned(self, analysis_id: int, user_id: int) -> tuple[Analysis, AnalysisInput] | None:
        query = (
            select(Analysis, AnalysisInput)
            .join(AnalysisInput, AnalysisInput.input_id == Analysis.input_id)
            .where(Analysis.analysis_id == analysis_id, AnalysisInput.user_id == user_id)
        )
        row = (await self.db.execute(query)).first()
        return (row[0], row[1]) if row else None

    # 본인의 분석 목록 (최신순)
    async def list_by_user(self, user_id: int, limit: int) -> list[tuple[Analysis, AnalysisInput]]:
        query = (
            select(Analysis, AnalysisInput)
            .join(AnalysisInput, AnalysisInput.input_id == Analysis.input_id)
            .where(AnalysisInput.user_id == user_id)
            .order_by(Analysis.analysis_created_at.desc(), Analysis.analysis_id.desc())
            .limit(limit)
        )
        result = await self.db.execute(query)
        return [(r[0], r[1]) for r in result.all()]


def get_report_analysis_repository(db: AsyncSession = Depends(get_postgresql_db)):
    return ReportAnalysisRepository(db)
