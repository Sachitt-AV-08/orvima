"""No-Developer-Mode Android Accessibility Daemon WebSocket Hub.

Instead of ADB / USB Debugging, the Orvima Android Companion APK runs a
persistent foreground AccessibilityService ("AOD-style" daemon) on the phone,
opens an outbound WebSocket to `/ws/android/{device_id}`, streams accessibility
snapshots/screenshots on demand, and executes taps, text input, swipes, and app
launches via Android Accessibility APIs.
"""

from __future__ import annotations

import asyncio
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any


@dataclass
class DaemonClient:
    device_id: str
    model: str = "Android"
    android_version: str = ""
    sdk: int = 0
    screen_width: int = 1080
    screen_height: int = 2400
    connected_at: float = field(default_factory=time.time)
    last_seen: float = field(default_factory=time.time)
    ws: Any = None
    loop: Any = None

    def to_public(self) -> dict[str, Any]:
        return {
            "serial": f"daemon:{self.device_id}",
            "device_id": self.device_id,
            "state": "device",
            "transport": "accessibility_daemon",
            "developer_mode_required": False,
            "model": self.model,
            "android_version": self.android_version,
            "sdk": self.sdk,
            "screen": f"{self.screen_width}x{self.screen_height}",
            "connected_at": self.connected_at,
            "last_seen": self.last_seen,
        }


class AndroidDaemonHub:
    """Thread-safe RPC bridge between synchronous Orvima tools and phone WebSockets."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._clients: dict[str, DaemonClient] = {}
        self._pending: dict[str, tuple[threading.Event, dict[str, Any]]] = {}

    def register(
        self,
        device_id: str,
        *,
        ws: Any,
        loop: Any,
        meta: dict[str, Any] | None = None,
    ) -> DaemonClient:
        info = meta or {}
        client = DaemonClient(
            device_id=device_id,
            model=str(info.get("model") or "Android"),
            android_version=str(info.get("android_version") or ""),
            sdk=int(info.get("sdk") or 0),
            screen_width=int(info.get("screen_width") or 1080),
            screen_height=int(info.get("screen_height") or 2400),
            ws=ws,
            loop=loop,
        )
        with self._lock:
            self._clients[device_id] = client
        return client

    def unregister(self, device_id: str) -> None:
        with self._lock:
            self._clients.pop(device_id, None)

    def update_meta(self, device_id: str, meta: dict[str, Any]) -> None:
        with self._lock:
            client = self._clients.get(device_id)
            if client is None:
                return
            client.last_seen = time.time()
            if meta.get("model"):
                client.model = str(meta["model"])
            if meta.get("android_version"):
                client.android_version = str(meta["android_version"])
            if meta.get("sdk"):
                client.sdk = int(meta["sdk"])
            if meta.get("screen_width"):
                client.screen_width = int(meta["screen_width"])
            if meta.get("screen_height"):
                client.screen_height = int(meta["screen_height"])

    def resolve_response(self, msg: dict[str, Any]) -> bool:
        req_id = str(msg.get("id") or "")
        if not req_id:
            return False
        with self._lock:
            slot = self._pending.pop(req_id, None)
        if slot is None:
            return False
        ev, box = slot
        box.update(msg)
        ev.set()
        return True

    def list_devices(self) -> list[dict[str, Any]]:
        with self._lock:
            return [c.to_public() for c in self._clients.values()]

    def pick_device(self, explicit: str = "") -> str | None:
        raw = (explicit or "").strip()
        with self._lock:
            if raw:
                clean = raw.removeprefix("daemon:")
                if clean in self._clients:
                    return clean
                return None
            if not self._clients:
                return None
            # Prefer most recently active daemon
            latest = max(self._clients.values(), key=lambda c: c.last_seen)
            return latest.device_id

    def call(
        self,
        device_id: str,
        action: str,
        params: dict[str, Any] | None = None,
        *,
        timeout: float = 15.0,
    ) -> dict[str, Any]:
        clean_id = device_id.removeprefix("daemon:")
        with self._lock:
            client = self._clients.get(clean_id)
        if client is None:
            return {"ok": False, "error": f"No active Android daemon for {device_id!r}"}

        req_id = uuid.uuid4().hex[:12]
        ev = threading.Event()
        box: dict[str, Any] = {}
        with self._lock:
            self._pending[req_id] = (ev, box)

        payload = {"id": req_id, "action": action, "params": params or {}}
        try:
            fut = asyncio.run_coroutine_threadsafe(client.ws.send_json(payload), client.loop)
            fut.result(timeout=3.0)
        except Exception as exc:
            with self._lock:
                self._pending.pop(req_id, None)
            return {"ok": False, "error": f"failed sending {action} to daemon: {exc}"}

        if not ev.wait(timeout=timeout):
            with self._lock:
                self._pending.pop(req_id, None)
            return {"ok": False, "error": f"daemon {clean_id} timed out on {action}"}

        with self._lock:
            if clean_id in self._clients:
                self._clients[clean_id].last_seen = time.time()

        result = box.get("result")
        if isinstance(result, dict):
            return result
        if "ok" in box:
            return box
        return {"ok": False, "error": box.get("error", "malformed daemon response")}


HUB = AndroidDaemonHub()
