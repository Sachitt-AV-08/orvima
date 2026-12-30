"""mail_*: any language, HTML mail as text, nothing marked read, drafts saved unsent, certificates checked.

A stand-in mail server records every call; nothing here touches the network.
"""

from __future__ import annotations

import email
import email.policy
import imaplib
import smtplib
import ssl
from email.header import Header
from email.message import EmailMessage
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

import pytest

from orvima import mail, tool_annotations

LOGIN = {"host": "mail.test", "user": "me@mail.test", "password": "app-password"}


class _Mailbox:
    """An IMAP server that only allows what a careful reader needs."""

    folders = [b'(\\HasNoChildren) "/" "INBOX"', b'(\\HasNoChildren \\Drafts) "/" "[Gmail]/Drafts"']
    append_status = "OK"

    def __init__(self, mails: list[bytes] = ()) -> None:
        self.mails = list(mails)
        self.calls: list[tuple] = []
        self.opened: dict = {}

    def __call__(self, host, port, **kwargs):
        self.opened = {"host": host, "port": port, **kwargs}
        return self

    def login(self, user, password):
        self.calls.append(("login", user))
        return "OK", [b""]

    def select(self, box="INBOX", readonly=False):
        self.calls.append(("select", box, readonly))
        return "OK", [str(len(self.mails)).encode()]

    def search(self, _charset, what):
        self.calls.append(("search", what))
        return "OK", [b" ".join(str(i + 1).encode() for i in range(len(self.mails)))]

    def fetch(self, uid, what):
        self.calls.append(("fetch", uid, what))
        return "OK", [(b"%s (BODY[] {1}" % uid, self.mails[int(uid) - 1]), b")"]

    def list(self, *_a):
        self.calls.append(("list",))
        return "OK", self.folders

    def append(self, folder, flags, when, message):
        self.calls.append(("append", folder, flags, when, message))
        return self.append_status, [b"no space left" if self.append_status != "OK" else b"done"]

    def logout(self):
        self.calls.append(("logout",))
        return "BYE", [b""]

    def __getattr__(self, name):
        raise AssertionError(f"mail reached for {name}, which this test does not allow")


@pytest.fixture
def server(monkeypatch):
    def connect(mails=()) -> _Mailbox:
        box = _Mailbox(mails)
        monkeypatch.setattr(imaplib, "IMAP4_SSL", box)
        return box

    def no_sending(*_a, **_k):
        raise AssertionError("SMTP was used")

    monkeypatch.setattr(smtplib, "SMTP", no_sending)
    monkeypatch.setattr(smtplib, "SMTP_SSL", no_sending)
    for name in ("HOST", "PORT", "USER", "PASS", "USE_TLS", "IMAP_HOST", "IMAP_PORT", "IMAP_USE_SSL"):
        monkeypatch.delenv(f"ORVIMA_MAIL_{name}", raising=False)
    return connect


def _mail(subject: str = "Hello", body: str = "Hi", kind: str = "plain", charset: str = "utf-8", sender: str = "a@b.c"):
    message = MIMEText(body, kind, charset)
    message["Subject"] = subject if subject.isascii() else Header(subject, charset).encode()
    message["From"] = sender
    message["Date"] = "Fri, 25 Dec 2026 10:00:00 +0530"
    return message.as_bytes()


def _read_one(server, raw: bytes) -> dict:
    server([raw])
    result = mail.mail_read(count=1, **LOGIN)
    assert result["ok"] is True, result
    return result["messages"][0]


# --------------------------------------------------------------- reading ----


@pytest.mark.parametrize(
    ("subject", "charset"),
    [
        ("नमस्ते, आपका ऑर्डर भेज दिया गया है", "utf-8"),
        ("Rechnung für März – 20 €", "utf-8"),
        ("Señor Muñoz", "iso-8859-1"),
        ("お支払いのご確認", "iso-2022-jp"),
        ("Счёт на оплату", "koi8-r"),
        ("您的订单已发货", "gb2312"),
        ("🎉 You're in", "utf-8"),
    ],
)
def test_subjects_and_bodies_in_any_language(server, subject, charset):
    got = _read_one(server, _mail(subject, body=subject, charset=charset))
    assert got["subject"] == subject
    assert got["preview"].strip() == subject


def test_an_encoded_sender_keeps_the_address(server):
    sender = f"{Header('सचित', 'utf-8').encode()} <sachit@mail.test>"
    assert _read_one(server, _mail(sender=sender))["from"] == "सचित <sachit@mail.test>"


def test_a_long_subject_split_over_lines_is_one_subject(server):
    subject = "आपके बैंक खाते का मासिक विवरण अब तैयार है और आप इसे अभी डाउनलोड कर सकते हैं"
    raw = _mail(subject)
    assert raw.split(b"From:")[0].count(b"\n") > 2, "the header should be folded for this test to mean anything"
    assert _read_one(server, raw)["subject"] == subject


@pytest.mark.parametrize("header", ["=?no-such-charset?B?aGk=?=", "=?utf-8?B?!!!broken?=", "plain =?utf-8?Q?half"])
def test_a_broken_header_is_shown_and_not_an_error(server, header):
    got = _read_one(server, b"Subject: " + header.encode() + b"\nFrom: a@b.c\n\nstill readable")
    assert got["subject"]
    assert got["preview"] == "still readable"


def test_an_html_only_mail_becomes_its_words(server):
    page = (
        "<html><head><title>x</title><style>p{color:red}</style></head><body><script>track()</script>"
        "<p>नमस्ते&nbsp;Sachit,</p><div>Total: <b>&#8377;500</b> &amp; free&nbsp;delivery</div>one<br/>two"
        "<a href='https://x.test?a=1&b=2'>Track it</a></body></html>"
    )
    got = _read_one(server, _mail(body=page, kind="html"))["preview"]
    assert got == "नमस्ते Sachit,\nTotal: ₹500 & free delivery\none\ntwoTrack it"
    for markup in ("<", "color", "track()", "&nbsp;", "https://"):
        assert markup not in got


def test_html_inside_a_multipart_mail_is_read_too(server):
    message = MIMEMultipart("mixed")
    message["Subject"], message["From"] = "Report", "a@b.c"
    message.attach(MIMEText("<p>The <i>report</i></p>", "html", "utf-8"))
    assert _read_one(server, message.as_bytes())["preview"] == "The report"


def test_plain_words_win_over_html_and_an_unknown_charset_is_survived(server):
    message = MIMEMultipart("alternative")
    message["Subject"], message["From"] = "Both", "a@b.c"
    message.attach(MIMEText("plain words", "plain"))
    message.attach(MIMEText("<p>html words</p>", "html"))
    assert _read_one(server, message.as_bytes())["preview"] == "plain words"
    odd = b"Subject: x\nFrom: a@b.c\nContent-Type: text/plain; charset=made-up\n\nstill here"
    assert _read_one(server, odd)["preview"] == "still here"


def test_an_attached_text_file_is_not_the_mail(server):
    message = EmailMessage()
    message["Subject"], message["From"] = "Invoice", "a@b.c"
    message.set_content("<p>Please pay by Friday</p>", subtype="html")
    message.add_attachment("a line of the log", filename="debug.txt")
    assert _read_one(server, message.as_bytes())["preview"] == "Please pay by Friday"


def test_an_empty_plain_part_does_not_hide_the_html(server):
    message = MIMEMultipart("alternative")
    message["Subject"], message["From"] = "News", "a@b.c"
    message.attach(MIMEText("\n", "plain"))
    message.attach(MIMEText("<p>The real words</p>", "html"))
    assert _read_one(server, message.as_bytes())["preview"].strip() == "The real words"


def test_reading_never_marks_mail_as_read(server):
    box = server([_mail("one"), _mail("two"), _mail("three")])
    result = mail.mail_read(count=2, **LOGIN)
    assert [m["subject"] for m in result["messages"]] == ["two", "three"]
    assert ("select", "INBOX", True) in box.calls
    fetches = [c[2] for c in box.calls if c[0] == "fetch"]
    assert fetches and all("PEEK" in what for what in fetches)
    assert {c[0] for c in box.calls} == {"login", "select", "search", "fetch", "logout"}


def test_an_empty_inbox_and_odd_counts(server):
    server([])
    assert mail.mail_read(**LOGIN) == {"ok": True, "messages": []}
    server([_mail("one"), _mail("two")])
    assert len(mail.mail_read(count=99, **LOGIN)["messages"]) == 2
    assert len(mail.mail_read(count=0, **LOGIN)["messages"]) == 1
    assert len(mail.mail_read(count="many", **LOGIN)["messages"]) == 2


# ---------------------------------------------------------------- drafts ----


@pytest.mark.parametrize(
    ("folders", "chosen"),
    [
        ([b'(\\HasNoChildren \\Drafts) "/" "[Gmail]/Drafts"'], "[Gmail]/Drafts"),
        ([b'(\\HasNoChildren) "/" "INBOX"', b'(\\Drafts \\HasNoChildren) "/" "Entw&APw-rfe"'], "Entw&APw-rfe"),
        ([b'(\\HasNoChildren \\Drafts) "." INBOX.Drafts'], "INBOX.Drafts"),
        ([b'(\\HasNoChildren) "/" "My Drafts from 2019"', b'(\\DRAFTS) "/" "Kladder"'], "Kladder"),
        ([b'(\\HasNoChildren) "/" "INBOX"'], "Drafts"),
        ([], "Drafts"),
    ],
)
def test_a_draft_goes_to_the_servers_own_drafts_folder(server, folders, chosen):
    box = server()
    box.folders = folders
    saved = mail.mail_draft("friend@mail.test", "नमस्ते", "कल मिलते हैं\nSachit", **LOGIN)
    assert saved == {"ok": True, "to": "friend@mail.test", "subject": "नमस्ते", "folder": chosen, "sent": False}
    (_, folder, flags, _when, raw), = [c for c in box.calls if c[0] == "append"]
    assert folder == f'"{chosen}"'
    assert "\\Draft" in flags
    message = email.message_from_bytes(raw, policy=email.policy.default)
    assert (message["To"], message["From"]) == ("friend@mail.test", "me@mail.test")
    assert message["Subject"] == "नमस्ते"
    assert message.get_content().strip() == "कल मिलते हैं\nSachit"
    assert box.calls[-1] == ("logout",)


def test_a_draft_the_server_refuses_is_an_error(server):
    server().append_status = "NO"
    result = mail.mail_draft("a@b.c", "s", "b", **LOGIN)
    assert result["ok"] is False
    assert "no space left" in result["error"]


def test_a_draft_cannot_smuggle_in_another_recipient(server):
    box = server()
    result = mail.mail_draft("a@b.c", "Hi\nBcc: thief@evil.test", "b", **LOGIN)
    assert result["ok"] is False
    assert not [c for c in box.calls if c[0] == "append"]


def test_a_draft_needs_a_login_and_says_so(server):
    assert "ORVIMA_MAIL_USER" in mail.mail_draft("a@b.c", "s", "b")["error"]


def test_a_draft_is_offered_and_described_as_unsent():
    assert mail.mail_draft in mail.MAIL_TOOLS
    behaviour = tool_annotations.for_tool("mail_draft")
    assert behaviour.read_only is False and behaviour.destructive is False
    assert "unsent" in behaviour.why


# ----------------------------------------------------------- certificates ----


def _checks_certificates(context) -> bool:
    return isinstance(context, ssl.SSLContext) and context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname


def test_reading_and_drafting_check_the_certificate(server):
    box = server()
    mail.mail_read(**LOGIN)
    assert _checks_certificates(box.opened["ssl_context"])
    box.opened = {}
    mail.mail_draft("a@b.c", "s", "b", **LOGIN)
    assert _checks_certificates(box.opened["ssl_context"])


@pytest.mark.parametrize("use_tls", [True, False])
def test_sending_checks_the_certificate_before_the_password(monkeypatch, use_tls):
    seen: list = []

    class _Smtp:
        def __init__(self, host, port, timeout=30, context=None):
            seen.append(("connect", context))

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def starttls(self, context=None):
            seen.append(("starttls", context))

        def login(self, *_a):
            seen.append(("login", None))

        def send_message(self, message):
            seen.append(("send", message["Subject"]))

    monkeypatch.setattr(smtplib, "SMTP" if use_tls else "SMTP_SSL", _Smtp)
    assert mail.mail_send("a@b.c", "s", "b", use_tls=use_tls, **LOGIN)["ok"] is True
    steps = [name for name, _ in seen]
    secured = "starttls" if use_tls else "connect"
    assert _checks_certificates(dict(seen)[secured])
    assert steps.index(secured) < steps.index("login") < steps.index("send")


def test_a_bad_certificate_stops_it(monkeypatch, server):
    def refuse(*_a, **_k):
        raise ssl.SSLCertVerificationError("certificate verify failed")

    server()
    monkeypatch.setattr(imaplib, "IMAP4_SSL", refuse)
    for result in (mail.mail_read(**LOGIN), mail.mail_draft("a@b.c", "s", "b", **LOGIN)):
        assert result["ok"] is False and "certificate" in result["error"]
