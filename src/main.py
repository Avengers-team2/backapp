import asyncio
import os
from pathlib import Path
from fastapi import FastAPI
from app.security.cors import setup_cors
from app.security.security_headers import set_up_security
from contextlib import asynccontextmanager
from app.infrastructure.postgresql import engine, Base
from app.infrastructure.redis import start_redis_client
from app.infrastructure.s3 import start_s3_client
import app.model
from app.infrastructure.external.franchise_api import preload_brands
from app.service.support_service import preload_programs
from app.service.support_alert_service import run_deadline_alert_loop, run_new_program_alert_loop
from app.model.analysis_input import ANALYSIS_INPUT_MIGRATIONS
from app.model.report_job_model import REPORT_JOB_MIGRATIONS
from sqlalchemy import text

from app.api import (
    user_api,
    analysis_api,
    report_api,
    bookmark_api,
    subscription_api,
    payment_api,
    post_api,
    support_api,
    auth_api,
    s3_api,
    admin_auth_api,
    admin_notice_api,
    notice_api,
    admin_inquiry_api,
    inquiry_api,
    post_report_api,
    admin_post_api,
    admin_payment_api,
    admin_sanction_api,
    sanction_api,
    notification_api,
    admin_log_api
)

async def preload_ocr_reader():
    try:
        from app.util.report_ocr_util import _get_reader, is_ocr_available
        if is_ocr_available():
            await asyncio.to_thread(_get_reader)
    except Exception as e:
        print(f"OCR 모델 미리 불러오기 실패(검토 때 다시 시도): {e}")

def startup_check() -> None:
    """필수 설정·모델 파일을 점검해 빠진 것은 경고만 출력한다 (서버는 계속 켜짐, 키 값은 출력하지 않음)."""
    app_dir = Path(__file__).resolve().parent / "app"
    tag = "[STARTUP CHECK]"

    mode = os.getenv("REVIEW_MODE")
    if mode == "model":
        print(f"{tag} REVIEW_MODE: model (문단 분류 모델로 검토)")
    else:
        print(f"{tag} REVIEW_MODE: {mode or '없음'} → Gemini로 검토합니다 (모델 모드는 REVIEW_MODE=model)")

    model_dir = os.getenv("PARAGRAPH_MODEL_DIR")
    if model_dir and Path(model_dir).is_dir():
        print(f"{tag} PARAGRAPH_MODEL_DIR: 있음")
    else:
        print(f"{tag} PARAGRAPH_MODEL_DIR: 없음 → TF-IDF 모델로 대신 동작합니다")

    weights = Path(os.getenv("FORECAST_MODEL_PATH", app_dir / "weights" / "final_model4_15.pth"))
    if weights.is_file():
        print(f"{tag} weights/final_model4_15.pth: 있음")
    else:
        print(f"{tag} weights/final_model4_15.pth: 없음 → 매출 예측 기능을 쓸 수 없습니다")

    for key in ("GEMINI_API_KEY", "GEMINI_MODEL"):
        if os.getenv(key):
            print(f"{tag} {key}: 있음")
        else:
            print(f"{tag} {key}: 없음 → Gemini 검토(REVIEW_MODE가 model이 아닐 때)가 실패합니다")


@asynccontextmanager
async def lifespan(app: FastAPI):
    startup_check()
    # 비동기 연결
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        # create_all 은 이미 있는 테이블을 고치지 않으므로, 새 열·길이 변경을 여기서 맞춘다 (여러 번 실행해도 안전)
        for stmt in ANALYSIS_INPUT_MIGRATIONS:
            await conn.execute(text(stmt))
        for stmt in REPORT_JOB_MIGRATIONS:
            await conn.execute(text(stmt))
        print("PostgreSQL 연결 성공!")

    async with start_redis_client(app):
        print("Redis 연결 성공!")

        async with start_s3_client(app):
            print("S3 연결 성공!")

            brand_task = asyncio.create_task(preload_brands())
            support_task = asyncio.create_task(preload_programs())
            alert_task = asyncio.create_task(run_deadline_alert_loop())
            new_program_task = asyncio.create_task(run_new_program_alert_loop())
            ocr_task = asyncio.create_task(preload_ocr_reader())   # OCR 모델 미리 불러오기 (실패해도 서버는 계속 실행)

            # 4. 전이학습 모델 로드
            yield
            brand_task.cancel()
            support_task.cancel()
            alert_task.cancel()
            new_program_task.cancel()
            ocr_task.cancel()

app = FastAPI(
    lifespan=lifespan,
    title="Fast API Service",
    description="파이썬 백엔드 구축!😎",
    version="1.0.0",
    docs_url="/docs", # Swagger
    redoc_url="/redoc"
)

setup_cors(app) 
set_up_security(app)

@app.get("/")
def health_check():
    return {"message": "Hello World"}

app.include_router(user_api.router, prefix="/users", tags=["users"])
app.include_router(analysis_api.router, prefix="/analyses", tags=["analysis"])
app.include_router(report_api.router, prefix="/reports", tags=["report"])
app.include_router(bookmark_api.router, prefix="/bookmarks", tags=["bookmarks"])
app.include_router(subscription_api.router, prefix="/subscriptions", tags=["subscriptions"])
app.include_router(payment_api.router, prefix="/payments", tags=["payments"])
app.include_router(post_api.router, prefix="/post", tags=["posts"])
app.include_router(auth_api.router, prefix="/auth", tags=["auth"])
app.include_router(support_api.router, prefix="/support", tags=["support"])
app.include_router(s3_api.router, prefix="/upload", tags=["upload"])
app.include_router(admin_auth_api.router, prefix="/admin", tags=["admin"])
app.include_router(admin_notice_api.router, prefix="/admin/notices", tags=["admin"])
app.include_router(notice_api.router, prefix="/notices", tags=["notices"])
app.include_router(inquiry_api.router, prefix="/inquiries", tags=["inquiries"])
app.include_router(admin_inquiry_api.router, prefix="/admin/inquiries", tags=["admin"])
app.include_router(post_report_api.router, prefix="/post", tags=["posts"])
app.include_router(admin_post_api.router, prefix="/admin/posts", tags=["admin"])
app.include_router(admin_payment_api.router, prefix="/admin/payments", tags=["admin"])
app.include_router(admin_sanction_api.router, prefix="/admin/sanctions", tags=["admin"])
app.include_router(sanction_api.router, prefix="/sanctions", tags=["sanctions"])
app.include_router(notification_api.router, prefix="/notifications", tags=["notifications"])
app.include_router(admin_log_api.router, prefix="/admin/logs", tags=["admin"])
