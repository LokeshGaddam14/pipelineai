"""
Sends one approved email through Gmail SMTP.

Setup (once): Google Account -> Security -> turn on 2-Step Verification -> App passwords -> create one.
Put that 16-character app password in SMTP_APP_PASSWORD. Never use your normal Gmail password.

Safety built in: SEND_DRY_RUN defaults to true (nothing leaves your machine), only leads you approved
can be sent, and there is a rolling 24h cap (DAILY_SEND_CAP, default 15) to protect your inbox reputation.
"""
import smtplib
from email.message import EmailMessage
from email.utils import formataddr, make_msgid

try:
    from backend.core.config import SMTP_APP_PASSWORD, SMTP_USER, load_sender_profile
except ModuleNotFoundError:
    from core.config import SMTP_APP_PASSWORD, SMTP_USER, load_sender_profile


def smtp_configured() -> bool:
    return bool(SMTP_USER and SMTP_APP_PASSWORD)


def build_message(to_email: str, subject: str, body: str, in_reply_to: str = "", include_opt_out: bool = True) -> EmailMessage:
    profile = load_sender_profile()
    msg = EmailMessage()
    msg["From"] = formataddr((profile.get("name", ""), SMTP_USER))
    msg["To"] = to_email
    msg["Subject"] = subject
    msg["Message-ID"] = make_msgid(domain=(SMTP_USER.split("@")[-1] or "localhost"))
    if in_reply_to:  # makes the follow-up show up in the same thread in the founder's inbox
        msg["In-Reply-To"] = in_reply_to
        msg["References"] = in_reply_to

    parts = [body.rstrip()]
    signature = (profile.get("signature") or "").strip()
    if signature and signature not in parts[0]:
        lines = signature.split("\n")
        if len(lines) > 1:  # first line is just the name, which the writer already ends the email with
            parts[0] += "\n" + "\n".join(lines[1:])
    opt_out = (profile.get("opt_out_line") or "").strip()
    if include_opt_out and opt_out:
        parts.append(opt_out)
    msg.set_content("\n\n".join(parts))
    return msg


def send_email(to_email: str, subject: str, body: str, in_reply_to: str = "", include_opt_out: bool = True) -> str:
    """Raises on failure. Returns the Message-ID so a follow-up can be threaded."""
    msg = build_message(to_email, subject, body, in_reply_to, include_opt_out)
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=20) as server:
        server.login(SMTP_USER, SMTP_APP_PASSWORD)
        server.send_message(msg)
    return str(msg["Message-ID"])
