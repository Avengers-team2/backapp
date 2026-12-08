import asyncio
import os
import smtplib
from email.mime.image import MIMEImage
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from dotenv import load_dotenv

load_dotenv()

# Gmail SMTP 설정 (.env)
#   MAIL_USERNAME=보내는계정@gmail.com
#   MAIL_PASSWORD=Gmail 앱 비밀번호 16자리 (띄어쓰기 있어도 됨)
MAIL_SERVER = os.getenv("MAIL_SERVER", "smtp.gmail.com")
MAIL_PORT = int(os.getenv("MAIL_PORT", "587"))
MAIL_USERNAME = os.getenv("MAIL_USERNAME")
MAIL_PASSWORD = (os.getenv("MAIL_PASSWORD") or "").replace(" ", "")


def _html_part(html: str, images: dict[str, str] | None):
    if not images:
        return MIMEText(html, "html", "utf-8")
    related = MIMEMultipart("related")
    related.attach(MIMEText(html, "html", "utf-8"))
    for cid, path in images.items():
        with open(path, "rb") as f:
            image = MIMEImage(f.read())
        image.add_header("Content-ID", f"<{cid}>")
        image.add_header("Content-Disposition", "inline", filename=os.path.basename(path))
        related.attach(image)
    return related


def _send(to: str, subject: str, body: str, html: str | None = None, images: dict[str, str] | None = None) -> None:
    if not MAIL_USERNAME or not MAIL_PASSWORD:
        raise RuntimeError("메일 설정(MAIL_USERNAME·MAIL_PASSWORD)이 .env에 없습니다.")

    if html:
        message = MIMEMultipart("alternative")
        message.attach(MIMEText(body, "plain", "utf-8"))
        message.attach(_html_part(html, images))
    else:
        message = MIMEText(body, "plain", "utf-8")
    message["Subject"] = subject
    message["From"] = f"StartFit <{MAIL_USERNAME}>"
    message["To"] = to

    with smtplib.SMTP(MAIL_SERVER, MAIL_PORT, timeout=10) as smtp:
        smtp.starttls()
        smtp.login(MAIL_USERNAME, MAIL_PASSWORD)
        smtp.send_message(message)


# 메일 보내기 (smtplib는 기다리는 동안 서버를 멈추게 해서 별도 스레드에서 보낸다)
async def send_mail(to: str, subject: str, body: str, html: str | None = None, images: dict[str, str] | None = None) -> None:
    await asyncio.to_thread(_send, to, subject, body, html, images)
