"""Several free AI services behind one planner.

Free models are rate limited and go down without warning. A run that depends on
one of them stops when it does. This keeps every service the user has a key for
in one pool: each step goes to the best model that is up, can see if there is a
picture to look at, and is not already busy; one that fails is rested and the
step is asked again somewhere else. Nothing has been done at that point, so
asking again is safe.

Only models that cost nothing are listed here. On Gemini and NVIDIA that also
depends on the account: a project with billing turned on is charged by Google.
"""

from __future__ import annotations

import os
import queue
import re
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any, TypeVar

import httpx

from . import step_notes
from .errors import WRONG_KEY
from .planner import LLMPlanner, Planner, PlannerReplyError

T = TypeVar("T")

#: How long one model may take before the step is given to another.
CALL_SECONDS = 30.0
#: A model quiet for this long gets a rival; whichever answers first is used.
SECOND_OPINION_SECONDS = 3.5
SECOND_OPINION_SECONDS_PICTURE = 5.0
#: While all of those asked stay quiet, one more is asked each time, up to this many together.
MOST_ASKED = 4
#: How long to wait for a resting model when every one of them is resting.
MAX_WAIT_SECONDS = 65.0
#: How much being right counts: half as often right as usual weighs as much as two places in the list.
LEARNED = 5


@dataclass(frozen=True)
class Service:
    name: str
    title: str
    base: str
    provider: str
    env: tuple[str, ...]
    #: (model, can read pictures, usual seconds per answer), best first.
    models: tuple[tuple[str, bool, float], ...]
    #: Where a person gets a free key.
    get: str = ""
    #: What a model has to be told besides the question: most think out loud unless told not to.
    options: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)


_NO_THINKING = {"chat_template_kwargs": {"enable_thinking": False}}

#: Checked against each service on 2026-12-23, and those from Groq on down on 2026-12-30. Models that took over a minute
#: to answer are left out: a slow model holds up every step after it.
SERVICES: tuple[Service, ...] = (
    Service(
        "gemini", "Google Gemini", "https://generativelanguage.googleapis.com/v1beta", "gemini",
        ("ORVIMA_GEMINI_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"),
        # The strongest is the reserve: its free tier is 20 requests a day.
        (("gemini-3.5-flash-lite", True, 1.2), ("gemini-3.1-flash-lite", True, 1.7), ("gemini-4-hydrogen", True, 3.0)),
        "https://aistudio.google.com/apikey",
    ),
    Service(
        "nvidia", "NVIDIA NIM", "https://integrate.api.nvidia.com/v1", "openai",
        ("NVIDIA_API_KEY",),
        (
            ("nvidia/nemotron-3.5-super-vl-120b-a12b", True, 2.1),
            ("qwen/qwen4-35b-a3b", True, 3.2),
            ("thinkingmachines/inkling-2-mini", False, 5.0),
        ),
        "https://build.nvidia.com/settings/api-keys",
    ),
    Service(
        "openrouter", "OpenRouter", "https://openrouter.ai/api/v1", "openai",
        ("OPENROUTER_API_KEY",),
        (
            ("nvidia/nemotron-3.5-super-vl:free", True, 1.7),
            ("google/gemma-4-31b-it:free", True, 5.0),
            # Listed, but it answered "not found" on 29 December 2026. Last, so it is only tried as a reserve.
            ("nvidia/nemotron-3-ultra-550b-a55b:free", False, 5.0),
        ),
        "https://openrouter.ai/settings/keys",
    ),
    Service(
        "kilo", "Kilo", "https://ai-gateway.kilo.ai/api/v1", "openai",
        ("KILO_API_KEY",),
        (
            ("nvidia/nemotron-3.5-super-vl:free", True, 3.0),
            # Slow, but it aimed right on 29 December 2026 while the one above was down.
            ("particle-ai/particle-1:free", True, 10.0),
            ("kilo-auto/free", False, 3.0),
        ),
        "https://app.kilo.ai",
    ),
    Service(
        "groq", "Groq", "https://api.groq.com/openai/v1", "openai",
        ("GROQ_API_KEY",),
        # The quickest there is, for 100 questions a day each. The first one can see, but it pointed at the wrong
        # place in every picture it was tried on, so it gets none.
        (("qwen/qwen3.8-27b", False, 0.5), ("openai/gpt-oss-20b", False, 0.5)),
        "https://console.groq.com/keys",
        {"openai/gpt-oss-20b": {"reasoning_effort": "low"}},
    ),
    Service(
        "cloudflare", "Cloudflare", "https://api.cloudflare.com/client/v4/accounts/{account}/ai/v1", "openai",
        ("CLOUDFLARE_API_TOKEN",),
        # Free up to a daily amount and then refused, unless the account is on the paid plan. It points well, but
        # often types before it has clicked a box, so its time is set for it to come after the others.
        (("@cf/google/gemma-4-26b-a4b-it", True, 6.0),),
        "https://dash.cloudflare.com/profile/api-tokens",
        {"@cf/google/gemma-4-26b-a4b-it": _NO_THINKING},
    ),
    Service(
        "inferway", "Inferway", "https://api.inferway.ai/v1", "openai",
        ("INFERWAY_API_KEY",),
        # The only one of its models that is free. It reads pictures well, but it is a small company nobody here
        # knows yet, so it is not sent any.
        (("qwen/qwen4-35b-a3b-uncensored", False, 1.1),),
        "https://inferway.ai",
        {"qwen/qwen4-35b-a3b-uncensored": _NO_THINKING},
    ),
    Service(
        "cohere", "Cohere", "https://api.cohere.ai/compatibility/v1", "openai",
        ("COHERE_API_KEY", "CO_API_KEY"),
        # A trial key has 1,000 questions a month, so the time is set for it to be asked after the others.
        (("command-a-03-2025", False, 15.0),),
        "https://dashboard.cohere.com/api-keys",
    ),
)
SERVICE_NAMES = tuple(s.name for s in SERVICES)


def keys_dir() -> Path:
    return Path(os.environ.get("ORVIMA_KEYS_DIR") or Path.home() / ".orvima" / "keys")


def saved_key(service: Service) -> str:
    try:
        # utf-8-sig: older PowerShell writes a byte-order mark into the file.
        return (keys_dir() / service.name).read_text(encoding="utf-8-sig").strip()
    except OSError:
        return ""


def key_for(service: Service) -> str:
    """The key the user saved for this service, else the usual variables."""
    return saved_key(service) or next((v for n in service.env if (v := os.environ.get(n, "").strip())), "")


_accounts: dict[str, str] = {}


def _base(service: Service, key: str) -> str:
    """The address to ask. Cloudflare has the account in it, which the key itself can tell."""
    if "{account}" not in service.base:
        return service.base
    if key not in _accounts:
        root = service.base.split("/{account}")[0]
        said = httpx.get(root, headers={"Authorization": f"Bearer {key}"}, timeout=CALL_SECONDS)
        said.raise_for_status()
        found = said.json().get("result") or []
        if len(found) != 1:  # none it may see, or several and no way to tell which one is meant
            raise PlannerReplyError("this key does not belong to one account")
        _accounts[key] = str(found[0]["id"])
    return service.base.replace("{account}", _accounts[key])


def save_key(name: str, key: str) -> Path:
    if name not in SERVICE_NAMES:
        raise ValueError(f"unknown service {name!r}; have {', '.join(SERVICE_NAMES)}")
    folder = keys_dir()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.touch(mode=0o600, exist_ok=True)
    path.write_text(key.strip(), encoding="utf-8")
    return path


def remove_key(name: str) -> None:
    if name not in SERVICE_NAMES:
        raise ValueError(f"unknown service {name!r}; have {', '.join(SERVICE_NAMES)}")
    (keys_dir() / name).unlink(missing_ok=True)


def try_key(name: str) -> str:
    """Ask this service one tiny question. Empty when it answers, else why not."""
    slots = [s for s in ModelPool.from_keys().slots if s.service.name == name]
    why = "there is no key"
    for slot in slots:
        try:
            slot.planner().reply("Reply only with JSON.", 'Reply with exactly {"ok": true}')
            return ""
        except Exception as exc:  # noqa: BLE001 - any trouble is the answer here
            why = _rest_for(exc)[2]
    return why


class PoolStopped(RuntimeError):
    """The task was cancelled while it was waiting for a model."""


class NoModelError(RuntimeError):
    """Every model in the pool is down, limited or refusing."""


@dataclass
class Slot:
    """One model on one service, and how it has been behaving."""

    service: Service
    key: str = field(repr=False)
    model: str
    sees: bool
    rank: int
    busy: int = 0
    seconds: float = 0.0
    #: Whether `seconds` was measured here, and is not only the usual time.
    timed: bool = False
    #: Text and pictures rest apart: image models are often refused pictures
    #: for a while and still answer text.
    rest_until: dict[bool, float] = field(default_factory=lambda: {False: 0.0, True: 0.0})
    #: Failures since the last answer. Each one doubles the next rest.
    in_a_row: int = 0
    answered: int = 0
    failed: int = 0
    trouble: str = ""

    @property
    def name(self) -> str:
        return f"{self.service.title} {self.model}"

    def planner(self, *, plain: bool = False, **options: Any) -> LLMPlanner:
        planner = LLMPlanner(
            base=_base(self.service, self.key), key=self.key, model=self.model, provider=self.service.provider,
            structured_json=not plain, **options,
        )
        # The pool is the retry: another model answers sooner than this one recovers.
        planner.tries = 1
        planner.timeout = CALL_SECONDS
        planner.sees = self.sees
        planner.extra = dict(self.service.options.get(self.model) or {})
        planner.same_model_only = True
        planner.quick = True
        return planner


_UNREACHED = "could not be reached"
#: How long to keep trying when no service can be reached at all: that is the internet, not the models.
OFFLINE_SECONDS = 12.0


def _rest_for(exc: Exception) -> tuple[float, bool, str]:
    """(seconds to rest, whether the key itself is the problem, plain reason)."""
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        if code in (401, 403) or (code == 400 and WRONG_KEY.search(exc.response.text)):
            return 3600.0, True, "key refused"
        if code == 402:
            return 3600.0, False, "needs payment"
        if code == 429:
            # Google puts it in the body: seconds for a busy minute, hours for a used-up day.
            said = re.search(r'"retryDelay":\s*"([\d.]+)s"', exc.response.text)
            try:
                wait = float(said[1] if said else exc.response.headers.get("retry-after", ""))
            except ValueError:
                wait = 60.0
            return min(3600.0, max(5.0, wait)), False, "rate limited"
        if code >= 500:
            return 30.0, False, "service down"
        return 600.0, False, f"refused the request ({code})"
    if isinstance(exc, httpx.ConnectError):
        return 5.0, False, _UNREACHED
    if isinstance(exc, httpx.TransportError):
        return 30.0, False, "no answer in time"
    if isinstance(exc, PlannerReplyError):
        return 5.0, False, "unusable reply"
    return 30.0, False, type(exc).__name__


class ModelPool:
    def __init__(self, slots: list[Slot]) -> None:
        self.slots = slots
        self._lock = threading.Lock()

    @classmethod
    def from_keys(cls) -> ModelPool:
        slots = []
        for service in SERVICES:
            key = key_for(service)
            if key:
                slots += [
                    Slot(service, key, model, sees, rank, seconds=seconds)
                    for rank, (model, sees, seconds) in enumerate(service.models)
                ]
        return cls(slots)

    def __bool__(self) -> bool:
        return bool(self.slots)

    def _claim(
        self, picture: bool, tried: set[int], prefer: Slot | None,
        known: Mapping[str, step_notes.Standing] = MappingProxyType({}),
    ) -> Slot | None:
        with self._lock:
            now = time.monotonic()
            fit = [
                s for s in self.slots
                if s.rest_until[picture] <= now and id(s) not in tried and (s.sees or not picture)
            ]
            if not fit:
                return None
            # Idle services first, so parallel tasks spread out; then quality; then speed.
            load: dict[str, int] = {}
            for s in self.slots:
                load[s.service.name] = load.get(s.service.name, 0) + s.busy
            # A misread screen costs a wrong click, so there the better model counts for more.
            weight = 3 if picture else 1

            def cost(s: Slot) -> float:
                # What its own jobs taught Orvima about this model in this app, if there is enough of it.
                past = known.get(s.name)
                seconds = past.seconds if past and past.seconds and not s.timed else s.seconds
                behind = LEARNED * weight * step_notes.worse_by(past)
                return 2 * load[s.service.name] + weight * s.rank + seconds / 5 + behind - (0.5 if s is prefer else 0)

            best = min(fit, key=cost)
            best.busy += 1
            return best

    def _rest(self, slot: Slot, exc: Exception, picture: bool) -> None:
        seconds, whole_service, why = _rest_for(exc)
        with self._lock:
            slot.failed += 1
            until = time.monotonic() + min(3600.0, seconds * 2 ** min(slot.in_a_row, 5))
            slot.in_a_row += 1
            limited = why in ("rate limited", "needs payment")
            for s in self.slots:
                if s is slot or (whole_service and s.service is slot.service):
                    for kind in (False, True) if whole_service or limited else (picture,):
                        s.rest_until[kind] = max(s.rest_until[kind], until)
                    s.trouble = why

    def call(
        self,
        fn: Callable[[Slot], T],
        *,
        picture: bool = False,
        prefer: Slot | None = None,
        stopped: Callable[[], bool] = lambda: False,
        timed: bool = True,
        about: str | None = None,
    ) -> tuple[T, Slot]:
        """Run `fn` on the best model that is up; returns its answer and the model.

        `timed=False` when `fn` gives only the start of an answer: that time says nothing about whole ones.
        `about` is the app a step is for: whoever has done well there is asked first."""
        if not self.slots:
            raise NoModelError("no AI keys saved. Add one with: orvima keys add gemini")
        # A step with a picture waits for a model that can see it. Handing it to
        # a blind one would change how the job is done half way through. With no
        # such model at all, a blind one still works by keyboard.
        picture = picture and any(s.sees for s in self.slots)
        known = step_notes.standing(about, picture) if about is not None else {}
        started = time.monotonic()
        deadline = started + MAX_WAIT_SECONDS
        tried: set[int] = set()
        answers: queue.SimpleQueue[tuple[Slot, Any, Exception | None]] = queue.SimpleQueue()
        asked = 0  # still being waited for
        patience = 0.0
        while True:
            if stopped():
                raise PoolStopped("cancelled")
            now = time.monotonic()
            if asked == 0 or (asked < MOST_ASKED and now > patience):
                slot = self._claim(picture, tried, prefer, known)
                if slot is not None:
                    tried.add(id(slot))
                    asked += 1
                    patience = now + (SECOND_OPINION_SECONDS_PICTURE if picture else SECOND_OPINION_SECONDS)
                    ask = (slot, fn, picture, answers, timed)
                    threading.Thread(target=self._ask_one, args=ask, daemon=True).start()
                elif asked == 0:
                    with self._lock:
                        soonest = min(s.rest_until[picture] for s in self.slots if s.sees or not picture)
                        offline = all(s.trouble == _UNREACHED for s in self.slots if s.sees or not picture)
                    if offline and now > started + OFFLINE_SECONDS:
                        raise NoModelError("no AI service could be reached. Check this computer's internet connection")
                    if max(soonest, now) > deadline:
                        raise NoModelError("no free model is available right now: " + self._troubles(picture))
                    tried.clear()
                    time.sleep(min(0.5, max(0.02, soonest - now)))
                    continue
                else:
                    patience = now + 1.0  # nobody else is free yet
            try:
                slot, answer, problem = answers.get(timeout=0.1)
            except queue.Empty:
                continue
            asked -= 1
            if problem is None:
                return answer, slot
            if asked == 0 and time.monotonic() > deadline:
                raise NoModelError("no free model is available right now: " + self._troubles(picture)) from problem

    def _ask_one(
        self, slot: Slot, fn: Callable[[Slot], Any], picture: bool, answers: queue.SimpleQueue, timed: bool = True,
    ) -> None:
        """Ask one model and note how it did, even if a rival has answered by then."""
        started = time.monotonic()
        try:
            answer = fn(slot)
        except Exception as exc:
            self._rest(slot, exc, picture)
            with self._lock:
                slot.busy -= 1
            answers.put((slot, None, exc))
            return
        took = time.monotonic() - started
        with self._lock:
            slot.busy -= 1
            if timed:
                slot.seconds = 0.7 * slot.seconds + 0.3 * took if slot.timed else took
                slot.timed = True
            slot.answered += 1
            slot.in_a_row = 0
            slot.trouble = ""
        answers.put((slot, answer, None))

    def _troubles(self, picture: bool) -> str:
        fit = [s for s in self.slots if s.sees or not picture]
        why = {s.service.title: {o.trouble or "resting" for o in fit if o.service is s.service} for s in fit}
        return ", ".join(
            # One line for a service whose models all have the same trouble, such as a refused key.
            f"{title} ({', '.join(same)})" if len(same) == 1 else ", ".join(
                f"{title} {s.model.split('/')[-1]} ({s.trouble or 'resting'})" for s in fit if s.service.title == title
            )
            for title, same in why.items()
        )

    def ask(self, system: str, user: str, *, stopped: Callable[[], bool] = lambda: False, parse: Any = str) -> Any:
        """One plain question. `parse` may raise PlannerReplyError to try another model."""

        def go(slot: Slot) -> Any:
            return parse(slot.planner(plain=parse is str).reply(system, user))

        return self.call(go, stopped=stopped)[0]

    def status(self) -> list[dict[str, Any]]:
        now = time.monotonic()
        with self._lock:
            return [
                {
                    "service": s.service.title,
                    "model": s.model,
                    "reads_pictures": s.sees,
                    "ready": s.rest_until[False] <= now,
                    "ready_for_pictures": s.sees and s.rest_until[True] <= now,
                    "resting_seconds": max(0, round(max(s.rest_until.values()) - now)),
                    "trouble": s.trouble,
                    "answered": s.answered,
                    "failed": s.failed,
                    "average_seconds": round(s.seconds, 1),
                }
                for s in self.slots
            ]


class PoolPlanner(Planner):
    """A planner whose every step may be answered by a different model."""

    wants_page = True

    def __init__(self, pool: ModelPool, *, stopped: Callable[[], bool] = lambda: False, **options: Any) -> None:
        self._pool = pool
        self._stopped = stopped
        self._options = options
        self._last: Slot | None = None
        #: "service model" for each step, for the record of the run.
        self.used: list[str] = []
        #: The app the next step is for. None when nobody said.
        self.about: str | None = None

    def ask_plain(self, system: str, user: str, *, parse: Any = str) -> Any:
        """A question of its own, with nothing of the job but what is in it."""
        return self._pool.ask(system, user, stopped=self._stopped, parse=parse)

    def decide(self, goal: str, history: list[dict], *, image_b64: str | None = None) -> dict:
        decision, slot = self._pool.call(
            lambda s: s.planner(**self._options).decide(goal, history, image_b64=image_b64),
            picture=bool(image_b64),
            prefer=self._last,
            stopped=self._stopped,
            **({} if self.about is None else {"about": self.about}),
        )
        self._last = slot
        self.used.append(slot.name)
        return decision


_shared: ModelPool | None = None
_shared_keys: tuple[str, ...] = ()
_shared_lock = threading.Lock()


def shared_pool() -> ModelPool:
    """The one pool for this process, rebuilt when a key is added or changed."""
    global _shared, _shared_keys
    keys = tuple(key_for(s) for s in SERVICES)
    with _shared_lock:
        if _shared is None or keys != _shared_keys:
            _shared, _shared_keys = ModelPool.from_keys(), keys
        return _shared


def pool_for_talk() -> ModelPool | None:
    """The pool for chat, calls and meetings. None when the owner named a model of their own: that one is asked."""
    return None if os.environ.get("ORVIMA_LLM_BASE", "").strip() else shared_pool() or None
