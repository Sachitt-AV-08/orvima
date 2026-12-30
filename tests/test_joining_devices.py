"""A phone or a PC that joins, drops and joins again, and somebody else using its name."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from orvima import api, users
from orvima.android_daemon import HUB
from orvima.remote_desktop import REMOTE_HUB

MINE, GUEST = {"X-API-Key": "made-up-token"}, {"X-API-Key": "orv_guest"}


@pytest.mark.parametrize("path, there", [
    ("/ws/remote/my-pc", lambda: REMOTE_HUB.has_peer("my-pc")),
    ("/ws/android/my-phone", lambda: HUB.pick_device("my-phone") is not None),
])
def test_a_device_that_came_back_stays_and_nobody_takes_its_name(path, there, monkeypatch):
    monkeypatch.setenv("ORVIMA_API_TOKEN", "made-up-token")
    monkeypatch.setattr(users, "verify_and_meter_api_key", lambda key, **_kw: key == "orv_guest")
    client = TestClient(api.create_app())
    old = client.websocket_connect(path, headers=MINE)
    with old as first:
        first.receive_json()
        with client.websocket_connect(path, headers=MINE) as second:
            second.receive_json()
            old.close()  # the old line is only now noticed to be dead
            first_gone = client.get("/api/health")
            assert first_gone.status_code == 200 and there()
            with pytest.raises(WebSocketDisconnect), client.websocket_connect(path, headers=GUEST) as other:
                other.receive_json()
            second.send_json({"type": "hello"})
            assert second.receive_json()["type"] == "ack"
    with client.websocket_connect("/ws/remote/guest-pc", headers=GUEST) as guest:
        assert guest.receive_json()["type"] == "welcome"


def test_the_owners_phone_is_used_before_a_guests():
    hub = type(HUB)()
    hub.register("mine", ws=None, loop=None, owner=True)
    hub.register("guest", ws=None, loop=None)
    hub.update_meta("guest", {})
    assert hub.pick_device() == "mine"
