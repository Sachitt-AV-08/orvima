"""Form boxes named by a separate <label>, or by nothing, must be fillable by ref."""
from __future__ import annotations

import pytest
from test_real_mode import _skip_reason

from orvima.browser import BrowserController
from orvima.identity import RefRegistry

if _skip_reason:
    pytestmark = pytest.mark.skip(reason=_skip_reason)

FORM = """<title>f</title>
<label for=c>Client</label><input id=c>
<label>Amount <input id=a></label>
<label for=n>Notes</label><textarea id=n></textarea>
<label for=k>Kind</label><select id=k><option>One<option>Two</select>
<input id=named name=reference>
<input id=blank>"""


@pytest.fixture(scope="module")
def ctl():
    controller = BrowserController(headless=True)
    controller.start()
    try:
        yield controller
    finally:
        controller.close()


def _fields(ctl):
    return [i for i in ctl.snapshot()["items"] if i["tag"] in ("input", "textarea", "select")]


def test_every_box_is_named_and_can_be_filled_by_ref(ctl):
    ctl.page.set_content(FORM)
    fields = _fields(ctl)
    assert [f["label"] for f in fields[:3]] == ["Client", "Amount", "Notes"]
    assert fields[3]["label"] == "Kind"
    assert fields[4]["label"] == "reference"
    for i, field in enumerate(fields):
        if field["tag"] == "select":
            continue
        out = ctl.fill(f'[data-orvima-ref="{field["ref"]}"]', f"v{i}")
        assert out["verified"] is True
    assert ctl.page.evaluate("[c.value,a.value,n.value,named.value,blank.value]") == ["v0", "v1", "v2", "v4", "v5"]
    assert _fields(ctl)[0]["value"] == "v0"


def _resolve(tag, role, now):
    registry = RefRegistry()
    registry.record_snapshot([{"ref": "e1", "tag": tag, "role": role}])
    other = RefRegistry()
    other.record_snapshot([{"ref": "e1", **now}])
    return registry.resolve("e1", other.identity_for("e1")).safe


def test_a_nameless_box_is_only_ever_the_same_kind_of_box():
    assert _resolve("input", "textbox", {"tag": "input", "role": "textbox"}) is True
    assert _resolve("input", "textbox", {"tag": "input", "role": "textbox", "label": "Card number"}) is False
    assert _resolve("input", "textbox", {"tag": "input", "role": "password"}) is False
    assert _resolve("button", "button", {"tag": "button", "role": "button"}) is False
    assert _resolve("input", "button", {"tag": "input", "role": "button"}) is False
