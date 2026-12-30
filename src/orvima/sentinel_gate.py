"""Sentinel-gated approvals: ask a human only when the action warrants it.

Why this exists
---------------
An approval prompt on every step is safe and useless: a snapshot and a "place
your order" click get the same treatment, so the gate trains people to approve
without reading. This module makes the gate *conditional*, so it is asked about
the actions that deserve attention and left alone otherwise.

There was never a per-step human approval gate underneath this one to fall back
on. `Session.__post_init__` sets the `_paused` event, so the `wait()` at the top
of the run loop returns immediately; it is an operator pause control for a live
run, not a check. So "no gate" means **fully unattended**, and the callers that
supply a gate are responsible for never quietly omitting one - see
`api.get_gate`, which returns a refusing gate rather than `None` when this
module cannot be built.

Design commitments
------------------
1. **Optional dependency.** orvima runs with no Sentinel installed. Import is
   lazy and failure is a normal mode, not a crash.
2. **Fail closed, loudly.** If Sentinel is present but misbehaving - throws,
   times out, returns nonsense - the action is *not* auto-approved. The gate
   reports why. A classifier bug must never become permission. This holds at
   every layer: the gate refuses when its policy is missing, and `api.get_gate`
   refuses when *this module* is missing, so the chain has no permissive end.
3. **No LLM, no network on the decision path.** The default configuration
   (`classifier_mode=off`) decides in ~0.1 ms with pure string matching and
   cannot be taken offline by a model that failed to load.
4. **Every decision is auditable.** Verdicts land in the session transcript with
   the risk, the reason, and what the classifier thought.

Ref-resolution note
-------------------
orvima addresses elements by `ref` (e12) as well as CSS selector, and its own
docstrings recommend refs. A ref carries no text, so this module snapshots the
page to resolve it - and because orvima renumbers refs on every snapshot by
document order, it also detects when an element has *moved* since the agent last
saw it. That case is always escalated: the decision was made about one button
and the click would land on another.
"""

from __future__ import annotations

import json
import re
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import unquote

from . import google_apps, skills, work_record

__all__ = [
    "ApprovalRequest",
    "GateResult",
    "SentinelGate",
    "make_gate",
]


#: Risk tiers, least to most severe. Mirrors Sentinel's ordering so a decision
#: recorded as "outward" can be compared against one that now reads "destructive".
_RISK_ORDER = ("safe", "low", "outward", "destructive")


@dataclass
class ApprovalRequest:
    """A decision the agent would like to make, and needs a yes/no on."""

    id: str
    session_id: str
    tool: str
    args: dict
    risk: str
    reason: str
    #: everything a human needs to judge without reading the code
    detail: dict = field(default_factory=dict)
    #: the page and element this was asked about; None if the element is gone
    where: str | None = ""
    created: float = field(default_factory=time.time)

    def public(self) -> dict:
        return {
            "id": self.id,
            "session_id": self.session_id,
            "tool": self.tool,
            # Shown on the phone and the control page, where whoever looks on can read it.
            "args": {k: "***" if v and k == "password" else v for k, v in self.args.items()},
            "risk": self.risk,
            "reason": self.reason,
            "detail": self.detail,
            "created": self.created,
        }


@dataclass
class GateResult:
    """Outcome of consulting the gate."""

    allowed: bool
    #: True when a human must answer, and has not yet
    pending: bool = False
    risk: str = "unknown"
    reason: str = ""
    confidence: float = 0.0
    #: calibrated 0.0-1.0 chance this action would be approved by a similar past decision
    probability: float = 0.0
    #: True when Sentinel was unavailable or errored; the action is NOT approved
    degraded: bool = False
    classifier_said: str | None = None

    def as_log(self) -> dict:
        return {
            "allowed": self.allowed,
            "pending": self.pending,
            "risk": self.risk,
            "reason": self.reason,
            "confidence": round(self.confidence, 4),
            "probability": round(self.probability, 4),
            "degraded": self.degraded,
            "classifier_said": self.classifier_said,
        }


_FIRST_PARTY_POLICY_MAP: dict[str, str] = {
    "android_devices": "browse_list_tabs",
    "android_list_apps": "browse_list_tabs",
    "android_snapshot": "browse_snapshot",
    "android_device_status": "browse_snapshot",
    "android_notifications": "browse_snapshot",
    "android_screenshot": "browse_screenshot",
    "android_scroll": "browse_scroll",
    "android_swipe": "browse_scroll",
    "android_open_app": "browse_navigate",
    "android_open_settings": "browse_navigate",
    "android_open_url": "browse_navigate",
    "android_tap": "browse_click",
    "android_long_press": "browse_click",
    "android_tap_xy": "browse_click",
    "android_type": "browse_type",
    "android_clipboard": "browse_type",
    "android_volume": "browse_select",
    "android_key": "browse_press",
    "desktop_peers": "browse_list_tabs",
    "desktop_open": "browse_navigate",
    "desktop_read_link": "browse_navigate",
    "desktop_search_web": "browse_snapshot",
    "desktop_google_read": "browse_snapshot",
    "desktop_google_add": "browse_snapshot",
    "desktop_snapshot": "browse_snapshot",
    "desktop_screenshot": "browse_screenshot",
    "desktop_scroll": "browse_scroll",
    "desktop_click": "browse_click",
    "desktop_type": "browse_type",
    "desktop_hotkey": "browse_press",
    # They show something to the person at the screen and change nothing.
    "screen_point": "browse_snapshot",
    "screen_draw": "browse_snapshot",
    "screen_clear": "browse_snapshot",
}


def _map_tool_for_policy(tool: str, args: Mapping[str, Any] | None) -> tuple[str, dict[str, Any]]:
    """Map Orvima's native Android/Desktop tools onto Sentinel's baseline schema."""
    raw_args = dict(args or {})
    mapped = _FIRST_PARTY_POLICY_MAP.get(tool)
    if not mapped:
        return tool, raw_args
    if tool.startswith("screen_"):
        # Its words are a note for the person to read, not a button that gets pressed: pointing at "Pay" pays nothing.
        return mapped, {}

    normalized = dict(raw_args)
    if tool in ("android_tap", "android_long_press", "desktop_click") and not normalized.get("selector"):
        label = (
            normalized.get("target_label")
            or normalized.get("target")
            or (f"({normalized.get('x')},{normalized.get('y')})" if "x" in normalized and "y" in normalized else "")
        )
        if label:
            normalized["selector"] = str(label)
    elif tool in ("android_type", "android_clipboard", "desktop_type") and not normalized.get("selector"):
        label = normalized.get("target_label") or normalized.get("target") or "input"
        normalized["selector"] = str(label)
    elif tool in ("android_open_app", "android_open_settings", "android_open_url", "desktop_open"):
        app = str(
            normalized.get("url")
            or normalized.get("target")
            or normalized.get("panel")
            or normalized.get("package_or_name")
            or normalized.get("app")
            or ""
        ).strip()
        if app:
            normalized.setdefault("url", app if "://" in app else f"app://{app}")
            normalized.setdefault("selector", app)
    elif tool in ("android_key", "desktop_hotkey"):
        keys = normalized.get("keys") or normalized.get("key") or ""
        if isinstance(keys, (list, tuple)):
            keys = "+".join(str(k) for k in keys)
        if keys:
            normalized["key"] = str(keys)
            normalized.setdefault("selector", str(keys))
    return mapped, normalized


#: Keys that only move around, edit reversibly or look at things.
_HARMLESS_KEYS = frozenset(
    {
        "ctrl+c", "ctrl+v", "ctrl+z", "ctrl+y", "ctrl+a", "ctrl+f", "ctrl+l", "ctrl+t", "ctrl+w",
        "ctrl+tab", "ctrl+shift+tab", "ctrl+plus", "ctrl+minus", "ctrl+0", "alt+tab", "alt+left", "alt+right",
        "tab", "shift+tab", "esc", "escape", "up", "down", "left", "right", "home", "end",
        "ctrl+home", "ctrl+end", "pageup", "pagedown",
        "pgup", "pgdn", "f5", "f11", "win", "win+d", "win+tab", "backspace",
        # Starts a picture of the screen, or puts the window in front elsewhere. Nothing is closed or sent.
        "win+shift+s", "win+printscreen", "win+left", "win+right", "win+up",
        "ctrl+b", "ctrl+i", "ctrl+u",
        "back", "recents", "volume_up", "volume_down", "wakeup",
    }
)
_DANGEROUS_TEXT = re.compile(
    r"\brm\s+-[a-z]*[rf]|\bdel\s+/|\brmdir\b|\bremove-item\b|\bformat(-volume)?\s+[a-z]:|\bmkfs|\bdd\s+if=|"
    r"\bshutdown\b|\breg\s+delete\b|\bdrop\s+(table|database)\b|\|\s*(sh|bash|iex)\b|\biex\b|\binvoke-expression\b|"
    r"-enc(odedcommand)?\s",
    re.I,
)
_KNOWN_APPS = frozenset(
    {
        "youtube", "google", "github", "calculator", "calc", "notepad", "settings", "explorer", "files",
        "edge", "chrome", "msedge", "spotify", "discord", "brave", "firefox", "opera", "vivaldi",
    }
)
_WEB_TARGET = re.compile(r"^(https?://\S+|[a-z0-9.-]+\.(com|org|net|io|in|dev|ai)(/\S*)?)$", re.I)


#: These open this computer's microphone. A whole spoken conversation (`voice_call_local`) is one question.
MICROPHONE_TOOLS = frozenset(
    {"voice_listen", "voice_call_listen", "voice_call_local", "voice_call_record", "voice_call_answer"}
)


def _device_risk(tool: str, args: Mapping[str, Any] | None, plan: str = "") -> tuple[str, str] | None:
    """`(risk, reason)` when a PC or phone action needs a human, else None.

    The policy judges a browser click by the words on the element. A desktop
    click is only a pair of coordinates, so there are no words, and "nothing
    alarming found" used to read as "safe". Not knowing is a reason to ask.
    """
    if tool in MICROPHONE_TOOLS:
        return "outward", "this turns on the microphone, and everyone in the room can be heard"
    if not tool.startswith(("desktop_", "android_")):
        return None
    a = dict(args or {})
    if tool in google_apps.TOOL_NAMES:
        return google_apps.risk(tool, a, plan)
    label = str(a.get("target_label") or "").strip()
    if tool in ("desktop_click", "android_tap_xy") and not label:
        return "outward", "this clicks a screen position without saying what is there"
    if tool in ("android_tap", "android_long_press") and not label:
        if re.fullmatch(r"a?\d*", str(a.get("target") or "").strip()):
            return "outward", "this taps an element whose label is unknown"
    if tool == "android_swipe":
        try:
            moved = max(abs(int(a["x2"]) - int(a["x1"])), abs(int(a["y2"]) - int(a["y1"])))
        except (KeyError, TypeError, ValueError, OverflowError):
            moved = 0
        if moved < 60:  # a finger that hardly moves presses
            return "outward", "this swipe stays in place, so it presses what is there"
    if tool in ("desktop_type", "android_type"):
        text = str(a.get("text") or "")
        if _DANGEROUS_TEXT.search(text):
            return "destructive", "the text looks like a destructive command"
        if a.get("submit") or "\n" in text or "\r" in text:
            return "outward", "this types and presses Enter, which can send, pay or run something"
    if tool in ("desktop_hotkey", "android_key"):
        keys = a.get("keys") or a.get("key") or ""
        parts = keys if isinstance(keys, (list, tuple)) else re.split(r"[+\s]+", str(keys))
        combo = "+".join(str(k).strip().lower() for k in parts if str(k).strip())
        if combo not in _HARMLESS_KEYS and not (tool == "android_key" and combo == "home"):
            return "outward", f"pressing {combo or 'an unnamed key'} can send, close or delete something"
    if tool == "desktop_open":
        target = str(next((a[k] for k in ("target", "app", "url", "name", "application") if a.get(k)), "")).strip()
        if target.lower() not in _KNOWN_APPS and not _WEB_TARGET.match(target) and not skills.address(target):
            return "outward", f"this starts {target or 'an unnamed program'}, which is not a known app or website"
    return None


#: Verbs that commit to something when they are what a button says. The policy
#: needs a phrase such as "delete account", but most buttons are one word.
_COMMITTING_VERBS = frozenset(
    """
    delete remove erase wipe destroy discard send submit confirm pay buy purchase order book reserve
    transfer withdraw donate post publish tweet reply share invite merge deploy release approve accept
    agree authorize authorise allow grant revoke sign subscribe unsubscribe deactivate leave block report
    eliminar borrar enviar comprar pagar confirmar aceptar publicar
    supprimer envoyer acheter payer confirmer accepter publier
    l\u00f6schen senden kaufen bezahlen best\u00e4tigen akzeptieren
    excluir apagar aceitar elimina invia acquista paga conferma accetta
    trash terminate unfriend bid upgrade checkout uninstall
    pedir commander valider bestellen abonnieren kündigen stornieren ordina
    удалить отправить купить оплатить подтвердить заказать
    حذف إرسال شراء دفع تأكيد بھیجیں خریدیں מחק שלח קנה שלם
    verwijderen verzenden kopen betalen bevestigen usuń wyślij kup zapłać potwierdź
    sil gönder öde onayla xóa gửi mua hapus kirim beli bayar poista lähetä osta maksa
    skicka köp betala bort slet διαγραφή αποστολή αγορά πληρωμή
    """.split()
)
#: Orders that take more than one word: "cancel" alone only closes a box.
_COMMITTING_PHRASE = re.compile(
    r"\bcancel (\w+ )?(subscription|order|booking|plan|membership|account|reservation|appointment|contract|renewal)|"
    r"\b(complete|make|proceed to|continue to|go to) (\w+ )?(payment|purchase|checkout)\b|\bclose (\w+ )?account\b|"
    r"^(proceed to |continue to )?check out( now| securely)?$|\breset (\w+ )?(account|device|phone|data)\b|"
    r"\bcancelar (\w+ )?(suscripci|pedido|reserva|assinatura|cuenta)|\b(realizar|finalizar) (\w+ )?(pedido|compra)|"
    r"\bannuler (\w+\W)?(abonnement|commande)|\bpasser (\w+ )?commande\b|\bsatın al\b|\bthanh toán\b|"
    r"^hold to say yes$",  # Orvima's own
    re.I,
)
#: How a long button starts when it is an answer or an order, and not a headline.
_ANSWERS = frozenset("yes ok okay sure i click tap press please proceed continue".split())
#: The same for scripts that do not put spaces between words, and for Hindi.
_COMMITTING_FRAGMENTS = (
    "\u5220\u9664", "\u524a\u9664", "\u53d1\u9001", "\u9001\u4fe1", "\u8d2d\u4e70", "\u8cfc\u5165",
    "\u652f\u4ed8", "\u652f\u6255", "\u786e\u8ba4", "\u78ba\u8a8d", "\u63d0\u4ea4", "\uc0ad\uc81c",
    "\uad6c\ub9e4", "\uacb0\uc81c", "\ubcf4\ub0b4\uae30",
    "\u0939\u091f\u093e\u090f\u0902", "\u092d\u0947\u091c\u0947\u0902", "\u0916\u0930\u0940\u0926\u0947\u0902",
)
#: More of them, common enough inside longer text that only a short label counts.
_SHORT_FRAGMENTS = tuple(
    (
        "刪除|發送|傳送|購買|付款|下单|下單|结账|結帳|转账|轉帳|发布|發佈|注文|投稿する|전송|"
        "주문하기|확인|हटा|भेजो|भेजना|भुगतान कर|डिलीट|"
        "पुष्टि कर|ऑर्डर कर|पाठवा|हटवा|મોકલો|পাঠান|মুছুন|কিনুন|அனுப்பு|நீக்கு|வாங்கு|పంపు|తొలగించు|"
        "ಕಳುಹಿಸಿ|ಅಳಿಸಿ|അയയ്ക്കുക|ഇല്ലാതാക്കുക|ਭੇਜੋ|ਮਿਟਾਓ|ลบ|ส่ง|ซื้อ|ชำระเงิน"
    ).split("|")
)
#: Labels that use one of those verbs and only change the view.
_HARMLESS_LABEL = re.compile(
    r"^(sign in|order (by|history|details|status)|sort order|remove (all )?filters?|clear filters?|"
    r"(share|leave|report|release) (history|notes?|details)|release notes)\b",
    re.I,
)
#: Keys that press whatever has the focus, or send the form it sits in.
_PRESSING_KEYS = frozenset({"enter", "return", "numpadenter", "space", " ", "\n", "\r"})
#: Stands in the place of a button's words when Enter may send something and the page does not say what.
UNSURE = "(Enter may send this)"
#: The same for typed text that ends in Enter, once the page has shown that Enter sends nothing there.
NOTHING_SENT = "(Enter sends nothing here)"
_CLICK_TOOLS = frozenset({"browse_click", "browse_download", "android_tap", "android_long_press", "desktop_click"})


def _label_commits(label: str, *, is_selector: bool = False) -> bool:
    """True when a button's own words say that pressing it commits to something."""
    text = " ".join(str(label or "").split())
    if not text or _HARMLESS_LABEL.match(text):
        return False
    if any(fragment in text for fragment in _COMMITTING_FRAGMENTS):
        return True
    if len(text) <= 24 and any(fragment in text for fragment in _SHORT_FRAGMENTS):
        return True
    words = re.findall(r"[^\W\d_]+", text.lower())
    if words[:1] == ["apply"] and words[1:2] in ([], ["now"]):
        return True
    # A long label is a headline or a link, where only a leading verb is an order.
    all_count = is_selector or len(words) <= 4 or words[0] in _ANSWERS
    if (all_count or len(words) <= 8) and _COMMITTING_PHRASE.search(text):
        return True
    return any(w in _COMMITTING_VERBS for w in (words if all_count else words[:1]))


_PLAIN_DATA = re.compile(r"data:(,|;|text/plain|image/(png|jpeg|gif|webp))")
#: Spaces are gone by the time this looks.
_DATA_THAT_ACTS = re.compile(
    r";base64|<(script|form|meta|base|svg|iframe|object|embed)|src=|on\w{3,}=|javascript:"
)


def _browser_risk(tool: str, args: Mapping[str, Any] | None) -> tuple[str, str] | None:
    """`(risk, reason)` when a browser call does more than its tool name says."""
    a = args or {}
    if tool == "android_open_url":
        other = re.match(r"\s*([a-z][a-z0-9+.-]*):(\d)?", str(a.get("url") or ""), re.I)
        port = other and other.group(2) and ("." in other.group(1) or other.group(1).lower() == "localhost")
        if other and not port and other.group(1).lower() not in ("http", "https"):
            return "outward", f"a {other.group(1).lower()}: address can call, message or start another app"
    if tool in ("browse_navigate", "browse_open_tab"):
        # Browsers ignore whitespace and control characters inside a scheme.
        url = re.sub(r"[\x00-\x20]+", "", str(a.get("url") or "")).lower()
        scheme = re.match(r"([a-z][a-z0-9+.-]*):(\d)?", url)
        # "localhost:8000" is a computer and a port. "javascript:1;..." is not, and it runs.
        port = scheme and scheme.group(2) and (scheme.group(1) == "localhost" or "." in scheme.group(1))
        if scheme and not port and scheme.group(1) not in ("http", "https", "about", "data"):
            return "outward", f"a {scheme.group(1)}: address can run code or open files on this computer"
        if url.startswith("data:") and not _PLAIN_DATA.match(url) and _DATA_THAT_ACTS.search(unquote(url)):
            return "outward", "this page is written in the address itself, and it runs code or sends something"
    if tool == "browse_type" and re.search(r"[\r\n]", str(a.get("text") or "")) and not (
        a.get("target_label") == NOTHING_SENT and _presses_enter(tool, a)
    ):
        return "outward", "this types and presses Enter, which can send, pay or run something"
    return None


class SentinelGate:
    """Decides which actions may run unattended, and queues the rest.

    Thread-safety: the agent loop runs on its own thread and the HTTP API
    approves from another, so `_pending` is guarded. The decision itself is pure
    and runs outside the lock - holding a lock across a model call would stall
    every approval for the duration.
    """

    def __init__(
        self,
        policy: Any | None = None,
        *,
        enabled: bool = True,
        page_url: Callable[[], str] | None = None,
        snapshot: Callable[[], dict | None] | None = None,
        classifier_mode: str = "off",
        approval_ttl: float = 300.0,
        probability_threshold: float | None = None,
    ) -> None:
        """
        `page_url` and `snapshot` let the gate see the page. Without them it
        still works, but it cannot resolve refs or notice that the agent is
        standing on a checkout page - both of which are fail-closed gaps.

        `approval_ttl` bounds how long a queued decision may sit unanswered. A
        request left open over lunch is a request that will be approved on
        autopilot against a page that has since changed.
        """
        self.enabled = enabled
        self._page_url = page_url
        self._snapshot = snapshot
        self._classifier_mode = classifier_mode
        self._policy = policy
        self._policy_error: str | None = None
        self._lock = threading.Lock()
        self._pending: dict[str, ApprovalRequest] = {}
        #: request ids dropped for expiring, so a waiter can tell that apart
        #: from one that was answered (which also leaves the queue)
        self._lapsed: set[str] = set()
        # (session_id, ref) -> fingerprint of the text it last resolved to.
        # Keyed by session because one gate is shared by every session, and ref
        # names are per-page: without the session, session A looking at e9 and
        # then session B looking at its own e9 reads as the element having moved.
        self._seen_refs: dict[tuple[str, str], str] = {}
        # Approvals not yet used: signature -> (expires, where it applied).
        # One approval covers one action, on the page it was asked about.
        self._approval_memory: dict[str, tuple[float, str]] = {}
        self._override_log: list[dict] = []
        self.approval_ttl = approval_ttl
        self._probability_threshold = probability_threshold
        self.stats: dict[str, int] = {
            "evaluated": 0,
            "auto_approved": 0,
            "prompted": 0,
            "approved": 0,
            "denied": 0,
            "degraded": 0,
            "expired": 0,
            "override": 0,
            "override_denied": 0,
        }

    # ------------------------------------------------------------------ setup

    @property
    def policy(self) -> Any | None:
        return self._policy

    def attach_policy(self, policy: Any | None) -> None:
        with self._lock:
            self._policy = policy
            self._policy_error = None

    @property
    def available(self) -> bool:
        return self._policy is not None

    # --------------------------------------------------------------- classify

    def _resolver(
        self, session_id: str, *, record: bool = True
    ) -> Callable[[str], tuple[Mapping[str, object] | str, bool] | None]:
        """Build a ref -> (item, stale) resolver from the live page.

        Staleness is the interesting part. A ref is only a label for an element,
        not a permanent name: orvima's `RefRegistry` tracks element identity
        across re-renders, so a ref that survives a rebuild points at the same
        element, while one that does not may be reused for something else. We
        remember the text each ref last resolved to and escalate when it changes,
        which catches the reuse case without needing to know how orvima detects
        it.

        `record=False` reads without updating the cache, which is what
        re-validation needs: a second look at the same ref must not make the
        first look look stale by overwriting the fingerprint.
        """
        def resolve(ref: str) -> tuple[Mapping[str, object] | str, bool] | None:
            if self._snapshot is None:
                return None
            snap = self._snapshot()
            if not snap:
                return None
            for item in snap.get("items", []) or []:
                if str(item.get("ref")) != str(ref):
                    continue
                fingerprint = f"{item.get('label', '')}|{item.get('text', '')}"
                key = (session_id, str(ref))
                with self._lock:
                    previous = self._seen_refs.get(key)
                    if record:
                        self._seen_refs[key] = fingerprint
                return item, previous is not None and previous != fingerprint
            return None

        return resolve

    def revalidate(
        self,
        session_id: str,
        tool: str,
        args: Mapping[str, Any] | None = None,
        approved_risk: str = "",
        plan: str = "",
        approved_args: Mapping[str, Any] | None = None,
    ) -> GateResult:
        """Check whether an already-granted approval still applies.

        `args` describe the action as the page is now, `approved_args` as the
        person saw it, when a label was read from the page.

        A queued approval can sit unanswered for minutes, and the page moves in
        that time. Without this, a human reviews "Checkout" and the click lands
        on whatever now occupies that ref.

        Note this does *not* ask "does this still need a human?" - it does, it is
        still risky, that is why it was queued. It asks the narrower question:
        **has anything changed that this approval was not a decision about?**

        Three things invalidate it:

        * the button says something else than what was approved;
        * the element a ref points at has changed, so the human reviewed a
          different control than the one that will be clicked;
        * the action is now *more* dangerous than when it was approved, e.g. a
          click on "Save" was approved and the page has since become a checkout.

        A lower or equal risk passes. Being approved for a purchase is not
        revoked because the element's text is unchanged.
        """
        # The caller is about to act on its approval, so it must not also be
        # left behind to wave through a second identical action.
        self._take_approval(session_id, tool, args if approved_args is None else approved_args)
        if approved_args is not None and (now_says := (args or {}).get("target_label")) != approved_args.get(
            "target_label"
        ):
            return GateResult(
                allowed=False,
                risk="outward",
                reason=f"approval no longer applies: the button now says {str(now_says)[:60]!r}",
                confidence=1.0,
                probability=0.0,
            )
        current = self.check(
            tool, args, session_id=session_id, revalidate=True, plan=plan
        )
        if "moved since" in current.reason:
            return GateResult(
                allowed=False,
                risk=current.risk,
                reason=(
                    "approval no longer applies: the element changed while it was "
                    "waiting for a human"
                ),
                confidence=current.confidence,
                probability=0.0,
                degraded=current.degraded,
            )
        if approved_risk:
            order = _RISK_ORDER
            try:
                was = order.index(approved_risk)
                now = order.index(current.risk)
            except ValueError:
                was, now = 0, len(order) - 1
            if now > was:
                return GateResult(
                    allowed=False,
                    risk=current.risk,
                    reason=(
                        f"approval was for {approved_risk} but the action is now "
                        f"{current.risk}"
                    ),
                    confidence=current.confidence,
                    probability=0.0,
                    degraded=current.degraded,
                )
        return GateResult(
            allowed=True,
            risk=current.risk,
            reason=f"approval still valid for {current.risk} ({current.reason})",
            confidence=current.confidence,
            probability=current.probability if hasattr(current, "probability") else 0.5,
            degraded=current.degraded,
        )

    def _page(self) -> str:
        if self._page_url is None:
            return ""
        try:
            return self._page_url() or ""
        except Exception:
            return ""

    def check(
        self,
        tool: str,
        args: Mapping[str, Any] | None = None,
        *,
        session_id: str = "",
        revalidate: bool = False,
        plan: str = "",
        user_requested: bool = False,
    ) -> GateResult:
        """Decide whether `tool(**args)` may run unattended.

        Never raises. Every failure path returns a non-allow result, because the
        one unacceptable outcome is a decision that permits something because
        the thing meant to judge it was broken.

        `session_id` scopes ref-staleness memory, since one gate is shared by
        every session and ref names are per-page. `revalidate=True` reads refs
        without recording them, so re-checking an action cannot make the
        original check look stale.

        `plan` describes what the agent is trying to do, for callers that have a
        plan (Errands). It can only raise the risk, never lower it.

        `user_requested` models a strong, explicit user order (Jev's
        ``user_requested`` semantics). It can lift an outward-risk action from
        ask→allow, but it can NEVER lift a destructive-risk denial: some
        actions are simply not overridable.
        """
        if not self.enabled:
            return GateResult(allowed=True, risk="unknown", reason="gate disabled", probability=1.0)

        # A caller that was held asks again once a human has said yes (MCP does
        # this), so the answer is waiting here. Taking it uses it up.
        if not revalidate and self._take_approval(session_id, tool, args):
            self.stats["auto_approved"] += 1
            return GateResult(
                allowed=True,
                risk="remembered",
                reason="a human approved this exact action",
                confidence=1.0,
                probability=1.0,
                degraded=False,
            )

        policy = self._policy
        if policy is None:
            self.stats["degraded"] += 1
            return GateResult(
                allowed=False,
                risk="unknown",
                reason=(
                    "sentinel not loaded, so no action can be judged; "
                    "refusing to auto-approve. Install the 'sentinel' package "
                    "to enable judging, or set ORVIMA_SENTINEL=off to run "
                    "unattended with no gate in force."
                ),
                probability=0.0,
                degraded=True,
            )

        self.stats["evaluated"] += 1
        try:
            policy_tool, policy_args = _map_tool_for_policy(tool, args)
            decision = policy.evaluate(
                policy_tool,
                policy_args,
                resolver=self._resolver(session_id, record=not revalidate),
                page_url=self._page(),
                item_resolver=_item_resolver(),
                plan=plan,
            )
        except Exception as exc:
            # A gate that throws must not become a gate that permits.
            self.stats["degraded"] += 1
            return GateResult(
                allowed=False,
                risk="unknown",
                reason=f"sentinel raised {type(exc).__name__}: {exc}; refusing to auto-approve",
                probability=0.0,
                degraded=True,
            )

        # Probability: calibrated 0.0-1.0 chance this action would be
        # approved by a similar past decision.
        #   - safe/low risk → high (0.85-0.95)
        #   - outward/destructive → lower (0.3-0.5)
        #   - degraded → capped at 0.3
        #   - approval memory hit already returned 1.0 above
        risk = decision.risk.value
        raw_conf = float(decision.confidence) if decision.confidence is not None else 0.5
        if risk in ("safe", "low"):
            base = max(0.85, raw_conf)
        elif risk == "outward":
            base = 0.45 + raw_conf * 0.15
        elif risk == "destructive":
            base = 0.15 + raw_conf * 0.10
        else:
            base = raw_conf
        prob = max(0.05, min(0.99, base))
        if decision.degraded:
            prob = min(prob, 0.3)
        result = GateResult(
            allowed=not decision.needs_human,
            risk=decision.risk.value,
            reason=decision.reason,
            confidence=decision.confidence,
            probability=prob,
            degraded=decision.degraded,
            classifier_said=decision.classifier_said.value if decision.classifier_said else None,
        )
        if result.degraded:
            self.stats["degraded"] += 1

        device = _device_risk(tool, args, plan) or _browser_risk(tool, args)
        if device is not None and (result.allowed or device[0] == "destructive" or tool in MICROPHONE_TOOLS):
            result = GateResult(
                allowed=False, risk=device[0], reason=device[1], confidence=1.0, probability=0.3, degraded=False
            )

        reads_words = tool in _CLICK_TOOLS or (tool == "browse_press" and (args or {}).get("target_label"))
        if result.allowed and reads_words and (args or {}).get("target_label") == UNSURE:
            result = GateResult(
                allowed=False, risk="outward", confidence=1.0, probability=0.3,
                reason="Enter may send something here, and the page does not say what",
            )
        if result.allowed and reads_words:
            says = self._committing_label(args)
            if says:
                result = GateResult(
                    allowed=False,
                    risk="outward",
                    reason=f'the button says "{says[:60]}", which may not be undoable',
                    confidence=1.0,
                    probability=0.3,
                )

        # Strong-request override: ask→allow, but never lift deny.
        if user_requested and not result.allowed:
            if result.risk == "destructive":
                self.stats["override_denied"] += 1
                self._log_override(
                    tool, args, result.risk, allowed=False,
                    reason="destructive risk cannot be overridden",
                )
                return GateResult(
                    allowed=False,
                    risk=result.risk,
                    reason=f"strong user request cannot override destructive risk: {result.reason}",
                    confidence=result.confidence,
                    probability=min(result.probability, 0.3),
                    degraded=result.degraded,
                    classifier_said=result.classifier_said,
                )
            self.stats["override"] += 1
            self._log_override(
                tool, args, result.risk, allowed=True,
                reason="strong user request overrode human approval",
            )
            return GateResult(
                allowed=True,
                risk="overridden",
                reason=f"strong user request overrode {result.risk} risk: {result.reason}",
                confidence=1.0,
                probability=1.0,
                degraded=result.degraded,
                classifier_said=result.classifier_said,
            )

        if result.allowed:
            self.stats["auto_approved"] += 1
        else:
            self.stats["prompted"] += 1
        return result

    def _log_override(
        self,
        tool: str,
        args: Mapping[str, Any] | None,
        original_risk: str,
        allowed: bool,
        reason: str,
    ) -> None:
        """Append an override audit entry. Every override is logged."""
        import time as _time

        entry = {
            "tool": tool,
            "args": dict(args or {}),
            "original_risk": original_risk,
            "allowed": allowed,
            "reason": reason,
            "at": _time.time(),
        }
        with self._lock:
            self._override_log.append(entry)

    # -------------------------------------------------------------- approvals

    def request_approval(
        self,
        session_id: str,
        tool: str,
        args: Mapping[str, Any] | None,
        result: GateResult,
        snapshot: dict | None = None,
    ) -> str:
        """Queue a decision for a human and return its request id."""
        import uuid

        where = self._where(args)
        request = ApprovalRequest(
            where=where,
            id=uuid.uuid4().hex[:12],
            session_id=session_id,
            tool=tool,
            args=dict(args or {}),
            risk=result.risk,
            reason=result.reason,
            detail=_human_detail(tool, args, snapshot),
        )
        with self._lock:
            self._pending[request.id] = request
        work_record.asked(request.id, tool, request.args)
        return request.id

    def pending(self, session_id: str | None = None) -> list[ApprovalRequest]:
        # A pure read. Expiry is applied by whoever presents the queue, not
        # here: this accessor is also called from the agent's own wait loop, and
        # a getter that drops state would consume the request out from under
        # whichever caller happened to poll first.
        with self._lock:
            items = list(self._pending.values())
        if session_id is None:
            return items
        return [r for r in items if r.session_id == session_id]

    def resolve(self, request_id: str, approved: bool) -> ApprovalRequest | None:
        """Record a human's answer. Returns the request, or None if unknown.

        An expired request is dropped rather than answered, and reported as
        expired. Letting it through would mean honouring a decision made about a
        page as it was several minutes ago.
        """
        with self._lock:
            request = self._pending.get(request_id)
            if request is not None and self._expired(request):
                del self._pending[request_id]
                self.stats["expired"] += 1
                self._lapsed.add(request_id)
                return None
            request = self._pending.pop(request_id, None)
            if request is not None:
                self.stats["approved" if approved else "denied"] += 1
                if approved and request.where is not None:
                    ttl = self.approval_ttl if self.approval_ttl > 0 else float("inf")
                    key = self._approval_signature(request.tool, request.args, request.session_id)
                    self._approval_memory[key] = (time.time() + ttl, request.where)
        if request is not None:
            work_record.answered(request_id, approved)
        return request

    def withdraw(self, request_id: str) -> None:
        """Take back a question whose run has stopped: nobody is waiting for the answer."""
        with self._lock:
            self._pending.pop(request_id, None)

    def lapsed(self, request_id: str) -> bool:
        """True if this request was dropped for expiring rather than answered.

        The waiting loop needs to tell "expired" apart from "the answer is on its
        way": a normal `resolve()` pops the request too, so absence alone cannot
        distinguish the two.
        """
        with self._lock:
            return request_id in self._lapsed

    def _mark_lapsed(self, request_id: str) -> None:
        with self._lock:
            self._lapsed.add(request_id)

    def _expired(self, request: ApprovalRequest) -> bool:
        if self.approval_ttl <= 0:
            return False
        return (time.time() - request.created) > self.approval_ttl

    def expire_stale(self) -> list[ApprovalRequest]:
        """Drop every request that has gone unanswered for too long."""
        dropped: list[ApprovalRequest] = []
        with self._lock:
            for request_id, request in list(self._pending.items()):
                if self._expired(request):
                    del self._pending[request_id]
                    self._lapsed.add(request_id)
                    dropped.append(request)
            if dropped:
                self.stats["expired"] += len(dropped)
        return dropped

    def forget_refs(self, session_id: str | None = None) -> None:
        """Drop cached ref text for one session, or all of them.

        Call after any known navigation or re-render - a page change makes every
        ref on the old page meaningless, so carrying them forward only invites
        false staleness.
        """
        with self._lock:
            if session_id is None:
                self._seen_refs.clear()
            else:
                for key in [k for k in self._seen_refs if k[0] == session_id]:
                    del self._seen_refs[key]

    def snapshot_stats(self) -> dict:
        with self._lock:
            return {**self.stats, "pending": len(self._pending)}


    def _committing_label(self, args: Mapping[str, Any] | None) -> str:
        """The words on the element this click lands on, if they commit to something."""
        a = args or {}
        for key in ("target_label", "selector", "target"):
            value = str(a.get(key) or "")
            if _label_commits(value, is_selector=key == "selector"):
                return value
        ref = a.get("ref")
        if ref and self._snapshot is not None:
            try:
                items = (self._snapshot() or {}).get("items") or []
            except Exception:
                return ""  # the policy has already refused a ref it could not read
            for item in items:
                if isinstance(item, Mapping) and str(item.get("ref")) == str(ref):
                    for key in ("label", "text", "value"):
                        if _label_commits(str(item.get(key) or "")):
                            return str(item[key])
        return ""

    def _where(self, args: Mapping[str, Any] | None) -> str | None:
        """The page and element an action points at, or None if it is gone.

        A ref such as `e12` names a different element on every page, so an
        approval that only remembered the ref would carry from a search button
        to a payment button.
        """
        page = self._page()
        ref = (args or {}).get("ref")
        if not ref or self._snapshot is None:
            return page
        try:
            items = (self._snapshot() or {}).get("items") or []
        except Exception:
            return None
        for item in items:
            if isinstance(item, Mapping) and str(item.get("ref")) == str(ref):
                return f"{page}|{item.get('label', '')}|{item.get('text', '')}"
        return None

    def _take_approval(self, session_id: str, tool: str, args: Mapping[str, Any] | None) -> bool:
        """Use up a waiting approval for this action. True if there was one."""
        key = self._approval_signature(tool, args, session_id)
        with self._lock:
            entry = self._approval_memory.pop(key, None)
        # Read the page outside the lock: it can take a while.
        return entry is not None and time.time() <= entry[0] and self._where(args) == entry[1]

    def _approval_signature(
        self, tool: str, args: Any = None, session_id: str = ""
    ) -> str:
        """Create a deterministic signature for an action.

        Every argument counts. Listing the ones that matter left out click
        coordinates and key names, so approving one desktop click approved all
        of them.
        """
        return f"{session_id}::{tool}::" + json.dumps(dict(args or {}), sort_keys=True, default=str)


# ----------------------------------------------------------------- helpers ----

def _item_resolver() -> Callable[[Mapping[str, object]], str]:
    """Turn a resolved snapshot item into words the policy can match.

    Prefers Sentinel's resolver, which knows that orvima emits no `type` field
    and an empty `role` for inputs, and can still spot a password box from the
    `***` its own redaction left behind.

    The fallback is written out rather than imported, because it must work in
    exactly the case where Sentinel is missing - which is the one case where a
    ref has no text and a click would otherwise be unclassifiable.
    """
    try:
        from orvima.sentinel import make_item_resolver

        return make_item_resolver()
    except (ImportError, ModuleNotFoundError):
        try:
            from sentinel import make_item_resolver

            return make_item_resolver()
        except (ImportError, ModuleNotFoundError):
            pass

        def describe(item: Mapping[str, object]) -> str:
            parts = [
                str(item[key])
                for key in ("role", "label", "text", "value")
                if item.get(key)
            ]
            tag = str(item.get("tag") or "").lower()
            if tag in ("input", "textarea", "select") and str(item.get("value") or "") == "***":
                # orvima redacts password values to "***", which marks the field
                # as a credential sink even though no `type` is exposed.
                parts.insert(0, "password field")
            elif not parts and tag:
                parts.append(tag)
            return " ".join(parts)

        return describe


def _human_detail(
    tool: str,
    args: Mapping[str, Any] | None,
    snapshot: dict | None,
) -> dict:
    """What a human needs to answer, so approving is not guesswork.

    Includes the page title and the element's own text, because the common
    failure of an approval dialog is asking someone to approve a click without
    telling them what they are clicking.
    """
    detail: dict[str, Any] = {"tool": tool}
    if snapshot:
        detail["page_title"] = snapshot.get("title")
        detail["page_url"] = snapshot.get("url")
    ref = (args or {}).get("ref")
    if ref and snapshot:
        for item in snapshot.get("items", []) or []:
            if str(item.get("ref")) == str(ref):
                detail["element"] = {
                    "ref": item.get("ref"),
                    "tag": item.get("tag"),
                    "role": item.get("role"),
                    "label": item.get("label"),
                    "text": item.get("text"),
                }
                break
    return detail


def with_label(browser: Any, tool: str, args: Mapping[str, Any]) -> dict[str, Any]:
    """`args` plus the words on what this step would press, read from the page itself.

    A selector such as `#b2` says nothing about the button behind it, so a click
    on Send went through unasked. Pressing Enter in a form, or in a chat box, is
    the same click by another name.
    """
    known = dict(args or {})
    if tool.startswith("browse_"):
        known.pop("target_label", None)  # the page says what a button is called, not the AI
    target = ""
    if tool in ("browse_click", "browse_download"):
        # A ref too: the list it came from may be old by now, and it leaves out what a drawing means.
        ref = str(known.get("ref") or "")
        target = str(known.get("selector") or (f'[data-orvima-ref="{ref}"]' if _REF.match(ref) else ""))
    clicks, deletes = bool(target), _presses_delete(tool, known)
    if not clicks and not deletes and not _presses_enter(tool, known):
        return known
    if deletes:
        try:
            in_box = getattr(browser, "in_text_box", None)
            if callable(in_box) and not in_box():
                known["target_label"] = "Delete key, outside a text box"
        except Exception:  # noqa: BLE001 - no browser could be opened, so there is nothing to press
            pass
        return known
    try:
        read = getattr(browser, "words_on_target", None)
    except Exception:  # noqa: BLE001 - no browser could be opened, so there is nothing to press
        return known
    if not callable(read):
        return known
    try:
        words = read(target) if clicks else read()
    except Exception:  # noqa: BLE001 - the browser itself refuses a click on what it could not read
        words = None
    said = [w for w in words if isinstance(w, str) and w.strip()] if isinstance(words, (list, tuple)) else []
    label = next((w for w in said if _label_commits(w)), "")
    if clicks:
        label = label or next(iter(said), "")
    elif not label:
        label = UNSURE if words is None or UNSURE in said else NOTHING_SENT if tool == "browse_type" else ""
    if label:
        known["target_label"] = label[:200]
    return known


_REF = re.compile(r"(?:f\d+:)?e\d+$")


def _presses_delete(tool: str, args: Mapping[str, Any]) -> bool:
    """Many mail, file and photo pages delete what is chosen when this key is pressed. In Gmail it is #."""
    key = str(args.get("key") or "").lower()
    return tool == "browse_press" and (key.split("+")[-1] in ("delete", "backspace", "#") or key == "shift+3")


def _presses_enter(tool: str, args: Mapping[str, Any]) -> bool:
    """Does this step press Enter, or Space, on whatever has the keyboard?"""
    if tool == "browse_press":
        key = str(args.get("key") or "")
        return key.lower() in _PRESSING_KEYS or key.split("+")[-1].lower() in _PRESSING_KEYS
    # Only one Enter, at the end: what a second one would press cannot be read yet.
    return tool == "browse_type" and not args.get("selector") and not args.get("ref") and bool(
        re.fullmatch(r"[^\r\n]*(\r\n|\r|\n)", str(args.get("text") or ""))
    )


def make_gate(**kwargs: Any) -> SentinelGate:
    """Build a gate with a policy if Sentinel is importable, else without.

    Never raises. A missing or broken Sentinel produces a gate that declines to
    auto-approve, which is the correct behaviour for a safety component that
    cannot do its job.
    """
    mode = kwargs.pop("classifier_mode", "off")
    gate = SentinelGate(enabled=kwargs.pop("enabled", True), classifier_mode=mode, **kwargs)
    try:
        from orvima.sentinel import Classifier, ClassifierMode, HashingEmbedder, Policy

        policy = Policy(
            Classifier(HashingEmbedder()),
            classifier_mode=ClassifierMode(mode),
        )
        gate.attach_policy(policy)
    except (ImportError, ModuleNotFoundError):
        try:
            from sentinel import Classifier, ClassifierMode, HashingEmbedder, Policy

            policy = Policy(
                Classifier(HashingEmbedder()),
                classifier_mode=ClassifierMode(mode),
            )
            gate.attach_policy(policy)
        except Exception:
            # Left with no policy: every check returns degraded/refuse.
            pass
    except Exception:
        # Left with no policy: every check returns degraded/refuse.
        pass
    return gate
