"""Gmail, drafts only.

Scopes: gmail.compose (create drafts) and gmail.readonly (see whether a draft was sent and
whether anyone replied). This module never sends mail; tests/test_safety.py enforces it.

Auth uses your own Google Cloud OAuth client ("Desktop app") in testing mode, with you as
the only test user. The token lives in <data>/secrets/, never in the image or in git.
"""

from __future__ import annotations

import base64
import html
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from email.message import EmailMessage
from pathlib import Path

SCOPES = [
    "https://www.googleapis.com/auth/gmail.compose",
    "https://www.googleapis.com/auth/gmail.readonly",
]
CLIENT_FILE = "gmail_client_secret.json"
TOKEN_FILE = "gmail_token.json"
OAUTH_PORT = 8765


class GmailError(Exception):
    pass


# ---------------------------------------------------------------- markdown -> email parts

_LINK = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
_BOLD = re.compile(r"\*\*([^*]+)\*\*")


def _inline_html(text: str) -> str:
    out, last = [], 0
    for m in _LINK.finditer(text):
        out.append(html.escape(text[last : m.start()]))
        out.append(f'<a href="{html.escape(m.group(2), quote=True)}">{html.escape(m.group(1))}</a>')
        last = m.end()
    out.append(html.escape(text[last:]))
    return _BOLD.sub(r"<b>\1</b>", "".join(out))


def markdown_to_html(md: str) -> str:
    """Paragraphs, '- ' bullets, [text](url) links and **bold**. Enough for a short email."""
    blocks = [b for b in re.split(r"\n\s*\n", md.strip()) if b.strip()]
    parts = []
    for block in blocks:
        lines = block.splitlines()
        if all(line.lstrip().startswith(("- ", "* ")) for line in lines):
            items = "".join(f"<li>{_inline_html(line.lstrip()[2:])}</li>" for line in lines)
            parts.append(f"<ul>{items}</ul>")
        else:
            parts.append("<p>" + "<br>".join(_inline_html(line) for line in lines) + "</p>")
    return "<div>" + "".join(parts) + "</div>"


def markdown_to_text(md: str) -> str:
    """Plain-text fallback: links become 'text (url)'; bold markers dropped."""
    return _BOLD.sub(r"\1", _LINK.sub(r"\1 (\2)", md.strip()))


def build_message(
    *, to: str, subject: str, body_md: str, signature_md: str, attachment: Path | None, attachment_name: str
) -> EmailMessage:
    full = f"{body_md.strip()}\n\n{signature_md.strip()}"
    msg = EmailMessage()
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(markdown_to_text(full))
    msg.add_alternative(markdown_to_html(full), subtype="html")
    if attachment is not None:
        msg.add_attachment(attachment.read_bytes(), maintype="application", subtype="pdf", filename=attachment_name)
    return msg


def encode(msg: EmailMessage) -> str:
    return base64.urlsafe_b64encode(msg.as_bytes()).decode()


# ---------------------------------------------------------------- auth + service


def secrets_dir(data_dir: Path) -> Path:
    path = Path(data_dir) / "secrets"
    path.mkdir(parents=True, exist_ok=True)
    return path


def authorize(data_dir: Path, *, bind_all: bool = True) -> Path:
    """Interactive one-time login. Prints a URL; open it in your browser on the host."""
    from google_auth_oauthlib.flow import InstalledAppFlow

    client = secrets_dir(data_dir) / CLIENT_FILE
    if not client.exists():
        raise GmailError(f"put your OAuth client file at {client} first (see docs/GMAIL_SETUP.md)")
    flow = InstalledAppFlow.from_client_secrets_file(str(client), SCOPES)
    creds = flow.run_local_server(
        host="localhost",
        bind_addr="0.0.0.0" if bind_all else None,  # inside Docker the port is published to the host
        port=OAUTH_PORT,
        open_browser=False,
        authorization_prompt_message="Open this URL in your browser to allow Gmail drafts:\n{url}\n",
        success_message="Job Intel can now create Gmail drafts. You can close this tab.",
    )
    token = secrets_dir(data_dir) / TOKEN_FILE
    token.write_text(creds.to_json(), encoding="utf-8")
    return token


def service(data_dir: Path):
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    token = secrets_dir(data_dir) / TOKEN_FILE
    if not token.exists():
        raise GmailError("Gmail is not connected yet; run `jobintel auth gmail`")
    creds = Credentials.from_authorized_user_file(str(token), SCOPES)
    if not creds.valid:
        if creds.expired and creds.refresh_token:
            creds.refresh(Request())
            token.write_text(creds.to_json(), encoding="utf-8")
        else:
            raise GmailError("Gmail login expired; run `jobintel auth gmail` again")
    return build("gmail", "v1", credentials=creds, cache_discovery=False)


def create_draft(svc, msg: EmailMessage) -> tuple[str, str]:
    """Returns (draft id, thread id). Drafts only: there is no send path in this module."""
    result = svc.users().drafts().create(userId="me", body={"message": {"raw": encode(msg)}}).execute()
    return result["id"], result["message"]["threadId"]


# ---------------------------------------------------------------- sent / reply tracking


@dataclass(frozen=True)
class ThreadState:
    draft_exists: bool
    sent_at: datetime | None
    replied_at: datetime | None


def thread_state(svc, draft_id: str, thread_id: str) -> ThreadState:
    from googleapiclient.errors import HttpError

    try:
        svc.users().drafts().get(userId="me", id=draft_id, format="minimal").execute()
        exists = True
    except HttpError as exc:
        if (getattr(exc, "status_code", None) or exc.resp.status) != 404:
            raise
        exists = False
    if exists:
        return ThreadState(True, None, None)
    try:
        thread = svc.users().threads().get(userId="me", id=thread_id, format="minimal").execute()
    except HttpError:
        return ThreadState(False, None, None)  # draft deleted without sending
    sent_at = replied_at = None
    for message in thread.get("messages", []):
        when = datetime.fromtimestamp(int(message.get("internalDate", "0")) / 1000, tz=UTC)
        labels = set(message.get("labelIds", []))
        if "SENT" in labels:
            sent_at = sent_at or when
        elif "DRAFT" not in labels and sent_at and when > sent_at:
            replied_at = replied_at or when
    return ThreadState(False, sent_at, replied_at)


def add_working_days(start: date, days: int) -> date:
    current = start
    while days > 0:
        current += timedelta(days=1)
        if current.weekday() < 5:
            days -= 1
    return current
