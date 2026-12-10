import asyncio
import html
import logging
import os
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy import or_, select

from app.infrastructure.postgresql import AsyncSessionLocal
from app.model.analysis_input import AnalysisInput
from app.model.analysis_model import Analysis
from app.model.notification_model import Notification
from app.model.support_bookmark_model import SupportBookmark
from app.model.user_model import User
from app.repository.analysis_input_repository import AnalysisInputRepository
from app.repository.user_repository import WITHDRAWN_STATUS
from app.service.support_bookmark_service import _fallback_url, _program_index
from app.service.support_service import SupportService, _in_seoul, load_programs
from app.util.mail_util import send_mail

log = logging.getLogger(__name__)

KST = ZoneInfo("Asia/Seoul")
SEND_START_HOUR = 9
SEND_END_HOUR = 21
CHECK_INTERVAL_SECONDS = 30 * 60
ALERT_DAYS = (2, 0)
KIND_SUPPORT_NEW = "SUPPORT_NEW"
NEW_PROGRAM_DAYS = 7
NEW_PROGRAM_MAX_PER_ANALYSIS = 3
NEW_PROGRAM_INTERVAL_SECONDS = 3 * 60 * 60
FRONT_URL = os.getenv("FRONT_END_URL", "").rstrip("/")
SUPPORT_PAGE_URL = f"{FRONT_URL}/support"
MAIL_ASSET_DIR = Path(__file__).resolve().parent.parent / "data" / "mail"
ICON_CID = "startfit-icon"
MAIL_IMAGES = {ICON_CID: str(MAIL_ASSET_DIR / "icon.png")}


WEEKDAYS = "월화수목금토일"
MAIN = "#1F3A5F"
DANGER = "#E5484D"
MINT = "#5EF0DC"
BRAND_BG = "#0E1A2E"
FOOTER_TEXT = "#ACBBD0"
SERVICE_LINKS = [
    ("서비스 소개", "/about"),
    ("상권 분석", "/analysis"),
    ("지원사업 매칭", "/support"),
    ("기획서 AI 분석", "/report-job"),
    ("커뮤니티", "/posts"),
]
DATA_SOURCES = [
    ("소상공인시장진흥공단", "https://www.semas.or.kr"),
    ("서울시 상권분석서비스", "https://golmok.seoul.go.kr"),
    ("한국부동산원", "https://www.reb.or.kr"),
]


def _label(deadline: date, today: date) -> str:
    return "D-DAY" if deadline == today else f"D-{(deadline - today).days}"


def _date_text(d: date) -> str:
    return f"{d:%Y.%m.%d} ({WEEKDAYS[d.weekday()]})"


def _body(name: str | None, items: list[dict]) -> str:
    lines: list[str] = []
    for item in items:
        lines.append(f"[{item['label']}] {item['title']} (마감 {_date_text(item['deadline'])})")
        if item["url"]:
            lines.append(f"  {item['url']}")
    return "\n".join([
        f"{name or '회원'}님, 관심 등록한 지원사업의 마감이 다가왔습니다.",
        "",
        *lines,
        "",
        f"StartFit 지원사업 보기: {SUPPORT_PAGE_URL}",
        "",
        "이 메일은 회원가입 때 '지원사업 마감 알림'에 동의하신 분께 보내 드립니다.",
        "공고의 관심 등록을 해제하면 그 공고의 알림은 더 이상 보내지 않습니다.",
    ])


def _card(item: dict) -> str:
    color = DANGER if item["label"] == "D-DAY" else MAIN
    link = (
        f'<a href="{html.escape(item["url"])}" style="display:inline-block;margin-top:14px;font-size:14px;'
        f'font-weight:600;color:{MAIN};text-decoration:underline;">공고 자세히 보기</a>'
        if item["url"] else ""
    )
    return f"""
<tr><td style="padding:0 0 12px;">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="border:1px solid #E5E8EC;border-radius:12px;background:#FFFFFF;">
    <tr><td style="padding:20px 22px;">
      <span style="display:inline-block;padding:4px 10px;border-radius:6px;background:{color};color:#FFFFFF;font-size:13px;font-weight:700;">{item["label"]}</span>
      <p style="margin:12px 0 6px;font-size:16px;font-weight:700;line-height:1.5;color:#1A1A1A;">{html.escape(item["title"])}</p>
      <p style="margin:0;font-size:14px;color:#6B7280;">마감일 {_date_text(item["deadline"])}</p>
      {link}
    </td></tr>
  </table>
</td></tr>"""


def _footer_links(title: str, links: list[tuple[str, str]]) -> str:
    rows = "".join(
        f'<p style="margin:0 0 8px;"><a href="{html.escape(url)}" style="font-size:13px;color:{FOOTER_TEXT};text-decoration:none;">{label}</a></p>'
        for label, url in links
    )
    return f'<p style="margin:0 0 14px;font-size:14px;font-weight:700;color:{MINT};">{title}</p>{rows}'


def _footer() -> str:
    services = [(label, f"{FRONT_URL}{path}") for label, path in SERVICE_LINKS]
    return f"""
    <tr><td style="background:{BRAND_BG};padding:36px 32px 32px;">
      <table role="presentation" cellpadding="0" cellspacing="0"><tr>
        <td valign="middle"><img src="cid:{ICON_CID}" width="32" height="32" alt="" style="display:block;border:0;"></td>
        <td valign="middle" style="padding-left:10px;font-size:22px;font-weight:800;color:#FFFFFF;">StartFit</td>
      </tr></table>
      <p style="margin:14px 0 28px;font-size:13px;color:{FOOTER_TEXT};">창업, 데이터로 먼저 확인하세요.</p>
      <table role="presentation" width="100%" cellpadding="0" cellspacing="0">
        <tr>
          <td valign="top" width="34%">{_footer_links("서비스", services)}</td>
          <td valign="top" width="40%">{_footer_links("데이터 출처", DATA_SOURCES)}</td>
          <td valign="top"><p style="margin:0 0 14px;font-size:14px;font-weight:700;color:{MINT};">안내</p><p style="margin:0;font-size:13px;color:{FOOTER_TEXT};">데이터 기준일 2026.10</p></td>
        </tr>
      </table>
      <p style="margin:28px 0 0;padding-top:20px;border-top:1px solid #22324A;font-size:12px;line-height:1.7;color:#7C8BA1;">이 메일은 회원가입 때 '지원사업 마감 알림'에 동의하신 분께 보내 드립니다.<br>공고의 관심 등록을 해제하면 그 공고의 알림은 더 이상 보내지 않습니다.</p>
    </td></tr>"""


def _html(name: str | None, items: list[dict]) -> str:
    cards = "".join(_card(item) for item in items)
    return f"""<!DOCTYPE html>
<html lang="ko"><body style="margin:0;padding:0;background:#F3F4F6;">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#F3F4F6;font-family:'Apple SD Gothic Neo','Malgun Gothic',sans-serif;">
<tr><td align="center" style="padding:40px 16px;">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:560px;background:#FFFFFF;border-radius:16px;overflow:hidden;">
    <tr><td align="center" style="background:{BRAND_BG};padding:36px 24px 32px;">
      <table role="presentation" cellpadding="0" cellspacing="0"><tr>
        <td valign="middle"><img src="cid:{ICON_CID}" width="44" height="44" alt="" style="display:block;border:0;"></td>
        <td valign="middle" style="padding-left:12px;font-size:32px;font-weight:800;letter-spacing:-0.5px;color:#FFFFFF;">StartFit</td>
      </tr></table>
      <p style="margin:14px 0 0;font-size:14px;color:{FOOTER_TEXT};">지원사업 마감 알림</p>
    </td></tr>
    <tr><td style="padding:36px 32px 8px;">
      <p style="margin:0 0 10px;font-size:22px;font-weight:700;color:#1A1A1A;">곧 마감되는 지원사업이 있어요</p>
      <p style="margin:0 0 28px;font-size:15px;line-height:1.6;color:#4B5563;">{html.escape(name or "회원")}님이 관심 등록한 지원사업 {len(items)}건의 마감이 다가왔습니다.<br>신청을 놓치지 않도록 확인해 보세요.</p>
      <table role="presentation" width="100%" cellpadding="0" cellspacing="0">{cards}</table>
    </td></tr>
    <tr><td align="center" style="padding:20px 32px 40px;">
      <a href="{html.escape(SUPPORT_PAGE_URL)}" style="display:inline-block;padding:15px 40px;border-radius:10px;background:{MAIN};color:#FFFFFF;font-size:16px;font-weight:700;text-decoration:none;">StartFit에서 확인하기</a>
    </td></tr>
    {_footer()}
  </table>
</td></tr>
</table>
</body></html>"""


async def send_deadline_alerts(today: date) -> int:
    targets = {today + timedelta(days=d) for d in ALERT_DAYS}
    start_of_today = datetime.combine(today, time.min, KST).astimezone(timezone.utc)

    async with AsyncSessionLocal() as db:
        result = await db.execute(
            select(SupportBookmark, User)
            .join(User, User.user_id == SupportBookmark.user_id)
            .where(
                or_(SupportBookmark.bookmark_deadline_date.is_(None), SupportBookmark.bookmark_deadline_date >= today),
                SupportBookmark.bookmark_created_at < start_of_today,
                User.user_agree_marketing.is_(True),
                User.user_status != WITHDRAWN_STATUS,
                or_(SupportBookmark.bookmark_notified_at.is_(None), SupportBookmark.bookmark_notified_at < start_of_today),
            )
        )
        rows = result.all()
        if not rows:
            return 0

        index = await _program_index()
        by_user: dict[int, tuple[User, list[SupportBookmark]]] = {}
        for bookmark, user in rows:
            program = index.get((bookmark.bookmark_program_source, bookmark.bookmark_program_id))
            if program and program["end_date"] != bookmark.bookmark_deadline_date:
                bookmark.bookmark_deadline_date = program["end_date"]
            if bookmark.bookmark_deadline_date in targets:
                by_user.setdefault(user.user_id, (user, []))[1].append(bookmark)
        await db.commit()

        sent = 0
        for user, bookmarks in by_user.values():
            bookmarks.sort(key=lambda b: b.bookmark_deadline_date)
            items: list[dict] = []
            for b in bookmarks:
                program = index.get((b.bookmark_program_source, b.bookmark_program_id))
                items.append({
                    "label": _label(b.bookmark_deadline_date, today),
                    "title": program["title"] if program else "관심 지원사업",
                    "deadline": b.bookmark_deadline_date,
                    "url": (program["detail_url"] or program["apply_url"]) if program else _fallback_url(b.bookmark_program_source, b.bookmark_program_id),
                })

            subject = f"[StartFit] 곧 마감되는 관심 지원사업 {len(bookmarks)}건"
            try:
                await send_mail(user.user_email, subject, _body(user.user_name, items), _html(user.user_name, items), MAIL_IMAGES)
            except Exception as e:
                log.warning("마감 알림 메일 실패 user_id=%s: %s", user.user_id, e)
                continue

            now = datetime.now(timezone.utc)
            for b in bookmarks:
                b.bookmark_notified_at = now
            await db.commit()
            sent += 1
        return sent


async def run_deadline_alert_loop() -> None:
    while True:
        now = datetime.now(KST)
        if SEND_START_HOUR <= now.hour < SEND_END_HOUR:
            try:
                count = await send_deadline_alerts(now.date())
                if count:
                    log.info("지원사업 마감 알림 %d명에게 발송", count)
            except Exception:
                log.exception("지원사업 마감 알림 실행 실패, 다음 확인 때 다시 시도")
        await asyncio.sleep(CHECK_INTERVAL_SECONDS)


async def _fresh_programs(today: date) -> list[dict]:
    since = today - timedelta(days=NEW_PROGRAM_DAYS)
    return [
        r for r in await load_programs()
        if r["start_date"] and since <= r["start_date"] <= today
        and (r["end_date"] is None or r["end_date"] >= today)
        and _in_seoul(r)
    ]


async def send_new_program_notices(today: date) -> int:
    fresh = await _fresh_programs(today)
    if not fresh:
        return 0

    async with AsyncSessionLocal() as db:
        saved = (await db.execute(
            select(AnalysisInput.input_id, AnalysisInput.user_id)
            .join(Analysis, Analysis.input_id == AnalysisInput.input_id)
            .join(User, User.user_id == AnalysisInput.user_id)
            .where(Analysis.analysis_is_saved.is_(True), User.user_status != WITHDRAWN_STATUS)
            .distinct()
        )).all()
        service = SupportService(AnalysisInputRepository(db), None)

        created = 0
        for input_id, user_id in saved:
            try:
                matched = await service._filter_by_analysis(fresh, input_id, user_id)
            except Exception as e:
                log.warning("새 지원사업 알림 매칭 실패 input_id=%s: %s", input_id, e)
                continue
            titles = list(dict.fromkeys(r["title"][:200] for r in matched))
            if not titles:
                continue
            sent = set((await db.execute(
                select(Notification.post_title).where(
                    Notification.receiver_id == user_id,
                    Notification.notification_kind == KIND_SUPPORT_NEW,
                    Notification.post_id == input_id,
                    Notification.post_title.in_(titles),
                )
            )).scalars())
            now = datetime.now(timezone.utc)
            for title in [t for t in titles if t not in sent][:NEW_PROGRAM_MAX_PER_ANALYSIS]:
                db.add(Notification(
                    receiver_id=user_id,
                    notification_kind=KIND_SUPPORT_NEW,
                    post_id=input_id,
                    post_title=title,
                    notification_count=1,
                    notification_created_at=now,
                ))
                created += 1
        await db.commit()
        return created


async def run_new_program_alert_loop() -> None:
    while True:
        now = datetime.now(KST)
        if SEND_START_HOUR <= now.hour < SEND_END_HOUR:
            try:
                count = await send_new_program_notices(now.date())
                if count:
                    log.info("새 지원사업 알림 %d건 생성", count)
            except Exception:
                log.exception("새 지원사업 알림 실행 실패, 다음 확인 때 다시 시도")
        await asyncio.sleep(NEW_PROGRAM_INTERVAL_SECONDS)
