"""The laptop app's server, its chat page and its key screen. No window is opened here."""

import os
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from orvima import api_access, front_window, laptop, pool, webchat
from orvima.api import create_app


@pytest.fixture(autouse=True)
def fresh(monkeypatch, tmp_path):
    monkeypatch.delenv("ORVIMA_API_TOKEN", raising=False)
    monkeypatch.setenv("ORVIMA_KEYS_DIR", str(tmp_path / "keys"))
    monkeypatch.setattr(api_access, "_run_token", None)
    monkeypatch.setattr(api_access, "_locked", False)
    monkeypatch.setattr(api_access, "_approval_ports", set())
    monkeypatch.setattr(front_window, "own_windows_approve", False)


def test_locked_server_wants_its_password_for_everything_that_acts():
    token = api_access.lock(8311)
    client = TestClient(create_app())
    for method, path, body in (
        ("POST", "/api/chat", {"messages": []}),
        ("POST", "/api/approvals/x", {"approve": True}),
        ("POST", "/api/device/approvals/x", {"approve": True}),
        ("POST", "/api/live", {"goal": "x"}),
        ("GET", "/api/keys", None),
        ("POST", "/api/keys/gemini", {"key": "a-made-up-key"}),
    ):
        assert client.request(method, path, json=body).status_code == 401, path
        assert client.request(method, path, json=body, headers={"X-Orvima-Token": "wrong"}).status_code == 401, path
    assert client.get("/api/keys", headers={"X-Orvima-Token": token}).status_code == 200
    assert not (pool.keys_dir() / "gemini").exists()


def test_the_owners_own_password_is_used_and_nothing_is_put_in_the_environment(monkeypatch):
    first = api_access.lock(8311)
    assert first == api_access.lock(8311)
    assert first not in "".join(os.environ.values())
    assert api_access.without_token({"seen": f"x {first}"}) == {"seen": "x ***"}
    monkeypatch.setenv("ORVIMA_API_TOKEN", "the-owners-own")
    assert api_access.lock(8311) == "the-owners-own"


def test_the_ai_is_kept_off_the_chat_that_takes_a_yes(monkeypatch):
    api_access.lock(8311)
    assert api_access.is_approval_address("http://127.0.0.1:8311/chat/")
    window = front_window.Window(1, os.getpid(), "Orvima")
    monkeypatch.setattr(front_window, "front_window", lambda: window)
    assert not front_window.approval_page_in_front()
    monkeypatch.setattr(front_window, "own_windows_approve", True)
    assert front_window.approval_page_in_front()
    monkeypatch.setattr(front_window, "front_window", lambda: window._replace(owner=-1, title="Orvima Chat - Brave"))
    assert front_window.approval_page_in_front()
    monkeypatch.setattr(front_window, "front_window", lambda: window._replace(owner=-1, title="Notes"))
    assert not front_window.approval_page_in_front()


@pytest.mark.parametrize("where", ["/chat/", "/ide/"])
def test_the_pages_ship_whole_and_no_other_site_can_frame_them(where):
    client = TestClient(create_app())
    page = client.get(where)
    assert page.status_code == 200 and "Orvima" in page.text
    assert page.headers["content-security-policy"] == "frame-ancestors 'none'"
    parts = set(re.findall(r'(?:src|href)="(/(?:_next|glass)/[^"]+|/icon\.svg)"', page.text)) | {"/glass/sky.js"}
    assert len(parts) > 5
    for part in parts:
        assert client.get(part).status_code == 200, part


def test_the_front_door_is_the_chat(monkeypatch):
    client = TestClient(create_app())
    assert client.get("/", follow_redirects=False).headers["location"] == "/chat/#token="
    assert "control" in client.get("/control").text
    monkeypatch.setenv("ORVIMA_API_TOKEN", "secret-of-the-owner")
    assert TestClient(create_app()).get("/", follow_redirects=False).headers["location"] == "/chat/"


def test_an_install_without_the_chat_still_opens(monkeypatch, tmp_path):
    monkeypatch.setattr(webchat, "FOLDER", tmp_path)
    assert "control" in TestClient(create_app()).get("/", follow_redirects=False).text


def test_a_key_is_saved_tried_and_removed_but_never_sent_back(monkeypatch):
    client = TestClient(create_app())
    monkeypatch.setattr(pool, "try_key", lambda name: "the key was refused")
    made_up = "made-up-key-123"
    said = client.post("/api/keys/gemini", json={"key": made_up})
    assert said.json() == {"ok": True, "works": False, "why": "the key was refused"}
    listed = client.get("/api/keys")
    assert made_up not in listed.text
    assert [s["name"] for s in listed.json()["services"] if s["saved"]] == ["gemini"]
    assert all(s["get"].startswith("https://") for s in listed.json()["services"])
    assert client.delete("/api/keys/gemini").status_code == 200
    assert not (pool.keys_dir() / "gemini").exists()
    assert client.post("/api/keys/..%2f..%2fx", json={"key": made_up}).status_code == 404
    assert client.post("/api/keys/other", json={"key": made_up}).status_code == 404
    assert client.post("/api/keys/gemini", json={"key": "has a space"}).status_code == 422


def test_each_copy_takes_a_port_of_its_own():
    first, second = laptop.Server._take_a_port(), laptop.Server._take_a_port()
    try:
        assert first.getsockname()[1] != second.getsockname()[1]
        assert {s.getsockname()[0] for s in (first, second)} == {"127.0.0.1"}
    finally:
        first.close()
        second.close()


@pytest.mark.skipif(os.name != "nt", reason="Windows events")
def test_a_second_copy_knocks_on_the_first():
    import threading

    heard = threading.Event()
    first = laptop.OnlyCopy("OrvimaTestCopy")
    first.on_knock(heard.set)
    second = laptop.OnlyCopy("OrvimaTestCopy")
    assert first.first and not second.first
    second.knock()
    assert heard.wait(5)


def test_only_known_helpers_run_inside_the_app():
    assert laptop.main(["-m", "http.server"]) == 2


@pytest.mark.skipif(os.name != "nt", reason="Windows events")
def test_a_copy_with_another_folder_is_not_the_same_orvima(monkeypatch, tmp_path):
    monkeypatch.setattr(laptop, "folder", lambda: tmp_path / "a")
    mine = laptop.OnlyCopy()
    monkeypatch.setattr(laptop, "folder", lambda: tmp_path / "b")
    assert mine.first and laptop.OnlyCopy().first
    monkeypatch.setattr(laptop, "folder", lambda: tmp_path / "a")
    assert not laptop.OnlyCopy().first


def test_uninstalling_never_closes_every_program_called_orvima():
    script = (Path(__file__).parents[1] / "packaging/laptop/orvima.iss").read_text(encoding="utf-8")
    assert "/IM " not in script  # `orvima serve` is an orvima.exe too


def test_the_installer_carries_every_page_the_program_opens():
    """A page left out of the recipe only shows up as a dead button on somebody else's computer."""
    root = Path(__file__).resolve().parents[1]
    recipe = (root / "packaging" / "laptop" / "orvima.spec").read_text(encoding="utf-8")
    pages = [p.name for p in (root / "src" / "orvima").glob("*.html")]
    assert "meeting.html" in pages
    assert [name for name in pages if f'"{name}"' not in recipe] == []


def test_the_setup_guide_has_the_hello_it_plays():
    pages = Path(webchat.__file__).with_name("chat_page")
    code = "".join(f.read_text(encoding="utf-8") for f in pages.rglob("*.js"))
    assert "/glass/hello.mp3" in code and (pages / "glass" / "hello.mp3").stat().st_size > 5000
