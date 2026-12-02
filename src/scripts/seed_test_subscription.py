# ⚠️ 로컬 테스트 전용 스크립트입니다. 운영/공용 DB에서는 절대 실행하지 마세요.
#
# 특정 사용자에게 ACTIVE 구독을 넣거나(--remove 시 만료 처리) 합니다.
# 프로젝트의 ORM 모델과 비동기 세션(AsyncSessionLocal)만 사용합니다.
#
# 실행 (backend/src 에서, conda 환경 backapp):
#   python -m scripts.seed_test_subscription --email 내이메일@example.com
#   python -m scripts.seed_test_subscription --email 내이메일@example.com --with-payment
#   python -m scripts.seed_test_subscription --email 내이메일@example.com --remove
import argparse
import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import select

import app.model  # noqa: F401  (모든 모델 매퍼 등록)
from app.enum.payment_enum import PaymentStatus
from app.enum.subscription_enum import SubscriptionStatus
from app.infrastructure.postgresql import AsyncSessionLocal, engine
from app.model.payment_model import Payment
from app.model.subscription_model import Subscription
from app.model.user_model import User

PERIOD_DAYS = 30
TEST_AMOUNT = Decimal("4990")


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="로컬 테스트용 구독 시드 (로컬 전용)")
    p.add_argument("--email", required=True, help="대상 사용자 이메일")
    p.add_argument("--with-payment", action="store_true", help="결제 완료 기록(PAID) 1건도 추가")
    p.add_argument("--remove", action="store_true", help="구독을 만료 상태로 되돌리기 (행은 삭제하지 않음)")
    return p.parse_args()


async def main(args: argparse.Namespace) -> None:
    engine.echo = False  # SQL 로그 끄기
    now = datetime.now(timezone.utc)  # 프로젝트와 동일하게 UTC aware

    async with AsyncSessionLocal() as db:
        users = (await db.execute(select(User).where(User.user_email == args.email))).scalars().all()
        if not users:
            print(f"[안내] 이메일 '{args.email}' 사용자를 찾을 수 없습니다.")
            return
        if len(users) > 1:
            print(f"[안내] 같은 이메일의 사용자가 {len(users)}명입니다 (provider만 다름). 어느 쪽인지 확인이 필요합니다:")
            for u in users:
                print(f"  user_id={u.user_id}, provider={u.user_provider}")
            return
        user = users[0]

        # require_subscription이 보는 것과 같은 기준: 가장 최근 생성된 구독 1건
        sub = (await db.execute(
            select(Subscription)
            .where(Subscription.user_id == user.user_id)
            .order_by(Subscription.subscription_created_at.desc())
            .limit(1)
        )).scalar_one_or_none()

        if args.remove:
            if sub is None:
                print(f"[안내] user_id={user.user_id} 의 구독 행이 없어 되돌릴 것이 없습니다.")
                return
            sub.subscription_status = SubscriptionStatus.EXPIRED
            sub.subscription_current_period_end = now - timedelta(days=1)
            sub.subscription_cancel_at_period_end = False
            await db.commit()
            action = "만료 처리"
        else:
            if sub is None:
                sub = Subscription(user_id=user.user_id, subscription_created_at=now)
                db.add(sub)
                action = "새로 생성"
            else:
                action = "갱신"
            sub.subscription_status = SubscriptionStatus.ACTIVE
            sub.subscription_current_period_start = now
            sub.subscription_current_period_end = now + timedelta(days=PERIOD_DAYS)
            sub.subscription_cancel_at_period_end = False
            sub.subscription_cancel_requested_at = None
            await db.flush()  # subscription_id 확보

            if args.with_payment:
                stamp = now.strftime("%Y%m%d%H%M%S")
                db.add(Payment(
                    subscription_id=sub.subscription_id,
                    payment_order_id=f"TEST-{stamp}",
                    payment_provider_tx_id=f"TEST-TX-{stamp}",
                    payment_amount=TEST_AMOUNT,
                    payment_status=PaymentStatus.PAID,
                    payment_method="CARD",
                    payment_paid_at=now,
                    payment_created_at=now,
                ))
            await db.commit()

        print(f"[완료] {action} (user_id={user.user_id}, email={args.email})")
        print(f"  subscription_id : {sub.subscription_id}")
        print(f"  status          : {sub.subscription_status.value}")
        print(f"  period_end      : {sub.subscription_current_period_end}")
        if args.with_payment and not args.remove:
            print(f"  payment         : TEST-{now.strftime('%Y%m%d%H%M%S')} (PAID, {TEST_AMOUNT}, CARD)")

    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main(parse_args()))
