from fastapi import Depends

from app.repository.admin_log_repository import AdminLogRepository, get_admin_log_repository
from app.enum.admin_log_enum import AdminLogAction
from app.schema.common_schema import PageResponseDTO
from app.schema.admin_log_schema import AdminLogResponseDTO


# 관리자 작업 기록 조회
class AdminLogService:

    def __init__(self, log_repo: AdminLogRepository):
        self.log_repo = log_repo

    # 1. 작업 기록 목록 (최신순, 종류별 필터)
    async def get_log_list(
        self,
        page: int,
        size: int,
        action: AdminLogAction | None = None
    ) -> PageResponseDTO[AdminLogResponseDTO]:
        offset = _calc_offset(page, size)
        rows, total = await self.log_repo.find_logs_by_paging(offset, size, action)

        items = [AdminLogResponseDTO.model_validate(dict(row)) for row in rows]

        total_pages = (total + size - 1) // size  # 올림 나눗셈
        return PageResponseDTO(
            total_count=total,
            total_pages=total_pages,
            offset=offset,
            limit=size,
            items=items
        )


def get_admin_log_service(log_repo: AdminLogRepository = Depends(get_admin_log_repository)):
    return AdminLogService(log_repo)


# 페이지 번호를 1 이상으로 맞추고 offset 계산
def _calc_offset(page: int, size: int) -> int:
    if page < 1:
        page = 1
    return (page - 1) * size
