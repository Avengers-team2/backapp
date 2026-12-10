from fastapi import Depends, HTTPException, status

from app.repository.inquiry_repository import InquiryRepository, get_inquiry_repository
from app.enum.inquiry_enum import InquiryStatus
from app.schema.common_schema import PageResponseDTO
from app.schema.inquiry_schema import (
    InquiryCreateDTO, InquiryAnswerDTO,
    InquiryListResponseDTO, InquiryDetailResponseDTO,
    InquiryAdminListResponseDTO, InquiryAdminDetailResponseDTO
)


# 예외처리, 트랜잭션 관리
class InquiryService:

    def __init__(self, inquiry_repo: InquiryRepository):
        self.inquiry_repo = inquiry_repo

    # ----- 회원 -----

    # 1. 문의 작성
    async def create_inquiry(self, user_id: int, inquiry: InquiryCreateDTO) -> int:
        inquiry_id = await self.inquiry_repo.create_inquiry(user_id, inquiry)
        await self.inquiry_repo.db.commit()
        return inquiry_id


    # 2. 내 문의 목록
    async def get_my_inquiries(
        self, user_id: int, page: int, size: int
    ) -> PageResponseDTO[InquiryListResponseDTO]:
        offset = _calc_offset(page, size)
        inquiries, total = await self.inquiry_repo.find_my_inquiries(user_id, offset, size)
        items = [InquiryListResponseDTO.model_validate(i) for i in inquiries]
        return _build_page(items, total, offset, size)

    # 3. 내 문의 상세 (본인 문의만)
    async def get_my_inquiry_detail(self, user_id: int, inquiry_id: int) -> InquiryDetailResponseDTO:
        inquiry = await self.inquiry_repo.get_by_id(inquiry_id)
        if inquiry is None:
            raise _inquiry_not_found_error()

        # 다른 회원의 문의는 못 봄
        if inquiry.user_id != user_id:
            raise _inquiry_forbidden_error()

        return InquiryDetailResponseDTO.model_validate(inquiry)

    # 4. 내 문의 취소 (본인 문의, 답변 대기 중일 때만)
    async def cancel_my_inquiry(self, user_id: int, inquiry_id: int) -> None:
        inquiry = await self.inquiry_repo.get_by_id(inquiry_id)
        if inquiry is None:
            raise _inquiry_not_found_error()

        if inquiry.user_id != user_id:
            raise _inquiry_forbidden_error()

        # 이미 답변됐거나 취소된 문의는 취소 못 함 (조회~취소 사이에 답변이 달린 경우도 rowcount 0으로 막힘)
        updated = await self.inquiry_repo.cancel_inquiry(inquiry_id)
        if updated == 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="답변 대기 중인 문의만 취소할 수 있습니다."
            )
        await self.inquiry_repo.db.commit()

    # ----- 관리자 -----

    # 4. 문의 목록 (상태별)
    async def get_inquiry_list(
        self, page: int, size: int, inquiry_status: InquiryStatus | None = None, search: str | None = None
    ) -> PageResponseDTO[InquiryAdminListResponseDTO]:
        offset = _calc_offset(page, size)
        inquiries, total = await self.inquiry_repo.find_inquiries_by_paging(
            offset, size, inquiry_status, search
        )
        items = [InquiryAdminListResponseDTO.model_validate(i) for i in inquiries]
        return _build_page(items, total, offset, size)

    # 5. 문의 상세
    async def get_inquiry_detail(self, inquiry_id: int) -> InquiryAdminDetailResponseDTO:
        inquiry = await self.inquiry_repo.get_by_id(inquiry_id)
        if inquiry is None:
            raise _inquiry_not_found_error()

        return InquiryAdminDetailResponseDTO.model_validate(inquiry)

    # 6. 답변 작성 (이미 답변한 문의에 다시 보내면 덮어쓰기 -> 답변 수정)
    async def answer_inquiry(self, inquiry_id: int, admin_id: int, answer_dto: InquiryAnswerDTO) -> None:
        inquiry = await self.inquiry_repo.get_by_id(inquiry_id)
        if inquiry is None:
            raise _inquiry_not_found_error()

        # 회원이 취소한 문의에는 답변 못 함
        if inquiry.inquiry_status == InquiryStatus.CANCELED:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="회원이 취소한 문의에는 답변할 수 없습니다."
            )

        await self.inquiry_repo.answer_inquiry(inquiry_id, admin_id, answer_dto.inquiry_answer)
        await self.inquiry_repo.db.commit()


def get_inquiry_service(inquiry_repo: InquiryRepository = Depends(get_inquiry_repository)):
    return InquiryService(inquiry_repo)


def _inquiry_not_found_error() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail="문의가 없습니다."
    )


def _inquiry_forbidden_error() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="본인 문의만 볼 수 있습니다."
    )




# 공통 함수
def _calc_offset(page: int, size: int) -> int:
    if page < 1:
        page = 1
    return (page - 1) * size


def _build_page(items: list, total: int, offset: int, size: int) -> PageResponseDTO:
    total_pages = (total + size - 1) // size  # 올림 나눗셈
    return PageResponseDTO(
        total_count=total,
        total_pages=total_pages,
        offset=offset,
        limit=size,
        items=items
    )
