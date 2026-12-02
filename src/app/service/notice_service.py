from fastapi import Depends, HTTPException, status

from app.repository.notice_repository import NoticeRepository, get_notice_repository
from app.schema.common_schema import PageResponseDTO
from app.schema.notice_schema import (
    NoticeCreateDTO, NoticeUpdateDTO, NoticeListResponseDTO, NoticeDetailResponseDTO
)


# 예외처리, 트랜잭션 관리
class NoticeService:

    def __init__(self, notice_repo: NoticeRepository):
        self.notice_repo = notice_repo

    # ----- 회원·관리자 공통 -----

    # 1. 공지 목록
    async def get_notice_list(
        self, page: int, size: int, search: str | None = None
    ) -> PageResponseDTO[NoticeListResponseDTO]:
        offset = _calc_offset(page, size)
        notices, total = await self.notice_repo.find_notice_by_paging(offset, size, search)

        total_pages = (total + size - 1) // size   # 올림 나눗셈
        items = [NoticeListResponseDTO.model_validate(n) for n in notices]

        return PageResponseDTO(
            total_count=total,
            total_pages=total_pages,
            offset=offset,
            limit=size,
            items=items
        )

    # 2. 공지 상세 (회원이 볼 때는 조회수 +1)
    async def get_notice_detail(self, notice_id: int, increase_view: bool = True) -> NoticeDetailResponseDTO:
        notice = await self.notice_repo.get_by_id(notice_id)
        if notice is None:
            raise _notice_not_found_error()

        if increase_view:
            await self.notice_repo.increase_view_count(notice_id)
            await self.notice_repo.db.commit()
            await self.notice_repo.db.refresh(notice)  # 올라간 조회수를 다시 읽어오기

        return NoticeDetailResponseDTO.model_validate(notice)

    # ----- 관리자 -----

    # 3. 공지 작성
    async def create_notice(self, admin_id: int, notice: NoticeCreateDTO) -> int:
        notice_id = await self.notice_repo.create_notice(admin_id, notice)
        await self.notice_repo.db.commit()
        return notice_id

    # 4. 공지 수정
    async def update_notice(self, notice_id: int, update_dto: NoticeUpdateDTO) -> None:
        if await self.notice_repo.get_by_id(notice_id) is None:
            raise _notice_not_found_error()

        await self.notice_repo.update_notice(notice_id, update_dto.model_dump())
        await self.notice_repo.db.commit()

    # 5. 공지 삭제
    async def delete_notice(self, notice_id: int) -> None:
        if await self.notice_repo.get_by_id(notice_id) is None:
            raise _notice_not_found_error()

        await self.notice_repo.delete_notice(notice_id)
        await self.notice_repo.db.commit()


def get_notice_service(notice_repo: NoticeRepository = Depends(get_notice_repository)):
    return NoticeService(notice_repo)


def _notice_not_found_error() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail="공지사항이 없거나 삭제되었습니다."
    )


# 페이지 번호를 1 이상으로 맞추고 offset 계산
def _calc_offset(page: int, size: int) -> int:
    if page < 1:
        page = 1
    return (page - 1) * size
