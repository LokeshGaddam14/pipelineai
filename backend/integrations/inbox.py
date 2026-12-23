"""Finds replies in Gmail (IMAP, read-only) using the same app password as sending."""
import imaplib
from datetime import datetime

try:
    from backend.core import config, database as db
except ModuleNotFoundError:
    from core import config, database as db


def sync_replies() -> dict:
    """Marks a sent lead 'replied' if that address has written since we mailed it. A 'no' counts too."""
    found = []
    box = imaplib.IMAP4_SSL("imap.gmail.com", timeout=20)
    try:
        box.login(config.SMTP_USER, config.SMTP_APP_PASSWORD)
        box.select("INBOX", readonly=True)
        for lead in db.get_all_leads():
            if lead["status"] != "sent" or not lead["email"] or '"' in lead["email"]:
                continue
            since = datetime.fromisoformat(lead["sent_at"]).strftime("%d-%b-%Y")
            _, data = box.search(None, "FROM", f'"{lead["email"]}"', "SINCE", since)
            if data and data[0]:
                db.update_lead(lead["id"], {"status": "replied"})
                found.append(lead["company"])
    finally:
        box.logout()
    return {"replied": found}
