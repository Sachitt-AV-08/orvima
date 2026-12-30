"""Start while the person is still talking.

"Open Calculator and work out ..." names the app a good second in. A small model on this computer reads the sentence
again and again while it is spoken, and the app is opened as soon as its name is certain. Nothing else is done early:
only something from this short list is opened, which can do no harm if the sentence ends differently. The job itself
begins with the whole sentence, read by the better model.
"""

from __future__ import annotations

import logging
import os
import re
import threading
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any

log = logging.getLogger("orvima.ahead")

#: What is said, and what is opened for it. Front pages and programs that open empty.
PLACES = {
    "calculator": "calculator", "notepad": "notepad", "settings": "settings", "file explorer": "explorer",
    "chrome": "chrome", "youtube": "youtube", "google": "google", "github": "github",
    "wikipedia": "https://www.wikipedia.org",
}
_FIRST = re.compile(
    r"^(?:(?:ok|okay|hey|hi|hello|please|now|orvima|(?:can|could|will) you)\W+)*"
    r"(?:open|launch|start|go to)\s+(?:up\s+|the\s+|my\s+)*(" + "|".join(PLACES) + r")\b"
    r"(?=\W*$|\W+(?:and|then|to|for|please)\b)",
    re.IGNORECASE,
)
#: Speech read again after this much more of it, and the whole of it after this much quiet, in tenths of a second.
EVERY, HUSH = 4, 4


def place_in(words: str) -> str:
    """The place a sentence begins by opening, however far it has got. Empty when it is not certain."""
    found = _FIRST.match(words.strip())
    return found[1].lower() if found else ""


class Ahead:
    """Reads one spoken sentence while it is being said. `opens` is called once at most, on a thread of its own."""

    def __init__(self, quick: Callable[[Any], str], full: Callable[[Any], str], opens: Callable[[str], None]) -> None:
        self._quick, self._full, self._opens = quick, full, opens
        self._pool = ThreadPoolExecutor(3, thread_name_prefix="orvima-ahead")
        self._lock = threading.Lock()
        self._reading: Future | None = None
        self._last = ""
        self._read_to = 0
        self._whole: tuple[int, Future] | None = None  # how much had been said, and the words of it
        self._opening: Future | None = None
        self.opened = ""

    def block(self, blocks: list[Any], spoken: int, quiet: int) -> None:
        """Called for every tenth of a second that is heard. Never waits."""
        import numpy as np  # noqa: PLC0415

        if spoken < 2:
            return
        if quiet == 0:
            self._whole = None  # they went on
        elif quiet >= HUSH and self._whole is None:
            self._whole = spoken, self._pool.submit(self._full, np.concatenate(blocks))
        idle = self._reading is None or self._reading.done()
        if idle and not self.opened and quiet < HUSH and len(blocks) - self._read_to >= EVERY:
            self._read_to = len(blocks)
            self._reading = self._pool.submit(self._read, np.concatenate(blocks))

    def _read(self, audio: Any) -> None:
        try:
            place = place_in(self._quick(audio))
        except Exception:  # noqa: BLE001 - then it begins when the sentence is over, as before
            log.info("could not read ahead", exc_info=True)
            return
        with self._lock:
            sure, self._last = bool(place) and place == self._last, place
            if not sure or self.opened:
                return
            self.opened = place
            self._opening = self._pool.submit(self._opens, place)

    def words(self, audio: Any) -> str:
        """The whole sentence, once it is over. What was being opened is open by then."""
        try:
            if self._whole is not None:
                words = self._whole[1].result()
            else:
                words = self._full(audio)
            if self._reading is not None:
                self._reading.result()
            if self._opening is not None:
                try:
                    self._opening.result(10)
                except Exception:  # noqa: BLE001 - the job opens it itself
                    self.opened = ""
            return words
        finally:
            self._pool.shutdown(wait=False)


_small: Any = None


def _quick_words(audio: Any) -> str:
    global _small
    if _small is None:
        from faster_whisper import WhisperModel  # noqa: PLC0415

        _small = WhisperModel("tiny.en", device="cpu", compute_type="int8", cpu_threads=min(6, os.cpu_count() or 4))
    parts, _info = _small.transcribe(audio, language="en", beam_size=1, hotwords="Orvima")
    return " ".join(p.text.strip() for p in parts).strip()


def warm() -> None:
    """Load both models, so that the first sentence is read as fast as the next."""
    import numpy as np  # noqa: PLC0415

    from . import voice_call  # noqa: PLC0415

    voice_call._get_whisper_model()
    _quick_words(np.zeros(16000, np.float32))


def open_for(gate: Any) -> Callable[[str], None]:
    """Opens one of the places, if the safety gate lets it."""
    from . import remote_desktop as rd  # noqa: PLC0415

    def opens(place: str) -> None:
        args = {"target": PLACES[place]}
        verdict = gate.check("desktop_open", args, plan=f"open {place}", user_requested=True)
        if not verdict.allowed:
            raise PermissionError(verdict.reason)
        done = rd.desktop_open(**args)
        if not done.get("ok"):
            raise OSError(str(done.get("error")))

    return opens


def hear_job(
    opens: Callable[[str], None], *, read: Callable[[], Any] | None = None,
    quick: Callable[[Any], str] = _quick_words, full: Callable[[Any], str] | None = None,
) -> tuple[str, str]:
    """One spoken job from the microphone: its words, and what was opened for it already."""
    from . import voice_call  # noqa: PLC0415

    it = Ahead(quick, full or (lambda audio: voice_call._heard(audio, "en")["transcript"]), opens)
    if read is None:
        audio = voice_call._record_turn(each=it.block)
    else:
        audio = voice_call._until_quiet(read, 20.0, 8.0, each=it.block)
    words = it.words(audio)
    return words, it.opened
