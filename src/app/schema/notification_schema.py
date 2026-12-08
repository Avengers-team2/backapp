from datetime import datetime

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel


class NotificationItemDTO(BaseModel):
    """알림 한 줄. count 가 2 이상이면 같은 종류 알림을 묶은 것 (예: 댓글 3개)"""
    notification_id: int
    kind: str                 # COMMENT / REPLY / LIKE
    post_id: int
    post_title: str
    count: int
    created_at: datetime
    read_at: datetime | None = None
    is_read: bool

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class NotificationListDTO(BaseModel):
    unread_count: int         # 안 읽은 알림 줄 수 (벨의 빨간 숫자)
    items: list[NotificationItemDTO]

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)
