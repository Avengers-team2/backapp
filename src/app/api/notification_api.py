from fastapi import APIRouter, Depends, HTTPException, status

from app.dependencie.auth_dependency import get_current_user
from app.schema.common_schema import ApiResponseDTO
from app.schema.user_schema import UserClaimDTO
from app.service.notification_service import NotificationService, get_notification_service

router = APIRouter()


@router.get("", summary="내 알림 목록 (최신순) + 안 읽은 개수", response_model=ApiResponseDTO)
async def list_notifications(
    user_claims: UserClaimDTO = Depends(get_current_user),
    service: NotificationService = Depends(get_notification_service),
):
    data = await service.list_notifications(user_claims.user_id)
    return ApiResponseDTO(success=True, message="알림 목록 조회 성공", data=data)


@router.post("/read-all", summary="알림 전체 읽음", response_model=ApiResponseDTO)
async def mark_all_read(
    user_claims: UserClaimDTO = Depends(get_current_user),
    service: NotificationService = Depends(get_notification_service),
):
    await service.mark_all_read(user_claims.user_id)
    return ApiResponseDTO(success=True, message="모두 읽음 처리했습니다.", data=None)


@router.post("/{notification_id}/read", summary="알림 하나 읽음", response_model=ApiResponseDTO)
async def mark_read(
    notification_id: int,
    user_claims: UserClaimDTO = Depends(get_current_user),
    service: NotificationService = Depends(get_notification_service),
):
    changed = await service.mark_read(notification_id, user_claims.user_id)
    if not changed:
        # 없거나, 내 알림이 아니거나, 이미 읽은 경우
        return ApiResponseDTO(success=True, message="이미 읽었거나 알림이 없습니다.", data=None)
    return ApiResponseDTO(success=True, message="읽음 처리했습니다.", data=None)


@router.delete("/{notification_id}", summary="알림 하나 삭제", response_model=ApiResponseDTO)
async def delete_notification(
    notification_id: int,
    user_claims: UserClaimDTO = Depends(get_current_user),
    service: NotificationService = Depends(get_notification_service),
):
    deleted = await service.delete(notification_id, user_claims.user_id)
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="알림이 없거나 삭제되었습니다.")
    return ApiResponseDTO(success=True, message="알림을 삭제했습니다.", data=None)
