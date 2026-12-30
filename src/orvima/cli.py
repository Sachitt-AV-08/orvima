"""orvima command line.

    orvima demo                   pointers for the offline tour
    orvima serve --mode real      run the local API at http://127.0.0.1:8301
    orvima mcp                    stdio MCP server for any AI tool
    orvima run "your goal"        headless agent loop
    orvima doctor                 health check: browser, profile, port, LLM, MCP
    orvima --version
"""

from __future__ import annotations

import errno
import json
import os
import socket
import sys
import time
import urllib.request
from collections.abc import Iterator

from . import __version__
from .browser import DEFAULT_PROFILE, bundled_chromium_path, detect_channel


def _out(obj: dict) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def cmd_demo() -> int:
    print(
        "orvima demo: offline tour - no Chrome, no internet, no keys.\n"
        "This is the simulated site, and it is opt-in. orvima runs against a real\n"
        "browser by default, so nothing here is a preview of what your AI sees.\n"
        "\nTo try it:\n"
        "  orvima run \"send a message to Acme support\" --mode demo\n"
        "  orvima mcp --mode demo        (add to any MCP client)\n"
        "  orvima serve --mode demo\n"
        "\nReal mode (the default - a live Chromium you watch):\n"
        "  orvima serve\n"
        "  orvima run \"summarize the top story on hackernews\""
    )
    return 0


def is_loopback(host: str) -> bool:
    """Whether binding `host` keeps the port on this machine only.

    Resolved rather than string-matched, because the strings that matter are not
    all loopback: an empty host means every interface, and a hostname like
    `127.0.0.1.example.com` merely contains a loopback address.
    """
    import ipaddress
    import socket as _socket

    candidate = (host or "").strip()
    if not candidate:
        return False  # 0.0.0.0 / all interfaces
    bare = candidate.strip("[]")
    try:
        return ipaddress.ip_address(bare).is_loopback
    except ValueError:
        pass
    try:
        resolved = _socket.getaddrinfo(candidate, None, proto=_socket.IPPROTO_TCP)
    except OSError:
        return False  # unresolvable: cannot be shown to be local
    for info in resolved:
        address = info[4][0]
        try:
            if not ipaddress.ip_address(address).is_loopback:
                return False
        except ValueError:
            return False
    return bool(resolved)


def check_bind(host: str) -> str | None:
    """Why this bind is unsafe, or None if it is fine.

    The refusal is at startup rather than per request because the alternative -
    an endpoint that rejects unauthenticated calls - still means the port is
    open and serving a logged-in browser's control surface to the network. The
    refusal has to be "orvima will not start like that".

    Loopback needs no token: there is no trust boundary to cross. Everything
    else does, because `--host` exists and someone will eventually use it to
    reach orvima from a phone.
    """
    if is_loopback(host):
        return None
    from .api import configured_token  # noqa: PLC0415 - keeps --version light

    if configured_token():
        return None
    return (
        f"refusing to serve on {host or '(every interface)'}: that puts an "
        "unauthenticated approval endpoint - which can spend money in a real "
        "logged-in browser - on your network.\n"
        "  Fix one of:\n"
        "    set ORVIMA_API_TOKEN to a secret you generate, and send it as\n"
        f"      the X-Orvima-Token header or 'Authorization: Bearer <token>'\n"
        "    or bind loopback instead: --host 127.0.0.1\n"
        "  Reaching it from a phone is better done over Tailscale than by "
        "exposing this port to a network."
    )


def _orvima_answers(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=2) as resp:
            told = json.loads(resp.read(10000).decode("utf-8", errors="ignore") or "{}")
            return resp.status == 200 and told.get("ok") is True and "sessions" in told
    except Exception:  # noqa: BLE001 - whatever it is, it is not Orvima
        return False


def port_problem(host: str, port: int) -> str | None:
    """Why Orvima cannot listen there, in words to act on, or None. Asked before it gives out a link."""
    if not 0 <= port <= 65535:
        return f"{port} is not a port. Use a number from 1 to 65535, such as --port 8301."
    try:
        family = socket.getaddrinfo(host or None, port, type=socket.SOCK_STREAM)[0][0]
        with socket.socket(family, socket.SOCK_STREAM) as s:
            if os.name == "nt":  # Windows otherwise lets two programs share a port
                s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind((host, port))
        return None
    except OSError as exc:
        no_such = (errno.EADDRNOTAVAIL, getattr(errno, "WSAEADDRNOTAVAIL", errno.EADDRNOTAVAIL))
        if isinstance(exc, socket.gaierror) or exc.errno in no_such:
            return f"this computer has no address {host}. Use --host 127.0.0.1."
        if os.name != "nt" and exc.errno == errno.EACCES:
            return f"port {port} is only for administrators here. Use --port 8301."
        if _orvima_answers(port):
            return f"Orvima is already running. Open http://127.0.0.1:{port}, or close that one first."
        return f"another program is using port {port}. Close it, or choose another one: --port {port % 65535 + 1}"


def _cannot_start(host: str, port: int) -> bool:
    """Say why this address will not do, if it will not. Else keep the AI's own browser off it."""
    problem = check_bind(host) or port_problem(host, port)
    if problem:
        print(f"orvima: {problem}", file=sys.stderr)
        return True
    from .api_access import note_approval_port  # noqa: PLC0415

    note_approval_port(port)
    return False


def _keep_jobs(app) -> None:
    """Standing jobs run, Nila goes to its meetings, and linked phones can come in, while this server does."""
    from . import nila_calls  # noqa: PLC0415
    from .phone_door import door  # noqa: PLC0415
    from .standing import start_keeper  # noqa: PLC0415

    start_keeper(app)
    nila_calls.start()
    door.begin(app)


def cmd_serve(host: str, port: int, mode: str) -> int:
    import uvicorn  # noqa: PLC0415

    if _cannot_start(host, port):
        return 1

    # mode is per-session when creating a session; server just carries the app
    _mode_env(mode)
    # create_app re-checks the bind, so the guard holds for any caller and not
    # just this one.
    from .api import create_app  # noqa: PLC0415 - lazy so --version stays light

    app = create_app(host)
    _keep_jobs(app)
    from . import webchat  # noqa: PLC0415

    if webchat.mounted(app):
        shown = "127.0.0.1" if host in ("0.0.0.0", "::") else host  # every address: not one a browser can open
        print(f"Open Orvima in your browser: http://{shown}:{port}")
        print("The control page is at /control, and the API docs are at /docs")
    else:
        print(f"orvima API listening on http://{host}:{port}  (docs at /docs)")
    print("new session -> POST /api/sessions  |  watch -> GET /api/sessions/{id}/events")
    if mode == "demo":
        print("demo mode: every session runs against the offline acme.dev simulator")
    else:
        print("real mode: sessions launch a local Chromium (playwright)")
    from .api import configured_token  # noqa: PLC0415

    if configured_token():
        print(
            "API token set: acting endpoints require it. Keep it off shared "
            "screens and out of shell history."
        )
    else:
        print(
            f"no API token set, so acting endpoints are open to anything on "
            f"{host} - fine on loopback, not fine on a network"
        )
    from .phone_door import door  # noqa: PLC0415

    door.on_linked.append(lambda name: print(f"{name} is linked to this computer", flush=True))
    try:
        uvicorn.run(app, host=host, port=port, log_level="warning")
    finally:
        door.close()
    return 0


def cmd_mcp(
    mode: str,
    *,
    packs: str | None = None,
    watch: bool = False,
    watch_port: int = 8301,
) -> int:
    if not _optional_module("mcp"):
        print("orvima: the part AI apps talk to is not installed. To add it: orvima doctor --fix", file=sys.stderr)
        return 1
    from .mcp_server import run  # noqa: PLC0415

    return run(demo=(mode == "demo"), name="orvima", packs=packs, watch=watch, watch_port=watch_port)


def cmd_proxy(
    command: list[str], *, trace_dir: str | None = None, watch: bool = False, watch_port: int = 8301
) -> int:
    from .proxy import run_stdio_proxy  # noqa: PLC0415

    cmd = command[1:] if command and command[0] == "--" else command
    return run_stdio_proxy(cmd, trace_dir=trace_dir, watch=watch, watch_port=watch_port)


def cmd_trace(action: str, trace_file: str, out: str | None = None) -> int:
    from . import trace  # noqa: PLC0415

    events = trace.read_trace(trace_file)
    if action == "audit":
        report = trace.audit(events)
        _out(report)
        clean = (
            not report["chain_problems"]
            and not report["ordering_violations"]
            and not report["ungated_effects"]
        )
        return 0 if clean else 1
    if action == "view":
        from .flight_recorder import write_flight_recorder  # noqa: PLC0415

        dst = write_flight_recorder(trace_file, out_path=out)
        print(str(dst))
        return 0
    return 2


def cmd_learn(
    trace_file: str,
    *,
    name: str,
    out: str | None = None,
    triggers: list[str] | None = None,
) -> int:
    from .learner import save_learned_recipe  # noqa: PLC0415

    dst = save_learned_recipe(trace_file, name=name, out_path=out, triggers=triggers)
    print(str(dst))
    return 0


def cmd_hud(url: str = "http://127.0.0.1:8301") -> int:
    from .hud import launch_desktop_hud  # noqa: PLC0415

    return launch_desktop_hud(base_url=url, token=os.environ.get("ORVIMA_API_TOKEN", ""))


def cmd_jarvis(host: str = "127.0.0.1", port: int = 8301, mode: str = "real") -> int:
    """Start the local control API/UI and launch the ambient desktop pill HUD together."""
    import threading  # noqa: PLC0415

    import uvicorn  # noqa: PLC0415

    if _cannot_start(host, port):
        return 1
    _mode_env(mode)
    from .api import create_app  # noqa: PLC0415

    app = create_app(host)
    _keep_jobs(app)
    threading.Thread(
        target=lambda: uvicorn.run(app, host=host, port=port, log_level="warning"),
        daemon=True,
        name="orvima-jarvis-api",
    ).start()
    print(f"orvima jarvis listening on http://{host}:{port} (dashboard /, ambient HUD /hud)")
    return cmd_hud(url=f"http://{host}:{port}")


def _open_app_window(url: str) -> None:
    import shutil  # noqa: PLC0415
    import subprocess  # noqa: PLC0415
    import webbrowser  # noqa: PLC0415

    for candidate in ("msedge", "chrome", "chromium", "brave", "google-chrome"):
        exe = shutil.which(candidate)
        if exe:
            try:
                subprocess.Popen([exe, f"--app={url}"])
                return
            except Exception:
                pass
    if sys.platform.startswith("win"):
        for path in (
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        ):
            if os.path.exists(path):
                try:
                    subprocess.Popen([path, f"--app={url}"])
                    return
                except Exception:
                    pass
    webbrowser.open(url)


def cmd_app(host: str = "127.0.0.1", port: int = 8301, mode: str = "real", with_hud: bool = False) -> int:
    """Orvima in a window of its own. Without the window parts, in a browser window without its bars."""
    from . import laptop  # noqa: PLC0415

    if laptop.ready() and mode == "real" and not with_hud and is_loopback(host) and port == 8301:
        return laptop.run()
    import threading  # noqa: PLC0415
    import time  # noqa: PLC0415

    import uvicorn  # noqa: PLC0415

    if _cannot_start(host, port):
        return 1
    _mode_env(mode)
    from .api import create_app  # noqa: PLC0415

    app = create_app(host)
    _keep_jobs(app)
    url = f"http://{host}:{port}/"
    threading.Thread(
        target=lambda: (time.sleep(0.7), _open_app_window(url)),
        daemon=True,
        name="orvima-app-window",
    ).start()
    print(f"orvima app listening on {url}")
    if with_hud:
        threading.Thread(
            target=lambda: uvicorn.run(app, host=host, port=port, log_level="warning"),
            daemon=True,
            name="orvima-app-api",
        ).start()
        return cmd_hud(url=url)
    uvicorn.run(app, host=host, port=port, log_level="warning")
    return 0


def _phone_said(outcome: str) -> None:
    print(f"\nphone: {outcome}", file=sys.stderr)


def cmd_run(goal: str, mode: str, max_steps: int, notify: bool = False, call: bool = False) -> int:
    from .task_call import for_owner  # noqa: PLC0415

    caller = for_owner(goal, asked=call, tell=_phone_said)
    try:
        return _run_here(goal, mode, max_steps, notify, caller)
    finally:
        if caller is not None:
            caller.wait()


def _run_here(goal: str, mode: str, max_steps: int, notify: bool, caller) -> int:
    from .agent import AgentLoop, SessionStore  # noqa: PLC0415

    store = SessionStore()
    try:
        sess = store.create(mode=mode)
    except Exception as exc:
        if caller is not None:
            caller.finished({"ok": False, "error": str(exc)}, [])
        raise
    try:
        result = AgentLoop(sess, max_steps=max_steps, caller=caller).run(goal)
        if not result.get("ok"):
            _out(result)
            return 1
        _out(result)
        if notify:
            try:
                from .voice import _EDGE_AVAILABLE, voice_say

                if _EDGE_AVAILABLE:
                    summary = result.get("summary", "Task complete.") if isinstance(result, dict) else "Task complete."
                    voice_say(summary)
            except Exception:  # best-effort local notification
                pass
        print("\ntranscript:")
        for row in sess.transcript:
            kind = row["kind"]
            if kind == "tool_call":
                print(f"  step {row['step']}: {row['tool']}({_brief(row['args'])})")
            elif kind == "tool_result":
                ok = row["result"].get("ok")
                print(f"      -> ok={ok} {_brief(row['result'])[:160]}")
            elif kind == "goal":
                print(f"  goal: {row['goal']}")
        return 0
    finally:
        sess.close()


def cmd_media(action: str) -> int:
    """Fetch the models that make pictures on this computer, or say what is missing."""
    from . import media, picture_engine  # noqa: PLC0415

    host = media.media_capabilities()["host"]
    if not host.get("has_diffusers"):
        print("the picture engine is not installed. Run: pip install orvima[image]")
        return 1
    if action == "setup" and not picture_engine.ready():
        print("downloading the free picture models, about 4.5 GB. This happens once.")
        picture_engine.download()
    done = picture_engine.ready()
    print("models: " + ("on this computer" if done else "not downloaded. Run: orvima media setup"))
    print("graphics card: " + (host.get("gpu_name") or "no NVIDIA card found"))
    return 0 if done and host.get("cuda_available") else 1


def cmd_colab(action: str, project: str = "") -> int:
    """Make pictures and clips on the owner's own Google Colab, or stop doing so."""
    from . import colab  # noqa: PLC0415

    if action == "stop":
        try:
            name = colab.stop()
        except colab.ColabError as exc:
            print(f"the Colab machine could not be stopped: {exc}")
            return 1
        print("stopped the Colab machine Orvima opened" if name else "Orvima has no Colab machine open")
        return 0
    if action == "off":
        colab.switch(False)
        print("Colab is off. Pictures and clips are made on this computer.")
        return 0
    told = colab.switch(True, project) if action == "on" else colab.status()
    print("Colab: " + ("on" if told["on"] else "off"))
    if not told["ok"]:
        print(told["error"])
        return 1
    print(f"plan: {told['plan']}")
    if told["plan"] != "free":
        print("a graphics card could use up paid units on this plan, so Orvima will not open one")
    print("free graphics card: " + ("offered" if told["free_card"] else "not offered now"))
    print("machine open: " + ("yes. To give it back: orvima colab stop" if told["runtime"] else "no"))
    return 0


def cmd_keys(action: str, service: str) -> int:
    """Save or check keys. A key is typed hidden and never printed."""
    from . import pool  # noqa: PLC0415

    if action == "add":
        if service not in pool.SERVICE_NAMES:
            print(f"which one? {', '.join(pool.SERVICE_NAMES)}")
            return 2
        import getpass  # noqa: PLC0415

        key = getpass.getpass(f"{service} key (hidden): ").strip()
        if not key:
            print("nothing saved")
            return 1
        print(f"saved to {pool.save_key(service, key)}")
        return 0
    for s in pool.SERVICES:
        print(f"{s.title:14} {'saved' if pool.saved_key(s) else 'from environment' if pool.key_for(s) else 'no key'}")
    if action == "test":
        return _test_keys()
    return 0


def cmd_learned(action: str) -> int:
    """Read, delete or turn off what Orvima learned from its own jobs."""
    from . import lessons, step_notes  # noqa: PLC0415

    if action in ("on", "off"):
        step_notes.learn(action == "on")
        print("Orvima learns from its own jobs" if step_notes.learning() else "Orvima does not learn from its jobs")
        return 0
    if action == "forget":
        print(f"deleted {step_notes.forget()} notes")
        return 0
    rows = step_notes.learned()
    print("learning: " + ("on" if step_notes.learning() else "off"))
    if not rows:
        print("nothing learned yet")
    for r in rows:
        kind = "with a picture" if r["picture"] else "from names"
        early = "" if r["counts"] else f", not used before {step_notes.ENOUGH}"
        score = f"right {r['right']} of {r['steps']}, {r['seconds']:.1f}s{early}"
        print(f"  {r['app']:16} {kind:15} {r['brain']:52} {score}")
    for x in lessons.everything():
        used = "used" if x["used"] else "not used"
        print(f"  {x['app']:16} {x['lesson']}  ({x['jobs']} jobs, {used})")
    return 0


def cmd_skills(action: str, name: str, how: str, when: str) -> int:
    """Read what Orvima knows how to do, and add to it."""
    from . import skills  # noqa: PLC0415

    if action == "teach":
        done = skills.keep(name, how, when)
        print(done.get("summary") or done.get("error"))
        return 0 if done["ok"] else 1
    if action == "forget":
        gone = skills.forget(name)
        print(f"forgot {name}" if gone else f"there is no skill of yours called {name!r}")
        return 0 if gone else 1
    if action == "show":
        card = next((c for c in skills.cards() if c.name.lower() == name.lower()), None)
        print(card.text if card else f"there is no skill called {name!r}")
        return 0 if card else 1
    for c in skills.cards():
        print(f"  {'yours' if c.own else 'built in':9} {c.name}: used for {', '.join(c.when[:6])}")
    print(f"  opened at once: {', '.join(sorted(skills.PLACES))}")
    print(f"your own are kept in {skills.OWN}")
    return 0


def _test_keys() -> int:
    """Ask every model one tiny question, all at once."""
    from concurrent.futures import ThreadPoolExecutor  # noqa: PLC0415

    from . import pool  # noqa: PLC0415

    slots = pool.ModelPool.from_keys().slots

    def ask(slot) -> tuple[bool, str]:
        started = time.monotonic()
        try:
            slot.planner().reply("Reply only with JSON.", 'Reply with exactly {"ok": true}')
            return True, f"works, {time.monotonic() - started:.1f}s"
        except Exception as exc:
            return False, pool._rest_for(exc)[2]

    with ThreadPoolExecutor(max_workers=6) as workers:
        results = list(workers.map(ask, slots))
    for slot, (_ok, said) in zip(slots, results, strict=True):
        print(f"  {slot.service.title:14} {slot.model:44} {'pictures' if slot.sees else 'text':9} {said}")
    return 0 if any(ok for ok, _ in results) else 1


def cmd_crew(goal: str, plan_only: bool = False, call: bool = False) -> int:
    """Run a split request here, asking in this terminal before anything risky."""
    from . import api, device_approvals  # noqa: PLC0415
    from .crew import Crew  # noqa: PLC0415
    from .pool import shared_pool  # noqa: PLC0415
    from .task_call import for_owner  # noqa: PLC0415

    pool = shared_pool()
    if not pool:
        print("no AI keys saved. Add one with: orvima keys add gemini")
        return 2
    caller = None if plan_only else for_owner(goal, asked=call, tell=_phone_said)
    try:
        crew = Crew(goal, pool=pool, store=api.store, gate=api.get_gate(), judge=api.judge_session, caller=caller)
    except ValueError as exc:
        print(exc)
        return 2
    if plan_only:
        for t in crew.split():
            print(f"{t.id} [{t.kind}] {t.goal}" + (f"  (after {', '.join(t.needs)})" if t.needs else ""))
        return 0

    def ask(what: str, reason: str) -> bool:
        try:
            said = input(f"\nNeeds your OK: {what}\n  {reason}\n  Allow this once? [y/N] ")
            return said.strip().lower() in ("y", "yes")
        except EOFError:  # nobody is there to ask
            return False

    crew.start()
    shown: dict[str, str] = {}
    try:
        while True:
            finished = bool(crew.ended)
            for t in crew.tasks:
                if shown.get(t.id) != t.status:
                    shown[t.id] = t.status
                    print(f"{t.status:9} {t.id} [{t.kind}] {t.error or t.goal}")
            if finished:
                break
            mine = {t.session_id for t in crew.tasks if t.session_id}
            for r in [r for r in crew._gate.pending() if r.session_id in mine]:
                allowed = ask(f"{r.tool} {_brief(r.args)}", r.reason)
                if crew._gate.resolve(r.id, allowed) is not None:
                    api.store.get(r.session_id)._loop.resolve_approval(r.id, allowed)
            for held in device_approvals.pending():
                device_approvals.answer(held["approval_id"], ask(f"{held['tool']} {held['args']}", held["reason"]))
            time.sleep(0.2)
    except KeyboardInterrupt:
        crew.cancel()
        print("\nstopping")
        while not crew.ended:
            time.sleep(0.1)
    finally:
        api.store.close_all()
    for t in crew.tasks:
        if t.result:
            print(f"\n{t.goal}\n  {t.result}")
    why = f": {crew.error}" if crew.error else ""
    print(f"\n{crew.status.replace('_', ' ')} in {crew.public()['seconds']}s{why}")
    if caller is not None:
        caller.wait()
    return 0 if crew.status == "done" else 1


def _typed_lines() -> Iterator[str]:
    """What is typed or piped in, line by line.

    On Windows, a read that is waiting on a pipe holds up every library that loads meanwhile, and the
    picture code loads after the job starts. So on a pipe, look for words first and read only what is there.
    """
    if os.name == "nt":
        import ctypes  # noqa: PLC0415
        import msvcrt  # noqa: PLC0415
        from ctypes import wintypes  # noqa: PLC0415

        try:
            fd = sys.stdin.fileno()
            pipe, ready, had = wintypes.HANDLE(msvcrt.get_osfhandle(fd)), wintypes.DWORD(), b""
        except (AttributeError, OSError, ValueError):
            yield from sys.stdin
            return
        # Fails at once for a terminal or a file, which are safe to wait on, and for a pipe that was closed.
        while ctypes.windll.kernel32.PeekNamedPipe(pipe, None, 0, None, ctypes.byref(ready), None):
            if not ready.value:
                time.sleep(0.05)
                continue
            *lines, had = (had + os.read(fd, ready.value)).split(b"\n")
            yield from (line.decode("utf-8", "replace") for line in lines)
        if had:
            yield had.decode("utf-8", "replace")
    yield from sys.stdin


def cmd_live(goal: str, voice: bool = False) -> int:
    """Work on this PC while the user steers from this terminal, or by voice."""
    import threading  # noqa: PLC0415

    from . import api, front_window, live  # noqa: PLC0415
    from . import remote_desktop as rd  # noqa: PLC0415

    home, opened = front_window.front_window(), ""
    if not goal:
        from . import ahead  # noqa: PLC0415

        try:
            print("Getting ready to listen.")
            ahead.warm()
            print("Say what to do.")
            goal, opened = ahead.hear_job(ahead.open_for(api.get_gate()))
        except Exception as exc:  # noqa: BLE001 - no microphone, or no voice installed
            print(f"I could not listen, so type the job instead. {exc}")
            return 2
        if not goal:
            print("I did not hear anything.")
            return 2
        print(f"You said: {goal}")
        if opened and rd._only_opens(goal, opened):
            print(f"  Opened {opened.capitalize()}.")
            return 0
    try:
        run = live.start(goal, gate=api.get_gate(), home=home, opened=opened)
    except ValueError as exc:
        print(exc)
        return 2
    # The mouse and Esc can only be watched on Windows.
    take_over = "Moving the mouse takes over; Esc twice stops." if os.name == "nt" else "Ctrl+C here stops it."
    print(f"Type to change what it does. wait, go on and stop work too. {take_over}")

    def read() -> None:
        for line in _typed_lines():
            run.say(line)

    threading.Thread(target=read, daemon=True, name="live-typing").start()
    if voice:
        print('Listening: start with "Orvima", or just say wait or stop. Yes has to be typed.')
        threading.Thread(target=live.listen, args=(run,), daemon=True, name="live-voice").start()
    shown = 1  # the goal, which the user just typed
    try:
        while True:
            now = run.public()
            for row in now["log"][shown:]:
                if row["who"] == "orvima":
                    print(f"  {row['text']}" + ("  Type yes or no." if row["text"].startswith("Needs your OK") else ""))
            shown = len(now["log"])
            if now["status"] in ("done", "failed", "stopped"):
                return 0 if now["status"] == "done" else 1
            time.sleep(0.1)
    except KeyboardInterrupt:
        run.stop()
        print("\nstopped")
        return 1


def _at(moment: float) -> str:
    return time.strftime("%a %d %b %H:%M", time.localtime(moment))


def cmd_every(when: str, goal: str, uses: list[str]) -> int:
    from . import standing  # noqa: PLC0415

    try:
        job = standing.add_job(when, goal, uses)
    except ValueError as exc:
        print(exc)
        return 2
    print(f"job {job['id']}: first run {_at(job['next_at'])}, while Orvima is running (orvima serve)")
    for name in job["uses"]:
        print(f"  it {standing.EXTRAS[name]}")
    return 0


def cmd_jobs(action: str, job_id: int) -> int:
    from . import standing  # noqa: PLC0415

    if action == "list":
        for j in standing.jobs():
            state = "paused" if j["paused"] else "running now" if j["running"] else f"next {_at(j['next_at'])}"
            print(f"{j['id']:4}  {j['when']:16} {state:24} {j['goal']}")
        if not standing.jobs():
            print('no regular jobs. Add one with: orvima every "weekdays 08:00" "what to do"')
        return 0
    do = {
        "remove": standing.remove_job, "run": standing.run_soon,
        "pause": lambda i: standing.pause_job(i, True), "resume": lambda i: standing.pause_job(i, False),
    }[action]
    done = do(job_id)
    print("ok" if done else f"there is no job {job_id} to {action}")
    return 0 if done else 1


def cmd_inbox(everything: bool = False) -> int:
    from . import standing  # noqa: PLC0415

    rows = standing.news(everything=everything)
    for row in reversed(rows):
        print(f"{_at(row['at'])}  {row['title']}")
        if row["body"]:
            print("  " + row["body"].replace("\n", "\n  "))
    if not rows:
        print("nothing new")
    if not everything:
        for row in rows:  # only what was shown: there can be more, or something new
            standing.mark_read(row["id"])
    return 0


def cmd_memory(text: str = "", forget: int = 0) -> int:
    from . import standing  # noqa: PLC0415

    if forget:
        gone = standing.forget(forget)
        print("forgotten" if gone else f"there is no {forget}")
        return 0 if gone else 1
    if text:
        try:
            standing.remember(text)
        except ValueError as exc:
            print(exc)
            return 2
    for fact in standing.facts():
        print(f"{fact['id']:4}  {fact['text']}")
    return 0


def _brief(data: dict) -> str:
    return str({k: v for k, v in data.items() if k not in ("png_b64",)})


def _optional_module(name: str) -> bool:
    """Whether an optional Python module is importable."""
    try:
        from importlib.util import find_spec

        return find_spec(name) is not None
    except Exception:
        return False


def _doctor_fix() -> None:
    """Best-effort repair for missing optional components."""
    import subprocess

    if getattr(sys, "frozen", False):
        print("  This is the laptop app: its parts come with it. To repair it, install it again.")
        return
    python = sys.executable
    extras = []
    voice_libs = []
    if not _optional_module("edge_tts"):
        voice_libs.append("edge-tts")
    if not _optional_module("sounddevice"):
        voice_libs.append("sounddevice")
    if not _optional_module("soundfile"):
        voice_libs.append("soundfile")
    if not _optional_module("faster_whisper"):
        voice_libs.append("faster-whisper")
    if voice_libs:
        extras.append(("voice", voice_libs))
    mcp_libs = []
    if not _optional_module("mcp"):
        mcp_libs.append("mcp>=1.2")
    if mcp_libs:
        extras.append(("mcp", mcp_libs))

    if extras:
        package_list = [lib for _, libs in extras for lib in libs]
        print("$ " + python + " -m pip install --upgrade " + " ".join(package_list))
        try:
            result = subprocess.run(
                [python, "-m", "pip", "install", "--upgrade", *package_list],
                check=False,
            )
            if result.returncode == 0:
                print("  Optional extras installed.")
                return
            print("  pip install did not complete, trying uv if available...")
        except FileNotFoundError:
            print("  pip is not available for this Python; trying uv...")

        import shutil

        uv = shutil.which("uv")
        if uv:
            print("$ " + uv + " pip install --python " + python + " " + " ".join(package_list))
            try:
                result = subprocess.run(
                    [uv, "pip", "install", "--python", python, *package_list],
                    check=False,
                )
                if result.returncode == 0:
                    print("  Optional extras installed with uv.")
                    return
            except FileNotFoundError:
                pass
        print("  Install manually with one of:")
        print("    python -m pip install --upgrade " + " ".join(package_list))
        print("    uv pip install --python .venv/Scripts/python " + " ".join(package_list))
    else:
        print("  Python extras already installed.")

    if not _optional_tesseract():
        print()
        print("  OCR (Tesseract) is missing. Install the binary:")
        if sys.platform.startswith("win"):
            print("    winget install tesseract-ocr.tesseract")
        elif sys.platform == "darwin":
            print("    brew install tesseract")
        else:
            print("    sudo apt install tesseract-ocr  # or your distro equivalent")
        print("  Or set ORVIMA_TESSERACT_PATH to an existing binary.")


def _optional_tesseract() -> bool:
    """Whether the Tesseract binary behind pytesseract is reachable."""
    try:
        import pytesseract

        pytesseract.get_tesseract_version()
        return True
    except Exception:
        return False


def _mode_env(mode: str) -> None:
    """Carry the requested serve mode into session creation without exporting it.

    Previously this wrote ORVIMA_MODE into os.environ, which leaked into sibling
    tests and other processes sharing the interpreter. The API now keeps its own
    per-process default (see orvima.api.set_default_session_mode).
    """
    try:
        from .api import set_default_session_mode as _set_default  # noqa: PLC0415
    except Exception:  # pragma: no cover - api import failure surfaces elsewhere
        os.environ.setdefault("ORVIMA_MODE", mode)
        return
    _set_default(mode)


def resolve_mode(mode: str | None) -> str:
    """Which mode this invocation will actually run in.

    One function, so `doctor` cannot disagree with the commands it checks.

    The default is `real`. It used to be `demo`, and that default was the whole
    problem: `orvima mcp` with no flags served a scripted acme.dev and answered
    `{"ok": true}` about it, so a client could be told it had read a website no
    browser ever opened. The offline tour is still there and still one command
    away -- `orvima demo`, or `--mode demo` -- but it is now something you ask
    for rather than something you inherit.
    """
    return mode or os.environ.get("ORVIMA_MODE", "real")


def _warn_inert_browser_flag(browser: str | None, mode: str) -> None:
    """Say so when `--browser` will have no effect.

    In demo mode there is no browser behind orvima, so the channel is stored
    and never read. A flag that is accepted and does nothing reads as "that part
    is configured", which is how a config asking for Brave came to be serving
    acme.dev for an entire session without a word of complaint.
    """
    if browser and mode != "real":
        print(
            f"orvima: --browser {browser} has no effect in {mode} mode — there is "
            "no real browser behind this. Add --mode real (or set ORVIMA_MODE=real) "
            "to drive an actual browser.",
            file=sys.stderr,
        )


def cmd_doctor(mode: str | None = None, fix: bool = False) -> int:
    """Run a health check on the Orvima environment.

    Reports the mode it would run in, and fails when that mode is not the one
    that drives a browser. A health check that passes while the product is in a
    non-functional configuration is worse than none: it is trusted.
    """
    from pathlib import Path

    checks = []
    active = resolve_mode(mode)
    if fix:
        print("Attempting to fix missing optional components...")
        _doctor_fix()
        print()
    drives_a_browser = active == "real"

    # 0. The mode itself, first because everything below depends on it.
    checks.append(
        {
            "name": "Mode",
            "ok": drives_a_browser,
            "detail": (
                f"{active} — will drive your real browser"
                if drives_a_browser
                else f"{active} — NOT driving a real browser; "
                "acme.dev is a scripted site and nothing you do here reaches the web"
            ),
        }
    )

    # 1. Browser detection. Only what real mode would use, and only as a
    # detection result — never reported as a browser in use.
    channel = detect_channel()
    bundle = bundled_chromium_path() if not channel else None
    browser_ok = channel is not None or bundle is not None
    # In real mode, also check for a running browser with remote debugging
    # that orvima can auto-attach to (adapts to the running port).
    auto_attach = None
    if drives_a_browser:
        from .browser import _auto_detach_url
        auto_attach = _auto_detach_url()
    detail = ""
    if drives_a_browser and auto_attach:
        detail = f"would use {channel or 'bundled Chromium'}; to use the one that is open: --attach {auto_attach}"
    elif channel:
        detail = f"would use {channel}"
    elif bundle:
        detail = "would use bundled Chromium (Playwright)"
    else:
        detail = "no Chrome/Edge/Chromium/Brave found on PATH; run 'playwright install chromium' for a real browser"
    checks.append(
        {
            "name": "Browser",
            # In demo mode a missing browser is not a problem, because nothing
            # needs one. Reporting it as a failure would be noise; reporting it
            # as ready would be the lie this check used to tell.
            "ok": browser_ok or not drives_a_browser,
            "detail": detail,
        }
    )

    # 2. Profile directory writable
    profile_dir = Path(os.environ.get("ORVIMA_PROFILE", DEFAULT_PROFILE))
    try:
        profile_dir.mkdir(parents=True, exist_ok=True)
        test_file = profile_dir / ".orvima_write_test"
        test_file.write_text("ok")
        test_file.unlink()
        profile_ok = True
        detail = f"writable at {profile_dir}"
    except Exception as exc:
        profile_ok = False
        detail = f"not writable: {exc}"
    checks.append({"name": "Profile dir", "ok": profile_ok, "detail": detail})

    # 3. API port free (or already serving Orvima /api/health)
    port_free = port_problem("127.0.0.1", 8301) is None
    port_detail = "free"
    if not port_free:
        port_free = _orvima_answers(8301)
        port_detail = (
            "Orvima API already live on 127.0.0.1:8301" if port_free
            else "in use by another program. Close it, or start with: orvima serve --port 8302"
        )
    checks.append(
        {
            "name": "API port 8301",
            "ok": port_free,
            "detail": port_detail,
        }
    )

    # 4. LLM endpoint reachable (if real mode configured)
    llm_base = os.environ.get("ORVIMA_LLM_BASE")
    llm_key = os.environ.get("ORVIMA_LLM_KEY")
    if llm_base:
        try:
            req = urllib.request.Request(
                f"{llm_base.rstrip('/')}/models",
                headers={"Authorization": f"Bearer {llm_key}"} if llm_key else {},
            )
            with urllib.request.urlopen(req, timeout=5) as resp:
                llm_ok = resp.status == 200
                detail = f"reachable at {llm_base}"
        except Exception as exc:
            llm_ok = False
            detail = f"unreachable: {exc}"
    else:
        from . import pool  # noqa: PLC0415

        saved = [s.title for s in pool.SERVICES if pool.key_for(s)]
        llm_ok = True if saved else None
        detail = (
            f"free AI keys for {', '.join(saved)} (check them with: orvima keys test)" if saved
            else "not configured. Save a free key with: orvima keys add gemini"
        )
    checks.append({"name": "LLM endpoint", "ok": llm_ok, "detail": detail})

    # 5. MCP config validity (basic JSON check)
    if sys.platform.startswith("win"):
        mcp_config_path = Path.home() / "AppData" / "Roaming" / "orvima" / "mcp.json"
    elif sys.platform == "darwin":
        mcp_config_path = Path.home() / "Library" / "Application Support" / "orvima" / "mcp.json"
    else:
        mcp_config_path = Path.home() / ".config" / "orvima" / "mcp.json"
    if mcp_config_path.exists():
        try:
            json.loads(mcp_config_path.read_text())
            mcp_ok = True
            detail = f"valid JSON at {mcp_config_path}"
        except json.JSONDecodeError as exc:
            mcp_ok = False
            detail = f"invalid JSON: {exc}"
    else:
        mcp_ok = None
        detail = "none, and none is needed: add Orvima in your AI app, with the command orvima and the argument mcp"
    checks.append({"name": "MCP config", "ok": mcp_ok, "detail": detail})

    # Optional capabilities: these broaden what Orvima can do but are not
    # required for the MCP browser loop. Report them as informational
    # (○) instead of red (✗) so a missing one is visible without making a
    # core `doctor` fail, and without papering over it as "passed".
    optional = [
        ("Voice (Edge TTS)", _optional_module("edge_tts")),
        ("Voice (audio I/O)", _optional_module("sounddevice") and _optional_module("soundfile")),
        ("Voice STT", _optional_module("faster_whisper") or _optional_module("whisper")),
        ("OCR (Tesseract)", _optional_tesseract()),
    ]
    for name, ok in optional:
        detail = "available" if ok else "missing. To add it: orvima doctor --fix"
        checks.append({"name": name, "ok": None, "detail": detail})

    mcp_ready = _optional_module("mcp")
    if not mcp_ready:
        detail = "missing, so AI apps cannot use Orvima yet. To add it: orvima doctor --fix"
        checks.append({"name": "MCP", "ok": None, "detail": detail})

    # Print results
    all_ok = all(c["ok"] is True for c in checks if c["ok"] is not None)
    for c in checks:
        status = "✓" if c["ok"] is True else ("✗" if c["ok"] is False else "○")
        print(f"  {status} {c['name']}: {c['detail']}")

    print()
    if all_ok:
        # Say which surfaces are actually usable. In real mode with no LLM
        # configured, `orvima mcp` works and `orvima run` raises -- and a bare
        # "ready" sends the first-time user straight into the one that fails.
        llm_missing = llm_ok is None
        if drives_a_browser and llm_missing:
            print(
                (
                    f"All checks passed — Orvima is ready for MCP ({active} mode).\n"
                    "  'orvima mcp' will drive your browser now.\n"
                    if mcp_ready
                    else f"All checks passed ({active} mode), but AI apps cannot use Orvima yet.\n"
                    "  'orvima mcp' needs one more part: orvima doctor --fix\n"
                ) +
                "  'orvima run' additionally needs an AI: a free key (orvima keys add gemini), Ollama,\n"
                "  or ORVIMA_LLM_BASE and ORVIMA_LLM_KEY."
            )
            return 0
        print(f"All checks passed — Orvima is ready ({active} mode).")
        return 0
    if not drives_a_browser:
        # Named first, because it is the reason to care and the rest are noise
        # next to it.
        print(
            f"Some checks failed — and note that orvima is in {active} mode, so "
            "no real browser is behind it. Pass --mode real (the default) to drive one."
        )
        return 1
    print("Some checks failed — see above.")
    return 1


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        prog="orvima",
        description="The browser your AI drives — and you can watch. Local-first, MCP-native, no cloud.",
    )
    parser.add_argument("--version", action="version", version=f"orvima {__version__}")
    # Global browser flags (work with any subcommand)
    parser.add_argument("--browser", default=None, choices=["chrome", "msedge", "brave", "chromium"],
                        help="default: autodetect your installed Chrome/Edge")
    parser.add_argument("--attach", default=None, metavar="CDP_URL",
                        help="drive an already-running browser, e.g. http://127.0.0.1:9222")
    parser.add_argument("--headless", action="store_true", help="no visible window (CI/pod-friendly)")
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("demo", help="offline tour — try everything with zero setup")

    p_serve = sub.add_parser("serve", help="run the local API + UI (http://127.0.0.1:8301)")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=8301)
    p_serve.add_argument("--mode", default=None, choices=["demo", "real"])

    p_mcp = sub.add_parser("mcp", help="stdio MCP server for any AI tool")
    p_mcp.add_argument("--mode", default=None, choices=["demo", "real"])
    p_mcp.add_argument(
        "--packs",
        default=None,
        help="tool packs: all (default), core (~28 browser/gate tools), or comma list",
    )
    p_mcp.add_argument("--watch", action="store_true", help="start live viewport + /phone approval server")
    p_mcp.add_argument("--port", type=int, default=8301, help="port for --watch dashboard (default 8301)")

    p_proxy = sub.add_parser("proxy", help="wrap any stdio MCP server behind Orvima SentinelGate + trace")
    p_proxy.add_argument("--trace-dir", default=None, help="directory for hash-chained proxy traces")
    p_proxy.add_argument("--watch", action="store_true", help="start the /phone page where you approve held calls")
    p_proxy.add_argument("--port", type=int, default=8301, help="port for --watch (default 8301)")
    p_proxy.add_argument("proxy_cmd", nargs=argparse.REMAINDER, help="downstream MCP command (after --)")

    p_trace = sub.add_parser("trace", help="audit or render an orvima.trace/1 JSONL log")
    p_trace.add_argument("trace_action", choices=["audit", "view"])
    p_trace.add_argument("trace_file", help="path to .jsonl trace file")
    p_trace.add_argument("--out", default=None, help="output HTML path for `trace view`")

    p_learn = sub.add_parser("learn", help="compile a verified trace JSONL into a deterministic Errand recipe")
    p_learn.add_argument("trace_file", help="path to .jsonl trace file")
    p_learn.add_argument("--name", required=True, help="recipe name")
    p_learn.add_argument("--out", default=None, help="destination .json path")
    p_learn.add_argument("--trigger", action="append", dest="triggers", help="trigger phrase (repeatable)")

    call_help = "ring your linked phone when it ends or needs you (always: ORVIMA_CALL_WHEN_DONE=1)"
    p_run = sub.add_parser("run", help="run a goal as a headless agent loop")
    p_run.add_argument("goal")
    p_run.add_argument("--mode", default=None, choices=["demo", "real"])
    p_run.add_argument("--max-steps", type=int, default=20, help="cap on actions before giving up")
    p_run.add_argument("--notify", action="store_true", help="speak a local voice summary when done")

    p_run.add_argument("--call", action="store_true", help=call_help)

    p_crew = sub.add_parser("crew", help="split one request into tasks and run them side by side")
    p_crew.add_argument("goal")
    p_crew.add_argument("--plan", action="store_true", help="show the split and stop")
    p_crew.add_argument("--call", action="store_true", help=call_help)

    p_live = sub.add_parser("live", help="work on this PC while you watch, talk to it and take over")
    p_live.add_argument("goal", nargs="?", default="", help="leave it out with --voice to say it")
    p_live.add_argument("--voice", action="store_true", help="listen to the microphone")

    p_every = sub.add_parser("every", help='a standing job: orvima every "weekdays 08:00" "..."')
    p_every.add_argument("when", help='"every 2 hours", "daily 18:30", "weekdays 8am", "monday 09:00"')
    p_every.add_argument("goal")
    p_every.add_argument("--mail", action="store_true", help="let it read your mail (sent to the free AI services)")
    p_every.add_argument("--browser", dest="own_browser", action="store_true", help="let it use your signed-in browser")

    p_jobs = sub.add_parser("jobs", help="see, pause, run or remove standing jobs")
    p_jobs.add_argument("action", nargs="?", default="list", choices=["list", "pause", "resume", "run", "remove"])
    p_jobs.add_argument("id", nargs="?", type=int, default=0)

    p_inbox = sub.add_parser("inbox", help="what the standing jobs have to tell you")
    p_inbox.add_argument("--all", action="store_true", help="also what you have read, and runs with nothing to tell")

    p_remember = sub.add_parser("remember", help="tell Orvima something to keep in mind, or list what it knows")
    p_remember.add_argument("text", nargs="?", default="")
    p_forget = sub.add_parser("forget", help="remove one thing it remembers")
    p_forget.add_argument("id", type=int)

    p_keys = sub.add_parser("keys", help="save free AI keys for the model pool, or check them")
    p_keys.add_argument("action", nargs="?", default="list", choices=["list", "add", "test"])
    p_keys.add_argument("service", nargs="?", default="", help="which service, such as gemini or groq")

    p_learned = sub.add_parser("learned", help="what Orvima learned from its own jobs: which AI does well in which app")
    p_learned.add_argument("action", nargs="?", default="show", choices=("show", "on", "off", "forget"))

    p_skills = sub.add_parser("skills", help="what Orvima knows how to do, and teach it something of your own")
    p_skills.add_argument("action", nargs="?", default="list", choices=("list", "show", "teach", "forget"))
    p_skills.add_argument("name", nargs="?", default="", help='what it is called: "fill in the leave form"')
    p_skills.add_argument("how", nargs="?", default="", help="how it is done, in plain words")
    p_skills.add_argument("--when", default="", help="words that call for it, with commas between")

    p_media = sub.add_parser("media", help="fetch the free picture and clip models (4.5 GB, once), or check them")
    p_media.add_argument("action", choices=("setup", "status"))

    p_colab = sub.add_parser("colab", help="make pictures and clips on your own Google Colab (free card only)")
    p_colab.add_argument("action", nargs="?", default="status", choices=("status", "on", "off", "stop"))
    p_colab.add_argument("--project", default="", help="with on: the Google Cloud project to use")

    p_bench = sub.add_parser("bench", help="measure agent-loop task pass rate (no browser needed)")
    p_bench.add_argument("--json", action="store_true", help="machine-readable summary")
    p_bench.add_argument("--shape", help="only run tasks of this shape")
    p_bench.add_argument("--out", help="write the full report to this JSON file")

    p_doctor = sub.add_parser("doctor", help="health check: browser, profile, port, LLM, MCP")
    p_doctor.add_argument("--fix", action="store_true", help="install missing optional dependencies when possible")

    p_hud = sub.add_parser("hud", help="launch the sleek Wispr-style ambient desktop pill HUD")
    p_hud.add_argument("--url", default="http://127.0.0.1:8301", help="local Orvima API URL")

    p_jarvis = sub.add_parser("jarvis", help="start local control API + UI and ambient pill HUD together")
    p_jarvis.add_argument("--host", default="127.0.0.1")
    p_jarvis.add_argument("--port", type=int, default=8301)
    p_jarvis.add_argument("--mode", choices=["real", "demo"], default=None)

    p_app = sub.add_parser("app", help="open Orvima as an app, in a window of its own")
    p_app.add_argument("--host", default="127.0.0.1")
    p_app.add_argument("--port", type=int, default=8301)
    p_app.add_argument("--mode", choices=["real", "demo"], default=None)
    p_app.add_argument("--hud", action="store_true", help="also float the ambient pill HUD")

    p_node = sub.add_parser("node", help="join this PC/Pi to an Orvima server for Remote Desk & Brain control")
    p_node.add_argument("--server", default="ws://127.0.0.1:8301", help="Orvima server URL (ws:// or https://)")
    p_node.add_argument("--id", default="", help="Peer ID shown in Remote Desk (default: hostname)")
    p_node.add_argument("--api-key", default="", help="Optional OrVima orv_... API key")
    p_node.add_argument("--token", default="", help="Optional ORVIMA_TOKEN if bound remotely")

    p_start = sub.add_parser("start", help="launch Orvima API (:8301) and Media/Voice Worker (:8766) together")
    p_start.add_argument("--host", default="127.0.0.1")
    p_start.add_argument("--port", type=int, default=8301)
    p_start.add_argument("--media-port", type=int, default=8766)
    p_start.add_argument("--mode", choices=["real", "demo"], default="real")

    args = parser.parse_args(argv)

    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    mode = resolve_mode(getattr(args, "mode", None))
    if getattr(args, "browser", None):
        _warn_inert_browser_flag(args.browser, mode)
        os.environ["ORVIMA_BROWSER"] = args.browser
    if getattr(args, "attach", None):
        os.environ["ORVIMA_ATTACH"] = args.attach
    if getattr(args, "headless", False):
        os.environ["ORVIMA_HEADLESS"] = "1"

    try:
        if not args.command:
            parser.print_help()
            return 0
        if args.command == "demo":
            return cmd_demo()
        if args.command == "serve":
            return cmd_serve(args.host, args.port, mode)
        if args.command == "mcp":
            return cmd_mcp(
                mode,
                packs=getattr(args, "packs", None),
                watch=getattr(args, "watch", False),
                watch_port=getattr(args, "port", 8301),
            )
        if args.command == "proxy":
            return cmd_proxy(args.proxy_cmd, trace_dir=args.trace_dir, watch=args.watch, watch_port=args.port)
        if args.command == "trace":
            return cmd_trace(args.trace_action, args.trace_file, out=args.out)
        if args.command == "learn":
            return cmd_learn(args.trace_file, name=args.name, out=args.out, triggers=args.triggers)
        if args.command == "run":
            return cmd_run(
                args.goal, mode, args.max_steps, notify=(args.notify or os.environ.get("ORVIMA_VOICE_NOTIFY") == "1"),
                call=args.call,
            )
        if args.command == "crew":
            return cmd_crew(args.goal, plan_only=args.plan, call=args.call)
        if args.command == "media":
            return cmd_media(args.action)
        if args.command == "colab":
            return cmd_colab(args.action, args.project)
        if args.command == "live":
            if not args.goal and not args.voice:
                parser.error("say what to do, or add --voice to speak it")
            return cmd_live(args.goal, voice=args.voice)
        if args.command == "every":
            uses = [name for name, on in (("mail", args.mail), ("browser", args.own_browser)) if on]
            return cmd_every(args.when, args.goal, uses)
        if args.command == "jobs":
            return cmd_jobs(args.action, args.id)
        if args.command == "inbox":
            return cmd_inbox(everything=args.all)
        if args.command == "remember":
            return cmd_memory(args.text)
        if args.command == "forget":
            return cmd_memory(forget=args.id)
        if args.command == "learned":
            return cmd_learned(args.action)
        if args.command == "skills":
            return cmd_skills(args.action, args.name, args.how, args.when)
        if args.command == "keys":
            return cmd_keys(args.action, args.service)
        if args.command == "bench":
            from .bench import main as bench_main

            bench_argv: list[str] = []
            if args.json:
                bench_argv.append("--json")
            if args.shape:
                bench_argv += ["--shape", args.shape]
            if args.out:
                bench_argv += ["--out", args.out]
            return bench_main(bench_argv)
        if args.command == "doctor":
            return cmd_doctor(mode, fix=getattr(args, "fix", False))
        if args.command == "hud":
            return cmd_hud(url=args.url)
        if args.command == "jarvis":
            return cmd_jarvis(host=args.host, port=args.port, mode=mode)
        if args.command == "app":
            return cmd_app(host=args.host, port=args.port, mode=mode, with_hud=getattr(args, "hud", False))
        if args.command == "start":
            import subprocess  # noqa: PLC0415
            from pathlib import Path  # noqa: PLC0415

            media_proc = None
            bhaasm_dir = Path(__file__).resolve().parents[3] / "bhaasm-transformer"
            cuda_py = bhaasm_dir / ".venv-cuda" / "Scripts" / "python.exe"
            if not cuda_py.exists():
                cuda_py = bhaasm_dir / ".venv-cuda" / "bin" / "python"
            if cuda_py.exists():
                os.environ.setdefault("ORVIMA_MEDIA_WORKER_URL", f"http://127.0.0.1:{args.media_port}")
                media_proc = subprocess.Popen(
                    [str(cuda_py), "-m", "bhaasm.media.server", "--host", "127.0.0.1", "--port", str(args.media_port)],
                    cwd=str(bhaasm_dir),
                )
            try:
                return cmd_serve(args.host, args.port, mode)
            finally:
                if media_proc is not None and media_proc.poll() is None:
                    media_proc.terminate()
        if args.command == "node":
            from .remote_desktop import run_remote_node

            return run_remote_node(
                server=args.server,
                peer_id=args.id,
                api_key=args.api_key,
                token=args.token,
            )
        return 2
    except FileNotFoundError as exc:
        print(f"orvima: there is no file {exc.filename}" if exc.filename else f"orvima: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # noqa: BLE001 - friendly CLI errors
        print(f"orvima: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
