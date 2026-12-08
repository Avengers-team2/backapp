from fastapi import Depends, HTTPException, status
from app.repository.post_repository import PostRepository, get_post_repository
from app.enum.post_enum import PostSortEnum, PostCategoryEnum
from app.schema.post_schema import PostCreateDTO, PostUpdateDTO, PostListResponseDTO, PostDetailResponseDTO
from app.schema.common_schema import PageResponseDTO
from app.schema.post_comment_schema import CommentResponseDTO
from app.schema.post_like_schema import PostLikeStatusResponseDTO
from app.schema.user_schema import UserSummaryDTO
from app.repository.post_like_repository import PostLikeRepository, get_post_like_repository
from app.repository.post_bookmark_repository import PostBookmarkRepository, get_post_bookmark_repository
from app.schema.post_bookmark_schema import PostBookmarkStatusResponseDTO
from app.service.post_image_service import PostImageService, get_post_image_service
from app.repository.user_sanction_repository import UserSanctionRepository, get_user_sanction_repository
from app.service.user_sanction_service import ensure_can_write
from app.service.notification_service import NotificationService, get_notification_service, KIND_LIKE
from app.util.profanity_util import mask_profanity


class PostService:
    def __init__(self, post_repo: PostRepository, like_repo: PostLikeRepository, bookmark_repo: PostBookmarkRepository,
                 image_service: PostImageService, sanction_repo: UserSanctionRepository,
                 notification_service: NotificationService | None = None):
        self.post_repo = post_repo
        self.like_repo = like_repo
        self.bookmark_repo = bookmark_repo
        self.image_service = image_service
        self.sanction_repo = sanction_repo
        self.notification_service = notification_service

    async def create_post(self, user_id: int, post: PostCreateDTO) -> int:
        await ensure_can_write(self.sanction_repo, user_id)  # 경고 누적 정지 중이면 403
        _check_writable_category(post.post_category)
        post = post.model_copy(update={
            "post_title": mask_profanity(post.post_title),
            "post_content": mask_profanity(post.post_content),
        })  # 욕설은 * 로 가려서 저장
        new_post_id = await self.post_repo.create_post(user_id, post)
        await self.image_service.save_images(new_post_id, post.post_image_urls)
        return new_post_id


    async def get_post_list(
            self,
            page: int,
            size: int = 10,
            sort_by: PostSortEnum = PostSortEnum.LATEST,
            keyword: str | None = None,
            category: PostCategoryEnum | None = None
            ) -> PageResponseDTO[PostListResponseDTO]:

        offset = _calc_offset(page, size)

        if keyword:
            keyword = keyword.strip() or None

        posts, total = await self.post_repo.find_post_by_paging(
            offset=offset,
            limit=size,
            sort_by=sort_by,
            search=keyword,
            category=category
        )

        return _build_post_page(posts, total, offset, size)


    async def get_post_detail(self, post_id: int, user_id: int | None = None) -> PostDetailResponseDTO:
        post = await self.post_repo.get_by_id(post_id)

        if post is None:
            raise _post_not_found_error()
        view_count = await self.post_repo.increase_view_count(post_id)

        comments = sorted(post.comments, key=lambda c: c.comment_id)
        comments_map: dict[int, CommentResponseDTO] = {}
        for c in comments:
            comments_map[c.comment_id] = CommentResponseDTO(
                comment_id=c.comment_id,
                comment_content=c.comment_content,
                parent_comment_id=c.parent_comment_id,
                comment_created_at=c.comment_created_at,
                comment_updated_at=c.comment_updated_at,
                comment_deleted_at=c.comment_deleted_at,
                user=UserSummaryDTO.model_validate(c.user),
                children=[]
          )
        root_comments = []
        for dto in comments_map.values():
            if dto.parent_comment_id is None:
                root_comments.append(dto)
            else:
                parent = comments_map.get(dto.parent_comment_id)
                if parent:
                    parent.children.append(dto)

        # 화면에 실제로 보이는 댓글 수 (부모가 삭제돼 숨겨진 답글은 제외)
        comment_count = _count_tree(root_comments)

        # 로그인한 경우에만 좋아요·북마크 여부 확인
        is_liked = False
        is_bookmarked = False
        if user_id is not None:
            is_liked = await self.like_repo.exists_like(user_id, post_id)
            is_bookmarked = await self.bookmark_repo.exists_bookmark(user_id, post_id)

        return PostDetailResponseDTO(
            post_id=post.post_id,
            post_category=post.post_category,
            post_title=post.post_title,
            post_content=post.post_content,
            images=await self.image_service.get_images(post_id),
            post_view_count=view_count,
            post_like_count=post.post_like_count,
            post_created_at=post.post_created_at,
            post_updated_at=post.post_updated_at,
            post_deleted_at=post.post_deleted_at,
            user=UserSummaryDTO.model_validate(post.user),
            comments=root_comments,
            post_comment_count=comment_count,
            is_liked=is_liked,
            is_bookmarked=is_bookmarked
        )


    async def update_post(self, post_id: int, user_id: int, update_dto: PostUpdateDTO) -> int:
        _check_writable_category(update_dto.post_category)
        await _get_owned_post(self.post_repo, post_id, user_id, "본인 글만 수정할 수 있습니다")

        update_data = update_dto.model_dump(exclude={"post_image_urls"})   # 사진은 post_image 테이블에 따로 저장
        update_data["post_title"] = mask_profanity(update_data["post_title"])  # 욕설은 * 로 가려서 저장
        update_data["post_content"] = mask_profanity(update_data["post_content"])
        updated_id = await self.post_repo.update_post(post_id, update_data)

        if updated_id is None:
            raise _post_not_found_error()

        await self.image_service.replace_images(post_id, update_dto.post_image_urls)
        return updated_id

    async def delete_post(self, post_id: int, user_id: int) -> bool:
        await _get_owned_post(self.post_repo, post_id, user_id, "본인 글만 삭제할 수 있습니다")

        deleted = await self.post_repo.delete_post(post_id)

        if deleted is False:
            raise _post_not_found_error()

        # 글이 지워지면 그 글을 가리키는 알림도 함께 지운다
        if self.notification_service is not None:
            await self.notification_service.delete_for_post(post_id)

        return True

    async def get_my_posts(
            self,
            user_id: int,
            page: int,
            size: int = 10,
            keyword: str | None = None
        )-> PageResponseDTO[PostListResponseDTO]:

        offset = _calc_offset(page, size)
        posts, total = await self.post_repo.find_my_posts(user_id, offset, size, keyword)   # keyword 추가

        return _build_post_page(posts, total, offset, size)

    async def toggle_like(self, post_id: int, user_id: int) -> PostLikeStatusResponseDTO:
        try:
            liked = await self.like_repo.exists_like(user_id, post_id)
            if not liked:
                like_count = await self.post_repo.increase_like_count(post_id)
                if like_count is None:
                    await self.post_repo.db.rollback()
                    raise _post_not_found_error()
                await self.like_repo.create_like(user_id, post_id)
                is_liked = True
            else:
                await self.like_repo.delete_like(user_id, post_id)
                like_count = await self.post_repo.decrease_like_count(post_id)
                if like_count is None:
                    await self.post_repo.db.rollback()
                    raise _post_not_found_error()
                is_liked = False
            await self.post_repo.db.commit()
        except HTTPException:
            raise
        except Exception:
            await self.post_repo.db.rollback()
            raise

        # 알림: 좋아요를 눌렀을 때만 글쓴이에게 (취소는 알림 없음)
        if is_liked and self.notification_service is not None:
            post = await self.post_repo.get_by_id(post_id)
            if post is not None:
                await self.notification_service.notify(post.user_id, user_id, KIND_LIKE, post_id, post.post_title)
        return PostLikeStatusResponseDTO(is_liked=is_liked, post_like_count=like_count)


    async def toggle_bookmark(self, post_id: int, user_id: int) -> PostBookmarkStatusResponseDTO:
        try:
            bookmarked = await self.bookmark_repo.exists_bookmark(user_id, post_id)

            if not bookmarked:
                # 북마크: 삭제 안 된 글인지 먼저 확인
                if not await self.post_repo.exists_post(post_id):
                    raise _post_not_found_error()
                await self.bookmark_repo.create_bookmark(user_id, post_id)
                is_bookmarked = True

            else:
                # 북마크 취소 (글이 삭제됐어도 취소는 가능)
                await self.bookmark_repo.delete_bookmark(user_id, post_id)
                is_bookmarked = False

            await self.post_repo.db.commit()

        except HTTPException:
            raise
        except Exception:
            await self.post_repo.db.rollback()
            raise

        return PostBookmarkStatusResponseDTO(is_bookmarked=is_bookmarked)

    async def get_my_bookmarks(
            self,
            user_id: int,
            page: int,
            size: int = 10
        ) -> PageResponseDTO[PostListResponseDTO]:

        offset = _calc_offset(page, size)
        posts, total = await self.bookmark_repo.find_my_bookmarks(user_id, offset, size)

        return _build_post_page(posts, total, offset, size)


def get_post_service(
        post_repository: PostRepository = Depends(get_post_repository),
        like_repository: PostLikeRepository = Depends(get_post_like_repository),
        bookmark_repository: PostBookmarkRepository = Depends(get_post_bookmark_repository),
        image_service: PostImageService = Depends(get_post_image_service),
        notification_service: NotificationService = Depends(get_notification_service),
        sanction_repository: UserSanctionRepository = Depends(get_user_sanction_repository)
    ):
    return PostService(post_repository, like_repository, bookmark_repository, image_service, sanction_repository,
                       notification_service)


# ===== 공통 함수 =====

# 게시글이 없거나 삭제된 경우의 404 에러 생성
# 회원은 공지 분류로 글을 쓸 수 없음 (공지는 관리자 페이지의 notices로 작성)
def _check_writable_category(category: PostCategoryEnum) -> None:
    if category == PostCategoryEnum.NOTICE:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="공지는 관리자만 작성할 수 있습니다."
        )


def _post_not_found_error() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail="게시글이 없거나 삭제되었습니다."
    )

# 페이지 번호를 1 이상으로 맞추고 offset 계산
def _calc_offset(page: int, size: int) -> int:
    if page < 1:
        page = 1
    return (page - 1) * size


# (게시글, 댓글 수) → 목록 DTO
def _to_list_dto(post, comment_count: int) -> PostListResponseDTO:
    dto = PostListResponseDTO.model_validate(post)
    dto.post_comment_count = comment_count
    return dto


# 조회된 목록을 PageResponseDTO로 변환
def _build_post_page(posts, total: int, offset: int, size: int) -> PageResponseDTO[PostListResponseDTO]:
    total_pages = (total + size - 1) // size
    items = [_to_list_dto(p, c) for p, c in posts]

    return PageResponseDTO(
        total_count=total,
        total_pages=total_pages,
        offset=offset,
        limit=size,
        items=items
    )


# 댓글 트리에서 화면에 보이는 댓글 수 계산
def _count_tree(nodes) -> int:
    return sum(1 + _count_tree(n.children) for n in nodes)


# 글을 찾고, 없으면 404 / 본인 글이 아니면 forbidden_detail 메시지로 403
async def _get_owned_post(post_repo: PostRepository, post_id: int, user_id: int, forbidden_detail: str):
    post = await post_repo.get_by_id(post_id)

    if post is None:
        raise _post_not_found_error()

    if post.user_id != user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=forbidden_detail
        )

    return post
