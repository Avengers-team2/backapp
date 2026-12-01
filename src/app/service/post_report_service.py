from fastapi import Depends, HTTPException, status

from app.repository.post_report_repository import PostReportRepository, get_post_report_repository
from app.repository.post_repository import PostRepository, get_post_repository
from app.schema.post_report_schema import PostReportCreateDTO, PostReportResponseDTO


# 회원 게시글 신고 (예외처리, 트랜잭션 관리)
class PostReportService:

    def __init__(self, report_repo: PostReportRepository, post_repo: PostRepository):
        self.report_repo = report_repo
        self.post_repo = post_repo

    # 1. 게시글 신고
    async def report_post(self, user_id: int, post_id: int, report: PostReportCreateDTO) -> PostReportResponseDTO:
        # 1) 글이 없거나 삭제됐으면 404
        post = await self.post_repo.get_by_id(post_id)
        if post is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="게시글이 없거나 삭제되었습니다."
            )

        # 2) 내 글은 신고할 수 없음
        if post.user_id == user_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="본인 글은 신고할 수 없습니다."
            )

        # 3) 같은 글을 이미 신고했으면 409
        if await self.report_repo.exists_report(user_id, post_id):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="이미 신고한 게시글입니다."
            )

        # 4) 저장
        new_report = await self.report_repo.create_report(user_id, post_id, report)
        await self.report_repo.db.commit()
        return PostReportResponseDTO.model_validate(new_report)


def get_post_report_service(
    report_repo: PostReportRepository = Depends(get_post_report_repository),
    post_repo: PostRepository = Depends(get_post_repository)
):
    return PostReportService(report_repo, post_repo)
