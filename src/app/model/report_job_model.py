from datetime import datetime, timezone
from sqlalchemy import BigInteger, DateTime, Enum, ForeignKey, Identity, String, Text
from sqlalchemy import Integer
from sqlalchemy.orm import Mapped, mapped_column
from app.enum.report_enum import ReportStatus

# PostgreSQL의 Base를 상속받아서 서버가 켜질 때 동기화시킨다.
from app.infrastructure.postgresql import Base
from typing import TYPE_CHECKING


class ReportJob(Base):
    __tablename__ = "report_job"

    # PK
    report_job_id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    # FK
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.user_id"), nullable=False)

    report_job_file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    report_job_file_type: Mapped[str] = mapped_column(String(10), nullable=False)
    report_job_file_size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    report_job_file_path: Mapped[str] = mapped_column(String(500), nullable=False)
    report_job_page_count: Mapped[int | None] = mapped_column(Integer)      # PDF 쪽수 (DOCX는 None)
    report_job_file_hash: Mapped[str | None] = mapped_column(String(64))    # SHA-256, 같은 파일 캐시용

    report_job_created_at: Mapped[datetime] = mapped_column( DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc),)
    report_job_completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    report_job_status: Mapped[ReportStatus] = mapped_column(Enum(ReportStatus, native_enum=False, length=20), default=ReportStatus.PENDING, nullable=False,)
    report_job_error_message: Mapped[str | None] = mapped_column(Text)
    # 검토 시작 때 연결한 상권 분석 (연결 안 하면 NULL)
    report_job_analysis_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("analysis.analysis_id"), nullable=True)


# 기존 report_job 테이블을 새 구조에 맞추는 SQL (main.py 시작 시 실행. 여러 번 실행해도 안전)
# create_all 은 이미 있는 테이블에 열을 추가하지 않으므로, 새로 추가한 열은 여기에 적는다.
REPORT_JOB_MIGRATIONS = [
    "ALTER TABLE report_job ADD COLUMN IF NOT EXISTS report_job_analysis_id BIGINT REFERENCES analysis(analysis_id)",
]
