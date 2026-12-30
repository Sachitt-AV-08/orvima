"""Show me how: Orvima points and waits, and never presses anything itself."""

from types import SimpleNamespace

import pytest

from orvima import doing, front_window, guide, remote_desktop, screen_draw, sun


@pytest.mark.parametrize("words", [
    "show me how to turn on battery saver", "Orvima, can you show me how to pair my earbuds?", "teach me to use layers",
    "please walk me through joining the wifi", "Guide me to the printer page", "show me where the volume is",
])
def test_asking_to_be_shown(words):
    assert guide.wanted(words)


@pytest.mark.parametrize("words", [
    "turn on battery saver", "show me lofi beats on YouTube", "open settings", "", "write a note: show me how",
])
def test_asking_to_have_it_done(words):
    assert not guide.wanted(words)


class Brain:
    def __init__(self, *decisions):
        self.left, self.seen = list(decisions), []

    def decide(self, goal, history, image_b64=None):
        self.seen.append((goal, [dict(h) for h in history]))
        return self.left.pop(0) if self.left else {"done": True, "summary": "Battery saver is on."}


@pytest.fixture
def screen(monkeypatch, tmp_path):
    did: list = []
    monkeypatch.setattr(guide, "os", SimpleNamespace(name="nt"))  # only here: the rest must see the real system
    monkeypatch.setattr(sun, "_file", lambda: tmp_path / "sun.json")
    monkeypatch.setattr(guide.time, "sleep", lambda s: None)
    monkeypatch.setattr(front_window, "front_window", lambda: front_window.Window(5, -1, "Settings"))
    monkeypatch.setattr(remote_desktop, "desktop_snapshot", lambda pid: {
        "ok": True, "screen_text": "Battery saver", "screenshot_b64": "aa", "scale_x": 2.0, "scale_y": 2.0})
    monkeypatch.setattr(screen_draw, "screen_point", lambda **k: did.append(("point", k)) or {"ok": True})
    monkeypatch.setattr(screen_draw, "screen_clear", lambda: did.append(("clear",)) or {"ok": True})
    monkeypatch.setattr(screen_draw, "_speak", lambda words, chosen: did.append(("say", words)))
    monkeypatch.setattr(remote_desktop, "desktop_open", lambda **k: did.append(("open", k)) or {"ok": True})
    for name in ("desktop_click", "desktop_type", "desktop_hotkey", "desktop_scroll"):
        monkeypatch.setattr(remote_desktop, name, lambda *a, _n=name, **k: pytest.fail(f"{_n} was used"))
    return did


def point(text, **more):
    return {"tool": "screen_point", "args": {"text": text, "label": "Turn this on", "say": "Press it.", **more}}


def test_it_opens_points_waits_and_says_it_is_done(screen):
    settings = {"tool": "desktop_open", "args": {"target": "ms-settings:batterysaver"}}
    brain = Brain(settings, point("Battery saver", x=10, y=20))
    out = guide.run("show me how to turn on battery saver", brain, wait=lambda *a: "did")
    assert out["ok"] and out["guided"] and out["summary"] == "Battery saver is on."
    assert [d[0] for d in screen] == ["open", "point", "clear", "clear", "say"]
    assert screen[1][1]["text"] == "Battery saver" and screen[1][1]["say"] == "Press it."
    assert "The user did something" in str(brain.seen[-1][1])


def test_a_click_becomes_pointing_and_typing_is_left_to_the_person(screen):
    brain = Brain({"tool": "desktop_type", "args": {"text": "hello"}},
                  {"tool": "desktop_click", "args": {"x": 5, "y": 6, "target_label": "Save"}})
    assert guide.run("show me how to save", brain, wait=lambda *a: "did")["ok"]
    assert [d[1]["text"] for d in screen if d[0] == "point"] == ["Save"]
    assert "You only show" in str(brain.seen[1][1])


def test_the_place_is_used_where_the_name_is_not_found(screen, monkeypatch):
    tried = []

    def by_place_only(**k):
        tried.append(k)
        return {"ok": "text" not in k, "error": "not found"}

    monkeypatch.setattr(screen_draw, "screen_point", by_place_only)
    guide.run("show me how", Brain(point("Gear", x=10, y=20, width=4)), wait=lambda *a: "did")
    assert (tried[1]["x"], tried[1]["y"], tried[1]["width"]) == (20, 40, 8)  # screen pixels, not the small picture's


@pytest.mark.parametrize("came,ok", [("gave_up", False), ("nothing", False)])
def test_it_ends_when_the_person_does_not_go_on(screen, came, ok):
    out = guide.run("show me how", Brain(point("Save")), wait=lambda *a: came)
    assert out["ok"] is ok and bool(out.get("cancelled")) is (came == "gave_up") and screen[-1] == ("clear",)


def test_it_does_not_go_round_in_circles(screen):
    out = guide.run("show me how", Brain(*[point("Save")] * 9), wait=lambda *a: "did")
    assert not out["ok"] and "Save" in out["error"] and sum(d[0] == "point" for d in screen) == guide.MOST_SAME


def test_drawing_turned_off_is_said_at_once(screen):
    sun.change(drawing=False)
    out = guide.run("show me how", Brain(point("Save")))
    assert not out["ok"] and "Settings" in out["error"] and not any(d[0] == "point" for d in screen)


def test_the_gate_can_refuse_to_open(screen):
    class No:
        def check(self, *a, **k):
            return type("V", (), {"allowed": False})()

    guide.run("show me how", Brain({"tool": "desktop_open", "args": {"target": "x"}}), gate=No())
    assert not any(d[0] == "open" for d in screen)


def test_the_laptop_job_hands_over_to_it(screen, monkeypatch):
    monkeypatch.setattr(guide, "wait_for_person", lambda *a: "did")
    monkeypatch.setattr(guide.run, "__kwdefaults__", {**guide.run.__kwdefaults__, "wait": lambda *a: "did"})
    out = remote_desktop.run_remote_brain_goal("local:desktop", "show me how to save", planner=Brain(point("Save")))
    assert out["guided"] and out["ok"]
    assert remote_desktop.run_remote_brain_goal("local:desktop", "show me how to save", dry_run=True)["dry_run"]


class Hands:
    def __init__(self, *when, clock, esc=None):
        self.when, self.clock, self.esc = list(when), clock, esc

    def gave_up(self):
        return self.esc is not None and self.clock() >= self.esc

    def did(self):
        if self.when and self.clock() >= self.when[0]:
            self.when.pop(0)
            return True
        return False


def wait(*when, looks, seconds=30.0, esc=None, dropped=lambda: False):
    now, drawn = [0.0], []

    def nap(s):
        now[0] += s

    def look():
        return looks(now[0])

    came = guide.wait_for_person(
        dropped, seconds, lambda: drawn.append(now[0]), Hands(*when, clock=lambda: now[0], esc=esc), look, nap,
        lambda: now[0])
    return came, now[0], len(drawn)


def picture(shade):
    from PIL import Image

    return Image.new("L", (100, 60), shade)


def test_waiting():
    changes = lambda t: picture(0 if t < 5 else 200)  # noqa: E731
    came, at, _ = wait(5.0, looks=changes)
    assert came == "did" and 5.9 < at < 8
    assert wait(looks=changes, seconds=20)[0] == "nothing"  # it changed by itself, like a clock or a video
    assert wait(3.0, looks=lambda t: picture(0), seconds=20)[0] == "nothing"  # a press that did nothing
    assert wait(looks=changes, esc=2.0)[0] == "gave_up"
    assert wait(looks=changes, dropped=lambda: True)[0] == "dropped"
    assert wait(3.0, 6.0, looks=lambda t: picture(0), seconds=20)[0] == "did"  # but a second one is worth a look
    typed = [5.0, 5.5, 6.0, 6.5, 7.0]
    assert wait(*typed, looks=lambda t: picture(min(250, int(t * 30))), seconds=30)[1] > 7.8  # not between letters
    assert wait(looks=lambda t: picture(0), seconds=120)[2] == 2  # the drawing is kept up


def test_a_blinking_cursor_is_not_a_change():
    a = picture(255)
    b = a.copy()
    b.paste(0, (10, 10, 12, 30))
    assert not guide._changed(a, b) and guide._changed(a, picture(0)) and guide._changed(a, picture(225))


def test_what_it_waits_for_is_shown():
    with doing.job("x") as mine:
        token = doing._MINE.set(mine)
        doing.your_turn("Turn this on")
        doing._MINE.reset(token)
        assert mine.words == "Your turn: Turn this on"


def test_of_several_with_one_name_the_one_the_ai_saw_is_taken():
    parts = [("Off", (0, 0, 40, 20)), ("Off", (0, 300, 40, 320)), ("Offers", (0, 298, 40, 322))]
    assert screen_draw._best("Off", parts)[0] == (0, 0, 40, 20)
    assert screen_draw._best("Off", parts, (30, 290))[0] == (0, 300, 40, 320)
