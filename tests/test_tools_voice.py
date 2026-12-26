"""voice_* and voice_call_*: nothing is cut off, moods are remembered and a conversation ends when it should.

No test records, plays a sound, opens a window or uses the network: the
microphone, the speakers, the speech service and the AI model are stand-ins.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import threading
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, unquote, urlsplit

import pytest

np = pytest.importorskip("numpy")

from orvima import mcp_server, planner, pool, voice, voice_call  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
RATE = 24000


@pytest.fixture(autouse=True)
def quiet_room(monkeypatch, tmp_path):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(voice.tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(voice, "_CURRENT_STYLE", "vision")
    monkeypatch.setattr(voice, "_CURRENT_EMOTION", "neutral")
    monkeypatch.setattr(voice_call, "_active_call", None)
    for name in ("ORVIMA_CALL_PAGE", "ORVIMA_WEBRTC_SIGNAL_URL"):
        monkeypatch.delenv(name, raising=False)


def _tone(seconds: float):
    t = np.arange(int(seconds * RATE)) / RATE
    return (0.5 * np.sin(2 * np.pi * 180 * t)).astype(np.float32)


# ----------------------------------------------------- nothing is cut off ----

MOODS = [(style, emotion) for style in voice._STYLES for emotion in voice._EMOTIONS]


@pytest.mark.parametrize(("style", "emotion"), MOODS)
def test_the_whole_text_is_heard_at_the_wanted_speed(style, emotion):
    """The service is asked for a rate, the pitch change stretches it, and the two must meet at the style's speed."""
    params = voice._voice_params(style, emotion)
    rate = voice._speaking_rate(params)
    assert rate[0] in "+-" and rate.endswith("%")
    spoken = _tone(3 / (1 + int(rate[:-1]) / 100))
    out = voice._modulate(spoken, RATE, style, emotion)
    assert len(out) / RATE == pytest.approx(3 / params["speed"], rel=0.02)
    # Pitch alone decides the length, so no sample is dropped to fit.
    assert len(out) == pytest.approx(len(spoken) / voice._pitch_factor(params), rel=0.01)


@pytest.mark.parametrize("emotion", voice._EMOTIONS)
def test_the_last_word_is_still_there(emotion):
    """Silence with one word at the very end: it has to come out at the very end too."""
    spoken = np.concatenate([np.zeros(2 * RATE, np.float32), _tone(0.3)])
    out = voice._modulate(spoken, RATE, "ultron", emotion)
    assert np.abs(out[-int(0.1 * RATE):]).max() > 0.3
    assert np.abs(out[: RATE]).max() < 0.05


def test_the_sound_stays_in_range_and_silence_stays_silence():
    out = voice._modulate(_tone(1) * 3, RATE, "vision", "excited")
    assert out.dtype == np.float32 and np.abs(out).max() == pytest.approx(0.9, abs=0.01)
    assert not voice._modulate(np.zeros(RATE, np.float32), RATE, "vision").any()
    assert len(voice._modulate(np.zeros(0, np.float32), RATE, "vision")) == 0
    assert len(voice._modulate(None, RATE, "vision")) == 0


def test_every_mood_sounds_different():
    outs = {e: voice._modulate(_tone(1), RATE, "vision", e) for e in voice._EMOTIONS}
    settings = {e: json.dumps(voice._voice_params("vision", e), sort_keys=True) for e in voice._EMOTIONS}
    assert len(set(settings.values())) == len(voice._EMOTIONS)
    assert len({len(o) for o in outs.values()}) > 4


# ------------------------------------------------- moods are remembered ----


@pytest.fixture
def studio(monkeypatch):
    """A speech service and speakers that write down what they were given."""
    made = SimpleNamespace(asked=[], played=[], moods=[])

    def generate(text, speaker, rate, emotion=None):
        made.asked.append((text, speaker, rate))
        return b"mp3"

    class _Files:
        read = staticmethod(lambda _path: (_tone(0.5), RATE))
        write = staticmethod(lambda path, data, _sr: Path(path).write_bytes(b"WAV%d" % len(data)))

    class _Speaker:
        play = staticmethod(lambda data, sr: made.played.append(len(data) / sr))
        wait = staticmethod(lambda: None)

    real = voice._modulate

    def modulate(audio, sr, style, emotion=None):
        made.moods.append((style, emotion))
        return real(audio, sr, style, emotion=emotion)

    monkeypatch.setattr(voice, "_EDGE_AVAILABLE", True)
    monkeypatch.setattr(voice, "_AUDIO_AVAILABLE", True)
    monkeypatch.setattr(voice, "_generate_audio_bytes", generate)
    monkeypatch.setattr(voice, "_modulate", modulate)
    monkeypatch.setattr(voice, "sf", _Files, raising=False)
    monkeypatch.setattr(voice, "sd", _Speaker, raising=False)
    return made


def test_a_mood_and_a_style_stay_until_changed(studio):
    assert voice.voice_set_emotion("sad") == {"ok": True, "emotion": "sad"}
    assert voice.voice_set_style("calm") == {"ok": True, "style": "calm"}
    assert voice.voice_list_emotions()["current"] == "sad"
    assert voice.voice_list_styles()["current"] == "calm"

    said = voice.voice_say("one", play=False)
    assert (said["style"], said["emotion"]) == ("calm", "sad")
    assert voice.voice_say("two", style="crisp", emotion="angry", play=False)["emotion"] == "angry"
    voice.voice_say("three", play=False)
    assert studio.moods == [("calm", "sad"), ("crisp", "angry"), ("calm", "sad")]
    speakers = [speaker for _, speaker, _ in studio.asked]
    assert speakers == [voice._EDGE_VOICES[s] for s in ("calm", "crisp", "calm")]
    assert studio.asked[0][2] == voice._speaking_rate(voice._voice_params("calm", "sad"))
    assert studio.played == []


def test_an_unknown_mood_changes_nothing_and_lists_the_real_ones(studio):
    for answer in (voice.voice_set_emotion("grumpy"), voice.voice_set_style("robot"),
                   voice.voice_say("x", emotion="grumpy"), voice.voice_say("x", style="robot")):
        assert answer["ok"] is False and "calm" in answer["error"]
    assert (voice._CURRENT_STYLE, voice._CURRENT_EMOTION) == ("vision", "neutral")
    assert studio.asked == []


@pytest.mark.parametrize("emotion", voice.voice_list_emotions()["emotions"])
def test_every_listed_emotion_can_be_spoken(studio, emotion):
    assert voice.voice_set_emotion(emotion)["ok"] is True
    assert voice.voice_say("hello", play=False)["emotion"] == emotion


def test_a_sample_is_saved_where_asked_and_not_played(studio, tmp_path):
    voice.voice_set_emotion("cheerful")
    out = tmp_path / "नमूना.wav"
    made = voice.voice_sample("hello", str(out), style="crisp")
    assert made["ok"] is True and out.read_bytes().startswith(b"WAV")
    assert studio.moods == [("crisp", "cheerful")] and studio.played == []


def test_only_plain_words_are_sent_to_the_speech_service(monkeypatch):
    """The free service reads markup aloud, so it must get none."""
    sent: list = []

    class _Communicate:
        def __init__(self, text, speaker, rate="", pitch=""):
            sent.append(text)

        async def stream(self):
            for part in ({"type": "audio", "data": b"a"}, {"type": "WordBoundary"}, {"type": "audio", "data": b"b"}):
                yield part

    monkeypatch.setattr(voice, "edge_tts", SimpleNamespace(Communicate=_Communicate), raising=False)
    assert asyncio.run(voice._edge_tts_generate("Hi & <bye>", "x", "+5%", emotion="sad")) == b"ab"
    assert sent == ["Hi & <bye>"]


# ----------------------------------------------------- parameters in MCP ----


@pytest.mark.parametrize(
    ("tool", "wanted"),
    [
        (voice.voice_say, {"text": str, "style": None, "play": bool, "emotion": None}),
        (voice.voice_listen, {"duration": float, "language": str}),
        (voice.voice_sample, {"text": str, "out_path": str, "style": str, "emotion": None, "play": bool}),
        (voice_call.voice_call_local, {"max_turns": int, "greeting": str, "language": str, "wait": bool}),
        (voice_call.voice_call_webrtc, {"room": str, "name": str, "signal_url": str, "open_page": bool}),
    ],
    ids=lambda v: getattr(v, "__name__", ""),
)
def test_an_ai_app_sees_the_parameters(tool, wanted):
    parameters = inspect.signature(mcp_server._bind_callable(tool)).parameters
    assert list(parameters) == list(wanted)
    for name, kind in wanted.items():
        assert parameters[name].annotation is not inspect.Parameter.empty
        if kind:
            assert parameters[name].annotation is kind


def test_the_bound_tool_passes_them_on_even_inside_an_event_loop(studio):
    say = mcp_server._bind_callable(voice.voice_say)

    async def as_the_server_does():
        return say("hello", emotion="sad", play=False)

    said = asyncio.run(as_the_server_does())
    assert said["ok"] is True and said["emotion"] == "sad" and studio.asked[0][0] == "hello"


# ------------------------------------------------------------- listening ----


def _room(*parts: tuple[float, float]):
    """`(seconds, loudness)` parts as a microphone read, a tenth of a second at a time."""
    levels = [level for seconds, level in parts for _ in range(round(seconds * 10))]
    reads = iter(levels)
    return lambda: np.full(1600, next(reads, parts[-1][1]), np.float32)


def _seconds(*parts, longest=20.0, patience=8.0) -> float:
    return len(voice_call._until_quiet(_room(*parts), longest, patience)) / 16000


def test_a_turn_ends_when_the_speaker_pauses():
    assert _seconds((0.5, 0.002), (3, 0.2), (30, 0.002)) == pytest.approx(4.4, abs=0.15)


def test_a_breath_between_words_does_not_end_it():
    assert _seconds((0.5, 0.002), (1, 0.2), (0.6, 0.002), (1, 0.2), (0.6, 0.002), (1, 0.2), (30, 0.002)) > 5


def test_nobody_speaking_ends_after_the_patience():
    assert _seconds((60, 0.002)) == pytest.approx(8, abs=0.1)
    assert _seconds((60, 0.0), patience=2) == pytest.approx(2, abs=0.1)


def test_a_noisy_room_is_not_taken_for_speech():
    assert _seconds((60, 0.03)) == pytest.approx(8, abs=0.1)
    assert _seconds((1, 0.03), (2, 0.3), (30, 0.03)) == pytest.approx(3.9, abs=0.2)


def test_one_click_is_not_speech():
    assert _seconds((1, 0.002), (0.1, 0.5), (60, 0.002)) == pytest.approx(8, abs=0.1)


def test_a_long_answer_is_not_cut_in_the_middle():
    sentence = ((1.4, 0.12), (0.1, 0.03), (1.2, 0.09), (0.3, 0.004))
    assert _seconds((0.5, 0.002), *(sentence * 5), (30, 0.002)) > 15


def test_someone_already_speaking_is_heard_to_the_end():
    assert _seconds((0.4, 0.2), (0.1, 0.02), (2, 0.2), (0.1, 0.02), (2, 0.2), (30, 0.002)) > 4.6


def test_it_never_listens_longer_than_allowed():
    assert _seconds((60, 0.002), longest=3, patience=99) == pytest.approx(3, abs=0.1)
    assert len(voice_call._until_quiet(lambda: np.zeros(0, np.float32), 1, 9)) == 0


def test_silence_is_not_sent_to_be_transcribed(monkeypatch):
    def transcribe(*_a, **_k):
        raise AssertionError("silence was transcribed")

    monkeypatch.setattr(voice_call, "_transcribe", transcribe)
    heard = voice_call._heard(np.full(16000, 0.001, np.float32), "en")
    assert heard == {"ok": True, "transcript": "", "duration": 1.0, "silent": True}


def test_the_language_is_recognised_when_none_is_given(monkeypatch):
    asked: list = []

    class _Model:
        def transcribe(self, _audio, **kw):
            asked.append(kw["language"])
            return iter([SimpleNamespace(text=" नमस्ते "), SimpleNamespace(text="जी")]), SimpleNamespace(language="hi")

    monkeypatch.setattr(voice_call, "_get_whisper_model", _Model)
    monkeypatch.setattr(voice_call, "_record_audio", lambda duration=5.0: np.full(1600, 0.3, np.float32))
    assert voice.voice_listen(1) == {"ok": True, "text": "नमस्ते जी", "language": "hi", "silent": False}
    assert voice_call.voice_call_listen(1, language="en")["language"] == "en"
    assert asked == [None, "en"]


@pytest.mark.parametrize(
    ("heard", "sure", "again"),
    [("ta", 0.9, False), ("hi", 0.4, True), ("te", 0.5, True),
     ("en", 0.3, False), ("cy", 0.95, True), ("nn", 0.5, True)],
)
def test_a_language_it_is_not_sure_of_is_taken_as_english(monkeypatch, heard, sure, again):
    """English with an accent, or two words of it, is often taken for something else."""
    asked: list = []

    class _Model:
        def transcribe(self, _audio, **kw):
            asked.append(kw["language"])
            code = kw["language"] or heard
            return iter([SimpleNamespace(text=f"in {code}")]), SimpleNamespace(language=code, language_probability=sure)

    monkeypatch.setattr(voice_call, "_get_whisper_model", _Model)
    monkeypatch.setattr(voice_call, "_record_audio", lambda duration=5.0: np.full(1600, 0.3, np.float32))
    said = voice.voice_listen(1)
    assert asked == ([None, "en"] if again else [None])
    assert (said["language"], said["text"]) == (("en", "in en") if again else (heard, f"in {heard}"))


def test_a_language_it_cannot_write_down_is_said_plainly(monkeypatch):
    class _Model:
        def transcribe(self, _audio, **_kw):
            def never():
                raise AssertionError("it was written down anyway")
                yield

            return never(), SimpleNamespace(language="te", language_probability=0.97)

    monkeypatch.setattr(voice_call, "_get_whisper_model", _Model)
    monkeypatch.setattr(voice_call, "_record_audio", lambda duration=5.0: np.full(1600, 0.3, np.float32))
    said = voice.voice_listen(1)
    assert said["ok"] is False
    assert "Telugu" in said["error"]


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("Good evening. It is seven.", "en"), ("", "en"),
        ("123 — ok!", "en"), ("శుభ సాయంత్రం", "te"), ("नमस्ते, यह ओर्विमा है।", "hi"),
        ("வணக்கம்", "ta"), ("ನಮಸ್ಕಾರ", "kn"), ("നമസ്കാരം", "ml"), ("নমস্কার", "bn"), ("નમસ્તે", "gu"),
        ("YouTube తెరుస్తున్నాను", "te"),
    ],
)
def test_the_language_to_speak_is_told_by_its_letters(text, code):
    assert voice.language_of(text) == code
    voices = voice._voices_for(text, "vision")
    assert voices
    if code == "en":
        assert voices == [voice._EDGE_VOICES["vision"]]
    else:
        assert voices[-1].startswith(f"{code}-IN")
        assert (voices[0] == voice._VISION_ABROAD) == (code in voice._OWN_VOICE_FIRST)


@pytest.mark.parametrize("duration", [0, -1, 301, "five", None])
def test_an_impossible_listening_time_is_refused(duration):
    assert "between 0 and 300" in voice.voice_listen(duration)["error"]


def test_missing_audio_parts_are_named(monkeypatch):
    monkeypatch.setattr(voice_call, "_AUDIO_AVAILABLE", False)
    monkeypatch.setattr(voice, "_AUDIO_AVAILABLE", False)
    assert "pip install sounddevice" in voice.voice_listen(1)["error"]
    assert voice.voice_say("hi")["ok"] is False


# --------------------------------------------------------------- goodbye ----


@pytest.mark.parametrize(
    "text",
    ["goodbye", "Goodbye!", "Bye.", "OK, bye bye", "Stop.", "please stop", "quit", "exit", "stop now please",
     "OK thank you, bye", "I have to go now, bye",
     "Thanks for all of that, it was lovely, goodbye", "well that is everything I needed today bye bye"],
)
def test_words_that_end_a_call(text):
    assert voice_call._is_goodbye(text) is True


@pytest.mark.parametrize(
    "text",
    ["", "hello", "stop by the shop on the way home", "how do I exit full screen mode", "tell me about bypass surgery",
     "what time does the bus stop running", "nonstop flights"],
)
def test_words_that_do_not(text):
    assert voice_call._is_goodbye(text) is False


@pytest.mark.parametrize("text", ["don't stop", "stop the music", "how do you say goodbye", "say goodbye",
                                  "stop it raining", "did the bus stop", "bye bye birdie is a film"])
def test_a_short_sentence_with_stop_in_it_is_not_goodbye(text):
    assert voice_call._is_goodbye(text) is False


# --------------------------------------------------------------- answers ----


@pytest.fixture
def no_pool(monkeypatch):
    monkeypatch.setattr(pool, "shared_pool", lambda: None)


def test_with_no_model_it_says_so_aloud(monkeypatch, no_pool):
    monkeypatch.setattr(planner, "resolve_chat_backend", lambda **_k: ("openai", "", "", ""))
    monkeypatch.setattr(planner, "LLMPlanner", lambda **_k: pytest.fail("there is no model to ask"))
    said = voice_call._answer([{"role": "user", "text": "hello"}])
    assert "no AI model is set up" in said


def test_the_users_own_model_answers_and_markup_is_not_spoken(monkeypatch, no_pool):
    seen: dict = {}

    class _Model:
        def __init__(self, **kw):
            seen.update(kw)

        def reply(self, system, ask):
            seen.update(system=system, ask=ask)
            return "<think>hmm\nhmm</think>\nOrvima: **It is** `five`.\n# Bye"

    monkeypatch.setattr(planner, "resolve_chat_backend", lambda **_k: ("openai", "http://x/v1", "", "tiny"))
    monkeypatch.setattr(planner, "LLMPlanner", _Model)
    turns = [{"role": "assistant", "text": "Hello!"}, {"role": "user", "text": "what time is it"}]
    assert voice_call._answer(turns) == "It is five. Bye"
    assert (seen["base"], seen["model"], seen["structured_json"]) == ("http://x/v1", "tiny", False)
    assert "Them: what time is it" in seen["ask"] and "You: Hello!" in seen["ask"]
    assert "{now}" not in seen["system"]


def test_saved_keys_are_used_first_and_a_long_answer_is_kept_short(monkeypatch):
    monkeypatch.setattr(pool, "shared_pool", lambda: SimpleNamespace(ask=lambda _s, _a: "word " * 1000))
    monkeypatch.setattr(planner, "resolve_chat_backend", lambda **_k: pytest.fail("the pool answers"))
    assert len(voice_call._answer([{"role": "user", "text": "talk"}])) == 900


@pytest.mark.parametrize("reply", ["", "<think>only thoughts</think>", "***"])
def test_an_empty_answer_is_asked_again(monkeypatch, reply):
    monkeypatch.setattr(pool, "shared_pool", lambda: SimpleNamespace(ask=lambda _s, _a: reply))
    assert voice_call._answer([]) == "Sorry, could you say that again?"


def test_a_busy_model_does_not_end_the_conversation(monkeypatch):
    def busy(*_a):
        raise RuntimeError("429")

    monkeypatch.setattr(pool, "shared_pool", lambda: SimpleNamespace(ask=busy))
    assert "did not answer" in voice_call._answer([])


# --------------------------------------------------------- conversations ----


@pytest.fixture
def talk(monkeypatch):
    """A conversation in which the person says `lines`. Keeps what was said and how often the mic opened."""
    made = SimpleNamespace(lines=[], said=[], mic=0, on_say=lambda _t: None, on_answer=lambda: None)

    def record(*_a, **_k):
        made.mic += 1
        return np.full(1600, 0.3, np.float32)

    def heard(_audio, _language):
        return {"transcript": made.lines.pop(0) if made.lines else ""}

    def speak(text, voice="vision", emotion="neutral"):
        made.said.append(text)
        made.on_say(text)
        return {"ok": True}

    def answer(turns):
        made.on_answer()
        return f"answer to {turns[-1]['text']}"

    monkeypatch.setattr(voice_call, "_record_turn", record)
    monkeypatch.setattr(voice_call, "_heard", heard)
    monkeypatch.setattr(voice_call, "voice_call_speak", speak)
    monkeypatch.setattr(voice_call, "_answer", answer)
    return made


def test_a_conversation_from_hello_to_goodbye(talk):
    talk.lines = ["what is two plus two", "goodbye"]
    ended = voice_call.voice_call_local(greeting="Hi")
    assert ended["ok"] is True and ended["turns"] == 5
    assert talk.said == ["Hi", "answer to what is two plus two", "Goodbye! Have a great day."]
    assert talk.mic == 2
    assert [t["role"] for t in ended["transcript"]] == ["assistant", "user", "assistant", "user", "assistant"]
    listed = voice_call.voice_call_list()
    assert listed["count"] == 1 and listed["calls"][0]["turns"] == 5


def test_it_stops_after_three_silences_but_not_before(talk):
    talk.lines = ["", "", "hello", "", ""]
    voice_call.voice_call_local(greeting="Hi")
    assert talk.said == ["Hi", "answer to hello", "I can't hear anyone, so I'll stop here."]
    assert talk.mic == 6


def test_a_speaker_that_fails_is_reported_and_the_next_call_can_start(talk, monkeypatch):
    monkeypatch.setattr(voice_call, "voice_call_speak", lambda *_a, **_k: {"ok": False, "error": "no speaker"})
    assert voice_call.voice_call_local(greeting="Hi")["error"] == "no speaker"
    assert talk.mic == 0
    monkeypatch.setattr(voice_call, "voice_call_speak", lambda *_a, **_k: {"ok": True})
    talk.lines = ["bye"]
    assert voice_call.voice_call_local(greeting="Hi")["ok"] is True


def test_a_second_conversation_waits_for_the_first_to_end(talk):
    talking, go_on = threading.Event(), threading.Event()

    def hold(_text):
        talking.set()
        go_on.wait(5)

    talk.on_say = hold
    talk.lines = ["bye"]
    started = voice_call.voice_call_local(greeting="Hi", wait=False)
    assert started["ok"] is True and started["status"] == "active"
    assert talking.wait(5)
    assert "already going" in voice_call.voice_call_local(greeting="Hi again")["error"]
    assert voice_call.voice_call_status()["active"] is True
    assert voice_call.voice_call_transcript()["turns"][0] == {"role": "assistant", "text": "Hi"}
    call = voice_call._active_call
    go_on.set()
    for _ in range(500):
        if call["status"] != "active":
            break
        threading.Event().wait(0.01)
    assert call["status"] == "completed"


def test_the_microphone_is_not_opened_after_hanging_up(talk):
    """Hanging up while Orvima talks must not be followed by up to eight more seconds of listening."""
    talk.on_say = lambda _text: voice_call.voice_call_hangup()
    voice_call.voice_call_local(greeting="Hi")
    assert talk.mic == 0


def test_nothing_is_said_after_hanging_up(talk):
    talk.lines = ["tell me a story"]
    talk.on_answer = voice_call.voice_call_hangup
    voice_call.voice_call_local(greeting="Hi")
    assert talk.said == ["Hi"]


def test_hanging_up_while_the_person_is_speaking_ends_the_recording(monkeypatch):
    blocks = []

    def microphone():
        blocks.append(1)
        if len(blocks) == 5:
            voice_call.voice_call_hangup()
        return np.full(1600, 0.3, np.float32)

    class _Stream:
        def __init__(self, **_k):
            pass

        def __enter__(self):
            return SimpleNamespace(read=lambda _n: (microphone(), False))

        def __exit__(self, *_a):
            pass

    monkeypatch.setattr(voice_call, "_AUDIO_AVAILABLE", True)
    monkeypatch.setattr(voice_call, "sd", SimpleNamespace(InputStream=_Stream))
    monkeypatch.setattr(voice_call, "voice_call_speak", lambda *_a, **_k: {"ok": True})
    monkeypatch.setattr(voice_call, "_save_transcript", lambda *_a: None)
    monkeypatch.setattr(voice_call, "_heard", lambda *_a: pytest.fail("nothing more is written down"))
    voice_call.voice_call_local(greeting="Hi")
    assert len(blocks) == 5


def test_hanging_up_cuts_off_the_voice(monkeypatch):
    """At once while it speaks, and before it starts when the words are still being prepared."""
    heard, silence = [], threading.Event()
    monkeypatch.setattr(voice, "sd", SimpleNamespace(
        play=lambda sound, _rate: heard.append(sound), wait=lambda: silence.wait(5), stop=silence.set))
    speaking = threading.Thread(target=voice._play, args=("one", 1, voice._hushed))
    speaking.start()
    while not voice._playing:
        threading.Event().wait(0.01)
    prepared = voice._hushed
    voice.hush()
    speaking.join(2)
    assert not speaking.is_alive()
    voice._play("two", 1, prepared)
    assert heard == ["one"]
    voice._play("three", 1, voice._hushed)
    assert heard == ["one", "three"], "the next call can speak"


def test_a_finished_conversation_is_not_active(talk):
    talk.lines = ["bye"]
    voice_call.voice_call_local(greeting="Hi")
    status = voice_call.voice_call_status()
    assert status["active"] is False, status


# ----------------------------------------------------------- group calls ----


@pytest.fixture
def page(monkeypatch, no_real_devices):
    """Whether the shared page is being served, and the pages opened."""
    monkeypatch.setattr(voice_call, "_is_call_page", lambda url: page_is_up[0])
    page_is_up = [True]
    return SimpleNamespace(up=page_is_up, opened=no_real_devices)


def _inside(link: str) -> dict:
    return {k: v[0] for k, v in parse_qs(urlsplit(link).fragment).items()}


def test_the_link_opens_the_same_room_and_does_not_give_your_name(page):
    call = voice_call.voice_call_webrtc(name="सचित & co")
    assert call["ok"] is True and call["max_people"] == 8 and call["opened"] is True
    assert call["link"] == f"https://orvima.in/call.html#room={call['room']}"
    (mine,) = page.opened
    assert _inside(mine) == {"room": call["room"], "name": "सचित & co"}
    assert "ok_to_share" not in call and "note" not in call


def test_the_room_never_reaches_a_web_server(page):
    link = urlsplit(voice_call.voice_call_webrtc(room="tea", signal_url="https://peer.test:9000/x?y=1")["link"])
    assert (link.query, link.path) == ("", "/call.html")
    assert _inside(link.geturl()) == {"room": "tea", "server": "https://peer.test:9000/x?y=1"}


def test_rooms_cannot_be_guessed_and_names_are_cleaned(page):
    rooms = {voice_call.voice_call_webrtc(open_page=False)["room"] for _ in range(50)}
    assert len(rooms) == 50 and min(map(len, rooms)) >= 10 and all(r.isalnum() for r in rooms)
    assert voice_call.voice_call_webrtc(room="my room/#?&<b>-1", open_page=False)["room"] == "myroomb-1"
    assert len(voice_call.voice_call_webrtc(room="!!!", open_page=False)["room"]) >= 10
    assert page.opened == []


def test_a_page_that_is_not_online_yet_is_not_offered_to_others(page):
    page.up[0] = False
    call = voice_call.voice_call_webrtc(room="tea")
    assert call["ok"] is True and call["ok_to_share"] is False
    assert "not serving" in call["note"]
    (mine,) = page.opened
    assert mine.startswith("file:") and mine.endswith("#room=tea")
    assert Path(call["page"]).is_file()


def test_your_own_page_and_server_are_used(page, monkeypatch):
    monkeypatch.setenv("ORVIMA_CALL_PAGE", "https://mine.test/call.html")
    monkeypatch.setenv("ORVIMA_WEBRTC_SIGNAL_URL", "https://peer.mine.test")
    link = voice_call.voice_call_webrtc(room="tea")["link"]
    assert link.startswith("https://mine.test/call.html#") and unquote(link).endswith("server=https://peer.mine.test")


def test_only_orvimas_page_counts_as_the_call_page(monkeypatch):
    import httpx

    real = (ROOT / "src" / "orvima" / "call_room.html").read_text(encoding="utf-8")
    for text, answer in ((real, True), ("<h1>404</h1>", False)):
        monkeypatch.setattr(httpx, "get", lambda *_a, _t=text, **_k: SimpleNamespace(text=_t))
        assert voice_call._is_call_page("https://x.test") is answer

    def offline(*_a, **_k):
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(httpx, "get", offline)
    assert voice_call._is_call_page("https://x.test") is False


def test_the_page_on_the_website_is_the_one_in_the_package():
    ours = (ROOT / "src" / "orvima" / "call_room.html").read_bytes()
    assert ours == (ROOT / "web" / "public" / "call.html").read_bytes()
    assert b"SEATS = 8" in ours or b"SEATS=8" in ours
