"""The door for linked phones, over real TLS: who gets in, what they reach, and how they are put out."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import http.client
import io
import ipaddress
import json
import re
import socket
import ssl
import sys
import threading
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from starlette.requests import HTTPConnection
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, InvalidStatus

from orvima import android_daemon, api_access, laptop, phone_door, remote_desktop, window_only
from orvima.api import create_app

NONCE = "ab" * 16
OPEN = ssl._create_unverified_context()  # a phone goes by the fingerprint, which these tests read themselves


@pytest.fixture(autouse=True)
def fresh(monkeypatch, tmp_path):
    monkeypatch.delenv("ORVIMA_API_TOKEN", raising=False)
    monkeypatch.setattr(api_access, "_run_token", None)
    monkeypatch.setattr(api_access, "_locked", False)
    monkeypatch.setattr(api_access, "_approval_ports", set())
    monkeypatch.setattr(phone_door, "folder", lambda: tmp_path / "phones")
    monkeypatch.setattr(phone_door, "own_addresses", lambda: ["192.168.1.7", "10.0.0.4"])
    monkeypatch.setattr(phone_door, "HOST", "127.0.0.1")  # else Windows asks the developer about its firewall
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as free:
        free.bind(("127.0.0.1", 0))
        monkeypatch.setattr(phone_door, "FIND_PORT", free.getsockname()[1])


@pytest.fixture(scope="module")
def pem(tmp_path_factory):
    """One certificate for the tests that are not about it."""
    return phone_door._new_certificate()


@pytest.fixture
def here(monkeypatch, tmp_path, pem):
    """This computer: its first server, locked as in the laptop app, and its door."""
    phone_door._write(tmp_path / "phones" / "door.pem", pem)
    app = create_app()
    door = phone_door.Door()
    monkeypatch.setattr(phone_door, "door", door)
    monkeypatch.setattr("orvima.api_phones.door", door)
    token = api_access.lock(8311)
    did: list = []
    picture = {"ok": True, "bytes": b"p"}
    monkeypatch.setattr(remote_desktop, "peer_frame", lambda *a, **k: did.append("frame") or picture)
    monkeypatch.setattr(remote_desktop, "peer_input", lambda *a, **k: did.append(a) or {"ok": True})
    client = TestClient(app, headers={"X-Orvima-Token": token})
    yield SimpleNamespace(app=app, door=door, token=token, owner=client, did=did)
    door.close()


def ask(here, method, path, body=None, *, port=0, **headers):
    """(status, answer) through the door. The path goes out exactly as it is written."""
    link = http.client.HTTPSConnection("127.0.0.1", port or here.door.port, context=OPEN, timeout=10)
    try:
        raw = json.dumps(body).encode() if isinstance(body, (dict, list)) else body
        link.putrequest(method, path, skip_host=False, skip_accept_encoding=True)
        for name, value in headers.items():
            link.putheader(name.replace("_", "-"), value)
        if raw is not None:
            link.putheader("Content-Type", "application/json")
            link.putheader("Content-Length", str(len(raw)))
        link.endheaders(raw)
        got = link.getresponse()
        text = got.read()
        try:
            return got.status, json.loads(text)
        except ValueError:
            return got.status, text
    finally:
        link.close()


def shown_certificate(port):
    with socket.create_connection(("127.0.0.1", port), 5) as plain, OPEN.wrap_socket(plain) as s:
        return hashlib.sha256(s.getpeercert(binary_form=True)).hexdigest()


def sign(code, words):
    return hmac.new(code.encode(), words.encode(), hashlib.sha256).hexdigest()


def finish(here, code, seen, **more):
    nonce = ask(here, "POST", "/link/hello", {"nonce": NONCE, "phone": "Pixel"})[1]["nonce"]
    return ask(here, "POST", "/link/finish", {
        "nonce": nonce, "proof": sign(code, f"phone|{nonce}|{seen}"), "phone": "Pixel", "id": "pixel-8", **more,
    })


def link(here, **more):
    code = here.owner.post("/api/phones/link").json()["code"].replace("-", "")
    status, got = finish(here, code, shown_certificate(here.door.port), **more)
    assert status == 200, got
    return got


def wait(what, seconds=5.0):
    end = time.monotonic() + seconds
    while not what():
        assert time.monotonic() < end, "waited too long"
        time.sleep(0.01)


def closed(here):
    """Not by knocking on its port: another program may have that by now."""
    return here.door.port == 0 and here.door._thread is None and here.door._finder is None


def test_a_phone_links_and_gets_a_key_of_its_own(here):
    told: list[str] = []
    here.door.on_linked.append(told.append)
    shown = here.owner.post("/api/phones/link").json()
    assert re.fullmatch(r"([ABCDEFGHJKMNPQRSTVWXYZ2-9]{4}-){2}[ABCDEFGHJKMNPQRSTVWXYZ2-9]{4}", shown["code"])
    assert shown["seconds"] == 300 and shown["addresses"] == ["192.168.1.7", "10.0.0.4"]
    assert shown["port"] == here.door.port and shown["port"] in range(8331, 8341)
    assert shown["qr"].startswith("<svg") and "<script" not in shown["qr"]
    assert here.owner.get("/api/phones").json() == {"ok": True, "phones": [], "open": True}

    code, seen = shown["code"].replace("-", ""), shown_certificate(shown["port"])
    status, hello = ask(here, "POST", "/link/hello", {"nonce": NONCE, "phone": "Pixel"})
    assert status == 200 and re.fullmatch("[0-9a-f]{32}", hello["nonce"])
    assert hello["proof"] == sign(code, f"laptop|{NONCE}|{seen}") and hello["name"]
    status, linked = finish(here, code, seen)
    assert status == 200 and linked["id"] == "pixel-8" and len(linked["key"]) >= 43 and linked["name"] == hello["name"]

    listed = here.owner.get("/api/phones").json()
    assert listed["open"] is False and [(p["id"], p["name"], p["online"]) for p in listed["phones"]] == [
        ("pixel-8", "Pixel", False)
    ]
    kept = (phone_door.folder() / "phones.json").read_text(encoding="utf-8")
    assert linked["key"] not in kept and hashlib.sha256(linked["key"].encode()).hexdigest() in kept
    assert linked["key"] not in json.dumps(listed) and "key" not in listed["phones"][0]
    wait(lambda: told == ["Pixel"])
    # One code, one phone.
    assert ask(here, "POST", "/link/hello", {"nonce": NONCE, "phone": "x"})[0] == 404
    assert ask(here, "GET", "/api/health", X_Orvima_Phone=linked["key"])[0] == 200


def test_the_picture_holds_what_the_phone_needs(here, monkeypatch):
    import segno

    said: list[str] = []
    make = segno.make
    monkeypatch.setattr(segno, "make", lambda text, **k: said.append(text) or make(text, **k))
    monkeypatch.setattr(phone_door, "computer_name", lambda: "Asha's laptop")
    shown = here.owner.post("/api/phones/link").json()
    code = shown["code"].replace("-", "")
    assert said == [f"orvima://link?c={code}&h=192.168.1.7,10.0.0.4&p={shown['port']}&n=Asha%27s%20laptop"]


def test_a_wrong_code_a_used_number_and_a_program_in_between_get_nothing(here):
    code = here.owner.post("/api/phones/link").json()["code"].replace("-", "")
    seen = shown_certificate(here.door.port)
    assert finish(here, "A" * 12, seen) == (403, {"detail": "The code does not match."})
    # The phone was shown another certificate, by a program in between: its proof is for that one.
    assert finish(here, code, hashlib.sha256(b"another certificate").hexdigest())[0] == 403
    # A number works once, also after a wrong try, and only if it came from here.
    nonce = ask(here, "POST", "/link/hello", {"nonce": NONCE, "phone": "x"})[1]["nonce"]
    good = {"nonce": nonce, "proof": sign(code, f"phone|{nonce}|{seen}"), "phone": "x", "id": "x"}
    assert ask(here, "POST", "/link/finish", {**good, "proof": "\ud800"})[0] == 403
    assert ask(here, "POST", "/link/finish", good)[0] == 403
    made_up = {**good, "nonce": NONCE, "proof": sign(code, f"phone|{NONCE}|{seen}")}
    assert ask(here, "POST", "/link/finish", made_up)[0] == 403
    for bad in (b"[1]", b"not json", b"{}", {"nonce": 5}, {"nonce": "ab"}):
        assert ask(here, "POST", "/link/hello", bad)[0] == 400
    assert ask(here, "POST", "/link/hello", b"x" * 5000)[0] == 413
    assert here.door.phones.rows() == []
    assert finish(here, code, seen)[0] == 200  # and the right one still links


def test_the_window_closes_by_itself_by_hand_and_after_ten_wrong_codes(here):
    first = here.owner.post("/api/phones/link").json()["code"]
    seen, port = shown_certificate(here.door.port), here.door.port
    second = here.owner.post("/api/phones/link").json()["code"].replace("-", "")
    assert here.door.port == port
    assert finish(here, first.replace("-", ""), seen)[0] == 403  # only the newest code counts
    assert phone_door.being_linked()
    for _ in range(8):
        assert finish(here, "B" * 12, seen)[0] == 403
    nonce = ask(here, "POST", "/link/hello", {"nonce": NONCE, "phone": "x"})[1]["nonce"]
    assert ask(here, "POST", "/link/finish", {"nonce": nonce, "proof": "00"})[0] == 403  # the tenth
    assert not here.door.linking() and not phone_door.being_linked()
    served = here.door._thread
    wait(lambda: closed(here))  # nobody is linked, so the door closed too
    assert served is None or not served.is_alive()

    here.owner.post("/api/phones/link")
    here.door._window.until = time.monotonic() - 1  # five minutes later
    assert ask(here, "POST", "/link/hello", {"nonce": NONCE, "phone": "x"})[0] == 404
    assert ask(here, "POST", "/link/finish", {"nonce": NONCE, "proof": sign(second, "x")})[0] == 404
    assert here.owner.get("/api/phones").json()["open"] is False
    here.owner.post("/api/phones/link")
    assert here.owner.delete("/api/phones/link").json() == {"ok": True}
    assert here.door.port == 0


def test_a_linked_phone_reaches_what_it_needs_and_nothing_else(here, monkeypatch):
    from orvima import device_approvals

    monkeypatch.setattr(device_approvals, "answer", lambda *_: None)
    key = link(here)["key"]
    for method, path, body, status in (
        ("GET", "/api/health", None, 200),
        ("GET", "/api/live", None, 200),
        ("GET", "/api/live/nothing", None, 404),
        ("POST", "/api/live/nothing/stop", {}, 404),
        ("GET", "/api/device/approvals", None, 200),
        ("POST", "/api/device/approvals/abc", {"approved": True}, 404),
        ("GET", "/api/approvals?gate=1", None, 200),
        ("POST", "/api/approvals/abc", {"approved": False}, 404),
        ("GET", "/api/remote/frame/local:desktop?quality=50", None, 200),
        ("POST", "/api/remote/input/local%3Adesktop", {"action": "click", "params": {"x": 1, "y": 2}}, 200),
        ("GET", "/api/meeting", None, 200),
        ("POST", "/api/voice/speak", b"", 422),
        ("POST", "/api/voice/transcribe", b"", 422),
    ):
        got = ask(here, method, path, body, X_Orvima_Phone=key)
        assert got[0] == status and "for a phone" not in str(got[1]), (path, got)
    assert here.did == ["frame", ("local:desktop", "click", {"x": 1, "y": 2})]

    refused = (404, {"detail": "There is nothing here for a phone."})
    for method, path in (
        ("GET", "/"), ("GET", "/chat/"), ("GET", "/control"), ("GET", "/phone"), ("GET", "/meeting"), ("GET", "/docs"),
        ("GET", "/openapi.json"), ("GET", "/owner"), ("GET", "/hud"), ("GET", "/api/phones"),
        ("POST", "/api/phones/link"),
        ("DELETE", "/api/phones/link"), ("DELETE", "/api/phones/pixel-8"), ("GET", "/api/keys"),
        ("POST", "/api/keys/gemini"), ("POST", "/api/users/register"), ("GET", "/api/memory"), ("GET", "/api/inbox"),
        ("GET", "/api/standing"), ("GET", "/api/work"), ("GET", "/api/sessions"), ("POST", "/api/sessions"),
        ("GET", "/api/android/devices"), ("POST", "/api/android/action"), ("POST", "/api/android/run"),
        ("GET", "/api/remote/peers"), ("GET", "/api/remote/stream/local:desktop"), ("POST", "/api/remote/brain"),
        ("GET", "/api/remote/frame/pixel-9"), ("POST", "/api/remote/input/peer:other"), ("GET", "/api/owner/analytics"),
        ("POST", "/api/chat"), ("POST", "/api/v1/chat/completions"), ("GET", "/api/traces"), ("GET", "/api/errands"),
        ("GET", "/api/brain"), ("GET", "/api/tools"), ("GET", "/api/sun"), ("POST", "/api/sun"), ("POST", "/api/crew"),
        ("POST", "/api/media/generate"), ("POST", "/api/voice/converse"), ("POST", "/api/phone/call"),
        ("POST", "/api/health"), ("GET", "/api/voice/speak"), ("PUT", "/api/live"), ("OPTIONS", "/api/live"),
        ("GET", "/api/gate/stats"), ("POST", "/api/sentinel/evaluate"),
    ):
        assert ask(here, method, path, X_Orvima_Phone=key) == refused, path


def test_no_way_of_writing_a_path_gets_past(here):
    key = link(here)["key"]
    for path in (
        "/api/live/../keys", "/api/live/..%2fkeys", "/api/live/%2e%2e/keys", "/api/live%2f..%2fkeys", "//api/keys",
        "/api//live", "/api/live/", "/API/live", "/Api/Live", "/api/live/..\\keys", "/api/live/%5c..%5ckeys",
        "/api/live/%252e%252e/keys", "/api/live/./x", "/api/live;/api/keys", "/api/live%00", "/api/live%0a",
        "/api/liveX",
        "/api/remote/frame/local:desktop/../../../keys", "/api/remote/frame/local:desktop%2f..", "/api/live/%C3%A9",
        "https://127.0.0.1/api/keys", "/api/phones/../live", "/link/../api/keys", "/%61pi/keys",
    ):
        assert ask(here, "GET", path, X_Orvima_Phone=key)[0] in (400, 404), path
    assert here.did == []
    assert ask(here, "GET", "/%61pi/live", X_Orvima_Phone=key)[0] == 200  # the same path, and seen as such


def test_a_wrong_key_is_refused_and_too_many_lock_the_address(here, monkeypatch):
    key = link(here)["key"]
    refused = (401, {"detail": "This phone is not linked to this computer."})
    assert ask(here, "GET", "/api/health") == refused
    # The owner's password is worth nothing at this door.
    for name in ("X_Orvima_Token", "X_API_Key"):
        assert ask(here, "GET", "/api/health", **{name: here.token}) == refused
    assert ask(here, "GET", "/api/health", Authorization=f"Bearer {here.token}") == refused
    for _ in range(phone_door.WRONG_KEYS - 1):
        assert ask(here, "GET", "/api/health", X_Orvima_Phone="wrong", X_Forwarded_For="203.0.113.9") == refused
    assert ask(here, "GET", "/api/health", X_Orvima_Phone=key)[0] == 200
    assert ask(here, "GET", "/api/health", X_Orvima_Phone="wrong") == refused
    assert ask(here, "GET", "/api/health", X_Orvima_Phone=key)[0] == 429
    # Linking again from there works, and with it the new key.
    again = link(here)
    assert again["id"].startswith("pixel-8-") and ask(here, "GET", "/api/health", X_Orvima_Phone=again["key"])[0] == 200


def test_a_phone_counts_as_the_owner_only_by_the_servers_own_mark(here):
    seen: list = []

    async def app(scope, receive, send):
        conn = HTTPConnection(scope)
        seen.append((api_access.is_owner(conn), api_access.is_local(conn), dict(conn.headers), scope["query_string"]))
        await phone_door._reply(send, 200, {})

    guard = phone_door.Guard(app, here.door)
    key = link(here)["key"]
    scope = {
        "type": "http", "method": "GET", "path": "/api/live", "raw_path": b"/api/live", "client": ("127.0.0.1", 5),
        "query_string": b"token=abc&rev=3&api_key=orv_x",
        "headers": [(b"host", b"127.0.0.1"), (b"x-orvima-phone", key.encode()), (b"x-orvima-token", b"t"),
                    (b"x-api-key", b"orv_x"), (b"authorization", b"Bearer t"), (b"x-orvima-owner", b"p"),
                    (b"x-forwarded-for", b"1.2.3.4"), (b"forwarded", b"for=1.2.3.4"), (b"cf-connecting-ip", b"1.2.3.4"),
                    (b"origin", b"https://orvima.in"), (b"accept", b"*/*")],
    }

    async def nothing(*_):
        return {"type": "http.request", "body": b"", "more_body": False}

    asyncio.run(guard(scope, nothing, nothing))
    assert seen == [(True, False, {"host": "127.0.0.1", "accept": "*/*"}, b"rev=3")]

    # On the first server, saying so in a header or in the address does nothing.
    stranger = TestClient(here.app)
    pretend = {"orvima.linked_phone": "1", "X-Orvima-Linked-Phone": "1", "X-Orvima-Phone": key}
    assert stranger.get("/api/live?orvima.linked_phone=1", headers=pretend).status_code == 401
    for made_up in (True, "1", object()):
        assert not api_access.is_linked_phone(HTTPConnection({**scope, "orvima.linked_phone": made_up}))


def test_bodies_have_a_limit(here, monkeypatch):
    key = link(here)["key"]
    monkeypatch.setattr(phone_door, "BODY", 1000)
    monkeypatch.setattr(phone_door, "SOUND_BODY", 3000)
    big = json.dumps({"action": "x", "params": {"t": "y" * 1500}}).encode()
    assert ask(here, "POST", "/api/remote/input/local:desktop", big, X_Orvima_Phone=key)[0] == 413
    assert ask(here, "POST", "/api/voice/transcribe", big, X_Orvima_Phone=key)[0] == 422
    assert ask(here, "POST", "/api/voice/transcribe", big * 2, X_Orvima_Phone=key)[0] == 413
    # Without saying beforehand how long it is.
    c = http.client.HTTPSConnection("127.0.0.1", here.door.port, context=OPEN, timeout=10)
    c.request("POST", "/api/remote/input/local:desktop", iter([big[:700], big[700:]]), encode_chunked=True,
              headers={"X-Orvima-Phone": key, "Transfer-Encoding": "chunked", "Content-Type": "application/json"})
    assert c.getresponse().status == 413
    c.close()
    assert here.did == []


def _socket(here, key, device):
    # Not the client with threads: before Python 3.12 one TLS socket cannot be read and written by two at once.
    return connect(f"wss://127.0.0.1:{here.door.port}/ws/android/{device}", ssl=OPEN,
                   additional_headers={"X-Orvima-Phone": key}, open_timeout=10, proxy=None)


async def _told(ws):
    return json.loads(await asyncio.wait_for(ws.recv(), 5))["type"]


def test_a_phone_has_only_its_own_socket_and_a_removed_one_is_cut_off_at_once(here):
    asyncio.run(_sockets(here))


async def _sockets(here):
    first, second = link(here), link(here, id="tab-1", phone="Tablet")
    for key, device in ((first["key"], "tab-1"), (first["key"], "PIXEL-8"), (first["key"], "x"), ("wrong", "pixel-8")):
        with pytest.raises(InvalidStatus) as said:
            await _socket(here, key, device)
        assert said.value.response.status_code == (401 if key == "wrong" else 404)

    async with _socket(here, first["key"], "pixel-8") as phone, _socket(here, second["key"], "tab-1") as tablet:
        assert await _told(phone) == await _told(tablet) == "welcome"
        assert android_daemon.HUB.is_owners("pixel-8")
        online = {p["id"]: p["online"] for p in here.owner.get("/api/phones").json()["phones"]}
        assert online == {"pixel-8": True, "tab-1": True}
        assert here.owner.delete("/api/phones/pixel-8").json() == {"ok": True}
        with pytest.raises(ConnectionClosed):
            await asyncio.wait_for(phone.recv(), 2)
        assert phone.close_code == 4401
        wait(lambda: not android_daemon.HUB.is_owners("pixel-8"))
        assert ask(here, "GET", "/api/health", X_Orvima_Phone=first["key"])[0] == 401
        await tablet.send(json.dumps({"type": "hello", "model": "Tab"}))
        assert await _told(tablet) == "ack"
        # Another Orvima on this computer took it off the list: it ends with the next thing the tablet says.
        here.door.phones._keep([])
        await tablet.send(json.dumps({"type": "heartbeat"}))
        with pytest.raises(ConnectionClosed):
            await asyncio.wait_for(tablet.recv(), 5)
    assert here.owner.delete("/api/phones/pixel-8").status_code == 404


def test_the_door_closes_with_the_last_phone_and_opens_with_orvima(here, monkeypatch):
    link(here)
    served = here.door._thread
    here.door.close()
    assert closed(here) and not served.is_alive()
    here.door.begin(here.app)
    wait(lambda: here.door.port)
    assert shown_certificate(here.door.port) == here.door.fingerprint  # the same certificate as before
    served = here.door._thread
    assert here.owner.delete("/api/phones/pixel-8").status_code == 200
    assert closed(here) and not served.is_alive()
    here.door.begin(here.app)  # nobody is linked: it stays closed
    wait(lambda: not any(t.name == "orvima-phones-begin" for t in threading.enumerate()))
    assert closed(here)


def test_the_id_is_made_plain_and_nobody_takes_anothers(here):
    phones = here.door.phones
    row, _key = phones.add("  My\nphone\u202e\x07 ", "a/b\\c ../é" + "x" * 100)
    assert row["id"] == ("abc.." + "x" * 100)[:64] and row["name"] == "My phone"
    for wanted in ("link", "..", "", None, {"a": 1}, row["id"]):
        other = phones.add("", wanted)[0]
        assert re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", other["id"]) and other["id"] not in ("link", "..", row["id"])
        assert other["name"] == "Phone"
    assert len({r["id"] for r in phones.rows()}) == 7


def test_a_list_that_cannot_be_read_lets_nobody_in(here):
    key = link(here)["key"]
    (phone_door.folder() / "phones.json").write_text("{broken", encoding="utf-8")
    assert ask(here, "GET", "/api/health", X_Orvima_Phone=key)[0] == 401


def test_a_phone_finds_the_computer_again(here):
    def shout(what):
        raw = what if isinstance(what, bytes) else json.dumps(what).encode()
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(0.3)
            s.sendto(raw, ("127.0.0.1", phone_door.FIND_PORT))
            try:
                return json.loads(s.recv(2048))
            except OSError:
                return None

    here.owner.post("/api/phones/link")
    mine = here.door.fingerprint[:16]
    answer = {"orvima": "here", "id": "pair", "port": here.door.port, "name": phone_door.computer_name()}
    assert shout({"orvima": "find", "id": "pair"}) == answer
    assert shout({"orvima": "find", "id": mine}) == {**answer, "id": mine}
    for other in (b"", b"[]", b"x" * 100, b"[" * 400, {"orvima": "find"}, {"orvima": "find", "id": "0" * 16},
                  {"orvima": "here", "id": mine}, {"orvima": "find", "id": mine, "more": "x" * 600}):
        assert shout(other) is None, other
    here.door.phones.add("Pixel", "pixel-8")
    here.owner.delete("/api/phones/link")
    assert shout({"orvima": "find", "id": "pair"}) is None

    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:  # no more than twenty a second
        s.settimeout(0.3)
        for _ in range(60):
            s.sendto(json.dumps({"orvima": "find", "id": mine}).encode(), ("127.0.0.1", phone_door.FIND_PORT))
        got = 0
        try:
            while s.recv(2048):
                got += 1
        except OSError:
            pass
        assert 1 <= got <= 40


def test_the_door_opens_also_when_the_finding_port_is_taken(here):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as other:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            other.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        other.bind((phone_door.HOST, phone_door.FIND_PORT))
        link(here)
        assert here.door._finder is None and here.door.port


def test_linking_starts_only_on_this_computers_own_page(here):
    assert TestClient(here.app).post("/api/phones/link").status_code == 401
    assert TestClient(here.app).get("/api/phones").status_code == 401
    # Pages the AI's own browser can open: Orvima's website, and other programs here.
    for origin in ("https://orvima.in", "http://localhost:3000", "http://127.0.0.1:8399", "null"):
        said = here.owner.post("/api/phones/link", headers={"Origin": origin})
        assert said.status_code == 403, origin
    assert here.door.port == 0
    assert here.owner.post("/api/phones/link", headers={"Origin": "http://127.0.0.1:8311"}).status_code == 200
    assert api_access.is_approval_address("http://127.0.0.1:8311/chat/")
    assert api_access.is_approval_address(f"https://127.0.0.1:{here.door.port}/link/hello")


def test_no_ai_sees_the_screen_while_the_code_is_on_it(here, monkeypatch):
    from PIL import Image, ImageGrab

    monkeypatch.setattr(ImageGrab, "grab", lambda **_: Image.new("RGB", (40, 30), "white"))
    look = remote_desktop.capture_desktop_frame
    assert look(only_window=True)["empty"] == ""
    here.owner.post("/api/phones/link")
    for whole in ("", "1"):
        monkeypatch.setenv(window_only.WHOLE_SCREEN, whole)
        got = look(only_window=True, fmt="png")
        assert "links a phone" in got["empty"] and got["for_ai"]
        assert Image.open(io.BytesIO(got["bytes"])).getextrema() == ((0, 0),) * 3
    assert look(only_window=False)["empty"] == ""  # the owner, from a phone
    here.owner.delete("/api/phones/link")
    assert look(only_window=True)["empty"] == ""


def test_the_certificate_is_made_once(here, tmp_path, monkeypatch):
    monkeypatch.setattr(phone_door, "folder", lambda: tmp_path / "new")
    path, seen = phone_door.certificate()
    assert phone_door.certificate() == (path, seen) and re.fullmatch("[0-9a-f]{64}", seen)
    assert seen != here.door.fingerprint and len(list(path.parent.iterdir())) == 1
    if hasattr(phone_door.os, "getuid"):
        assert path.stat().st_mode & 0o077 == 0


def test_what_is_missing_is_said_plainly(here, monkeypatch):
    monkeypatch.setitem(sys.modules, "segno", None)
    said = here.owner.post("/api/phones/link")
    assert said.status_code == 503 and 'pip install "orvima[app]"' in said.json()["detail"]


def test_without_a_network_it_says_so(here, monkeypatch):
    monkeypatch.setattr(phone_door, "own_addresses", list)
    said = here.owner.post("/api/phones/link")
    assert said.status_code == 503 and "not on a network" in said.json()["detail"]
    assert here.door.port == 0 and not here.door.linking()


def test_only_addresses_of_a_home_network_are_given():
    inside = [a for a in ("192.168.0.4", "10.1.2.3", "172.16.0.1", "172.32.0.1", "127.0.0.1", "169.254.1.1", "8.8.8.8")
              if phone_door._in_a_home(ipaddress.IPv4Address(a))]
    assert inside == ["192.168.0.4", "10.1.2.3", "172.16.0.1"]


def test_the_first_server_is_as_closed_as_before(here):
    key = link(here)["key"]
    stranger = TestClient(here.app, headers={"X-Orvima-Phone": key})
    for path in ("/api/live", "/api/approvals/x", "/api/phones/link", "/api/remote/input/local:desktop"):
        assert stranger.post(path, json={"approved": True}).status_code == 401, path
    taken = laptop.Server._take_a_port()
    try:
        assert taken.getsockname()[0] == "127.0.0.1" and taken.getsockname()[1] in laptop.PORTS
    finally:
        taken.close()
    assert not any(getattr(r, "path", "").startswith("/link") for r in here.app.routes)
