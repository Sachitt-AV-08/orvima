"""`orvima proxy` in front of a server that behaves like real ones: it reports progress and asks things back."""

from __future__ import annotations

import json
import os
import queue
import re
import subprocess
import sys
import threading
import urllib.request

import pytest

SERVER = r'''
import json, sys
sys.stdin.reconfigure(encoding="utf-8"); sys.stdout.reconfigure(encoding="utf-8")
def out(m): print(json.dumps(m, ensure_ascii=False), flush=True)
print("Welcome to my server", flush=True)
for line in iter(sys.stdin.readline, ""):
    m = json.loads(line)
    if "id" not in m or "method" not in m: continue
    out({"jsonrpc": "2.0", "method": "notifications/message", "params": {"data": "working"}})
    if m["method"] == "tools/call":
        out({"jsonrpc": "2.0", "id": "mine", "method": "roots/list"})
        roots = json.loads(sys.stdin.readline())["result"]
        out({"jsonrpc": "2.0", "id": m["id"], "result": {"roots": roots, "args": m["params"]["arguments"]}})
    else:
        out({"jsonrpc": "2.0", "id": m["id"], "result": {"for": m["method"]}})
'''


class Host:
    """An AI app talking to `orvima proxy`."""

    def __init__(self, folder, *flags: str) -> None:
        script = folder / "server.py"
        script.write_text(SERVER, encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if k not in ("PYTHONIOENCODING", "PYTHONUTF8", "ORVIMA_API_TOKEN")}
        env.update(ORVIMA_TRACE_DIR=str(folder), HOME=str(folder), USERPROFILE=str(folder), ORVIMA_SENTINEL="on")
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "orvima.cli", "proxy", *flags, "--", sys.executable, str(script)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8", env=env,
        )
        self.said: queue.Queue = queue.Queue()
        self.notes: queue.Queue = queue.Queue()
        for pipe, to in ((self.proc.stdout, self.said), (self.proc.stderr, self.notes)):
            threading.Thread(target=lambda p=pipe, q=to: [q.put(line) for line in p], daemon=True).start()

    def tell(self, msg) -> None:
        self.proc.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
        self.proc.stdin.flush()

    def hear(self) -> dict:
        return json.loads(self.said.get(timeout=30))

    def close(self) -> int:
        self.proc.stdin.close()
        return self.proc.wait(40)


@pytest.fixture
def host(tmp_path):
    made: list[Host] = []

    def start(*flags: str) -> Host:
        made.append(Host(tmp_path, *flags))
        return made[-1]

    yield start
    for one in made:
        if one.proc.poll() is None:
            one.proc.kill()


def test_progress_questions_and_other_scripts_go_through(host):
    app = host()
    app.tell({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
    assert app.hear()["method"] == "notifications/message"
    assert app.hear() == {"jsonrpc": "2.0", "id": 1, "result": {"for": "initialize"}}
    app.tell({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
              "params": {"name": "browse_snapshot", "arguments": {"q": "नमस्ते"}}})
    assert [app.hear()["method"] for _ in range(2)] == ["notifications/message", "roots/list"]
    app.tell({"jsonrpc": "2.0", "id": "mine", "result": ["here"]})
    assert app.hear() == {"jsonrpc": "2.0", "id": 2, "result": {"roots": ["here"], "args": {"q": "नमस्ते"}}}
    # Several in one message: each of them is still checked.
    app.tell([{"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "delete_all", "arguments": {}}}])
    held = app.hear()
    assert held["id"] == 3 and held["result"]["isError"]
    assert "--watch" in held["result"]["content"][0]["text"]
    app.tell({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": "nonsense"})
    assert app.hear()["error"]["message"].startswith("not sent")
    assert app.close() == 0


def test_a_held_call_runs_once_after_a_yes(host):
    app = host("--watch", "--port", "0")
    link = None
    while link is None:
        link = re.search(r"(http://127\.0\.0\.1:\d+)/phone#token=(\S+)", app.notes.get(timeout=60))
    call = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "send_it", "arguments": {"to": "x"}}}
    app.tell(call)
    held = app.hear()["result"]["content"][0]["text"]
    assert '"held": true' in held and link[2] not in held  # the AI gets the page, never the key to it

    def ask(path: str, body: dict | None = None) -> dict:
        data = json.dumps(body).encode() if body is not None else None
        headers = {"X-Orvima-Token": link[2], "Content-Type": "application/json"}
        with urllib.request.urlopen(urllib.request.Request(link[1] + path, data, headers), timeout=10) as r:
            return json.load(r)

    question = ask("/api/approvals")["approvals"][0]
    assert (question["tool"], question["args"]) == ("send_it", {"to": "x"})
    assert ask(f"/api/approvals/{question['id']}", {"approved": True})["ok"]
    app.tell({**call, "id": 2, "params": {"name": "send_it", "arguments": {"to": "someone else"}}})
    assert app.hear()["result"]["isError"]  # another call than the one that got the yes
    app.tell({**call, "id": 3})
    assert app.hear()["method"] == "notifications/message"
    assert app.hear()["method"] == "roots/list"
    app.tell({"jsonrpc": "2.0", "id": "mine", "result": []})
    assert app.hear()["result"]["args"] == {"to": "x"}
    app.tell({**call, "id": 4})
    assert app.hear()["result"]["isError"]  # one yes, one call


def test_a_program_that_is_not_there_is_named():
    done = subprocess.run(
        [sys.executable, "-m", "orvima.cli", "proxy", "--", "no-such-program"],
        stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60,
    )
    assert done.returncode == 1 and "no program 'no-such-program'" in done.stderr
