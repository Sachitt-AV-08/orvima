"""Android phone control for Orvima: ADB + accessibility tree + multimodal agent.

Combines deterministic UI semantics extraction (from apkscope's uiautomator +
temporary accessibility service pattern) with Orvima's fail-closed SentinelGate
and multi-provider LLM planner (Gemini, Claude, OpenAI, Bhaasm, Ollama).
"""

from __future__ import annotations

import base64
import os
import re
import shlex
import shutil
import subprocess
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from . import device_approvals
from .android_daemon import HUB as DAEMON_HUB

_BOUNDS_RE = re.compile(r"\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]")
_A11Y_MENU = "com.android.systemui.accessibility.accessibilitymenu"
_LAST_REFS: dict[str, dict[str, dict[str, Any]]] = {}

_KEYCODES = {
    "home": "KEYCODE_HOME",
    "back": "KEYCODE_BACK",
    "recents": "KEYCODE_APP_SWITCH",
    "enter": "KEYCODE_ENTER",
    "tab": "KEYCODE_TAB",
    "space": "KEYCODE_SPACE",
    "delete": "KEYCODE_DEL",
    "backspace": "KEYCODE_DEL",
    "escape": "KEYCODE_ESCAPE",
    "power": "KEYCODE_POWER",
    "volume_up": "KEYCODE_VOLUME_UP",
    "volume_down": "KEYCODE_VOLUME_DOWN",
    "wake": "KEYCODE_WAKEUP",
}

_ANDROID_SYSTEM_PROMPT = (
    "You are the step-planner for Orvima controlling a real Android phone (via Accessibility Daemon or ADB). "
    "Given the user's goal, action history, and current accessibility tree (plus optional screenshot), "
    "return ONLY one JSON object: either "
    '{"tool": "<name>", "args": {...}} for the next action, or '
    '{"done": true, "summary": "..."} once the goal is complete or safely impossible, '
    'with "failed": true added if the goal was not reached. '
    "Tools: android_snapshot, android_tap, android_long_press, android_type, android_scroll, android_swipe, "
    "android_key, android_open_app, android_list_apps, android_device_status, android_notifications, "
    "android_volume, android_clipboard, android_open_settings, android_open_url."
)


class AdbError(RuntimeError):
    """Raised when ADB is missing, no device is attached, or an ADB command fails."""


def find_adb() -> str:
    """Locate adb binary cleanly across env vars, SDK paths, PATH, and Winget."""
    for var in ("ORVIMA_ADB", "APKSCOPE_ADB"):
        explicit = os.environ.get(var, "").strip()
        if explicit and Path(explicit).exists():
            return explicit
    for root_var in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        root = os.environ.get(root_var, "").strip()
        if root:
            for name in ("adb.exe", "adb"):
                cand = Path(root) / "platform-tools" / name
                if cand.exists():
                    return str(cand)
    which = shutil.which("adb")
    if which:
        return which
    if os.name == "nt":
        local_app = Path(os.environ.get("LOCALAPPDATA", ""))
        candidates = [
            local_app / "Microsoft" / "WinGet" / "Links" / "adb.exe",
            local_app / "Android" / "Sdk" / "platform-tools" / "adb.exe",
        ]
        winget_pkgs = local_app / "Microsoft" / "WinGet" / "Packages"
        if winget_pkgs.exists():
            candidates.extend(winget_pkgs.glob("Google.PlatformTools*/*/adb.exe"))
            candidates.extend(winget_pkgs.glob("Google.PlatformTools*/platform-tools/adb.exe"))
        for cand in candidates:
            if cand.exists():
                return str(cand)
    raise AdbError("adb not found. Set ORVIMA_ADB or install Android SDK Platform-Tools.")


def _adb(*args: str, device: str | None = None, check: bool = True, timeout: int = 30) -> str:
    cmd = [find_adb()]
    if device:
        cmd.extend(["-s", device])
    cmd.extend(args)
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise AdbError(f"adb timed out after {timeout}s: {' '.join(args)}") from exc
    if check and proc.returncode != 0:
        raise AdbError((proc.stderr or proc.stdout or f"adb failed ({proc.returncode})").strip())
    return proc.stdout


def _adb_bytes(*args: str, device: str | None = None, timeout: int = 30) -> bytes:
    cmd = [find_adb()]
    if device:
        cmd.extend(["-s", device])
    cmd.extend(args)
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired as exc:
        raise AdbError(f"adb timed out after {timeout}s: {' '.join(args)}") from exc
    if proc.returncode != 0:
        raise AdbError(proc.stderr.decode("utf-8", "replace").strip() or "adb binary call failed")
    return proc.stdout


def _pick_device(device: str | None = None) -> str:
    if device and device.strip():
        return device.strip()
    out = _adb("devices")
    online: list[str] = []
    for line in out.splitlines()[1:]:
        line = line.strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) >= 2 and parts[1] == "device":
            online.append(parts[0])
    if not online:
        raise AdbError("No online Android device found (enable USB/Wireless debugging in Developer Options).")
    return online[0]


def _resolve_backend(device: str = "") -> tuple[str, str]:
    """Return ('daemon', daemon_id) if a no-Dev-Mode daemon matches, else ('adb', serial)."""
    raw = (device or "").strip()
    if raw.startswith("daemon:"):
        did = DAEMON_HUB.pick_device(raw)
        if did:
            return "daemon", did
        raise AdbError(f"Android daemon {raw!r} is not connected.")
    if not raw:
        did = DAEMON_HUB.pick_device()
        if did:
            return "daemon", did
    else:
        did = DAEMON_HUB.pick_device(raw)
        if did:
            return "daemon", did
    return "adb", _pick_device(raw)


def android_devices() -> dict:
    """List connected Android phones across No-Dev-Mode Accessibility Daemons AND ADB."""
    daemon_list = DAEMON_HUB.list_devices()
    adb_list: list[dict[str, Any]] = []
    adb_bin = ""
    adb_err = ""
    try:
        adb_bin = find_adb()
        out = _adb("devices", "-l")
        for line in out.splitlines()[1:]:
            line = line.strip()
            if not line:
                continue
            parts = line.split()
            if len(parts) < 2:
                continue
            serial, state = parts[0], parts[1]
            meta = {}
            for tok in parts[2:]:
                if ":" in tok:
                    k, v = tok.split(":", 1)
                    meta[k] = v
            adb_list.append({
                "serial": serial,
                "state": state,
                "transport": "adb",
                "developer_mode_required": True,
                "model": meta.get("model", ""),
                "device": meta.get("device", ""),
            })
    except Exception as exc:
        adb_err = str(exc)

    combined = [*daemon_list, *adb_list]
    return {
        "ok": bool(daemon_list or adb_bin),
        "adb": adb_bin or None,
        "adb_error": adb_err or None,
        "daemons_online": len(daemon_list),
        "devices": combined,
    }


def android_connect(host: str) -> dict:
    """Connect to an Android phone over wireless ADB (`ip:port`)."""
    target = host.strip()
    if not target:
        return {"ok": False, "error": "host (ip:port) is required"}
    try:
        out = _adb("connect", target, timeout=15)
        ok = "connected" in out.lower() or "already connected" in out.lower()
        return {"ok": ok, "host": target, "message": out.strip()}
    except Exception as exc:
        return {"ok": False, "host": target, "error": str(exc)}


def _enable_temp_a11y(serial: str) -> tuple[str | None, str | None]:
    prev_enabled = _adb(
        "shell", "settings", "get", "secure", "accessibility_enabled", device=serial, check=False
    ).strip()
    prev_services = _adb(
        "shell", "settings", "get", "secure", "enabled_accessibility_services", device=serial, check=False
    ).strip()
    services = [s for s in prev_services.split(":") if s and s != "null"]
    changed = False
    if _A11Y_MENU not in services:
        services.append(_A11Y_MENU)
        _adb(
            "shell", "settings", "put", "secure", "enabled_accessibility_services",
            ":".join(services), device=serial, check=False,
        )
        _adb("shell", "settings", "put", "secure", "accessibility_enabled", "1", device=serial, check=False)
        changed = True
        time.sleep(0.35)
    return (prev_enabled, prev_services) if changed else (None, None)


def _restore_a11y(serial: str, state: tuple[str | None, str | None]) -> None:
    prev_enabled, prev_services = state
    if prev_enabled is None and prev_services is None:
        return
    try:
        if prev_services in (None, "", "null"):
            _adb("shell", "settings", "delete", "secure", "enabled_accessibility_services", device=serial, check=False)
        else:
            _adb(
                "shell", "settings", "put", "secure", "enabled_accessibility_services",
                prev_services, device=serial, check=False,
            )
        if prev_enabled in ("0", "1"):
            _adb(
                "shell", "settings", "put", "secure", "accessibility_enabled",
                prev_enabled, device=serial, check=False,
            )
    except Exception:
        pass


def parse_ui_xml(xml_text: str, *, tappable: bool = False) -> list[dict[str, Any]]:
    """Parse uiautomator XML into indexed interactive/readable refs (`a1`, `a2`, ...)."""
    root = ET.fromstring(xml_text)
    items: list[dict[str, Any]] = []
    idx = 0
    for elem in root.iter("node"):
        cls = elem.get("class", "")
        short_cls = cls.rsplit(".", 1)[-1] or "node"
        text = (elem.get("text") or "").strip()
        desc = (elem.get("content-desc") or "").strip()
        res_id = (elem.get("resource-id") or "").rsplit("/", 1)[-1]
        clickable = elem.get("clickable") == "true"
        focusable = elem.get("focusable") == "true"
        enabled = elem.get("enabled") != "false"
        editable = "EditText" in short_cls
        label = " / ".join(p.strip() for p in (text or desc).splitlines() if p.strip())
        m = _BOUNDS_RE.match(elem.get("bounds", ""))
        bounds = tuple(map(int, m.groups())) if m else (0, 0, 0, 0)
        x1, y1, x2, y2 = bounds
        if (x2 - x1) <= 0 or (y2 - y1) <= 0:
            continue
        if tappable and not (clickable or editable):
            continue
        if not (label or clickable or editable or res_id):
            continue
        idx += 1
        flags = "".join([
            "C" if clickable else "-",
            "F" if focusable else "-",
            "E" if enabled else "x",
            "I" if editable else "-",
        ])
        items.append({
            "ref": f"a{idx}",
            "role": short_cls,
            "label": label or res_id or f"<{short_cls}>",
            "named": bool(label),
            "resource_id": res_id,
            "flags": flags,
            "clickable": clickable,
            "editable": editable,
            "bounds": list(bounds),
            "center": [(x1 + x2) // 2, (y1 + y2) // 2],
        })
    return items


def android_snapshot(device: str = "", tappable: bool = False) -> dict:
    """Capture the active Android screen accessibility hierarchy (Daemon or ADB)."""
    try:
        kind, target_id = _resolve_backend(device)
        if kind == "daemon":
            res = DAEMON_HUB.call(target_id, "snapshot", {"tappable": tappable})
            if not res.get("ok"):
                return res
            elements = res.get("elements") or []
            ref_key = f"daemon:{target_id}"
            _LAST_REFS[ref_key] = {
                str(it["ref"]): it for it in elements if isinstance(it, dict) and "ref" in it
            }
            compact = [
                f"{it['ref']} [{it.get('flags', '----')}] {it.get('role', 'node')} "
                f"'{str(it.get('label', ''))[:60]}' @({it['center'][0]},{it['center'][1]})"
                for it in elements
                if isinstance(it, dict) and "center" in it
            ]
            return {
                "ok": True,
                "device": ref_key,
                "transport": "accessibility_daemon",
                "window": res.get("window", ""),
                "count": len(elements),
                "elements": elements,
                "items": compact,
                "screen_text": "\n".join(compact[:40]),
            }

        serial = target_id
        a11y_state = _enable_temp_a11y(serial)
        try:
            dump_out = _adb("shell", "uiautomator", "dump", "/sdcard/orvima_ui.xml", device=serial)
            if "error" in dump_out.lower() and "dumped" not in dump_out.lower():
                raise AdbError(dump_out.strip())
            xml_text = _adb("shell", "cat", "/sdcard/orvima_ui.xml", device=serial)
        finally:
            _restore_a11y(serial, a11y_state)

        focus_win = _adb("shell", "dumpsys", "window", device=serial, check=False)
        win_match = re.search(r"mCurrentFocus=Window\{[^\s]+\s+\S+\s+([^\}\s]+)", focus_win)
        window_name = win_match.group(1) if win_match else ""

        parsed = parse_ui_xml(xml_text, tappable=tappable)
        _LAST_REFS[serial] = {item["ref"]: item for item in parsed}
        compact_items = [
            f"{it['ref']} [{it['flags']}] {it['role']} '{it['label'][:60]}' @({it['center'][0]},{it['center'][1]})"
            for it in parsed
        ]
        return {
            "ok": True,
            "device": serial,
            "window": window_name,
            "count": len(parsed),
            "elements": parsed,
            "items": compact_items,
            "screen_text": "\n".join(compact_items[:40]),
        }
    except Exception as exc:
        return {"ok": False, "device": device, "error": str(exc)}


def android_screenshot(device: str = "", return_b64: bool = False) -> dict:
    """Capture current Android screen PNG bytes (via Accessibility Daemon or ADB)."""
    try:
        kind, target_id = _resolve_backend(device)
        if kind == "daemon":
            res = DAEMON_HUB.call(target_id, "screenshot", {}, timeout=20.0)
            if not res.get("ok"):
                return res
            b64 = str(res.get("screenshot_b64") or "")
            if not b64:
                return {"ok": False, "device": f"daemon:{target_id}", "error": "daemon returned empty screenshot"}
            raw_bytes = base64.b64decode(b64)
            out: dict[str, Any] = {
                "ok": True,
                "device": f"daemon:{target_id}",
                "transport": "accessibility_daemon",
                "bytes": len(raw_bytes),
            }
            if return_b64:
                out["screenshot_b64"] = b64
            else:
                out["png_bytes"] = raw_bytes
            return out

        serial = target_id
        png = _adb_bytes("exec-out", "screencap", "-p", device=serial, timeout=20)
        if not png.startswith(b"\x89PNG"):
            return {"ok": False, "device": serial, "error": "screencap did not return PNG bytes"}
        out: dict[str, Any] = {"ok": True, "device": serial, "bytes": len(png)}
        if return_b64:
            out["screenshot_b64"] = base64.b64encode(png).decode("ascii")
        else:
            out["png_bytes"] = png
        return out
    except Exception as exc:
        return {"ok": False, "device": device, "error": str(exc)}


def _resolve_target(serial: str, target: str, first: bool = False) -> dict[str, Any]:
    ref_map = _LAST_REFS.get(serial) or {}
    t = target.strip()
    if t in ref_map:
        return ref_map[t]
    snap = android_snapshot(serial)
    if not snap.get("ok"):
        raise AdbError(snap.get("error", "snapshot failed"))
    ref_map = _LAST_REFS.get(serial) or {}
    if t in ref_map:
        return ref_map[t]
    low = t.lower()
    hits = [item for item in ref_map.values() if low in item["label"].lower() or low == item["resource_id"].lower()]
    if not hits:
        raise AdbError(f"No element matching {target!r} on {serial}")
    if len(hits) > 1 and not first:
        exact = [h for h in hits if h["label"].strip().lower() == low or h["resource_id"].lower() == low]
        if len(exact) == 1:
            return exact[0]
        clickable_hits = [h for h in hits if h.get("clickable") or h.get("editable")]
        if len(clickable_hits) == 1:
            return clickable_hits[0]
        named = [h for h in hits if h.get("named", True)]
        if len(named) == 1:
            return named[0]
        names = ", ".join(f"{h['ref']}:{h['label'][:30]}" for h in hits[:5])
        raise AdbError(f"Ambiguous target {target!r} ({len(hits)} hits: {names}); pass ref id or first=True")
    return min(hits, key=lambda h: _tap_order(h, low))


def _named_in_full(node: dict[str, Any], target: str) -> None:
    """Whoever says yes sees the name that was asked for, so part of a name must not press a button that commits.

    A ref needs no check here: its label is looked up before anyone is asked, or the ref itself is held.
    """
    from .sentinel_gate import _label_commits  # noqa: PLC0415

    label, said = " ".join(str(node.get("label") or "").split()), " ".join(target.split())
    if said != node.get("ref") and said.lower() != label.lower() and _label_commits(label) and not _label_commits(said):
        raise AdbError(f"{said!r} would press {label!r}. Ask for it by that full name.")


def _tap_order(item: dict[str, Any], wanted: str) -> tuple[bool, bool, bool, int]:
    """Best first: says exactly that, says it on screen, can be pressed, smallest.

    Layout boxes carry names such as `search_view` that nobody sees. The first
    one can cover the whole screen, and tapping its middle opened whatever
    happened to be there.
    """
    x1, y1, x2, y2 = item.get("bounds") or (0, 0, 0, 0)
    return (
        item["label"].strip().lower() != wanted or not item.get("named", True),
        not item.get("named", True),
        not (item.get("clickable") or item.get("editable")),
        (x2 - x1) * (y2 - y1),
    )


def android_tap(target: str, device: str = "", first: bool = False, settle_s: float = 0.8) -> dict:
    """Tap an Android UI element by ref (`a4`) or label substring."""
    return _tap(target, device, first, settle_s)


def _tap(target: str, device: str, first: bool, settle_s: float, for_text: bool = False) -> dict:
    from .sentinel_gate import _label_commits  # noqa: PLC0415

    try:
        kind, target_id = _resolve_backend(device)
        ref_key = f"daemon:{target_id}" if kind == "daemon" else target_id
        node = _resolve_target(ref_key, target, first=first)
        if not for_text:
            _named_in_full(node, target)
        elif not node.get("editable") and _label_commits(node["label"]):
            raise AdbError(f"{node['label']!r} is a button, not a text box. Press it with android_tap.")
        x, y = node["center"]
        if kind == "daemon":
            res = DAEMON_HUB.call(target_id, "tap_xy", {"x": x, "y": y})
            if not res.get("ok"):
                return res
        else:
            _adb("shell", "input", "tap", str(x), str(y), device=target_id)
        if settle_s > 0:
            time.sleep(settle_s)
        return {"ok": True, "device": ref_key, "ref": node["ref"], "label": node["label"], "x": x, "y": y}
    except Exception as exc:
        return {"ok": False, "device": device, "error": str(exc)}


def android_tap_xy(x: int, y: int, device: str = "", settle_s: float = 0.6) -> dict:
    """Tap exact pixel coordinates on an Android screen."""
    try:
        kind, target_id = _resolve_backend(device)
        if kind == "daemon":
            res = DAEMON_HUB.call(target_id, "tap_xy", {"x": int(x), "y": int(y)})
            if not res.get("ok"):
                return res
            out_dev = f"daemon:{target_id}"
        else:
            _adb("shell", "input", "tap", str(int(x)), str(int(y)), device=target_id)
            out_dev = target_id
        if settle_s > 0:
            time.sleep(settle_s)
        return {"ok": True, "device": out_dev, "x": int(x), "y": int(y)}
    except Exception as exc:
        return {"ok": False, "device": device, "error": str(exc)}


def android_type(text: str, target: str = "", submit: bool = False, device: str = "") -> dict:
    """Type text on Android (optionally tapping `target` ref/label first, and pressing Enter)."""
    try:
        kind, target_id = _resolve_backend(device)
        if target.strip():
            where = f"daemon:{target_id}" if kind == "daemon" else target_id
            tapped = _tap(target, where, first=True, settle_s=0.3, for_text=True)
            if not tapped.get("ok"):
                return tapped
        if kind == "daemon":
            return DAEMON_HUB.call(target_id, "type", {"text": text, "target": target, "submit": submit})
        escaped = shlex.quote(text.replace(" ", "%s"))
        _adb("shell", "input", "text", escaped, device=target_id)
        if submit:
            _adb("shell", "input", "keyevent", "KEYCODE_ENTER", device=target_id)
        out: dict[str, Any] = {"ok": True, "device": target_id, "typed_len": len(text), "submitted": submit}
        if submit:
            return out
        # `input text` succeeds even with no text box in focus, so look.
        after = android_snapshot(target_id)
        if not after.get("ok"):
            # Typing again would double words that are there.
            out.update(verified=False, note="sent, but the screen could not be read to check; look before typing again")
            return out
        # An empty box has only its id for a label, which can contain the words.
        boxes = [e for e in after.get("elements") or [] if e.get("editable") and e.get("named", True)]
        landed = any(text.strip().lower() in e["label"].lower() for e in boxes)
        hidden = any(set(e["label"].strip()) <= {"\u2022", "*"} for e in boxes)
        out["verified"] = landed or hidden
        if not out["verified"]:
            out.update(ok=False, error="the words did not land in a text box; tap one first, or pass target")
        return out
    except Exception as exc:
        return {"ok": False, "device": device, "error": str(exc)}


def android_swipe(x1: int, y1: int, x2: int, y2: int, duration_ms: int = 300, device: str = "") -> dict:
    """Swipe between two pixel coordinates."""
    try:
        kind, target_id = _resolve_backend(device)
        if kind == "daemon":
            return DAEMON_HUB.call(
                target_id,
                "swipe",
                {"x1": int(x1), "y1": int(y1), "x2": int(x2), "y2": int(y2), "duration_ms": int(duration_ms)},
            )
        _adb(
            "shell", "input", "swipe",
            str(int(x1)), str(int(y1)), str(int(x2)), str(int(y2)), str(int(duration_ms)),
            device=target_id,
        )
        return {"ok": True, "device": target_id, "from": [x1, y1], "to": [x2, y2]}
    except Exception as exc:
        return {"ok": False, "device": device, "error": str(exc)}


def android_scroll(direction: str = "down", device: str = "") -> dict:
    """Scroll the Android screen (`down`, `up`, `left`, `right`)."""
    try:
        kind, target_id = _resolve_backend(device)
        if kind == "daemon":
            w, h = 1080, 2400
            for item in DAEMON_HUB.list_devices():
                if item.get("device_id") == target_id and "x" in str(item.get("screen", "")):
                    sw, sh = str(item["screen"]).split("x", 1)
                    w, h = int(sw), int(sh)
                    break
            dev_arg = f"daemon:{target_id}"
        else:
            size_out = _adb("shell", "wm", "size", device=target_id, check=False)
            m = re.search(r"(\d+)x(\d+)", size_out)
            w, h = (int(m.group(1)), int(m.group(2))) if m else (1080, 2400)
            dev_arg = target_id
        d = direction.strip().lower()
        coords = {
            "down": (w // 2, int(h * 0.72), w // 2, int(h * 0.28)),
            "up": (w // 2, int(h * 0.28), w // 2, int(h * 0.72)),
            "left": (int(w * 0.8), h // 2, int(w * 0.2), h // 2),
            "right": (int(w * 0.2), h // 2, int(w * 0.8), h // 2),
        }.get(d)
        if not coords:
            return {"ok": False, "error": f"unknown scroll direction {direction!r}"}
        return android_swipe(*coords, duration_ms=320, device=dev_arg)
    except Exception as exc:
        return {"ok": False, "device": device, "error": str(exc)}


def android_key(key: str, device: str = "") -> dict:
    """Send a hardware/navigation key (`back`, `home`, `recents`, `enter`, `power`, etc.)."""
    try:
        kind, target_id = _resolve_backend(device)
        if kind == "daemon":
            return DAEMON_HUB.call(target_id, "key", {"key": key.strip().lower()})
        raw = key.strip().lower()
        code = _KEYCODES.get(raw) or (key.upper() if key.upper().startswith("KEYCODE_") else f"KEYCODE_{key.upper()}")
        _adb("shell", "input", "keyevent", shlex.quote(code), device=target_id)
        return {"ok": True, "device": target_id, "key": code}
    except Exception as exc:
        return {"ok": False, "device": device, "error": str(exc)}


def android_list_apps(query: str = "", device: str = "") -> dict:
    """List installed packages on the phone (Daemon or ADB)."""
    try:
        kind, target_id = _resolve_backend(device)
        if kind == "daemon":
            return DAEMON_HUB.call(target_id, "list_apps", {"query": query})
        out = _adb("shell", "pm", "list", "packages", "-3", device=target_id)
        pkgs = [ln.removeprefix("package:").strip() for ln in out.splitlines() if ln.strip()]
        q = query.strip().lower()
        if q:
            pkgs = [p for p in pkgs if q in p.lower()]
        return {"ok": True, "device": target_id, "packages": sorted(pkgs)[:80]}
    except Exception as exc:
        return {"ok": False, "device": device, "error": str(exc)}


def android_open_app(package_or_name: str, device: str = "") -> dict:
    """Launch an Android app by exact package ID or substring match."""
    try:
        kind, target_id = _resolve_backend(device)
        if kind == "daemon":
            return DAEMON_HUB.call(target_id, "open_app", {"package_or_name": package_or_name.strip()})
        target = package_or_name.strip()
        if "." not in target:
            all_out = _adb("shell", "pm", "list", "packages", device=target_id)
            pkgs = [ln.removeprefix("package:").strip() for ln in all_out.splitlines() if ln.strip()]
            low = target.lower()
            matches = [p for p in pkgs if low in p.lower()]
            if not matches:
                return {"ok": False, "device": target_id, "error": f"No package matched {target!r}"}
            target = sorted(matches, key=lambda p: (not p.endswith("." + low), len(p)))[0]
        # The phone's shell reads what follows "shell" again, so a name with ";" in it was a command.
        safe = shlex.quote(target)
        _adb("shell", "monkey", "-p", safe, "-c", "android.intent.category.LAUNCHER", "1", device=target_id)
        time.sleep(1.0)
        return {"ok": True, "device": target_id, "package": target}
    except Exception as exc:
        return {"ok": False, "device": device, "error": str(exc)}


def android_long_press(target: str, device: str = "", first: bool = False, settle_s: float = 0.6) -> dict:
    """Long-press an Android UI element by ref (`a4`) or label substring."""
    try:
        kind, target_id = _resolve_backend(device)
        ref_key = f"daemon:{target_id}" if kind == "daemon" else target_id
        node = _resolve_target(ref_key, target, first=first)
        _named_in_full(node, target)
        x, y = node["center"]
        if kind == "daemon":
            res = DAEMON_HUB.call(target_id, "long_press", {"x": x, "y": y})
            if not res.get("ok"):
                return res
        else:
            _adb("shell", "input", "swipe", str(x), str(y), str(x), str(y), "650", device=target_id)
        if settle_s > 0:
            time.sleep(settle_s)
        return {"ok": True, "device": ref_key, "ref": node["ref"], "label": node["label"], "x": x, "y": y}
    except Exception as exc:
        return {"ok": False, "device": device, "error": str(exc)}


def android_device_status(device: str = "") -> dict:
    """Read battery, Wi-Fi, screen power, media volume, and foreground app on Android."""
    try:
        kind, target_id = _resolve_backend(device)
        if kind == "daemon":
            return DAEMON_HUB.call(target_id, "device_status", {})
        bat = _adb("shell", "dumpsys", "battery", device=target_id, check=False)
        lvl_m = re.search(r"level:\s*(\d+)", bat)

        def ask(*cmd: str) -> str:
            return _adb("shell", *cmd, device=target_id, check=False)

        power = re.search(r"mWakefulness=(\w+)", ask("dumpsys", "power"))
        sound = re.search(r"volume is (\d+) in range \[\d+\.\.(\d+)\]", ask(
            "cmd", "media_session", "volume", "--stream", "3", "--get"))
        front = re.search(r"mCurrentFocus=Window\{\S+ \S+ ([^\}\s/]+)", ask("dumpsys", "window"))
        return {
            "ok": True,
            "device": target_id,
            "battery_pct": int(lvl_m.group(1)) if lvl_m else -1,
            "charging": bool(re.search(r"(AC|USB|Wireless) powered: true", bat)),
            "wifi": ask("settings", "get", "global", "wifi_on").strip() in ("1", "2"),
            "screen_on": bool(power and power.group(1) == "Awake"),
            "media_volume_pct": round(100 * int(sound.group(1)) / int(sound.group(2))) if sound else -1,
            "foreground_app": front.group(1) if front else "",
            "transport": "adb",
        }
    except Exception as exc:
        return {"ok": False, "device": device, "error": str(exc)}


def parse_notifications(dump: str) -> list[dict[str, str]]:
    """App, title and text of each notification in `dumpsys notification` output."""
    found: list[dict[str, str]] = []
    for part in re.split(r"(?m)^\s*NotificationRecord\(", dump)[1:]:
        app = re.search(r"pkg=(\S+)", part)
        # The words can run over several lines: they end where the next entry begins.
        title, text = (
            re.search(rf"(?ms)^\s*android\.{key}=\w+ \((.*?)\)\s*$(?=\s*(?:[\w.]+=|}}|\Z))", part)
            for key in ("title", "(?:bigText|text)")
        )
        if title or text:
            item = {"app": app.group(1) if app else "", "title": title.group(1) if title else "",
                    "text": text.group(1) if text else ""}
            item = {k: re.sub(r"[\u200e\u200f\u202a-\u202e]", "", v).strip() for k, v in item.items()}
            if item not in found:
                found.append(item)
    return found


def android_notifications(device: str = "") -> dict:
    """Read active phone notifications via the Android Notification Reader service."""
    try:
        kind, target_id = _resolve_backend(device)
        if kind == "daemon":
            return DAEMON_HUB.call(target_id, "get_notifications", {})
        out = _adb("shell", "dumpsys", "notification", "--noredact", device=target_id, check=False)
        found = parse_notifications(out)
        return {"ok": True, "device": target_id, "count": len(found), "notifications": found[:40]}
    except Exception as exc:
        return {"ok": False, "device": device, "error": str(exc)}


def android_volume(stream: str = "media", percent: int = 50, device: str = "") -> dict:
    """Set Android audio volume (`media`, `ring`, `alarm`, `call`) to 0-100%."""
    try:
        kind, target_id = _resolve_backend(device)
        if kind == "daemon":
            return DAEMON_HUB.call(target_id, "set_volume", {"stream": stream, "percent": int(percent)})
        stream_map = {"media": 3, "music": 3, "ring": 2, "alarm": 4, "call": 0, "voice": 0, "notification": 5}
        stream_id = stream_map.get((stream or "media").strip().lower(), 3)
        max_idx = 15 if stream_id == 3 else 7
        idx = int(max(0, min(max_idx, round((int(percent) / 100.0) * max_idx))))
        _adb("shell", "cmd", "media_session", "volume", "--stream", str(stream_id), "--set", str(idx), device=target_id)
        return {"ok": True, "device": target_id, "stream": stream, "percent": int(percent)}
    except Exception as exc:
        return {"ok": False, "device": device, "error": str(exc)}


def android_clipboard(text: str = "", device: str = "") -> dict:
    """Read Android clipboard when `text` is empty, or write `text` to clipboard."""
    try:
        kind, target_id = _resolve_backend(device)
        if kind != "daemon":
            return {"ok": False, "device": target_id, "error": (
                "Android only lets an app on the phone use the clipboard. Install the Orvima phone app, "
                "or use android_type to put text in a box."
            )}
        if text:
            return DAEMON_HUB.call(target_id, "set_clipboard", {"text": text})
        return DAEMON_HUB.call(target_id, "get_clipboard", {})
    except Exception as exc:
        return {"ok": False, "device": device, "error": str(exc)}


def android_open_settings(panel: str = "main", device: str = "") -> dict:
    """Open an Android Settings panel (`wifi`, `bluetooth`, `display`, `sound`, `battery`, `apps`)."""
    try:
        kind, target_id = _resolve_backend(device)
        if kind == "daemon":
            return DAEMON_HUB.call(target_id, "open_settings", {"panel": panel})
        panel_map = {
            "wifi": "android.settings.WIFI_SETTINGS",
            "bluetooth": "android.settings.BLUETOOTH_SETTINGS",
            "display": "android.settings.DISPLAY_SETTINGS",
            "sound": "android.settings.SOUND_SETTINGS",
            "battery": "android.intent.action.POWER_USAGE_SUMMARY",
            "apps": "android.settings.APPLICATION_SETTINGS",
        }
        action = panel_map.get((panel or "main").strip().lower(), "android.settings.SETTINGS")
        _adb("shell", "am", "start", "-a", action, device=target_id)
        return {"ok": True, "device": target_id, "panel": panel, "action": action}
    except Exception as exc:
        return {"ok": False, "device": device, "error": str(exc)}


def android_open_url(url: str, device: str = "") -> dict:
    """Open a web URL or deep link on the Android device."""
    try:
        kind, target_id = _resolve_backend(device)
        if kind == "daemon":
            return DAEMON_HUB.call(target_id, "open_url", {"url": url})
        _adb("shell", "am", "start", "-a", "android.intent.action.VIEW", "-d", shlex.quote(url), device=target_id)
        return {"ok": True, "device": target_id, "url": url}
    except Exception as exc:
        return {"ok": False, "device": device, "error": str(exc)}


def _screenshot_file(device: str = "", return_b64: bool = False) -> dict:
    """Capture the phone's screen. Saves a PNG and returns its path, or the image itself as base64."""
    shot = android_screenshot(device, return_b64)
    png = shot.pop("png_bytes", None)
    if png:
        folder = Path.home() / ".orvima" / "media"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"phone_{time.strftime('%Y%m%d_%H%M%S')}.png"
        path.write_bytes(png)
        shot["path"] = str(path)
    return shot


# An MCP answer is JSON, which cannot carry raw picture bytes.
_screenshot_file.__name__ = "android_screenshot"

ANDROID_TOOLS = (
    android_devices,
    android_connect,
    android_snapshot,
    _screenshot_file,
    android_tap,
    android_long_press,
    android_tap_xy,
    android_type,
    android_swipe,
    android_scroll,
    android_key,
    android_list_apps,
    android_open_app,
    android_device_status,
    android_notifications,
    android_volume,
    android_clipboard,
    android_open_settings,
    android_open_url,
)

ANDROID_TOOL_NAMES = frozenset(fn.__name__ for fn in ANDROID_TOOLS)


def call_android_tool(name: str, args: dict[str, Any], *, device: str = "") -> dict:
    import inspect  # noqa: PLC0415

    fn = next((f for f in ANDROID_TOOLS if f.__name__ == name), None)
    if fn is None:
        return {"ok": False, "error": f"unknown android tool {name!r}"}
    sig = inspect.signature(fn)
    clean_args = {k: v for k, v in (args or {}).items() if k in sig.parameters}
    if device and "device" in sig.parameters and "device" not in clean_args:
        clean_args["device"] = device
    try:
        return fn(**clean_args)
    except Exception as exc:
        return {"ok": False, "error": f"{name} failed: {exc}"}


def run_android_goal(
    goal: str,
    *,
    device: str = "",
    api_key: str = "",
    provider: str = "auto",
    model: str = "",
    base_url: str = "",
    include_vision: bool = False,
    max_steps: int = 12,
    gate: Any = None,
    planner: Any = None,
    _state: dict[str, Any] | None = None,
) -> dict:
    """Drive an Android phone towards `goal` using any Gemini, Claude, OpenAI, or Bhaasm key."""
    if planner is None:
        from .instant_grammar import match_instant_android_command  # noqa: PLC0415

        matched = match_instant_android_command(goal, device=device)
        if matched is not None:
            tool_name, args = matched
            if gate is not None:
                # The user dictated this exact action, so only destructive ones are held.
                verdict = gate.check(tool_name, args, plan=goal, user_requested=True)
                if not getattr(verdict, "allowed", True):
                    held = device_approvals.hold(
                        tool_name, args, verdict, lambda: run_android_goal(goal, device=device, gate=None)
                    )
                    return {**held, "device": device, "steps": 0, "history": []}
            res = call_android_tool(tool_name, args, device=device)
            return {
                "ok": bool(res.get("ok", True)),
                "instant": True,
                "device": res.get("device", device),
                "steps": 1,
                "summary": res.get("error") or (
                    f"Opened {args['url']}." if tool_name == "android_open_url" else f"Executed {tool_name} instantly."
                ),
                "history": [{"step": 1, "tool": tool_name, "args": args, "result": res}],
            }

    from .planner import make_planner  # noqa: PLC0415

    active_planner = planner or make_planner(
        "real",
        api_key=api_key,
        provider=provider,
        model=model,
        base_url=base_url,
        allowed_tools=ANDROID_TOOL_NAMES,
        system_prompt=_ANDROID_SYSTEM_PROMPT,
    )
    serial = device or ""
    # `_state` carries a run that stopped for approval; its held step is approved.
    approved = _state["decision"] if _state else None
    history: list[dict[str, Any]] = _state["history"] if _state else []
    steps_log: list[dict[str, Any]] = _state["steps_log"] if _state else []
    first_step = _state["step"] if _state else 1

    # Prime step 0 with initial screen snapshot so the planner never flies blind.
    # A resumed run keeps the refs the human was asked about, so it skips this.
    initial = {"ok": True, "device": serial} if _state else android_snapshot(device=serial)
    if not _state:
        history.append({"kind": "tool", "tool": "android_snapshot", "args": {"device": serial}, "result": initial})
    if not initial.get("ok") and not planner:
        return {"ok": False, "error": initial.get("error", "android snapshot failed"), "steps": steps_log}
    serial = str(initial.get("device") or serial)

    for step in range(first_step, max_steps + 1):
        img_b64 = None
        if include_vision and serial:
            sc = android_screenshot(device=serial, return_b64=True)
            if sc.get("ok"):
                img_b64 = sc.get("screenshot_b64")

        try:
            try:
                decision = approved or active_planner.decide(goal, history, image_b64=img_b64)
            except TypeError:
                decision = active_planner.decide(goal, history)
        except Exception as exc:
            return {
                "ok": False,
                "device": serial,
                "error": f"planner failed: {exc}",
                "steps": step - 1,
                "history": steps_log,
            }

        if decision.get("done"):
            return {
                "ok": not decision.get("failed"),
                "device": serial,
                "steps": step - 1,
                "summary": decision.get("summary", "done"),
                "history": steps_log,
            }

        tool_name = str(decision.get("tool", ""))
        args = dict(decision.get("args") or {})

        if approved is not None:
            approved = None
        elif gate is not None:
            gate_args = dict(args)
            labelled = ("android_tap", "android_long_press", "android_type")
            if tool_name in labelled and gate_args.get("target") and serial:
                node_map = _LAST_REFS.get(serial) or {}
                node = node_map.get(str(gate_args["target"]))
                if node and node.get("label"):
                    gate_args["target_label"] = node["label"]
            verdict = gate.check(tool_name, gate_args, plan=goal, user_requested=False)
            if not getattr(verdict, "allowed", True):
                state = {"decision": decision, "history": history, "steps_log": steps_log, "step": step}
                held = device_approvals.hold(
                    tool_name,
                    args,
                    verdict,
                    lambda state=state: run_android_goal(
                        goal,
                        device=serial,
                        include_vision=include_vision,
                        max_steps=max_steps,
                        gate=gate,
                        planner=active_planner,
                        _state=state,
                    ),
                )
                return {**held, "device": serial, "steps": step - 1, "history": steps_log}

        res = call_android_tool(tool_name, args, device=serial)
        entry = {"step": step, "tool": tool_name, "args": args, "result": res}
        steps_log.append(entry)
        history.append({"kind": "tool", "tool": tool_name, "args": args, "result": res})
        if tool_name != "android_snapshot" and serial:
            refreshed = android_snapshot(device=serial)
            if refreshed.get("ok"):
                history.append({
                    "kind": "tool",
                    "tool": "android_snapshot",
                    "args": {"device": serial},
                    "result": refreshed,
                })

    return {
        "ok": False,
        "device": serial,
        "steps": max_steps,
        "error": f"Did not complete within {max_steps} steps.",
        "history": steps_log,
    }
