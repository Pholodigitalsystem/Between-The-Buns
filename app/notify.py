"""Email and text messages. Notifications always show in the app; email and text are sent only
once their settings are added in Vercel (see DEPLOY_VERCEL.md):

- email: SMTP_HOST, SMTP_PORT (587), SMTP_USER, SMTP_PASSWORD and EMAIL_FROM, from any email
  service that offers SMTP;
- text messages: TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN and TWILIO_FROM (a Twilio number).
  Text messages cost per message.

Never log or show these settings: they are passwords.
"""
import base64
import os
import re
import smtplib
import urllib.parse
import urllib.request
from email.message import EmailMessage

TIMEOUT = 10


def email_ready() -> bool:
    return bool(os.getenv("SMTP_HOST") and os.getenv("EMAIL_FROM"))


def text_ready() -> bool:
    return bool(os.getenv("TWILIO_ACCOUNT_SID") and os.getenv("TWILIO_AUTH_TOKEN")
                and os.getenv("TWILIO_FROM"))


def app_url() -> str:
    """The address of the app, for links in emails and texts."""
    url = os.getenv("APP_URL", "").strip().rstrip("/")
    if url:
        return url if url.startswith("http") else "https://" + url
    host = os.getenv("VERCEL_PROJECT_PRODUCTION_URL", "").strip()
    return f"https://{host}" if host else ""


def mobile(phone: str) -> str:
    """A phone number as +1XXXXXXXXXX (Canada and the US), or "" when it is not one."""
    digits = re.sub(r"\D", "", phone or "")
    if len(digits) == 10:
        return "+1" + digits
    if len(digits) == 11 and digits.startswith("1"):
        return "+" + digits
    return ""


def send_email(to: str, subject: str, body: str, reply_to: str = "") -> None:
    msg = EmailMessage()
    msg["From"] = os.environ["EMAIL_FROM"]
    msg["To"] = to
    msg["Subject"] = subject
    if reply_to:
        msg["Reply-To"] = reply_to
    msg.set_content(body)
    host, port = os.environ["SMTP_HOST"], int(os.getenv("SMTP_PORT") or 587)
    user, password = os.getenv("SMTP_USER", ""), os.getenv("SMTP_PASSWORD", "")
    if port == 465:
        server = smtplib.SMTP_SSL(host, port, timeout=TIMEOUT)
    else:
        server = smtplib.SMTP(host, port, timeout=TIMEOUT)
        server.starttls()
    try:
        if user:
            server.login(user, password)
        server.send_message(msg)
    finally:
        server.quit()


def send_text(to: str, body: str) -> None:
    sid, auth = os.environ["TWILIO_ACCOUNT_SID"], os.environ["TWILIO_AUTH_TOKEN"]
    data = urllib.parse.urlencode({"To": to, "From": os.environ["TWILIO_FROM"],
                                   "Body": body[:600]}).encode()
    req = urllib.request.Request(
        f"https://api.twilio.com/2010-04-01/Accounts/{urllib.parse.quote(sid)}/Messages.json",
        data=data, method="POST",
        headers={"Authorization": "Basic " + base64.b64encode(f"{sid}:{auth}".encode()).decode()})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as res:  # noqa: S310 (fixed https host)
        if res.status >= 300:
            raise RuntimeError(f"Twilio answered {res.status}")
