"""Sessions + AgentLoop: the "watch your agent work" layer.

A Session owns one browser, a transcript, and an EventBus that streams what
the agent is doing to the UI (tool calls, results, live frames). The AgentLoop
runs one goal as an adaptive loop: snapshot -> planner picks the next single
browse_* action -> execute -> verify -> repeat, until the planner reports done.
Without an LLM key, the demo planner drives the offline site; everything is
runnable in CI and demos.

Concurrency: each Session owns its own BrowserController instance, so multiple
sessions run independently. The SessionStore manages the session registry.
Human takeover: pause/resume + optional approve-before-action gate.
Redaction: password fields and obvious secrets masked in snapshots/transcripts.
"""

from __future__ import annotations

import os
import re
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from typing import Any

from . import tools
from .recovery import classify


class EventBus:
    """Minimal fan-out: emit() puts a message on every subscriber's queue."""

    def __init__(self) -> None:
        self._queues: list[list[dict]] = []
        self._lock = threading.Lock()

    def subscribe(self) -> list[dict]:
        with self._lock:
            q: list[dict] = []
            self._queues.append(q)
            return q

    def unsubscribe(self, q: list[dict]) -> None:
        with self._lock:
            if q in self._queues:
                self._queues.remove(q)

    def emit(self, event: dict) -> None:
        event = {**event, "ts": time.time()}
        with self._lock:
            for q in self._queues:
                if event.get("type") == "frame":
                    # A watcher that cannot keep up needs only the newest picture.
                    q[:] = [e for e in q if e.get("type") != "frame"]
                q.append(event)


#: Words that mark a key as holding a secret. Matched against *whole tokens* of
#: the key name, never as substrings.
#:
#: The previous implementation used ``any(s in key for s in sensitive_keys)``,
#: which is wrong in both directions at once. It destroyed ordinary page content
#: - ``author``, ``keyword``, ``keynote``, ``monkey``, ``authorship`` all contain
#: "auth" or "key" - so a planner reading a blog post saw the author replaced by
#: ***REDACTED***. And it missed ``bearer``, a real credential name, because no
#: entry was "bearer".
#:
#: Whole-token matching gets both right: ``author`` is one token and is not the
#: word "auth"; ``accessToken`` is two and one of them is "token".
_SENSITIVE_WORDS = frozenset(
    {
        # credentials
        "password",
        "passwd",
        "pwd",
        "passphrase",
        "secret",
        "credential",
        "credentials",
        "auth",
        "authorization",
        "bearer",
        "token",
        "key",
        "apikey",
        "privatekey",
        "accesskey",
        "secretkey",
        "sessionid",
        "session",
        "cookie",
        # payment and identity
        "card",
        "creditcard",
        "cardnumber",
        "cvv",
        "cvc",
        "pin",
        "otp",
        "mfa",
        "ssn",
        "seed",
        "mnemonic",
        # anti-CSRF
        "csrf",
        "xsrf",
    }
)

#: A number or a boolean under a sensitive-sounding key is a count or a flag, not
#: a credential. ``token_count: 42`` is information; redacting it destroys it for
#: no security benefit. Real secrets are strings.
_NEVER_A_SECRET = (bool, int, float)


def _key_tokens(key: str) -> list[str]:
    """Split a key into lowercased words.

    Separators (``_``, ``-``, ``.``, spaces) and camelCase boundaries both count,
    so ``api_key``, ``apiKey`` and ``x-api-key`` all yield the token "key".
    """
    tokens: list[str] = []
    for chunk in re.split(r"[^A-Za-z0-9]+", str(key)):
        if not chunk:
            continue
        tokens.extend(
            m.group(0).lower()
            for m in re.finditer(r"[A-Z]+(?![a-z])|[A-Z][a-z]*|[a-z]+|[0-9]+", chunk)
        )
    return tokens


def _is_sensitive_key(key: str, value) -> bool:
    """Whether this field holds a secret."""
    if not any(token in _SENSITIVE_WORDS for token in _key_tokens(key)):
        return False
    # A count, a flag or a measurement is not a credential, even under a name
    # that sounds like one.
    return not isinstance(value, _NEVER_A_SECRET)


def _redact_sensitive(data: dict) -> dict:
    """Redact password fields, API keys, and other secrets from data structures.

    Applied to snapshots, screenshots metadata, and transcript logs before
    they leave the process (e.g., to the UI or an LLM).
    """
    if not isinstance(data, dict):
        return data
    redacted = {}
    for k, v in data.items():
        if _is_sensitive_key(k, v):
            redacted[k] = "***REDACTED***"
        elif isinstance(v, dict):
            redacted[k] = _redact_sensitive(v)
        elif isinstance(v, list):
            redacted[k] = [_redact_sensitive(item) if isinstance(item, dict) else item for item in v]
        else:
            redacted[k] = v
    return redacted


def _redact_html(html: str) -> str:
    """Redact sensitive content in HTML (password fields, etc.)."""
    # Mask password input values
    html = re.sub(
        r'(<input[^>]*type=["\']password["\'][^>]*value=["\'])([^"\']*)(["\'])',
        r"\1***REDACTED***\3",
        html,
        flags=re.IGNORECASE,
    )
    # Mask data-* attributes that look sensitive
    html = re.sub(
        r'(data-(?:password|secret|token|key|auth)=["\'])([^"\']*)(["\'])',
        r"\1***REDACTED***\3",
        html,
        flags=re.IGNORECASE,
    )
    return html


#: Held while a session's status changes, so a cancel and the run cannot pass each other.
_STATUS = threading.Lock()


@dataclass
class Session:
    id: str
    mode: str
    browser: Any
    bus: EventBus = field(default_factory=EventBus)
    status: str = "idle"
    goal: str = ""
    # Empty rather than a default page. A session with no URL should sit at
    # about:blank, not be silently pointed at a fictional storefront because
    # that was the demo's default.
    start_url: str = ""
    transcript: list[dict] = field(default_factory=list)
    created: float = field(default_factory=time.time)
    _loop: AgentLoop | None = None
    _paused: threading.Event = field(default_factory=threading.Event)
    _last_frame: float = 0.0
    #: Has a throwaway profile of its own, so it never holds up the user's.
    own_profile: bool = False

    def __post_init__(self) -> None:
        self._paused.set()

    def __setattr__(self, name: str, value: Any) -> None:
        """A cancel stays. The run writes its own state as it goes, and one such write used to undo a cancel."""
        if name != "status":
            object.__setattr__(self, name, value)
            return
        with _STATUS:
            if self.__dict__.get("status") != "cancelled":
                object.__setattr__(self, name, value)

    def begin(self) -> None:
        """A new run: the only thing that ends a cancel."""
        with _STATUS:
            object.__setattr__(self, "status", "running")

    def pause(self) -> None:
        self._paused.clear()
        self.status = "paused"
        self.bus.emit({"type": "status", "status": self.status})

    def resume(self) -> None:
        self._paused.set()
        self.status = "running"
        self.bus.emit({"type": "status", "status": self.status})

    def log(self, kind: str, **data: Any) -> None:
        row = _redact_sensitive({"kind": kind, **data})
        self.transcript.append(row)
        self.bus.emit({"type": "log", "row": row})

    def maybe_frame(self, force: bool = False) -> None:
        """Stream a screenshot event, throttled to ~1 fps, so the UI stays light."""
        now = time.time()
        if not force and now - self._last_frame < 1.0:
            return
        try:
            shot = self.browser.screenshot()
            self._last_frame = now
            self.bus.emit({"type": "frame", "png_b64": shot["png_b64"]})
        except Exception:
            pass

    def close(self) -> None:
        try:
            self.browser.close()
        except Exception:
            pass
        folder = getattr(self, "_folder", None)
        if folder:
            import shutil  # noqa: PLC0415

            shutil.rmtree(folder, ignore_errors=True)


class AgentLoop:
    """Runs a goal: snapshot -> decide -> act -> verify, until done."""

    def __init__(
        self,
        session: Session,
        planner=None,
        max_steps: int = 20,
        max_attempts: int | None = None,
        gate=None,
        approval_timeout: float = 300.0,
        caller=None,
        remembers: bool = True,
    ):
        """Run a goal under a step budget and a separate attempt budget.

        ``max_steps`` bounds *progress*: how many decisions the planner may make.
        ``max_attempts`` bounds *work*: how many tool calls may actually run,
        retries included. They are separate on purpose - without the split, a
        retry loop spends the step budget and the run ends looking like it made
        progress when it only re-tried the same thing.

        ``gate`` is an optional Sentinel gate (see :mod:`orvima.sentinel_gate`).
        With one, each step is classified and only the actions that warrant it
        wait for a human; without one, every step waits, exactly as before.

        ``caller`` rings the owner's phone when the run stops to ask or ends
        (see :mod:`orvima.task_call`). Pass one only for the owner's own tasks.

        ``remembers`` is False when the goal is not only the user's own words:
        a proved job is found again by its words (see :mod:`orvima.engine`).
        """
        from .planner import planner_for

        self.session = session
        self.max_steps = max_steps
        # Enough headroom to recover from a few failures without letting a stuck
        # loop run forever.
        self.max_attempts = max_attempts if max_attempts is not None else max_steps * 3
        self.attempts = 0
        self.history: list[dict] = []
        self.planner = planner or planner_for(session.mode)
        self.gate = gate
        #: approval verdicts handed back by the API, keyed by request id
        self._approvals: dict[str, bool] = {}
        self._lock = threading.Lock()
        #: how long a run waits for a human before giving up on the step
        self.approval_timeout = approval_timeout
        self.caller = caller
        self.remembers = remembers

    def run(self, goal: str) -> dict:
        result = self._run(goal)
        if self.caller is not None:
            self.caller.finished(result, self.history)
        return result

    def _run(self, goal: str) -> dict:
        sess = self.session
        sess.goal = goal
        sess.begin()
        sess.bus.emit({"type": "status", "status": "running"})
        sess.log("goal", goal=goal)

        asked = goal if self.caller is None else self.caller.told(goal)
        # Try Errands recipe match first (no generative planning needed).
        errand_result = self._try_errand(goal)
        if errand_result is not None:
            return errand_result
        from .engine import in_session  # noqa: PLC0415

        if in_session.wanted():
            return in_session.run(self, goal, asked, remembers=self.remembers)

        try:
            for step in range(1, self.max_steps + 1):
                # Operator pause control, not an approval gate: _paused starts
                # signalled, so this returns immediately unless somebody pauses
                # the run. Authorisation is _authorise's job, below.
                while not sess._paused.wait(0.25):
                    if sess.status == "cancelled":
                        break
                if sess.status == "cancelled":
                    return self._cancelled(step - 1, goal)
                decision = self.planner.decide(asked, self.history)
                if sess.status == "cancelled":
                    # Cancelled while the model was thinking: do not act on it.
                    return self._cancelled(step - 1, goal)
                if decision.get("done"):
                    summary = decision.get("summary", "done")
                    if decision.get("failed"):
                        raise RuntimeError(summary)
                    sess.log("summary", summary=summary)
                    sess.status = "done"
                    sess.bus.emit({"type": "status", "status": "done"})
                    sess.maybe_frame(force=True)
                    return {
                        "ok": True,
                        "steps": step,
                        "attempts": self.attempts,
                        "goal": goal,
                        "summary": summary,
                    }

                name = decision["tool"]
                args = decision.get("args", {})

                # Only a person can say "the user asked for this". The planner
                # reads web pages, and a page can tell it to add this flag, so
                # its own claim is dropped instead of lifting the gate.
                if args.pop("user_requested", None) is not None:
                    sess.log("ignored_override", step=step, tool=name)

                if not self._authorise(step, name, args):
                    if sess.status == "cancelled":
                        return self._cancelled(step, goal)
                    # The gate asked a human and the answer was no. Not an
                    # error: the run ends cleanly, because "I will not do that"
                    # is a complete answer to "do this task".
                    sess.status = "denied"
                    sess.bus.emit({"type": "status", "status": sess.status})
                    sess.log("denied", step=step, tool=name, reason="approval refused")
                    return {
                        "ok": False,
                        "denied": True,
                        "steps": step,
                        "attempts": self.attempts,
                        "goal": goal,
                        "summary": f"stopped at step {step}: {name} was not approved",
                    }

                result = self._attempt(step, name, args)

                if result.get("ok") is not True:
                    verdict = classify(
                        result.get("error", "unknown"), tool=name, args=args
                    )
                    sess.log("recovery", step=step, tool=name, **asdict(verdict))

                    if not verdict.retryable:
                        # Irreversible, fatal, or simply not understood. Ending
                        # here is the safe choice: a duplicated action is worse
                        # than a failed run.
                        raise RuntimeError(
                            f"step {step} ({name}) failed and will not be retried "
                            f"[{verdict.cls.value}: {verdict.reason}]: "
                            f"{result.get('error', 'unknown')}"
                        )

                    # Transient. Hand the fresh page state back to the planner
                    # and let it choose again - re-snapshotting here is what
                    # turns a dead ref into a usable one.
                    self._refresh_after_failure(name, args)
                    continue

            raise RuntimeError(f"did not finish in {self.max_steps} steps")
        except Exception as exc:
            sess.status = "error"
            sess.bus.emit({"type": "status", "status": "error"})
            sess.log("error", error=str(exc))
            return {"ok": False, "error": str(exc)}

    def _cancelled(self, steps: int, goal: str) -> dict:
        sess = self.session
        sess.bus.emit({"type": "status", "status": "cancelled"})
        sess.log("cancelled", step=steps)
        return {
            "ok": False,
            "cancelled": True,
            "steps": steps,
            "attempts": self.attempts,
            "goal": goal,
            "summary": "cancelled",
        }

    def _try_errand(self, goal: str) -> dict | None:
        """Consult Errands' recipe registry before any generative planning.

        Returns a result dict when a recipe matched and ran (or refused),
        None when no recipe matched and the normal planner loop should run.
        """
        recipes_dir = os.environ.get("ORVIMA_RECIPES_DIR", "")
        if not recipes_dir:
            import pathlib
            recipes_dir = str(pathlib.Path.home() / ".orvima" / "recipes")
        try:
            import errands
        except ImportError:
            return None
        try:
            errands_list = errands.load_dir(recipes_dir)
        except Exception:
            return None
        if not errands_list:
            return None
        try:
            from errands.orvima_bridge import runner_for
        except Exception:
            return None
        try:
            runner, browser, gate = runner_for(
                self.session.browser, errands_list,
                session_id=self.session.id,
                classifier_mode=os.environ.get("ORVIMA_SENTINEL_MODE", "off"),
                approval_timeout=self.approval_timeout,
                on_event=self.session.bus.emit,
            )
            result = runner.run_goal(goal, errands_list)
        except Exception as exc:
            self.session.log("errand_error", error=str(exc))
            return None
        # Map errands result to orvima result shape
        sess = self.session
        if result.state.value == "refused":
            sess.status = "denied"
            sess.bus.emit({"type": "status", "status": sess.status})
            sess.log("refused", tool="", reason=result.refused or result.reason,
                     code=result.refused or "no_match")
            # Surface refusal code to UI
            sess.bus.emit({"type": "refused", "code": result.refused or "no_match",
                           "reason": result.reason or result.refused})
            return {"ok": False, "denied": True, "summary": result.refused or result.reason,
                    "steps": len(result.steps), "attempts": self.attempts, "goal": goal}
        if result.state.value == "done":
            summary = f"errand {result.errand} done: {len(result.steps)} steps"
            sess.log("summary", summary=summary)
            sess.status = "done"
            sess.bus.emit({"type": "status", "status": "done"})
            sess.maybe_frame(force=True)
            return {"ok": True, "steps": len(result.steps), "attempts": self.attempts,
                    "goal": goal, "summary": summary, "via": "errand"}
        # Other states (failed, abandoned) - fall through
        return None

    def _withdraw(self, request_id: str) -> None:
        """Do not leave a question on the user's list once this run has stopped waiting."""
        withdraw = getattr(self.gate, "withdraw", None)
        if withdraw is not None:
            withdraw(request_id)

    def _authorise(self, step: int, name: str, args: dict, user_requested: bool = False) -> bool:
        """Consult the gate. True = run it, False = a human said no.

        **No gate means fully unattended.** Every action runs without being
        judged. That is deliberate: ``bench.py`` and ``cli.py`` construct a loop
        with no gate and expect an autonomous run, and refusing there would break
        both.

        It used to be documented here as "the original behaviour where the pause
        event at the top of the loop is the only gate". That was false, and
        falsely reassuring in the worst way, because it described a safety net
        that does not exist. ``Session.__post_init__`` calls
        ``self._paused.set()``, so ``_paused.wait()`` returns immediately on
        every step - it is an operator pause control for a live run, not an
        approval gate.

        The consequence is that anything which *should* have a gate but ends up
        without one is running with no protection whatsoever. So the paths that
        supply a gate must never quietly yield ``None``: ``api.get_gate``
        returns a gate that refuses everything when the real one cannot be
        built, and only the explicit ``ORVIMA_SENTINEL=off`` disables gating -
        which is reported through ``api.gate_status`` instead of being silent.

        When the gate asks for approval, the run blocks here until the API posts
        a verdict via :meth:`resolve_approval`. There is no timeout on purpose:
        this is a purchase decision, and answering it in thirty seconds by reflex
        is worse than waiting. The API can cancel the run to unblock.

        ``user_requested`` models a strong, explicit user order (Jev's
        ``user_requested`` semantics). It can lift an outward-risk action from
        ask→allow, but it can NEVER lift a destructive-risk denial.
        """
        if self.gate is None:
            return True

        sess = self.session
        # plan text flows through to the gate (sentinel's plan-aware escalation).
        plan_text = args.pop("plan", "") if isinstance(args, dict) else ""
        from .sentinel_gate import with_label  # noqa: PLC0415

        judged = with_label(getattr(sess, "browser", None), name, args) if isinstance(args, dict) else args
        result = self.gate.check(name, judged, session_id=sess.id, user_requested=user_requested, plan=plan_text)
        sess.log("gate", step=step, tool=name, **result.as_log())
        sess.bus.emit({"type": "gate", "step": step, "tool": name, **result.as_log()})
        if result.allowed:
            return True
        return self._ask_person(step, name, args, judged, result)

    def _ask_person(self, step: int, name: str, args: dict, judged: dict, result: Any) -> bool:
        """Put a held step before a person and wait. True only for a yes that still fits the page."""
        from .sentinel_gate import with_label  # noqa: PLC0415

        sess = self.session
        request_id = self.gate.request_approval(
            sess.id, name, judged, result, self._safe_snapshot()
        )
        sess.status = "awaiting_approval"
        sess.bus.emit(
            {
                "type": "approval_required",
                "request_id": request_id,
                "step": step,
                "tool": name,
                "args": args,
                "risk": result.risk,
                "reason": result.reason,
            }
        )
        sess.log("approval_requested", step=step, tool=name, request_id=request_id)
        answered = None
        if self.caller is not None:
            answered = self.caller.waiting(name, str(judged.get("target_label") or ""), result.reason)
        approved = self._wait_for_answer(step, request_id)
        if answered is not None:
            answered(approved)

        if approved is None:
            return False
        if not approved:
            sess.status = "running"
            sess.bus.emit({"type": "status", "status": sess.status})
            sess.log("approval_resolved", step=step, request_id=request_id, approved=False)
            return False

        # Approved - but "approved" referred to the page as it was when the
        # request was queued, which may be minutes ago. Classify once more
        # against the page as it is now, so an approval cannot be spent on an
        # element that has since been replaced.
        now = with_label(getattr(sess, "browser", None), name, args) if isinstance(args, dict) else args
        extra = {"approved_args": judged} if now != args or judged != args else {}
        recheck = self.gate.revalidate(sess.id, name, now, approved_risk=result.risk, **extra)
        sess.log("gate_recheck", step=step, tool=name, **recheck.as_log())
        if not recheck.allowed:
            sess.log(
                "approval_invalidated",
                step=step,
                request_id=request_id,
                risk=recheck.risk,
                reason=recheck.reason,
            )
            return False

        sess.status = "running"
        if sess.status == "cancelled":  # after the yes, before the step
            sess.log("approval_abandoned", step=step, request_id=request_id, why="cancelled")
            return False
        sess.bus.emit({"type": "status", "status": sess.status})
        sess.log("approval_resolved", step=step, request_id=request_id, approved=True)
        return True

    def _wait_for_answer(self, step: int, request_id: str) -> bool | None:
        """The human's yes or no, or None if there was no answer to act on."""
        sess = self.session
        # Bounded wait. The loop previously ran until a verdict arrived or the
        # session was explicitly cancelled, which meant a session deleted out
        # from under it - `store.delete()` never sets `cancelled` - left this
        # thread spinning at 20 Hz for the life of the process. A run that is
        # nobody's business any more should stop being anybody's business.
        deadline = time.monotonic() + self.approval_timeout
        gone_since = None
        while True:
            with self._lock:
                if request_id in self._approvals:
                    return self._approvals.pop(request_id)
            if sess.status in ("cancelled", "error", "done"):
                sess.log("approval_abandoned", step=step, request_id=request_id, why=sess.status)
                self._withdraw(request_id)
                return None
            if self.gate is not None:
                # Leaving the queue is not itself a signal: `resolve()` pops the
                # request before this loop wakes, so an answered request looks
                # identical to an expired one from here. The gate records which
                # it was.
                if self.gate.lapsed(request_id):
                    sess.log("approval_expired", step=step, request_id=request_id)
                    return None
                if not any(r.id == request_id for r in self.gate.pending(sess.id)):
                    # Whoever answers takes it off the list first and tells this run second.
                    # Dropping it in between turned a yes into "was not approved".
                    gone_since = gone_since or time.monotonic()
                    if time.monotonic() - gone_since > 2.0:
                        sess.log("approval_dropped", step=step, request_id=request_id)
                        return None
            if time.monotonic() > deadline:
                sess.log(
                    "approval_timeout",
                    step=step,
                    request_id=request_id,
                    timeout=self.approval_timeout,
                )
                self._withdraw(request_id)
                return None
            time.sleep(0.05)

    def resolve_approval(self, request_id: str, approved: bool) -> bool:
        """Hand a verdict back to a blocked run. True if it was waiting."""
        with self._lock:
            if request_id not in self._approvals:
                # Record it anyway: the run may not have reached the wait yet.
                self._approvals[request_id] = approved
            return True

    def _safe_snapshot(self) -> dict | None:
        """Snapshot for the approval dialog, tolerating a page that is gone."""
        if self.gate is None:
            return None
        try:
            return self.session.browser.snapshot()
        except Exception:
            return None

    def _attempt(self, step: int, name: str, args: dict) -> dict:
        """Run one tool once, honouring the attempt budget.

        The attempt budget is checked here rather than in ``run`` because a retry
        loop must not be able to spend the whole step budget re-trying.
        """
        sess = self.session
        if self.attempts >= self.max_attempts:
            raise RuntimeError(
                f"attempt budget exhausted ({self.max_attempts} tool calls) - "
                "the run is not making progress"
            )
        self.attempts += 1
        sess.log("tool_call", step=step, attempt=self.attempts, tool=name, args=args)
        try:
            result = self._run_tool(name, args)
        except Exception as exc:  # keep the UI informed on bad args
            result = {"ok": False, "error": str(exc)}
        sess.log("tool_result", step=step, result=result)
        self.history.append(
            {
                "kind": "tool",
                "step": step,
                "attempt": self.attempts,
                "tool": name,
                "args": args,
                "result": result,
            }
        )
        # Without this the planner is shown the page from before its own action:
        # the field it just filled still looks empty, so it fills it again.
        if result.get("ok") is True and name != "browse_snapshot" and getattr(self.planner, "wants_page", False):
            try:
                self.history[-1]["page"] = self.session.browser.snapshot()
            except Exception:  # mid-navigation; the planner can still ask for one
                pass
        sess.maybe_frame()
        return result

    def _refresh_after_failure(self, name: str, args: dict) -> None:
        """Put current page state back in front of the planner after a failure.

        Skipped when the action that failed was itself a read, so a failed
        ``browse_snapshot`` does not trigger another one.
        """
        if name in ("browse_snapshot", "browse_list_tabs", "browse_extract"):
            return
        try:
            self._attempt(self.history[-1]["step"] if self.history else 0, "browse_snapshot", {})
        except RuntimeError:
            raise
        except Exception:
            # A snapshot that also fails is not itself a reason to give up; the
            # planner still gets the error from the action that did fail.
            pass

    def _run_tool(self, name: str, args: dict) -> dict:
        return tools.call_tool(self.session.browser, name, args)


# -------------------------------------------------------------- store -------

class SessionStore:
    def __init__(self) -> None:
        self._sessions: dict[str, Session] = {}
        self._lock = threading.Lock()

    def _free_the_profile(self) -> None:
        """Make room for a new real browser: one profile can be open only once.

        A finished session keeps its browser so its last page can be looked at.
        That must not stop the next one from starting, but a session still in
        use is never taken over.
        """
        for old in self.list():
            if old.own_profile or not isinstance(old.browser, ThreadedBrowser) or old.browser._closed:
                continue
            if old.status in ("done", "denied", "error", "cancelled"):
                old.close()
            else:
                from .errors import BrowserError

                raise BrowserError(
                    f"session {old.id} is still using the browser ({old.status}). Finish or delete it first, "
                    "or set ORVIMA_PROFILE to another folder for a separate browser."
                )

    def create(self, mode: str, start_url: str = "", goal: str = "") -> Session:
        if mode != "demo" and not os.environ.get("ORVIMA_ATTACH"):
            self._free_the_profile()
        sess = Session(
            id=str(uuid.uuid4()),
            mode=mode,
            browser=_make_browser(mode, start_url),
            start_url=start_url,
        )
        with self._lock:
            self._sessions[sess.id] = sess
        return sess

    def create_private(self) -> Session:
        """A session in a new, empty, unseen browser: signed in to nothing.

        Any number can run at once, next to the user's own.
        """
        import shutil  # noqa: PLC0415
        import tempfile  # noqa: PLC0415

        from .browser import BrowserController  # noqa: PLC0415
        from .browser_helpers import detect_channel  # noqa: PLC0415

        folder = tempfile.mkdtemp(prefix="orvima-private-")

        def launch() -> Any:
            controller = BrowserController(profile_dir=folder)
            # Set here because ORVIMA_HEADLESS and ORVIMA_ATTACH, which are about
            # the user's own browser, would otherwise win.
            controller._headless, controller._attach, controller._channel = True, None, detect_channel()
            controller.start()
            return controller

        browser = ThreadedBrowser(launch)
        try:
            browser.start()
        except BaseException:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        sess = Session(id=str(uuid.uuid4()), mode="real", browser=browser, own_profile=True)
        sess._folder = folder  # type: ignore[attr-defined]
        with self._lock:
            self._sessions[sess.id] = sess
        return sess

    def get(self, session_id: str) -> Session:
        from .errors import SessionNotFoundError

        with self._lock:
            sess = self._sessions.get(session_id)
        if sess is None:
            raise SessionNotFoundError(f"unknown session {session_id!r}")
        return sess

    def list(self) -> list[Session]:
        with self._lock:
            return list(self._sessions.values())

    def delete(self, session_id: str) -> None:
        with self._lock:
            sess = self._sessions.pop(session_id, None)
        if sess is not None:
            # A run may still be going; without this it carries on, unseen.
            sess.status = "cancelled"
            sess.close()

    def close_all(self) -> None:
        for sess in list(self._sessions.values()):
            sess.close()


class LazyBrowser:
    """The session's browser, or one opened on first use if it has none.

    It used to open its own every time. The session already had one on the same
    profile, and a profile can only be open once, so real MCP calls failed.
    """

    #: Shared by all of them: every tool group has a LazyBrowser of its own, and they need the same browser.
    _opening = threading.Lock()

    def __init__(self, session: Session) -> None:
        self._session = session
        self._browser = None

    def resolve(self) -> Any:
        if self._browser is None:
            with self._opening:
                if getattr(self._session, "browser", None) is None:
                    self._session.browser = _make_browser(self._session.mode, self._session.start_url)
                self._browser = self._session.browser
        return self._browser

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):
            raise AttributeError(name)
        return getattr(self.resolve(), name)

    def close(self) -> None:
        browser = self._browser
        self._browser = None
        if browser is not None:
            try:
                browser.close()
            except Exception:  # pragma: no cover - best-effort cleanup
                pass


class ThreadedBrowser:
    """Runs every call to a browser on the one thread that created it.

    Playwright's sync API only works on its own thread. A session is created by
    an HTTP request, driven by the agent's thread, photographed by another
    request and inspected by the gate, so without this a real session failed as
    soon as a second thread touched it.
    """

    def __init__(self, factory: Any) -> None:
        self._factory = factory
        self._real: Any = None
        #: On another page than the caller last saw, because the tab or the browser was closed.
        self._moved = False
        self._closed = False
        self._owner: int | None = None
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="orvima-browser")

    def _on_owner(self, fn: Any) -> Any:
        if threading.get_ident() == self._owner:
            return fn()  # already there: queueing would wait for itself
        if self._closed:
            from .errors import BrowserError

            raise BrowserError("the browser for this session is closed")
        return self._pool.submit(fn).result()

    #: Calls that show the caller the page it is on, and calls that change nothing.
    _LOOKS = frozenset({"snapshot", "navigate", "extract", "open_tab", "switch_tab"})
    #: Calls that still work on Orvima's own approval page: the ones that get away from it.
    _LEAVES = frozenset({"navigate", "open_tab", "switch_tab", "list_tabs", "close_tab"})
    _PASSIVE = frozenset({"words_on_target", "in_text_box", "screenshot", "list_tabs", "eval_audit_trail"})

    def _target(self, call: str = "") -> Any:
        if call and callable(getattr(type(self._real), "check_page", None)):
            self._moved = self._real.check_page() or self._moved
            if call not in self._LEAVES and not self._real.gone and self._real.shows_approvals():
                from .api_access import APPROVAL_PAGE_REFUSED
                from .errors import BrowserError

                raise BrowserError(f"{APPROVAL_PAGE_REFUSED} Go to another page or tab.")
        if getattr(self._real, "gone", False) is True:
            # The browser was closed, crashed or updated itself. Open it again.
            self._moved = True
            dead, self._real = self._real, None
            try:
                dead.close()
            except Exception:  # noqa: BLE001 - it is already gone
                pass
        if self._real is None:
            self._owner = threading.get_ident()
            self._real = self._factory()
        if self._moved and call and call not in self._PASSIVE:
            self._moved = False
            if call not in self._LOOKS:
                from .errors import BrowserError

                raise BrowserError(
                    "the page Orvima was working on was closed, so nothing was done. "
                    "Orvima is on another page now: take a snapshot, then go on from there."
                )
        return self._real

    def start(self) -> None:
        """Open the browser now, so a failure to launch is reported here."""
        try:
            self._on_owner(self._target)
        except BaseException:
            self._closed = True
            self._pool.shutdown(wait=False)
            raise

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):
            raise AttributeError(name)
        value = self._on_owner(lambda: getattr(self._target(), name))
        if not callable(value):
            return value

        def call(*args: Any, **kwargs: Any) -> Any:
            return self._on_owner(lambda: self._once_more(name, args, kwargs))

        return call

    def _once_more(self, name: str, args: tuple, kwargs: dict) -> Any:
        """The call. A look that failed because the browser closed under it is done again, in one that is open.

        A step that failed that way is not: nobody knows how far it got, and the page is another one now.
        """
        from .errors import BrowserError

        try:
            return getattr(self._target(name), name)(*args, **kwargs)
        except BrowserError:
            check = getattr(type(self._real), "check_page", None)
            if not callable(check) or not self._real.check_page():
                raise
            self._moved = True
            if name == "snapshot":
                return getattr(self._target(name), name)(*args, **kwargs)
            if name in self._LOOKS or name in self._PASSIVE:
                raise
            self._target()  # open again, so that the caller can look
            self._moved = False  # said here
            raise BrowserError(
                "the page Orvima was working on closed during this step, so it may not have been done. "
                "Orvima is on another page now: take a snapshot, then go on from there."
            ) from None

    def close(self) -> None:
        if self._closed:
            return
        done = None
        if self._real is not None:
            done = self._pool.submit(self._real.close)
        self._closed = True
        self._pool.shutdown(wait=False)
        if done is not None:
            # An action in progress finishes first; do not wait for it forever.
            done.result(timeout=20)


def _make_browser(mode: str, start_url: str = "") -> Any:
    if mode == "demo":
        from .demo import DemoBrowser

        return DemoBrowser()
    from .browser import BrowserController

    # Precedence: the URL the caller asked for, then ORVIMA_START_URL, then the
    # browser's own default. Previously this read only the env var, so
    # POST /api/sessions with start_url set was ignored and every real session
    # began at example.com regardless of what the client requested.
    target = start_url or os.environ.get("ORVIMA_START_URL", "") or ""

    def launch() -> Any:
        controller = BrowserController(base_url=target) if target else BrowserController()
        controller.start()
        return controller

    browser = ThreadedBrowser(launch)
    browser.start()
    return browser
