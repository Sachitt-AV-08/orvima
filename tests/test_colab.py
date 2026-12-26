"""Pictures and clips on the owner's own Google Colab.

Google is a small stand-in server on this computer. Nothing here signs in,
reaches the internet or uses a graphics card.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

from orvima import api_voice_chat, cli, colab, media

TOKEN = "ya29.test-owner-token"
PROXY = "test-proxy-token"
PNG = b"\x89PNG\r\n\x1a\n" + b"picture"
MP4 = b"\x00\x00\x00\x18ftypisom" + b"clip"
T4 = {"variant": "VARIANT_GPU", "accelerator": "T4", "shape": "SHAPE_STANDARD"}
A100 = {"variant": "VARIANT_GPU", "accelerator": "A100", "shape": "SHAPE_STANDARD"}


class Google:
    """What the stand-in answers, and what it was asked."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, dict]] = []
        self.headers: list[dict] = []
        self.files: list[tuple[str, str]] = []
        self.plan = "SUBSCRIPTION_TIER_FREE"
        self.specs = [{"key": A100, "eligible": True}, {"key": T4, "eligible": True}]
        self.runtimes: list[str] = ["runtimes/the-owners-own"]
        self.fail: dict[str, list[str]] = {}
        self.stream = False
        self.good_tokens = {TOKEN}
        self.stdout = 'loading\nORVIMA_RESULT {"ok": true}\n'
        self.extra: dict = {}
        self.file = PNG
        self.file_status: list[int] = []
        self.url = ""

    def names(self) -> list[str]:
        return [name for name, _ in self.asked]

    def answer(self, name: str, given: dict) -> dict:
        self.asked.append((name, given))
        if self.fail.get(name):
            code = self.fail[name].pop(0)
            if code:
                return {"isError": True, "content": [{"type": "text", "text": f"{code}: not now"}]}
        made: dict = {}
        if name == "get_subscription":
            made = {"name": "subscription", "tier": self.plan}
        elif name == "list_runtimes":
            made = {"runtimes": [{"name": n} for n in self.runtimes]}
        elif name == "list_runtime_specs":
            made = {"runtimeSpecs": self.specs}
        elif name == "create_runtime":
            made = {"name": f"runtimes/{given['runtimeId']}"}
            self.runtimes.append(made["name"])
        elif name == "create_session":
            made = {"name": f"{given['parent']}/sessions/{given['sessionId']}"}
        elif name == "execute_code":
            made = {"stdout": self.stdout, **self.extra}
        elif name == "get_runtime":
            made = {"name": given["name"], "connectionInfo": {"url": self.url, "token": PROXY}}
        return {"content": [{"type": "text", "text": json.dumps(made)}], "structuredContent": made}


@pytest.fixture
def google(monkeypatch, tmp_path):
    world = Google()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def reply(self, status: int, body: bytes, kind: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            ask = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            world.headers.append(dict(self.headers.items()))
            if self.headers.get("Authorization", "").removeprefix("Bearer ") not in world.good_tokens:
                text = "Request is missing required authentication credential."
                result, status = {"isError": True, "content": [{"type": "text", "text": text}]}, 401
            else:
                result, status = world.answer(ask["params"]["name"], ask["params"]["arguments"]), 200
            body = json.dumps({"jsonrpc": "2.0", "id": ask["id"], "result": result})
            if world.stream:
                note = json.dumps({"jsonrpc": "2.0", "method": "notifications/progress"})
                body = f"event: message\r\ndata: {note}\r\n\r\nevent: message\r\ndata: {body}\r\n\r\n"
            self.reply(status, body.encode(), "text/event-stream" if world.stream else "application/json")

        def do_GET(self):
            world.files.append((self.path, self.headers.get("X-Colab-Runtime-Proxy-Token", "")))
            assert "Authorization" not in self.headers
            status = world.file_status.pop(0) if world.file_status else 200
            self.reply(status, world.file if status == 200 else b"", "application/octet-stream")

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    world.url = f"http://127.0.0.1:{server.server_port}"
    monkeypatch.setattr(colab, "ENDPOINT", f"{world.url}/mcp")
    monkeypatch.setattr(colab, "_RETRY_SECONDS", 0.0)
    monkeypatch.setattr(colab, "_token", ("", 0.0))
    monkeypatch.setattr(colab, "_run_gcloud", lambda *_a: TOKEN)
    monkeypatch.setattr(colab, "_project", lambda: "")
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.delenv("ORVIMA_MEDIA_WORKER_URL", raising=False)
    monkeypatch.delenv("BHAASM_MEDIA_WORKER_URL", raising=False)
    yield world
    server.shutdown()
    server.server_close()


@pytest.fixture
def card(monkeypatch):
    """This computer's own card, as a stand-in. Returns what it was asked to make."""
    made: list[str] = []

    def from_card(kind, prompt, *_rest):
        made.append(kind)
        return {"ok": True, "kind": kind, "mode": "diffusion_cuda", "prompt": prompt}

    monkeypatch.setattr(media, "_from_graphics_card", from_card)
    monkeypatch.setattr(media, "media_capabilities", lambda worker_url="": {"ok": True, "host": {}, "worker_url": None})
    return made


# ------------------------------------------------------ the whole journey ----


@pytest.mark.parametrize("stream", [False, True])
def test_a_picture_is_made_on_colab_and_brought_back(google, card, stream):
    google.stream = stream
    assert colab.switch(True)["on"] is True
    out = media.media_generate_image("a red boat", seed=7)
    assert out["ok"] is True and out["mode"] == "google_colab" and out["seed"] == 7
    assert Path(out["file"]).read_bytes() == PNG
    assert (out["width"], out["height"]) == (1024, 1024)
    assert card == []
    path, token = google.files[0]
    assert path.startswith("/files/content/orvima/") and path.endswith(".png") and token == PROXY
    assert google.names()[-3:] == ["execute_code", "delete_session", "get_runtime"]
    assert "delete_runtime" not in google.names()


def test_a_clip_is_made_on_colab(google, card):
    google.file = MP4
    colab.switch(True)
    out = media.media_generate_video("waves", width=1280, height=720)
    assert out["ok"] is True and out["file"].endswith(".mp4")
    assert (out["width"], out["height"]) == (832, 480)


def test_the_script_is_valid_python_and_the_words_cannot_break_out(google, tmp_path):
    words = "a 'cat'\"\"\"\n%rm -rf /\n!ls \\ {x}"
    colab.make("image", words, tmp_path / "a.png")
    code = next(given["code"] for name, given in google.asked if name == "execute_code")
    compile(code, "colab", "exec")
    line = code.splitlines()[1]
    scope: dict = {"json": json}
    exec(line, scope)
    assert scope["REQUEST"]["prompt"] == words
    assert not any(row.startswith(("%", "!")) for row in code.splitlines())


# ---------------------------------------------------------- free, and own ----


def test_it_asks_only_for_the_free_card(google, tmp_path):
    colab.make("image", "x", tmp_path / "a.png")
    given = dict(google.asked)["create_runtime"]
    assert given["runtime"] == {"runtimeSpec": T4}


def test_no_free_card_means_no_machine(google, tmp_path):
    google.specs = [{"key": A100, "eligible": True}, {"key": T4, "eligible": False}]
    with pytest.raises(colab.ColabError, match="free graphics card"):
        colab.make("image", "x", tmp_path / "a.png")
    assert "create_runtime" not in google.names()


@pytest.mark.parametrize("plan", ["SUBSCRIPTION_TIER_PRO", "SUBSCRIPTION_TIER_UNSPECIFIED", ""])
def test_a_paid_or_unknown_plan_spends_nothing_unless_asked(google, card, plan):
    google.plan = plan
    colab.switch(True)
    out = media.media_generate_image("x")
    assert out["mode"] == "diffusion_cuda" and "paid units" in out["note"]
    assert "create_runtime" not in google.names()
    out = media.media_generate("image", "x", prefer="colab", owner_here=True)
    assert out["mode"] == "google_colab"


def test_only_its_own_machine_is_reused_and_stopped(google, tmp_path):
    assert colab.stop() == ""
    colab.make("image", "x", tmp_path / "a.png")
    colab.make("image", "y", tmp_path / "b.png")
    assert google.names().count("create_runtime") == 1
    ours = json.loads((tmp_path / ".orvima" / "colab.json").read_text())["runtime"]
    assert ours.startswith("runtimes/orvima-")
    assert all(given["parent"] == ours for name, given in google.asked if name == "create_session")
    assert colab.stop() == ours
    assert [given["name"] for name, given in google.asked if name == "delete_runtime"] == [ours]


def test_a_machine_that_ended_is_replaced(google, tmp_path):
    colab.make("image", "x", tmp_path / "a.png")
    google.runtimes = ["runtimes/the-owners-own"]
    colab.make("image", "x", tmp_path / "b.png")
    assert google.names().count("create_runtime") == 2


# ------------------------------------------------------- off, and private ----


def test_it_is_off_until_switched_on(google, card):
    assert media.media_generate_image("x")["mode"] == "diffusion_cuda"
    assert google.asked == []


def test_nobody_but_the_owner_here_reaches_it(google, card):
    colab.switch(True)
    google.asked.clear()
    for prefer in ("auto", "colab"):
        out = media.media_generate("image", "x", prefer=prefer)
        assert out["mode"] == "diffusion_cuda" and "note" not in out
    assert google.asked == []


def test_over_the_web_only_the_owner_reaches_it(google, monkeypatch):
    from fastapi.testclient import TestClient

    from orvima.api import create_app

    asked = []
    monkeypatch.setattr(
        media, "media_generate", lambda *_a, owner_here=False, **_k: asked.append(owner_here) or {"ok": True}
    )
    monkeypatch.setenv("ORVIMA_API_TOKEN", "the-owner")
    web = TestClient(create_app())
    body = {"kind": "image", "prompt": "a boat"}
    assert web.post("/api/media/generate", json=body, headers={"Authorization": "Bearer the-owner"}).status_code == 200
    assert asked == [True]
    web.post("/api/media/generate", json=body, headers={"Authorization": "Bearer somebody"})
    web.post("/api/media/generate", json=body)
    assert True not in asked[1:]
    source = Path(api_voice_chat.__file__).read_text(encoding="utf-8")
    assert source.count("owner_here") == 1, "the route for guests' keys must never say so"


@pytest.mark.parametrize("how", [{"prefer": "local"}, {"forma_code": "cube()"}, {"kind": "3d"}])
def test_what_belongs_here_stays_here(google, card, monkeypatch, how):
    monkeypatch.setattr(media, "_from_forma", lambda *_a: {"ok": True, "mode": "forma"})
    colab.switch(True)
    google.asked.clear()
    media.media_generate(**{"kind": "image", "prompt": "x", "owner_here": True, **how})
    assert google.asked == []


# ---------------------------------------------------- when it goes wrong -----


def test_when_colab_has_no_card_this_computer_makes_it_and_says_so(google, card):
    colab.switch(True)
    google.fail["create_runtime"] = ["FAILED_PRECONDITION"]
    out = media.media_generate_image("x")
    assert out["mode"] == "diffusion_cuda" and out["ok"] is True
    assert "Google Colab did not make this" in out["note"]
    assert "runtime" not in colab._state()


def test_long_work_is_picked_up_again_not_started_twice(google, tmp_path):
    google.fail = {"create_runtime": ["DEADLINE_EXCEEDED"], "execute_code": ["DEADLINE_EXCEEDED", "UNAVAILABLE"]}
    colab.make("image", "x", tmp_path / "a.png")
    for tool, times in (("create_runtime", 2), ("execute_code", 3)):
        calls = [given for name, given in google.asked if name == tool]
        assert len(calls) == times and all(c == calls[0] for c in calls)


def test_work_that_never_ends_is_given_up_and_its_session_closed(google, tmp_path, monkeypatch):
    monkeypatch.setitem(colab._JOB_SECONDS, "image", 0)
    google.fail["execute_code"] = ["DEADLINE_EXCEEDED"] * 3
    with pytest.raises(colab.ColabError):
        colab.make("image", "x", tmp_path / "a.png")
    assert google.names()[-1] == "delete_session"


def test_a_crash_on_the_machine_is_told(google, tmp_path):
    google.stdout = ""
    google.extra = {"executionError": {"name": "OutOfMemoryError", "value": "CUDA out of memory", "traceback": []}}
    with pytest.raises(colab.ColabError, match="OutOfMemoryError: CUDA out of memory"):
        colab.make("image", "x", tmp_path / "a.png")
    assert google.names()[-1] == "delete_session"


def test_a_refused_picture_is_not_tried_again_elsewhere(google, card):
    colab.switch(True)
    google.stdout = 'ORVIMA_RESULT {"ok": false, "refused": true, "error": "the picture check refused this result"}'
    out = media.media_generate_image("x")
    assert out["ok"] is False and "refused" in out["error"] and card == []


def test_a_file_link_that_ran_out_is_asked_for_again(google, tmp_path):
    google.file_status = [404]
    colab.make("image", "x", tmp_path / "a.png")
    assert google.names().count("get_runtime") == 2


def test_what_is_not_a_picture_is_not_saved(google, tmp_path):
    google.file = b"<html>sign in</html>"
    with pytest.raises(colab.ColabError, match="not a finished picture"):
        colab.make("image", "x", tmp_path / "a.png")
    assert not (tmp_path / "a.png").exists()


def test_a_redirect_is_not_followed(google, tmp_path):
    google.file_status = [302, 302]
    with pytest.raises(colab.ColabError, match="HTTP 302"):
        colab.make("image", "x", tmp_path / "a.png")


# ------------------------------------------------------------- signing in ----


def test_it_does_not_switch_on_without_a_sign_in(google, monkeypatch, capsys):
    monkeypatch.setattr(colab, "_run_gcloud", lambda *_a: "")
    assert cli.main(["colab", "on"]) == 1
    said = capsys.readouterr().out
    assert "gcloud auth application-default login --scopes=" in said and "auth/colaboratory" in said
    assert colab.is_on() is False


def test_no_gcloud_says_where_to_get_it(google, monkeypatch):
    monkeypatch.undo()
    monkeypatch.setattr(colab.shutil, "which", lambda _n: None)
    for name in ("LOCALAPPDATA", "ProgramFiles", "ProgramFiles(x86)"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(colab.ColabError, match="not installed"):
        colab._gcloud()


def test_an_old_token_is_renewed_once(google, monkeypatch):
    tokens = iter(["ya29.old-token", TOKEN])
    monkeypatch.setattr(colab, "_run_gcloud", lambda *_a: next(tokens))
    assert colab.call("get_subscription")["tier"].endswith("FREE")


@pytest.mark.parametrize(("text", "command"), [
    ("PERMISSION_DENIED: SERVICE_DISABLED", colab.ENABLE),
    ("PERMISSION_DENIED: Request had insufficient authentication scopes.", colab.SIGN_IN),
    ("PERMISSION_DENIED", colab.SIGN_IN),
])
def test_each_refusal_names_the_command_to_run(google, text, command):
    google.fail["get_subscription"] = [text]
    with pytest.raises(colab.ColabError) as told:
        colab.call("get_subscription")
    assert command in str(told.value)


def test_the_token_is_never_shown(google, monkeypatch, capsys, tmp_path):
    google.good_tokens = set()
    with pytest.raises(colab.ColabError) as told:
        colab.call("get_subscription")
    google.good_tokens = {TOKEN}
    google.fail["get_subscription"] = [f"INTERNAL {TOKEN}"]
    with pytest.raises(colab.ColabError) as other:
        colab.call("get_subscription")
    for action in ("on", "status", "off", "stop"):
        cli.main(["colab", action])
    kept = (tmp_path / ".orvima" / "colab.json").read_text()
    shown = f"{told.value}{other.value}{capsys.readouterr().out}{kept}"
    assert TOKEN not in shown and PROXY not in shown


def test_gclouds_own_words_are_not_passed_on(monkeypatch):
    monkeypatch.setattr(colab, "_gcloud", lambda: "gcloud")
    monkeypatch.setattr(colab.subprocess, "run", lambda *_a, **_k: SimpleNamespace(returncode=1, stdout=TOKEN))
    assert colab._run_gcloud("x") == ""


def test_the_project_goes_along_when_there_is_one(google, monkeypatch):
    monkeypatch.setattr(colab, "_project", lambda: "my-project")
    colab.call("get_subscription")
    assert {k.lower(): v for k, v in google.headers[-1].items()}["x-goog-user-project"] == "my-project"


def test_the_chosen_project_wins_over_the_one_of_the_sign_in(monkeypatch, tmp_path):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("CLOUDSDK_CONFIG", str(tmp_path))
    monkeypatch.delenv("ORVIMA_COLAB_PROJECT", raising=False)
    (tmp_path / "application_default_credentials.json").write_text('{"quota_project_id": "something-else"}')
    colab._remember(project="orvima-colab-1")
    assert colab._project() == "orvima-colab-1"


def test_only_the_project_is_read_from_the_sign_in_file(monkeypatch, tmp_path):
    monkeypatch.delenv("ORVIMA_COLAB_PROJECT", raising=False)
    monkeypatch.setenv("CLOUDSDK_CONFIG", str(tmp_path))
    assert colab._project() == ""
    (tmp_path / "application_default_credentials.json").write_text(
        json.dumps({"quota_project_id": "my-project", "refresh_token": "never"}))
    assert colab._project() == "my-project"
