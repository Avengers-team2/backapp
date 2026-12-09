from datetime import datetime, timedelta, timezone
from fastapi import Depends, HTTPException, status

from app.repository.user_sanction_repository import UserSanctionRepository, get_user_sanction_repository
from app.model.user_sanction_model import UserSanction
from app.enum.user_sanction_enum import SanctionStatusFilter
from app.schema.common_schema import PageResponseDTO
from app.schema.user_sanction_schema import (
    SanctionStateDTO,
    WarningResultDTO,
    MySanctionDTO,
    WarningItemDTO,
    SanctionUserListItemDTO,
    SanctionInquiryItemDTO,
    SanctionUserDetailDTO,
)
from app.util.user_sanction_util import level_for, is_suspended, next_suspension, suspension_message

KST = timezone(timedelta(hours=9))


# 경고·정지 관리 (관리자) + 글·댓글 작성 전 정지 검사
class UserSanctionService:

    def __init__(self, repo: UserSanctionRepository):
        self.repo = repo

    # 1. 경고 주기: 글 작성자에게 경고 1회 -> 3회마다 정지 단계 올림
    async def warn_post_author(self, post_id: int, admin_id: int, reason: str) -> WarningResultDTO:
        # 1) 글 확인 (삭제된 글도 가능)
        post = await self.repo.get_post_including_deleted(post_id)
        if post is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="게시글이 없습니다.")

        # 2) 같은 글로 이미 유효 경고를 줬으면 409
        if await self.repo.exists_active_warning_for_post(post_id):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="이미 이 글로 경고를 준 작성자입니다.")

        # 3) 경고 저장
        warning = await self.repo.create_warning(post.user_id, post_id, admin_id, reason.strip())

        # 4) 유효 경고 수 다시 세서 제재 상태 갱신
        now = datetime.now(KST)
        sanction = await self.repo.get_or_create_sanction(post.user_id)
        sanction.sanction_warning_count = await self.repo.count_active_warnings(post.user_id)

        # 5) 단계가 올라갔으면 새 정지 적용
        newly_suspended = False
        new_level = level_for(sanction.sanction_warning_count)
        if new_level > sanction.sanction_level:
            sanction.sanction_level = new_level
            sanction.sanction_is_permanent, sanction.sanction_suspended_until = next_suspension(
                new_level, sanction.sanction_suspended_until, now
            )
            newly_suspended = True

        sanction.sanction_updated_at = now
        await self.repo.db.commit()

        return WarningResultDTO(
            warning_id=warning.warning_id,
            user_id=post.user_id,
            post_id=post_id,
            newly_suspended=newly_suspended,
            state=_to_state_dto(sanction, post.user_id, now)
        )

    # 2. 경고 취소 (억울한 경고): 경고 수가 줄어 단계 아래로 내려가면 지금 정지도 풀림
    async def cancel_warning(self, user_id: int, warning_id: int, admin_id: int, reason: str) -> SanctionStateDTO:
        # 1) 경고 확인 (이 회원의 경고인지, 이미 취소됐는지)
        warning = await self.repo.get_warning(warning_id)
        if warning is None or warning.user_id != user_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="경고 내역이 없습니다.")
        if warning.warning_cancelled_at is not None:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="이미 취소된 경고입니다.")

        # 2) 취소 기록
        now = datetime.now(KST)
        warning.warning_cancelled_at = now
        warning.warning_cancelled_by = admin_id
        warning.warning_cancel_reason = reason.strip()
        await self.repo.db.flush()

        # 3) 유효 경고 수 다시 세기
        sanction = await self.repo.get_or_create_sanction(user_id)
        sanction.sanction_warning_count = await self.repo.count_active_warnings(user_id)

        # 4) 단계가 내려갔으면 지금 걸린 정지 해제 + 단계 낮춤
        new_level = level_for(sanction.sanction_warning_count)
        if new_level < sanction.sanction_level:
            sanction.sanction_level = new_level
            sanction.sanction_is_permanent = False
            sanction.sanction_suspended_until = None

        sanction.sanction_updated_at = now
        await self.repo.db.commit()
        return _to_state_dto(sanction, user_id, now)

    # 3. 정지 해제 (문의 보고 풀어주기): 경고 수·단계는 그대로, 지금 정지만 끝냄
    async def release(self, user_id: int, admin_id: int, reason: str) -> SanctionStateDTO:
        now = datetime.now(KST)
        sanction = await self.repo.get_sanction(user_id)

        # 1) 정지 중이 아니면 400
        if sanction is None or not is_suspended(
            sanction.sanction_is_permanent, sanction.sanction_suspended_until, now
        ):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="정지 중인 회원이 아닙니다.")

        # 2) 정지 끝내고 해제 기록
        sanction.sanction_is_permanent = False
        sanction.sanction_suspended_until = None
        sanction.sanction_released_at = now
        sanction.sanction_released_by = admin_id
        sanction.sanction_release_reason = reason.strip()
        sanction.sanction_updated_at = now

        await self.repo.db.commit()
        return _to_state_dto(sanction, user_id, now)

    # 4. 제재 회원 목록 (관리자 '제재 회원' 카테고리)
    async def get_sanction_users(
        self, page: int, size: int, status_filter: SanctionStatusFilter, keyword: str | None
    ) -> PageResponseDTO[SanctionUserListItemDTO]:
        now = datetime.now(KST)
        offset = (max(page, 1) - 1) * size
        rows, total = await self.repo.find_sanction_users(offset, size, status_filter, keyword, now)

        items = [
            SanctionUserListItemDTO(
                user_id=user.user_id,
                user_nickname=user.user_nickname,
                user_email=user.user_email,
                user_status=user.user_status,
                reported_post_count=reported_count or 0,
                pending_inquiry_count=pending_count or 0,
                state=_to_state_dto(sanction, user.user_id, now)
            )
            for user, sanction, reported_count, pending_count in rows
        ]

        return PageResponseDTO(
            total_count=total,
            total_pages=(total + size - 1) // size,
            offset=offset,
            limit=size,
            items=items
        )

    # 5. 제재 회원 상세 (제재 상태 + 경고 내역 + 문의 목록)
    async def get_sanction_user_detail(self, user_id: int) -> SanctionUserDetailDTO:
        user = await self.repo.get_user(user_id)
        if user is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="회원을 찾을 수 없습니다.")

        now = datetime.now(KST)
        sanction = await self.repo.get_sanction(user_id)
        warnings = await self.repo.list_warnings(user_id)
        inquiries = await self.repo.list_inquiries(user_id)

        return SanctionUserDetailDTO(
            user_id=user.user_id,
            user_nickname=user.user_nickname,
            user_email=user.user_email,
            user_status=user.user_status,
            state=_to_state_dto(sanction, user_id, now),
            warnings=[_to_warning_item(w) for w in warnings],
            inquiries=[
                SanctionInquiryItemDTO(
                    inquiry_id=i.inquiry_id,
                    inquiry_type=i.inquiry_type,
                    inquiry_title=i.inquiry_title,
                    inquiry_status=i.inquiry_status,
                    inquiry_created_at=i.inquiry_created_at
                )
                for i in inquiries
            ]
        )

    # 회원용: 내 정지 상태 + 가장 최근 경고 사유 (정지 중이 아니면 기본값)
    async def get_my_sanction(self, user_id: int) -> MySanctionDTO:
        sanction = await self.repo.get_sanction(user_id)
        now = datetime.now(KST)
        if sanction is None or not is_suspended(sanction.sanction_is_permanent, sanction.sanction_suspended_until, now):
            return MySanctionDTO()

        latest = await self.repo.get_latest_active_warning(user_id)
        return MySanctionDTO(
            is_suspended=True,
            is_permanent=sanction.sanction_is_permanent,
            suspended_until=None if sanction.sanction_is_permanent else sanction.sanction_suspended_until,
            latest_reason=latest.warning_reason if latest else None
        )


def get_user_sanction_service(repo: UserSanctionRepository = Depends(get_user_sanction_repository)):
    return UserSanctionService(repo)


# ===== 글·댓글 작성 전 정지 검사 (post_service, post_comment_service 에서 호출) =====

# 정지 중이면 403 (영구정지 / 기간 정지 종료 일시 안내)
async def ensure_can_write(repo: UserSanctionRepository, user_id: int) -> None:
    sanction = await repo.get_sanction(user_id)
    if sanction is None:
        return

    now = datetime.now(KST)
    if is_suspended(sanction.sanction_is_permanent, sanction.sanction_suspended_until, now):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=suspension_message(sanction.sanction_is_permanent, sanction.sanction_suspended_until)
        )


# ===== 공통 함수 =====

# 제재 상태 -> 응답 DTO (제재 기록이 없으면 기본값)
def _to_state_dto(sanction: UserSanction | None, user_id: int, now: datetime) -> SanctionStateDTO:
    if sanction is None:
        return SanctionStateDTO(user_id=user_id)

    # 기간 정지가 이미 끝났으면 종료 일시는 내려주지 않음
    suspended = is_suspended(sanction.sanction_is_permanent, sanction.sanction_suspended_until, now)
    until = sanction.sanction_suspended_until if suspended and not sanction.sanction_is_permanent else None

    return SanctionStateDTO(
        user_id=user_id,
        warning_count=sanction.sanction_warning_count,
        sanction_level=sanction.sanction_level,
        is_suspended=suspended,
        is_permanent=sanction.sanction_is_permanent,
        suspended_until=until,
        released_at=sanction.sanction_released_at,
        release_reason=sanction.sanction_release_reason
    )


# 경고 기록 -> 내역 한 줄
def _to_warning_item(w) -> WarningItemDTO:
    return WarningItemDTO(
        warning_id=w.warning_id,
        post_id=w.post_id,
        post_title=w.post.post_title if w.post else None,
        warning_reason=w.warning_reason,
        warning_created_at=w.warning_created_at,
        admin_name=w.admin.admin_name if w.admin else None,
        is_cancelled=w.warning_cancelled_at is not None,
        cancelled_at=w.warning_cancelled_at,
        cancel_reason=w.warning_cancel_reason,
        cancelled_admin_name=w.cancelled_admin.admin_name if w.cancelled_admin else None
    )
