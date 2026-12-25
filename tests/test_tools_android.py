"""android_*: the right thing is tapped, notifications are read, and lost typing is reported.

`adb` is a stand-in that remembers what it was asked. No phone is touched.
"""

from __future__ import annotations

import base64
import json

import pytest

from orvima import android, tool_annotations

PNG = b"\x89PNG\r\n\x1a\n" + bytes(range(256))


def _item(ref, label, bounds, *, clickable=False, editable=False, named=True, resource_id=""):
    x1, y1, x2, y2 = bounds
    return {"ref": ref, "label": label, "named": named, "clickable": clickable, "editable": editable,
            "resource_id": resource_id, "bounds": list(bounds), "center": [(x1 + x2) // 2, (y1 + y2) // 2]}


def _node(text="", desc="", rid="", cls="android.widget.TextView", bounds="[0,0][100,100]", clickable=False):
    return (f'<node text="{text}" content-desc="{desc}" resource-id="{rid}" class="{cls}" bounds="{bounds}" '
            f'clickable="{str(clickable).lower()}" focusable="true" enabled="true"/>')


@pytest.fixture
def phone(monkeypatch):
    """A phone showing `screen`, with every adb call kept in `calls`."""

    class _Phone:
        screen = "<hierarchy></hierarchy>"
        dumps = True
        answers: dict = {}

        def __init__(self) -> None:
            self.calls: list[tuple] = []

        def show(self, *nodes: str) -> None:
            self.screen = f"<hierarchy>{''.join(nodes)}</hierarchy>"

        def adb(self, *args, device=None, check=True, timeout=30):
            assert device == "phone-1"
            self.calls.append(args)
            if args[:3] == ("shell", "uiautomator", "dump"):
                if not self.dumps:
                    raise android.AdbError("ERROR: could not get idle state.")
                return "UI hierarchy dumped to: /sdcard/orvima_ui.xml"
            if args[:2] == ("shell", "cat"):
                return self.screen
            for words, answer in self.answers.items():
                if words in " ".join(args):
                    return answer
            return ""

        def sent(self, word: str) -> list[tuple]:
            return [c for c in self.calls if c[:2] == ("shell", "input") and c[2] == word]

    made = _Phone()
    monkeypatch.setattr(android, "_adb", made.adb)
    monkeypatch.setattr(android, "_resolve_backend", lambda _device="": ("adb", "phone-1"))
    monkeypatch.setattr(android.time, "sleep", lambda _s: None)
    monkeypatch.setattr(android, "_LAST_REFS", {})
    return made


# --------------------------------------------------------- what is tapped ----


def _best(*items, wanted="search"):
    return min(items, key=lambda i: android._tap_order(i, wanted))["ref"]


def test_words_on_the_screen_beat_a_layout_box_with_that_name():
    box = _item("a1", "search_view", (0, 0, 1080, 2400), named=False, clickable=True, resource_id="search_view")
    button = _item("a2", "Search", (900, 100, 1000, 200), clickable=True)
    assert _best(box, button) == "a2"


def test_the_exact_words_beat_a_longer_text():
    assert _best(_item("a1", "Search settings and apps", (0, 0, 50, 50), clickable=True),
                 _item("a2", "Search", (0, 0, 900, 900))) == "a2"


def test_something_to_press_beats_plain_text_and_small_beats_big():
    text = _item("a1", "Search here", (0, 0, 20, 20))
    big = _item("a2", "Search songs", (0, 0, 1000, 1000), clickable=True)
    small = _item("a3", "Search films", (0, 0, 100, 100), clickable=True)
    box = _item("a4", "Search maps", (0, 0, 90, 90), editable=True)
    assert _best(text, big) == "a2"
    assert _best(text, big, small) == "a3"
    assert _best(text, big, small, box) == "a4"


def test_a_name_nobody_sees_does_not_count_as_the_exact_words():
    assert _best(_item("a1", "search", (0, 0, 10, 10), named=False, clickable=True),
                 _item("a2", "Search songs", (0, 0, 900, 900))) == "a2"


def test_items_without_bounds_are_still_ordered():
    assert _best({"ref": "a1", "label": "Search"}, {"ref": "a2", "label": "Search it"}) == "a1"


def test_a_tap_lands_on_the_button_and_not_in_the_middle_of_the_screen(phone):
    phone.show(
        _node(rid="com.app:id/search_view", cls="android.view.View", bounds="[0,0][1080,2400]", clickable=True),
        _node(text="Search", cls="android.widget.Button", bounds="[900,100][1000,200]", clickable=True),
    )
    tapped = android.android_tap("search", first=True)
    assert tapped["ok"] is True and tapped["label"] == "Search"
    assert phone.sent("tap") == [("shell", "input", "tap", "950", "150")]


def test_two_equal_choices_are_a_question_and_not_a_guess(phone):
    phone.show(_node(text="Delete chat", bounds="[0,0][10,10]", clickable=True),
               _node(text="Delete all", bounds="[0,20][10,30]", clickable=True))
    answer = android.android_tap("delete")
    assert answer["ok"] is False and "Ambiguous" in answer["error"]
    assert phone.sent("tap") == []


# --------------------------------------------------------- notifications ----

DUMP = """
Current Notification Manager state:
  Notification List:
    NotificationRecord(0x0a1b2c3d: pkg=com.whatsapp user=UserHandle{0} id=1 tag=null importance=4)
      uid=10123 userId=0
      extras={
        android.title=String (\u200eअनिका (2 messages))
        android.subText=null
        android.text=SpannableString (कल मिलते हैं (पक्का)?)
        android.progress=Integer (0)
      }
    NotificationRecord(0x0a1b2c3e: pkg=com.whatsapp user=UserHandle{0} id=2 tag=x importance=4)
      extras={
        android.title=String (\u200eअनिका (2 messages))
        android.text=SpannableString (कल मिलते हैं (पक्का)?)
      }
    NotificationRecord(0x0b: pkg=com.android.systemui user=UserHandle{-1} id=3 importance=1)
      extras={
        android.title=null
        android.text=null
      }
    NotificationRecord(0x0c: pkg=com.bank.app user=UserHandle{0} id=4 importance=3)
      extras={
        android.text=String (₹500 paid)
      }
  mArchive=Archive (3 notifications)
"""


def test_notifications_are_read_once_each_with_their_words():
    assert android.parse_notifications(DUMP) == [
        {"app": "com.whatsapp", "title": "अनिका (2 messages)", "text": "कल मिलते हैं (पक्का)?"},
        {"app": "com.bank.app", "title": "", "text": "₹500 paid"},
    ]


@pytest.mark.parametrize("dump", ["", "no records here", "NotificationRecord(", "    NotificationRecord(0x1: pkg=a.b"])
def test_nothing_to_read_is_an_empty_list(dump):
    assert android.parse_notifications(dump) == []


def test_a_notification_of_several_lines_keeps_its_words():
    dump = (
        "    NotificationRecord(0x0d: pkg=com.google.android.gm user=UserHandle{0} id=5)\n"
        "        android.title=String (Bank)\n"
        "        android.text=String (Your code is 1234.\nIt ends in 5 minutes.)\n"
        "        android.showWhen=Boolean (true)\n"
    )
    (item,) = android.parse_notifications(dump)
    assert item["title"] == "Bank"
    assert "Your code is 1234." in item["text"]


def test_the_tool_counts_and_limits_them(phone):
    phone.answers = {"dumpsys notification": DUMP}
    answer = android.android_notifications()
    assert answer["ok"] is True and answer["count"] == 2
    assert ("shell", "dumpsys", "notification", "--noredact") in phone.calls
    phone.answers = {"dumpsys notification": "".join(
        f"  NotificationRecord(0x{i}: pkg=a.b\n   android.title=String (note {i})\n" for i in range(60))}
    many = android.android_notifications()
    assert many["count"] == 60 and len(many["notifications"]) == 40


# ---------------------------------------------------------------- typing ----


def _box(text: str, **kw) -> str:
    return _node(text=text, cls="android.widget.EditText", bounds="[0,0][500,100]", clickable=True, **kw)


def test_words_that_landed_are_verified(phone):
    phone.show(_box("hello world"))
    answer = android.android_type("hello world")
    assert answer["ok"] is True and answer["verified"] is True
    assert phone.sent("text") == [("shell", "input", "text", "hello%sworld")]


@pytest.mark.parametrize(
    "screen", [[], [_node(text="hello world")], [_box("something else")], [_box("", rid="com.app:id/message")]],
    ids=["nothing", "only a label", "other words", "an empty box"],
)
def test_typing_that_did_not_land_is_a_failure(phone, screen):
    phone.show(*screen)
    answer = android.android_type("hello world")
    assert answer["ok"] is False and answer["verified"] is False
    assert "did not land" in answer["error"]


def test_the_name_of_an_empty_box_is_not_what_was_typed(phone):
    """An empty box is listed by its id. Typing "message" into a box with the id `message` proves nothing."""
    phone.show(_box("", rid="com.app:id/message"))
    assert android.android_type("message")["ok"] is False


def test_a_password_box_shows_dots_and_that_counts(phone):
    phone.show(_box("••••••••"))
    assert android.android_type("secret12")["ok"] is True


def test_enter_leaves_the_box_so_it_is_not_checked(phone):
    answer = android.android_type("hello", submit=True)
    assert answer["ok"] is True and answer["submitted"] is True and "verified" not in answer
    assert phone.sent("keyevent") == [("shell", "input", "keyevent", "KEYCODE_ENTER")]


def test_text_is_never_read_as_a_command_on_the_phone(phone):
    android.android_type("hi; reboot $(id) 'x'", submit=True)
    ((*_, sent),) = phone.sent("text")
    assert sent == """'hi;%sreboot%s$(id)%s'"'"'x'"'"''"""


def test_a_box_that_cannot_be_found_is_not_typed_into(phone):
    answer = android.android_type("hello", target="Message")
    assert answer["ok"] is False and "No element matching" in answer["error"]
    assert phone.sent("text") == []


def test_a_screen_that_cannot_be_read_is_not_reported_as_lost_words(phone):
    """On a moving screen the phone refuses to describe it. The words may be there: typing again doubles them."""
    phone.dumps = False
    answer = android.android_type("hello world")
    assert phone.sent("text"), "the words were sent"
    assert "did not land" not in answer.get("error", ""), answer
    assert answer["ok"] is True and answer["verified"] is False and "before typing again" in answer["note"]


# ------------------------------------------------------------ screenshot ----


@pytest.fixture
def camera(monkeypatch, tmp_path, phone):
    monkeypatch.setattr(android, "_adb_bytes", lambda *_a, **_k: PNG)
    monkeypatch.setattr(android.Path, "home", lambda: tmp_path)
    return tmp_path


def _tool(name: str):
    return next(fn for fn in android.ANDROID_TOOLS if fn.__name__ == name)


def test_the_screenshot_answer_is_plain_json(camera):
    answer = json.loads(json.dumps(_tool("android_screenshot")()))
    assert answer["ok"] is True and answer["bytes"] == len(PNG)
    assert "png_bytes" not in answer
    saved = android.Path(answer["path"])
    assert saved.read_bytes() == PNG and saved.is_relative_to(camera)


def test_the_picture_itself_can_be_asked_for(camera):
    answer = json.loads(json.dumps(android.call_android_tool("android_screenshot", {"return_b64": True})))
    assert base64.b64decode(answer["screenshot_b64"]) == PNG
    assert "path" not in answer


def test_a_screenshot_that_fails_is_plain_json_too(camera, monkeypatch):
    monkeypatch.setattr(android, "_adb_bytes", lambda *_a, **_k: b"error: closed")
    answer = json.loads(json.dumps(_tool("android_screenshot")()))
    assert answer["ok"] is False and "path" not in answer


def test_the_screenshot_tool_keeps_its_name_and_parameters_in_mcp(camera, monkeypatch):
    import inspect

    from orvima import mcp_server

    bound = mcp_server._bind_callable(_tool("android_screenshot"))
    assert bound.__name__ == "android_screenshot"
    assert list(inspect.signature(bound).parameters) == ["device", "return_b64"]
    assert "phone's screen" in bound.__doc__
    assert tool_annotations.for_tool("android_screenshot").read_only is True
    assert json.dumps(bound())


# ----------------------------------------------------------------- state ----


def test_the_phones_state_is_read_from_its_own_words(phone):
    phone.answers = {
        "dumpsys battery": "  AC powered: false\n  USB powered: true\n  level: 83\n",
        "wifi_on": "1\n",
        "dumpsys power": "  mWakefulness=Awake\n",
        "media_session": "[V] volume is 6 in range [0..15]\n",
        "dumpsys window": "  mCurrentFocus=Window{1a2b u0 com.android.chrome/com.google.Main}\n",
    }
    status = android.android_device_status()
    assert status == {
        "ok": True, "device": "phone-1", "battery_pct": 83, "charging": True, "wifi": True, "screen_on": True,
        "media_volume_pct": 40, "foreground_app": "com.android.chrome", "transport": "adb",
    }


def test_a_phone_that_says_nothing_is_not_guessed_at(phone):
    status = android.android_device_status()
    assert (status["battery_pct"], status["media_volume_pct"], status["foreground_app"]) == (-1, -1, "")
    assert status["screen_on"] is False and status["charging"] is False


def test_the_clipboard_says_why_it_cannot(phone):
    for text in ("", "hello"):
        answer = android.android_clipboard(text)
        assert answer["ok"] is False and "phone app" in answer["error"]
    assert phone.calls == []
