from fastapi import Depends
from sqlalchemy import insert, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.postgresql import get_postgresql_db
from app.model.analysis_input import AnalysisInput
from app.model.analysis_model import Analysis


class AnalysisInputRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    # [분석 시작하기] 사용자가 입력한 분석 조건을 저장하고 input_id 를 돌려준다
    async def create_input(self, values: dict) -> int:
        query = (
            insert(AnalysisInput)
            .values(**values)
            .returning(AnalysisInput.input_id)
        )
        result = await self.db.execute(query)
        await self.db.commit()
        return result.scalar_one()

    # [같은 조건 재사용] 본인이 입력값 전부가 같은 조건으로 이미 분석 결과(같은 모델 버전)를 받은 적 있으면 그 input_id 를 돌려준다 (없으면 None)
    async def find_same_input_with_result(self, user_id: int, values: dict, model_version: str) -> int | None:
        same_values = [getattr(AnalysisInput, key).is_not_distinct_from(value) for key, value in values.items()]
        query = (
            select(AnalysisInput.input_id)
            .join(Analysis, Analysis.input_id == AnalysisInput.input_id)
            .where(
                AnalysisInput.user_id == user_id,
                *same_values,
                Analysis.analysis_model_version == model_version,
                Analysis.analysis_result_detail.is_not(None),
            )
            .order_by(AnalysisInput.input_id.desc())
            .limit(1)
        )
        result = await self.db.execute(query)
        return result.scalar_one_or_none()

    # [결과 조회] 분석 조건 1건의 가장 최근 분석 결과를 가져온다 (없으면 None)
    async def get_analysis_by_input(self, input_id: int) -> Analysis | None:
        result = await self.db.execute(
            select(Analysis).where(Analysis.input_id == input_id).order_by(Analysis.analysis_id.desc()).limit(1)
        )
        return result.scalar_one_or_none()

    # [분석 실행] 모델이 계산한 분석 결과를 저장한다
    async def create_analysis(self, values: dict) -> Analysis:
        analysis = Analysis(**values)
        self.db.add(analysis)
        await self.db.commit()
        await self.db.refresh(analysis)
        return analysis

    # [분석결과 저장하기] 분석 결과를 저장됨으로 표시한다 (analysis_is_saved = True)
    async def mark_saved(self, analysis: Analysis) -> None:
        analysis.analysis_is_saved = True
        await self.db.commit()

    # [마이페이지 저장 목록] 본인이 저장한 분석을 최근 순으로 가져온다 -> [(Analysis, AnalysisInput), ...]
    async def list_saved(self, user_id: int) -> list[tuple[Analysis, AnalysisInput]]:
        query = (
            select(Analysis, AnalysisInput)
            .join(AnalysisInput, AnalysisInput.input_id == Analysis.input_id)
            .where(AnalysisInput.user_id == user_id, Analysis.analysis_is_saved.is_(True))
            .order_by(Analysis.analysis_created_at.desc(), Analysis.analysis_id.desc())
        )
        result = await self.db.execute(query)
        return [(row[0], row[1]) for row in result.all()]

    # [마이페이지 선택 삭제] 본인 것의 저장 표시를 해제하고, 해제된 input_id 목록을 돌려준다
    # (분석 기록 자체는 지우지 않는다)
    async def unmark_saved(self, user_id: int, input_ids: list[int]) -> list[int]:
        own_inputs = select(AnalysisInput.input_id).where(
            AnalysisInput.user_id == user_id,
            AnalysisInput.input_id.in_(input_ids),
        )
        query = (
            update(Analysis)
            .where(Analysis.input_id.in_(own_inputs), Analysis.analysis_is_saved.is_(True))
            .values(analysis_is_saved=False)
            .returning(Analysis.input_id)
        )
        result = await self.db.execute(query)
        removed = sorted(set(result.scalars().all()))
        await self.db.commit()
        return removed

    # [본인 확인] 본인이 입력한 분석 조건만 가져온다 (남의 input_id 면 None)
    async def get_input(self, input_id: int, user_id: int) -> AnalysisInput | None:
        query = select(AnalysisInput).where(
            AnalysisInput.input_id == input_id,
            AnalysisInput.user_id == user_id,
        )
        result = await self.db.execute(query)
        return result.scalar_one_or_none()

    # [내 분석 목록] 본인이 입력한 분석 조건을 최근 순으로 가져온다 (저장 여부와 상관없음)
    async def list_inputs(self, user_id: int, limit: int) -> list[AnalysisInput]:
        query = (
            select(AnalysisInput)
            .where(AnalysisInput.user_id == user_id)
            .order_by(AnalysisInput.input_requested_at.desc())
            .limit(limit)
        )
        result = await self.db.execute(query)
        return list(result.scalars().all())

    # [지원사업 지역 매칭] 상권코드가 속한 행정동 코드를 가져온다 (없으면 None)
    async def get_dong_code(self, trdar_cd: str) -> str | None:
        query = text(
            "SELECT dong_code FROM area_context_stat "
            "WHERE trdar_cd = :trdar_cd AND dong_code IS NOT NULL LIMIT 1"
        )
        result = await self.db.execute(query, {"trdar_cd": trdar_cd})
        return result.scalar_one_or_none()


def get_analysis_input_repository(db: AsyncSession = Depends(get_postgresql_db)):
    return AnalysisInputRepository(db)
