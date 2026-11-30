"""Unit tests for vision (OpenCV/Pillow) and cdp (PageSocket/CDPPage)."""

from __future__ import annotations

import json
import socket
import threading
from pathlib import Path

import cv2
import numpy as np
import pytest

from orvima import cdp, vision


def test_vision_image_and_video_tools(tmp_path: Path, monkeypatch) -> None:
    img = np.zeros((80, 120, 3), dtype=np.uint8)
    # Give template distinct horizontal+vertical structure for normalized cross-correlation.
    cv2.rectangle(img, (20, 20), (60, 60), (255, 200, 100), -1)
    cv2.rectangle(img, (30, 30), (50, 50), (20, 40, 220), -1)
    img_path = tmp_path / "sample.png"
    cv2.imwrite(str(img_path), img)

    tmpl_path = tmp_path / "tmpl.png"
    cv2.imwrite(str(tmpl_path), img[20:60, 20:60])

    desc = vision.vision_describe(str(img_path))
    assert desc["ok"] is True
    assert desc["width"] == 120 and desc["height"] == 80

    match = vision.vision_match_template(str(img_path), str(tmpl_path), threshold=0.7)
    assert match["ok"] is True
    assert match["matched"] is True

    faces = vision.vision_detect_faces(str(img_path))
    assert isinstance(faces, dict) and "ok" in faces
    if faces["ok"]:
        assert faces["face_count"] == 0

    # Video scene change detection
    vid_path = tmp_path / "scene.mp4"
    writer = cv2.VideoWriter(str(vid_path), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (32, 24))
    for i in range(6):
        val = 0 if i < 3 else 250
        writer.write(np.full((24, 32, 3), val, dtype="uint8"))
    writer.release()

    scenes = vision.vision_video_scene_changes(str(vid_path), threshold=0.2)
    assert scenes["ok"] is True
    assert scenes["scene_cuts_found"] >= 1

    # Exercise full OCR pipeline via pytesseract.image_to_data stub
    monkeypatch.setattr(vision, "_tesseract_available", lambda: True)
    monkeypatch.setattr(vision, "_TESSERACT_CMD", "tesseract")
    monkeypatch.setattr(
        vision.pytesseract,
        "image_to_data",
        lambda *_a, **_kw: {
            "text": ["Order", "Total", "$42"],
            "conf": ["95", "92", "90"],
            "left": [10, 50, 90],
            "top": [10, 10, 10],
            "width": [30, 30, 20],
            "height": [12, 12, 12],
        },
    )
    ocr = vision.vision_ocr(str(img_path))
    assert ocr["ok"] is True and "Order" in ocr["text"]
    reg = vision.vision_ocr_region(str(img_path), 0, 0, 50, 50)
    assert reg["ok"] is True
    found = vision.vision_find_text(str(img_path), "Order")
    assert found["ok"] is True and found["found"] is True
    cmp_res = vision.vision_compare_ocr(str(img_path))
    assert cmp_res["ok"] is True

    import base64

    b64_png = base64.b64encode(img_path.read_bytes()).decode()
    fake_browser = type("B", (), {"screenshot": lambda self: {"png_b64": b64_png}})()
    shot_ocr = vision.vision_ocr_screenshot(fake_browser)
    assert shot_ocr["ok"] is True and "Order" in shot_ocr["text"]

    # Graceful error on missing file
    assert vision.vision_describe(str(tmp_path / "nope.png"))["ok"] is False


def test_cdp_pagesocket_frames_and_cdppage_over_socketpair() -> None:
    with pytest.raises(cdp.CDPError, match="non-loopback"):
        cdp.PageSocket("ws://example.com:9222/devtools/page/1")

    client_sock, server_sock = socket.socketpair()
    ps = cdp.PageSocket("ws://127.0.0.1:9222/devtools/page/1", timeout=3.0)
    ps._sock = client_sock

    def _read_client_frame(sock: socket.socket) -> tuple[int, bytes]:
        def exact(n: int) -> bytes:
            buf = bytearray()
            while len(buf) < n:
                chunk = sock.recv(n - len(buf))
                if not chunk:
                    raise EOFError
                buf.extend(chunk)
            return bytes(buf)

        b1, b2 = exact(2)
        op = b1 & 0x0F
        masked = bool(b2 & 0x80)
        length = b2 & 0x7F
        if length == 126:
            length = int.from_bytes(exact(2), "big")
        elif length == 127:
            length = int.from_bytes(exact(8), "big")
        mask = exact(4) if masked else b""
        data = exact(length)
        if masked:
            data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
        return op, data

    def _server() -> None:
        # Read 2 commands and reply cleanly (with unmasked server frames)
        for _ in range(2):
            op, data = _read_client_frame(server_sock)
            assert op == 0x1
            req = json.loads(data)
            if req["method"] == "Runtime.evaluate":
                resp = {"id": req["id"], "result": {"result": {"type": "number", "value": 42}}}
            else:
                resp = {"id": req["id"], "result": {"url": "https://acme.dev"}}
            payload = json.dumps(resp).encode()
            header = bytes([0x81, len(payload)])
            server_sock.sendall(header + payload)

    t = threading.Thread(target=_server, daemon=True)
    t.start()
    try:
        page = cdp.CDPPage("http://127.0.0.1:9222")
        page._sock = ps
        assert page.eval("21 + 21") == 42
        assert ps.call("Page.getFrameTree")["url"] == "https://acme.dev"
    finally:
        ps.close()
        server_sock.close()
        t.join(timeout=2)


def test_cdp_page_methods_and_target_lookup(monkeypatch) -> None:
    import base64
    import io
    import urllib.request

    targets = [
        {"type": "service_worker", "webSocketDebuggerUrl": "ws://127.0.0.1:9222/sw"},
        {"type": "page", "url": "https://acme.dev", "title": "Acme", "webSocketDebuggerUrl": "ws://127.0.0.1:9222/p1"},
    ]
    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda *_a, **_kw: type(
            "R",
            (),
            {
                "__enter__": lambda self: self,
                "__exit__": lambda self, *a: False,
                "read": lambda self: json.dumps(targets).encode(),
            },
        )(),
    )
    assert len(cdp.list_page_targets("http://127.0.0.1:9222")) == 1
    assert cdp.find_page_socket("http://127.0.0.1:9222", "acme") == "ws://127.0.0.1:9222/p1"
    with pytest.raises(cdp.CDPError, match="no open tab"):
        cdp.find_page_socket("http://127.0.0.1:9222", "missing")

    calls: list[str] = []

    class _FakeSock:
        def call(self, method: str, params: dict | None = None, timeout: float | None = None):
            calls.append(method)
            if method == "Runtime.evaluate":
                expr = (params or {}).get("expression", "")
                if "readyState" in expr:
                    return {"result": {"value": "complete"}}
                if "location.href" in expr:
                    return {"result": {"value": "https://acme.dev"}}
                if "document.title" in expr:
                    return {"result": {"value": "Acme"}}
                if "document.body.innerText" in expr:
                    return {"result": {"value": "Hello"}}
                if "querySelectorAll" in expr:
                    return {"result": {"value": [{"tag": "A", "text": "Go", "href": "/go", "id": "", "class": ""}]}}
                if "activeElement" in expr:
                    return {"result": {"value": "typed"}}
                return {"result": {"value": True}}
            if method == "DOM.getDocument":
                return {"root": {"nodeId": 1}}
            if method == "DOM.querySelector":
                return {"nodeId": 2}
            if method == "Page.captureScreenshot":
                return {"data": base64.b64encode(b"PNG").decode()}
            return {}

        def close(self) -> None:
            pass

    page = cdp.CDPPage("http://127.0.0.1:9222")
    page._sock = _FakeSock()  # type: ignore[assignment]
    assert page.goto("https://acme.dev", timeout=1.0) == "https://acme.dev"
    assert page.title() == "Acme"
    assert page.text() == "Hello"
    assert page.query("a")["text"] == "Go"
    assert page.wait_for("#ok", timeout_s=0.1) is True
    assert page.click("#btn") is True
    assert page.focus("#inp") is True
    page.insert_text("hi")
    page.set_file_input("input[type=file]", ["a.txt"])
    assert page.screenshot(full_page=True) == b"PNG"
    assert isinstance(io.BytesIO(b"PNG").read(), bytes)
    assert "Page.navigate" in calls
    page.close()
