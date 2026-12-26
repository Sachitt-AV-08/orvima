"""mail_* tools: send and read email via SMTP/IMAP, no browser needed.

These run against the local machine's network, not a browser. Credentials come
from tool arguments or environment variables so secrets are never baked into
code. Environment fallback (per-call args override):

    ORVIMA_MAIL_HOST       SMTP host (default smtp.gmail.com)
    ORVIMA_MAIL_PORT       SMTP port (default 587)
    ORVIMA_MAIL_USER       SMTP username / email address
    ORVIMA_MAIL_PASS       SMTP password or app password
    ORVIMA_MAIL_USE_TLS    "1" to use STARTTLS (default 1)
    ORVIMA_MAIL_IMAP_HOST  IMAP host (default imap.gmail.com)
    ORVIMA_MAIL_IMAP_PORT  IMAP port (default 993)
    ORVIMA_MAIL_IMAP_USE_SSL "1" to use IMAP SSL (default 1)
"""

from __future__ import annotations

import email
import html
import imaplib
import os
import re
import smtplib
import ssl
import time
from email.header import decode_header, make_header
from email.message import EmailMessage
from email.utils import formatdate


def _env(name: str, default: str | None = None) -> str | None:
    return os.environ.get(name, default)


def _password(args: dict, host: str, own: tuple[str | None, ...]) -> dict:
    """The password for this server, or why there is none. The saved one goes to the owner's own servers only.

    An AI chooses `host`, and a web page can tell it which: logging in there would hand over the password.
    """
    if args.get("password"):
        return {"password": args["password"]}
    if args.get("host") and host.strip().lower() not in {(h or "").strip().lower() for h in own}:
        return {"password": "", "refused": f"the saved mail password is not for {host}, so it was not sent there"}
    return {"password": _env("ORVIMA_MAIL_PASS") or ""}


def _smtp_config(args: dict) -> dict:
    # Treat explicit None as "not provided" so env defaults apply
    use_tls = args.get("use_tls")
    if use_tls is None:
        use_tls = _env("ORVIMA_MAIL_USE_TLS", "1") == "1"
    own = _env("ORVIMA_MAIL_HOST") or "smtp.gmail.com"
    host = args.get("host") or own
    return {
        "host": host,
        "port": int(args.get("port") or _env("ORVIMA_MAIL_PORT") or "587"),
        "user": args.get("user") or _env("ORVIMA_MAIL_USER") or "",
        **_password(args, host, (own,)),
        "use_tls": use_tls,
    }


def _imap_config(args: dict) -> dict:
    # Treat explicit None as "not provided" so env defaults apply
    use_ssl = args.get("use_ssl")
    if use_ssl is None:
        use_ssl = _env("ORVIMA_MAIL_IMAP_USE_SSL", "1") == "1"
    own = _env("ORVIMA_MAIL_IMAP_HOST") or _env("ORVIMA_MAIL_HOST") or "imap.gmail.com"
    host = args.get("host") or own
    return {
        "host": host,
        "port": int(args.get("port") or _env("ORVIMA_MAIL_IMAP_PORT") or "993"),
        "user": args.get("user") or _env("ORVIMA_MAIL_USER") or "",
        **_password(args, host, (own, _env("ORVIMA_MAIL_HOST"))),
        "use_ssl": use_ssl,
    }


def _need_creds(cfg: dict) -> dict | None:
    if cfg.get("refused"):
        return {"ok": False, "error": cfg["refused"]}
    if not cfg["user"] or not cfg["password"]:
        return {
            "ok": False,
            "error": "no mail credentials configured. set ORVIMA_MAIL_USER and "
                     "ORVIMA_MAIL_PASS (or pass user/password in the call)",
        }
    return None


def _header(msg, name: str) -> str:
    """A header as a person reads it. Any subject that is not plain English arrives encoded."""
    raw = str(msg.get(name, "") or "")
    try:
        return str(make_header(decode_header(raw)))
    except Exception:  # noqa: BLE001 - a broken header is still worth showing
        return raw


def _plain(page: str) -> str:
    """The words of an HTML mail, without its markup."""
    page = re.sub(r"(?is)<(style|script|head)\b.*?</\1>", " ", page)
    page = re.sub(r"(?i)<(br|/p|/div|/tr|/li|/h\d)\b[^>]*>", "\n", page)
    page = html.unescape(re.sub(r"(?s)<[^>]+>", "", page))
    return re.sub(r"\s*\n\s*", "\n", re.sub(r"[ \t\xa0\u200c]+", " ", page)).strip()


def _imap(cfg: dict) -> imaplib.IMAP4:
    if cfg["use_ssl"]:
        box = imaplib.IMAP4_SSL(cfg["host"], cfg["port"], timeout=30, ssl_context=ssl.create_default_context())
    else:
        box = imaplib.IMAP4(cfg["host"], cfg["port"], timeout=30)
    box.login(cfg["user"], cfg["password"])
    return box


def _part_text(part) -> str:
    payload = part.get_payload(decode=True)
    if payload is None:
        raw = part.get_payload()
        return raw if isinstance(raw, str) else ""
    try:
        text = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
    except (LookupError, UnicodeError):
        text = payload.decode("utf-8", errors="replace")
    return _plain(text) if part.get_content_type() == "text/html" else text


def _extract_body(msg) -> str:
    """The words of a mail: its plain text, or its HTML when the plain part is missing or blank. Not attachments."""
    try:
        if not msg.is_multipart():
            return _part_text(msg)
        parts = [p for p in msg.walk() if not p.is_multipart() and not p.get_filename()
                 and p.get_content_disposition() != "attachment"]
        for kind in ("text/plain", "text/html"):
            for part in parts:
                text = _part_text(part) if part.get_content_type() == kind else ""
                if text.strip():
                    return text
        return ""
    except Exception:
        return ""


def mail_send(
    to: str,
    subject: str,
    body: str,
    host: str | None = None,
    port: int | None = None,
    user: str | None = None,
    password: str | None = None,
    use_tls: bool | None = None,
) -> dict:
    """Send an email via SMTP.

    Returns {"ok": True, "to": ..., "subject": ...} on success, or
    {"ok": False, "error": ...} on failure. Credentials fall back to
    ORVIMA_MAIL_* environment variables.
    """
    cfg = _smtp_config({
        "host": host, "port": port, "user": user, "password": password,
        "use_tls": use_tls,
    })
    problem = _need_creds(cfg)
    if problem:
        return problem

    try:
        msg = EmailMessage()
        msg["From"] = cfg["user"]
        msg["To"] = to
        msg["Subject"] = subject
        msg["Date"] = formatdate(localtime=True)
        msg.set_content(body)

        if cfg["use_tls"]:
            with smtplib.SMTP(cfg["host"], cfg["port"], timeout=30) as smtp:
                # Check the certificate: without this, anyone in between could read the password.
                smtp.starttls(context=ssl.create_default_context())
                smtp.login(cfg["user"], cfg["password"])
                smtp.send_message(msg)
        else:
            with smtplib.SMTP_SSL(cfg["host"], cfg["port"], timeout=30, context=ssl.create_default_context()) as smtp:
                smtp.login(cfg["user"], cfg["password"])
                smtp.send_message(msg)

        return {"ok": True, "to": to, "subject": subject}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def mail_read(
    count: int = 10,
    host: str | None = None,
    port: int | None = None,
    user: str | None = None,
    password: str | None = None,
    use_ssl: bool | None = None,
) -> dict:
    """Read the most recent emails via IMAP from INBOX.

    Returns {"ok": True, "messages": [...]} where each message has
    uid, subject, from, date, and a body preview. Credentials fall back to
    ORVIMA_MAIL_* environment variables.
    """
    cfg = _imap_config({
        "host": host, "port": port, "user": user, "password": password,
        "use_ssl": use_ssl,
    })
    problem = _need_creds(cfg)
    if problem:
        return problem

    try:
        try:
            n = int(count)
        except (TypeError, ValueError):
            n = 10
        n = max(1, n)

        m = _imap(cfg)
        # Read-only, and PEEK below: looking at a mail must not mark it as read.
        m.select("INBOX", readonly=True)
        _, data = m.search(None, "ALL")
        all_uids = data[0].split() if data and data[0] else []
        # Clamp count to available messages
        n = min(n, len(all_uids))
        if n <= 0:
            uids = []
        else:
            uids = all_uids[-n:]
        if not uids:
            m.logout()
            return {"ok": True, "messages": []}
        messages = []
        for uid in uids:
            _, fetch_data = m.fetch(uid, "(BODY.PEEK[])")
            for response_part in fetch_data:
                if isinstance(response_part, tuple):
                    raw = response_part[1]
                    if isinstance(raw, bytes):
                        # Parse raw RFC822 bytes directly - preserves headers correctly
                        msg = email.message_from_bytes(raw)
                        body = _extract_body(msg)
                        messages.append({
                            "uid": uid.decode() if isinstance(uid, bytes) else str(uid),
                            "subject": _header(msg, "Subject"),
                            "from": _header(msg, "From"),
                            "date": str(msg.get("Date", "") or ""),
                            "preview": body[:300],
                        })
        m.logout()
        return {"ok": True, "messages": messages}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _drafts_folder(box: imaplib.IMAP4) -> str:
    """The mailbox's own drafts folder; its name depends on the provider and the language."""
    _, lines = box.list()
    for line in lines or []:
        text = line.decode(errors="replace") if isinstance(line, bytes) else str(line)
        if "\\drafts" in text.lower():
            quoted = re.search(r'"([^"]*)"\s*$', text)
            return quoted.group(1) if quoted else text.split()[-1]
    return "Drafts"


def mail_draft(
    to: str,
    subject: str,
    body: str,
    host: str | None = None,
    port: int | None = None,
    user: str | None = None,
    password: str | None = None,
    use_ssl: bool | None = None,
) -> dict:
    """Save an email in your own Drafts folder, unsent, so you can read it and send it yourself.

    Uses the same ORVIMA_MAIL_* settings as mail_read.
    """
    cfg = _imap_config({"host": host, "port": port, "user": user, "password": password, "use_ssl": use_ssl})
    problem = _need_creds(cfg)
    if problem:
        return problem
    try:
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = cfg["user"], to, subject
        msg["Date"] = formatdate(localtime=True)
        msg.set_content(body)
        box = _imap(cfg)
        folder = _drafts_folder(box)
        status, detail = box.append(f'"{folder}"', "\\Draft", imaplib.Time2Internaldate(time.time()), msg.as_bytes())
        box.logout()
        if status != "OK":
            return {"ok": False, "error": f"the mail server refused the draft: {detail}"}
        return {"ok": True, "to": to, "subject": subject, "folder": folder, "sent": False}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


MAIL_TOOLS = (
    mail_send,
    mail_read,
    mail_draft,
)
