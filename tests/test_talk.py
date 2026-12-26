"""Answers bit by bit: written, cut into sentences, spoken in order, and kept for a moment."""

from __future__ import annotations

import json
import socketserver
import threading
import time
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from orvima import api_voice_chat, cache, planner, talk, voice, voice_call, voice_worker
from orvima.api import create_app
from orvima.pool import ModelPool, Service, Slot


class Ai:
    """Stands in for httpx.stream: each reply is a status and the rows sent back."""

    def __init__(self, *replies):
        self.replies, self.asked = list(replies), []

    def __call__(self, method, url, *, headers, json, timeout):
        self.asked.append((url, headers, dict(json)))
        status, rows = self.replies.pop(0)
        if not isinstance(rows, str):
            rows = "".join(f"data: {r if isinstance(r, str) else json_text(r)}\n\n" for r in rows)
        back = httpx.MockTransport(lambda _r: httpx.Response(status, text=rows))
        return httpx.Client(transport=back).stream(method, url)


def json_text(row) -> str:
    return json.dumps(row)


def openai(*bits):
    return 200, [*({"choices": [{"delta": {"content": b}}]} for b in bits), "[DONE]"]


ASK = [{"role": "system", "content": "Be brief."}, {"role": "user", "content": "Hi"}]


def test_each_kind_of_ai_is_read_as_it_writes(monkeypatch):
    hidden = {"text": "hidden", "thought": True}
    gemini = 200, [{"candidates": [{"content": {"parts": [hidden, {"text": t}]}}]} for t in "ab"]
    claude = 200, [
        {"type": "content_block_delta", "delta": {"type": "thinking_delta", "thinking": "hidden"}},
        *({"type": "content_block_delta", "delta": {"type": "text_delta", "text": t}} for t in "ab"),
        {"type": "message_delta", "delta": {"stop_reason": "end_turn"}},
    ]
    ai = Ai(openai("a", "b"), gemini, claude)
    monkeypatch.setattr(httpx, "stream", ai)
    for kind in ("openai", "gemini", "anthropic"):
        assert list(talk.pieces(kind, "https://ai.test/v1", "secret", "m", ASK, temperature=0.4)) == ["a", "b"]
    assert all("secret" not in url for url, _h, _p in ai.asked)
    assert ai.asked[1][2]["system_instruction"]["parts"][0]["text"] == ai.asked[2][2]["system"] == "Be brief."
    assert all(m["role"] != "system" for m in ai.asked[2][2]["messages"])


def test_an_option_the_ai_refuses_is_dropped_and_other_trouble_is_told(monkeypatch):
    ai = Ai((400, "temperature is not supported"), openai("ok"), (429, "slow down"))
    monkeypatch.setattr(httpx, "stream", ai)
    assert list(talk.pieces("openai", "https://ai.test", "k", "m", ASK, temperature=0.4)) == ["ok"]
    assert "temperature" not in ai.asked[1][2]
    with pytest.raises(httpx.HTTPStatusError):
        list(talk.pieces("openai", "https://ai.test", "k", "m", ASK))


def test_a_busy_free_model_is_replaced_before_anyone_notices(monkeypatch):
    service = Service("x", "X", "https://ai.test", "openai", (), (("one", False, 1.0), ("two", False, 1.0)), "")
    pool = ModelPool([Slot(service, "k", "one", False, 0), Slot(service, "k", "two", False, 1)])
    monkeypatch.setattr(httpx, "stream", Ai((503, "busy"), openai("Hello ", "there")))
    assert "".join(talk.from_pool(pool, ASK)) == "Hello there"
    assert pool.slots[1].answered == 1 and pool.slots[1].seconds == 0.0, "the start of an answer is no measure of speed"


@pytest.mark.parametrize("size", [1, 3, 7, 500])
def test_thoughts_are_left_out_however_the_bits_fall(size):
    whole = "<think>no. secret</think>Yes, 3 < 4. <think>more</think>Bye."
    bits = iter([whole[i:i + size] for i in range(0, len(whole), size)])
    assert "".join(talk.without_thoughts(bits)) == "Yes, 3 < 4. Bye."


@pytest.mark.parametrize("size", [1, 4, 500])
def test_sentences_are_whole_and_nothing_is_lost(size):
    whole = ("Orvima: Ask Dr. Rao at 5 p.m. today, not before. It costs 3.5 **times** less. Then rest.\n\n"
             "And drink some water, because it was a long day for you. Goodbye")
    got = list(talk.sentences(iter([whole[i:i + size] for i in range(0, len(whole), size)])))
    assert got[0] == "Ask Dr. Rao at 5 p.m. today, not before."
    assert " ".join(got) == talk.as_spoken(whole)
    assert all(len(p) >= talk.FIRST_PIECE for p in got[:-1])


def test_a_very_long_answer_is_cut_and_one_without_full_stops_is_still_spoken():
    assert sum(len(p) for p in talk.sentences(iter(["word " * 400]))) <= talk.MOST_SAID
    assert len(list(talk.sentences(iter(["one two three four, " * 20])))) > 2


def test_speaking_starts_before_the_answer_is_finished_and_keeps_its_order():
    spoke_first = threading.Event()

    def parts():
        yield "slow"
        assert spoke_first.wait(5), "the first part was not spoken until the rest was written"
        yield "quick"

    def speak(part):
        time.sleep(0.05 if part == "slow" else 0)
        return part

    got = []
    for kind, what in talk.spoken(parts(), speak):
        got.append((kind, what))
        spoke_first.set()
    assert [w for k, w in got if k == "audio"] == ["slow", "quick"] and ("text", "slow quick") in got


def test_trouble_with_the_voice_is_told_after_the_words():
    def speak(part):
        raise RuntimeError("no voice")

    seen = []
    with pytest.raises(RuntimeError, match="no voice"):
        for row in talk.spoken(iter(["one"]), speak):
            seen.append(row)
    assert seen in ([], [("text", "one")])


# ---------------------------------------------------------------- keeping


def test_what_is_kept_expires_and_makes_room(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(cache.time, "monotonic", lambda: now[0])
    cache.put("a", b"1", 10)
    assert cache.get("a") == b"1"
    now[0] += 11
    assert cache.get("a") is None
    monkeypatch.setattr(cache, "MOST_BYTES", 10)
    for k in "abc":
        cache.put(k, b"12345", 10)
    assert cache.get("a") is None and cache.get("c") == b"12345"
    cache.put("big", b"x" * (cache.MOST_EACH + 1), 10)
    assert cache.get("big") is None


def test_the_name_of_a_thing_tells_nothing_and_does_not_mix_things_up():
    assert "secret" not in cache.name("said", "my secret")
    assert cache.name("said", "a", "bc") != cache.name("said", "ab", "c")


class _Redis(socketserver.ThreadingTCPServer):
    """As much of Redis as Orvima uses, over a real connection."""

    allow_reuse_address = daemon_threads = True

    def __init__(self):
        self.held, self.asked = {}, []
        super().__init__(("127.0.0.1", 0), _Talk)
        threading.Thread(target=self.serve_forever, daemon=True).start()


class _Talk(socketserver.StreamRequestHandler):
    def handle(self):
        while head := self.rfile.readline():
            words = []
            for _ in range(int(head[1:])):
                size = int(self.rfile.readline()[1:])
                words.append(self.rfile.read(size + 2)[:-2])
            what = words[0].upper()
            self.server.asked.append(what)
            if what == b"GET":
                value = self.server.held.get(words[1])
                out = b"$-1\r\n" if value is None else b"$%d\r\n%s\r\n" % (len(value), value)
            elif what == b"SET":
                self.server.held[words[1]] = words[2]
                out = b"+OK\r\n"
            elif what == b"PTTL":
                out = b":5000\r\n"
            else:
                out = b"-ERR unknown command\r\n" if what == b"HELLO" else b"+OK\r\n"
            self.wfile.write(out)


def test_redis_is_shared_and_never_needed(monkeypatch):
    pytest.importorskip("redis")
    with _Redis() as server, monkeypatch.context() as patient:
        patient.setattr(cache, "REDIS_SECONDS", 10)  # a slow test machine is not what is tried here
        monkeypatch.setenv("ORVIMA_REDIS_URL", f"redis://127.0.0.1:{server.server_address[1]}/0")
        cache.put("orvima:x:1", b"\x00sound", 10)
        assert server.held == {b"orvima:x:1": b"\x00sound"}
        cache.clear()  # another Orvima, or this one after a restart
        assert cache.get("orvima:x:1") == b"\x00sound" and cache.status()["redis"] == "on"
        asked = len(server.asked)
        assert cache.get("orvima:x:1") == b"\x00sound" and len(server.asked) == asked, "the second time it is at hand"
        server.shutdown()
    monkeypatch.setenv("ORVIMA_REDIS_URL", "redis://127.0.0.1:1/0")
    started = time.monotonic()
    for i in range(20):
        cache.put(f"k{i}", b"v", 10)
        assert cache.get(f"k{i}") == b"v"
    assert time.monotonic() - started < 3 and cache.status()["redis"] == "not answering"


def test_a_wrong_redis_address_is_told_once_without_repeating_it(monkeypatch, caplog):
    pytest.importorskip("redis")
    monkeypatch.setenv("ORVIMA_REDIS_URL", "http://user:hunter2@nowhere")
    assert cache.get("a") is None and cache.get("b") is None
    assert len(caplog.records) == 1 and "hunter2" not in caplog.text


# ---------------------------------------------------------------- the app


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("ORVIMA_API_TOKEN", "t")
    monkeypatch.setattr(voice_worker, "_FOLDER", tmp_path)
    monkeypatch.setattr(api_voice_chat, "_worker_is_up", lambda port=8766: False)
    monkeypatch.delenv("ORVIMA_MEDIA_WORKER_URL", raising=False)
    return TestClient(create_app(), headers={"Authorization": "Bearer t"})


def test_a_call_listens_once_and_speaks_sentence_by_sentence(client, monkeypatch):
    heard = []
    monkeypatch.setattr(voice_worker, "_hear", lambda raw, language: heard.append(raw) or ("What is new?", 5.0))
    monkeypatch.setattr(voice_worker, "_speak", lambda text: (f"/artifacts/{'0' * 31}{len(text) % 10}.wav", 1.0))
    said = ["Nothing much today.", "And you, my friend?"]
    monkeypatch.setattr(voice_call, "_answer_bits", lambda turns, **k: iter(said))
    where, sound = "/api/voice/converse/stream", {"file": ("a.webm", b"sound")}
    early = client.post(where, files=sound, data={"transcript": "Read already."}).text
    assert not heard and "Read already." in early and '"audio"' in early
    rows = [json.loads(r) for r in client.post(where, files=sound, data={"history": "[]"}).text.splitlines()]
    assert len(heard) == 1
    assert [r["index"] for r in rows if r["type"] == "audio"] == [0, 1]
    assert all(r["audio_url"].startswith("/api/voice/artifacts/") for r in rows if r["type"] == "audio")
    said = next(r for r in rows if r["type"] == "text")
    assert (said["transcript"], said["reply"]) == ("What is new?", "Nothing much today. And you, my friend?")
    assert rows[-1]["type"] == "done"


def test_a_call_gives_the_ai_the_conversation_in_turns(monkeypatch):
    asked = []
    monkeypatch.setattr("orvima.pool.pool_for_talk", lambda: object())
    monkeypatch.setattr(talk, "from_pool", lambda pool, msgs: asked.extend(msgs) or iter(["All good here."]))
    said = "assistant:Hello! user:Hi. user:There? assistant:Yes. user:Good."
    turns = [dict(zip(("role", "text"), one.split(":"), strict=True)) for one in said.split()]
    assert list(voice_call._answer_bits(turns)) == ["All good here."]
    assert [m["role"] for m in asked] == ["system", "user", "assistant", "user"]
    assert asked[1]["content"] == "Hi.\nThere?"


def test_an_ai_that_stops_half_way_does_not_end_the_call(monkeypatch):
    def broken(pool, msgs):
        yield "First sentence is here. And th"
        raise httpx.ReadError("gone")

    monkeypatch.setattr("orvima.pool.pool_for_talk", lambda: object())
    monkeypatch.setattr(talk, "from_pool", broken)
    got = list(voice_call._answer_bits([{"role": "user", "text": "Hi"}]))
    assert got[0] == "First sentence is here." and "Sorry" in got[-1]


def _sent(answer) -> list[dict]:
    return [json.loads(r[5:]) for r in answer.text.splitlines() if r.startswith("data:")]


def test_messages_from_the_free_keys_arrive_bit_by_bit(client, monkeypatch):
    monkeypatch.setattr(planner, "resolve_chat_backend", lambda **k: ("", "", "", ""))
    monkeypatch.setattr("orvima.pool.pool_for_talk", lambda: object())
    monkeypatch.setattr(talk, "from_pool", lambda pool, msgs: iter(["One ", "two"]))
    rows = _sent(client.post("/api/chat/stream", json={"prompt": "Count"}))
    assert [r["delta"] for r in rows if "delta" in r] == ["One ", "two"]
    assert rows[-1]["done"] and rows[-1]["reply"] == "One two"


def test_only_the_example_questions_are_kept(client, monkeypatch):
    asked = []
    monkeypatch.setattr(planner, "resolve_chat_backend", lambda **k: ("", "", "", ""))
    monkeypatch.setattr("orvima.pool.pool_for_talk", lambda: object())
    long = "Rice and lentils. " * 20
    monkeypatch.setattr(talk, "from_pool", lambda pool, msgs: asked.append(msgs[-1]["content"]) or iter([long]))

    def ask(prompt, **more):
        return _sent(client.post("/api/chat/stream", json={"prompt": prompt, **more}))[-1]["reply"]

    first = api_voice_chat.STARTERS[0]
    before = {"messages": [{"role": "user", "content": "I hate rice"}]}
    assert ask(first) == ask(first) and len(asked) == 1
    ask(first, **before), ask(first, system="Rhyme."), ask("My own question"), ask("My own question")
    assert len(asked) == 5


def test_a_cut_off_example_is_not_kept(client, monkeypatch):
    asked = []
    monkeypatch.setattr(planner, "resolve_chat_backend", lambda **k: ("", "", "", ""))
    monkeypatch.setattr("orvima.pool.pool_for_talk", lambda: object())
    monkeypatch.setattr(talk, "from_pool", lambda pool, msgs: asked.append(1) or iter(["```html\n" + "<p>" * 99]))
    for _ in range(2):
        client.post("/api/chat/stream", json={"prompt": api_voice_chat.STARTERS[1]})
    assert len(asked) == 2


def test_the_examples_are_the_ones_on_the_page():
    page = Path(__file__).resolve().parents[1] / "web/src/app/(glass)/chat/page.tsx"
    words = page.read_text(encoding="utf-8")
    assert all(json.dumps(s, ensure_ascii=False) in words for s in api_voice_chat.STARTERS)


def test_the_same_sentence_is_fetched_once(monkeypatch):
    if not (voice._EDGE_AVAILABLE and voice._AUDIO_AVAILABLE):
        pytest.skip("voice is not installed")
    fetched = []
    monkeypatch.setattr(voice, "_generate_audio_bytes", lambda text, *a, **k: fetched.append(text) or b"")
    voice.voice_say("Hello.", play=False)
    voice.voice_say("Hello.", play=False)
    assert len(fetched) == 2, "no sound is not worth keeping"
    monkeypatch.setattr(voice, "_generate_audio_bytes", lambda text, *a, **k: fetched.append(text) or b"not sound")
    voice.voice_say("Hello.", play=False)
    voice.voice_say("Hello.", play=False)
    voice.voice_say("Bye.", play=False)
    assert fetched[2:] == ["Hello.", "Bye."]


def test_local_ais_are_looked_for_once_in_a_while(monkeypatch):
    looks = []
    monkeypatch.setattr(planner, "_look_for_ollama", lambda: looks.append(1) or ["bhaasm:v2.1"])
    assert planner._ollama_available() == planner._ollama_available() and len(looks) == 1
    planner.forget_local()
    planner._ollama_available()
    assert len(looks) == 2


def test_getting_ready_for_a_call_is_for_the_owner(client, monkeypatch):
    ready = threading.Event()
    monkeypatch.setattr(voice_worker, "warm", ready.set)
    assert client.post("/api/voice/warm").json()["warm"] and ready.wait(5)
    assert client.post("/api/voice/warm", headers={"Authorization": "Bearer wrong"}).status_code in (401, 403)


def test_the_linked_phone_gets_orvimas_voice_as_one_sound(monkeypatch, tmp_path):
    said = []

    def say(text, play=True, **_):
        said.append((text, play))
        made = tmp_path / "made.wav"
        made.write_bytes(b"RIFFsound")
        return {"ok": True, "audio_path": str(made)}

    monkeypatch.delenv("ORVIMA_MEDIA_WORKER_URL", raising=False)
    monkeypatch.setattr(api_voice_chat, "_worker_is_up", lambda: False)
    monkeypatch.setattr(voice, "voice_say", say)
    monkeypatch.setattr(voice_worker, "_FOLDER", tmp_path / "kept")
    app = create_app()
    owner = TestClient(app, client=("127.0.0.1", 1), base_url="http://127.0.0.1")
    got = owner.post("/api/voice/speak", data={"text": " Hello there. "})
    assert (got.status_code, got.content, got.headers["content-type"]) == (200, b"RIFFsound", "audio/wav")
    assert said == [("Hello there.", False)], "nothing plays on the computer"
    assert owner.post("/api/voice/speak", data={"text": " "}).status_code == 422
    assert owner.post("/api/voice/speak", data={"text": "a" * 601}).status_code == 422

    stranger = TestClient(app, client=("192.0.2.7", 1), base_url="http://192.0.2.7")
    assert stranger.post("/api/voice/speak", data={"text": "Hello"}).status_code in (401, 403)
    assert len(said) == 1
