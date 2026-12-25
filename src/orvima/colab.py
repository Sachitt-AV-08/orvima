"""Makes pictures and clips on the owner's own Google Colab.

Off until `orvima colab on`. Orvima talks to Google's official Colab endpoint
with the owner's own sign-in, opens a machine with a graphics card, runs the
script below on it and brings the finished file back.

* Free only: it asks for the free T4 card and nothing else. On a paid plan a
  graphics card uses up units, so there it stops unless `prefer="colab"`.
* Owner only: Google does not allow giving other people access to one's Colab.
  `media_generate` comes here only when its caller says the owner is asking.
* It uses and stops only the machine it opened itself, never another one.

The models are free to use: Stable Diffusion XL (CreativeML Open RAIL++-M) with
an MIT-licensed decoder for pictures, and Wan 2.1 1.3B (Apache 2.0) for clips.
"""

from __future__ import annotations

import contextlib
import http.client
import json
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any

ENDPOINT = "https://colaboratory.googleapis.com/mcp"
SCOPES = (
    "openid,https://www.googleapis.com/auth/userinfo.email,"
    "https://www.googleapis.com/auth/cloud-platform,https://www.googleapis.com/auth/colaboratory"
)
SIGN_IN = f'gcloud auth application-default login --scopes="{SCOPES}"'
ENABLE = "gcloud services enable colaboratory.googleapis.com"

#: The only card asked for. It is the one Colab gives without a paid plan.
_FREE_CARD = {"variant": "VARIANT_GPU", "accelerator": "T4", "shape": "SHAPE_STANDARD"}
_FREE_PLAN = "SUBSCRIPTION_TIER_FREE"
#: How long one call may take. Google cuts it off after 600 s and lets it be picked up again.
_CALL_SECONDS = 660
#: How long one picture or clip may take in all, the first download of the models included.
_JOB_SECONDS = {"image": 25 * 60, "video": 60 * 60}
_LARGEST_FILE = 300 * 2**20
_TOKEN_SECONDS = 45 * 60
_RETRY_SECONDS = 5.0

_CODES = (
    "DEADLINE_EXCEEDED", "FAILED_PRECONDITION", "RESOURCE_EXHAUSTED", "PERMISSION_DENIED", "UNAUTHENTICATED",
    "UNAVAILABLE", "NOT_FOUND", "ALREADY_EXISTS", "ABORTED",
)
_HTTP_CODES = {
    401: "UNAUTHENTICATED", 403: "PERMISSION_DENIED", 404: "NOT_FOUND", 409: "ALREADY_EXISTS",
    429: "RESOURCE_EXHAUSTED", 503: "UNAVAILABLE", 504: "DEADLINE_EXCEEDED",
}


class ColabError(RuntimeError):
    """Colab could not do it. The message is plain and safe to show; `code` is Google's name for the reason."""

    def __init__(self, message: str, code: str = "") -> None:
        super().__init__(message)
        self.code = code


# ---------------------------------------------------------- what is remembered

_one_at_a_time = threading.Lock()


def _state_file() -> Path:
    return Path.home() / ".orvima" / "colab.json"


def _state() -> dict[str, Any]:
    try:
        saved = json.loads(_state_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return saved if isinstance(saved, dict) else {}


def _remember(**changes: Any) -> None:
    state = {k: v for k, v in {**_state(), **changes}.items() if v is not None}
    path = _state_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    fresh = path.with_suffix(".new")
    fresh.write_text(json.dumps(state), encoding="utf-8")
    os.replace(fresh, path)


def is_on() -> bool:
    return _state().get("on") is True


# -------------------------------------------------------------- signing in ----

_token_lock = threading.Lock()
_token: tuple[str, float] = ("", 0.0)


def _gcloud() -> str:
    found = shutil.which("gcloud")
    if found:
        return found
    if os.name == "nt":
        for base in map(os.environ.get, ("LOCALAPPDATA", "ProgramFiles", "ProgramFiles(x86)")):
            exe = Path(base or "") / "Google" / "Cloud SDK" / "google-cloud-sdk" / "bin" / "gcloud.cmd"
            if base and exe.is_file():
                return str(exe)
    raise ColabError(
        "Google's gcloud program is not installed; get it from https://cloud.google.com/sdk/docs/install and then run: "
        + SIGN_IN,
        "UNAUTHENTICATED",
    )


def _run_gcloud(*args: str) -> str:
    try:
        done = subprocess.run([_gcloud(), *args], capture_output=True, text=True, timeout=60, check=False)
    except (OSError, subprocess.SubprocessError):
        return ""
    # What it printed is never passed on: it can hold the token.
    return done.stdout.strip() if done.returncode == 0 else ""


def _access_token(*, fresh: bool = False) -> str:
    """The owner's Google token, from gcloud. Kept in memory only, for less than the hour it lasts."""
    global _token
    with _token_lock:
        if not fresh and _token[0] and time.monotonic() < _token[1]:
            return _token[0]
        lines = _run_gcloud("auth", "application-default", "print-access-token").splitlines()
        token = lines[-1].strip() if lines else ""
        if not re.fullmatch(r"[\x21-\x7e]{8,}", token):
            _token = ("", 0.0)
            raise ColabError(f"you are not signed in to Google for Colab; run: {SIGN_IN}", "UNAUTHENTICATED")
        _token = (token, time.monotonic() + _TOKEN_SECONDS)
        return token


def _project() -> str:
    """The Cloud project that the calls are counted against, or nothing."""
    chosen = os.environ.get("ORVIMA_COLAB_PROJECT", "").strip() or str(_state().get("project") or "")
    if not chosen:
        base = os.environ.get("CLOUDSDK_CONFIG") or (
            Path(os.environ.get("APPDATA", "")) / "gcloud" if os.name == "nt" else Path.home() / ".config" / "gcloud"
        )
        try:
            saved = json.loads((Path(base) / "application_default_credentials.json").read_text(encoding="utf-8"))
            chosen = str(saved.get("quota_project_id") or "")
        except (OSError, ValueError, AttributeError):
            chosen = ""
    return chosen if re.fullmatch(r"[a-z0-9.:-]{4,80}", chosen) else ""


# ------------------------------------------------------- talking to Google ----


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_args: Any, **_kw: Any) -> None:
        return None  # a redirect would carry the token somewhere else


_web = urllib.request.build_opener(_NoRedirect)


def _safe_address(url: str) -> bool:
    parts = urllib.parse.urlsplit(url)
    return parts.scheme == "https" or (parts.scheme == "http" and parts.hostname == "127.0.0.1")


def _code_in(text: str) -> str:
    return next((code for code in _CODES if code in text), "")


def _explain(code: str, text: str) -> ColabError:
    """Google's refusal in plain words. `text` is Google's own and holds no token."""
    if "missing required authentication" in text or "invalid authentication credentials" in text:
        code = "UNAUTHENTICATED"
    if code == "UNAUTHENTICATED":
        return ColabError(f"Google did not accept the sign-in; run: {SIGN_IN}", code)
    if "SERVICE_DISABLED" in text or "has not been used in project" in text or "it is disabled" in text:
        return ColabError(f"Colab is not switched on in your Google Cloud project; run: {ENABLE}", "PERMISSION_DENIED")
    if "insufficient authentication scopes" in text or "ACCESS_TOKEN_SCOPE_INSUFFICIENT" in text:
        return ColabError(f"the Google sign-in does not include Colab; run: {SIGN_IN}", "PERMISSION_DENIED")
    if code == "PERMISSION_DENIED":
        return ColabError(
            f"Google refused access to Colab. Sign in again with: {SIGN_IN} "
            f"and, if that does not help, run: {ENABLE}. If you have just done that, wait a few minutes.", code)
    if code == "FAILED_PRECONDITION":
        return ColabError("Colab has no free graphics card for you now, or today's free time is used up", code)
    if code == "RESOURCE_EXHAUSTED":
        return ColabError("Colab says there were too many requests; try again in a few minutes", code)
    said = " ".join(re.sub(r"ya29\.\S+", "***", text).split())[:200]
    return ColabError(f"Colab answered: {said or code or 'nothing'}", code)


def _message(raw: bytes, content_type: str, asked: str) -> dict[str, Any]:
    """The JSON-RPC answer, whether it came as plain JSON or as a stream of events."""
    text = raw.decode("utf-8", "replace")
    if "event-stream" in content_type:
        found: dict[str, Any] = {}
        for event in re.split(r"\r?\n\r?\n", text):
            data = "\n".join(
                line[5:].removeprefix(" ") for line in event.splitlines() if line.startswith("data:")
            )
            with contextlib.suppress(ValueError):
                one = json.loads(data)
                if isinstance(one, dict) and one.get("id") == asked:
                    found = one
        return found
    try:
        one = json.loads(text)
    except ValueError:
        return {}
    return one if isinstance(one, dict) else {}


def _post(body: bytes, token: str, timeout: float) -> tuple[int, bytes, str]:
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "Authorization": f"Bearer {token}",
    }
    project = _project()
    if project:
        headers["x-goog-user-project"] = project
    request = urllib.request.Request(ENDPOINT, data=body, headers=headers)
    try:
        with _web.open(request, timeout=timeout) as answer:
            return answer.status, answer.read(), answer.headers.get("Content-Type", "")
    except urllib.error.HTTPError as exc:
        with exc:
            return exc.code, exc.read(200_000), exc.headers.get("Content-Type", "")
    except TimeoutError:
        raise ColabError("Colab took too long to answer", "DEADLINE_EXCEEDED") from None
    except (OSError, http.client.HTTPException) as exc:
        if isinstance(getattr(exc, "reason", None), TimeoutError):
            raise ColabError("Colab took too long to answer", "DEADLINE_EXCEEDED") from None
        raise ColabError("could not reach Google Colab; check the internet connection", "UNAVAILABLE") from None


def call(tool: str, arguments: dict[str, Any] | None = None, timeout: float = 60) -> dict[str, Any]:
    """Use one of Colab's tools. Raises ColabError with a plain reason."""
    asked = uuid.uuid4().hex
    body = json.dumps({
        "jsonrpc": "2.0", "id": asked, "method": "tools/call", "params": {"name": tool, "arguments": arguments or {}},
    }).encode()
    status, raw, kind = _post(body, _access_token(), timeout)
    if status == 401:
        status, raw, kind = _post(body, _access_token(fresh=True), timeout)
    answer = _message(raw, kind, asked)
    result = answer.get("result") if isinstance(answer.get("result"), dict) else {}
    said = " ".join(
        str(part.get("text") or "") for part in result.get("content") or [] if isinstance(part, dict)
    )
    if status != 200 or answer.get("error") or result.get("isError") or not answer:
        text = said or json.dumps(answer.get("error") or "") + raw[:2000].decode("utf-8", "replace")
        raise _explain(_code_in(text) or _HTTP_CODES.get(status, ""), text)
    structured = result.get("structuredContent")
    if not isinstance(structured, dict):
        try:
            structured = json.loads(said) if said.strip() else {}
        except ValueError:
            structured = {}
    return structured if isinstance(structured, dict) else {}


def _call_until_done(tool: str, arguments: dict[str, Any], until: float) -> dict[str, Any]:
    """Repeat the identical call while Google says it is still going on; that picks the same work up again."""
    while True:
        started = time.monotonic()
        try:
            return call(tool, arguments, timeout=max(5.0, min(_CALL_SECONDS, until - started)))
        except ColabError as exc:
            if exc.code not in ("DEADLINE_EXCEEDED", "UNAVAILABLE", "RESOURCE_EXHAUSTED"):
                raise
            if time.monotonic() + _RETRY_SECONDS >= until:
                raise
            if time.monotonic() - started < _RETRY_SECONDS:
                time.sleep(_RETRY_SECONDS)


# ------------------------------------------------------------- the machine ----


def _plan() -> str:
    return str(call("get_subscription").get("tier") or "")


def _own_runtime() -> str:
    """The machine Orvima opened earlier, if it is still running."""
    name = str(_state().get("runtime") or "")
    if not name:
        return ""
    running = {str(r.get("name")) for r in call("list_runtimes").get("runtimes") or [] if isinstance(r, dict)}
    return name if name in running else ""


def _free_card_offered() -> bool:
    for spec in call("list_runtime_specs").get("runtimeSpecs") or []:
        if isinstance(spec, dict) and spec.get("eligible") is True:
            key = spec.get("key") or {}
            if all(key.get(k) == v for k, v in _FREE_CARD.items()):
                return True
    return False


def _open_runtime() -> str:
    name = _own_runtime()
    if name:
        return name
    if not _free_card_offered():
        raise ColabError("Colab is not offering you its free graphics card now", "FAILED_PRECONDITION")
    ours = f"orvima-{uuid.uuid4().hex[:12]}"
    # Written down first, so a machine that opens after a crash is still known to be ours.
    _remember(runtime=f"runtimes/{ours}")
    try:
        made = _call_until_done("create_runtime", {
            "requestId": str(uuid.uuid4()), "runtimeId": ours, "runtime": {"runtimeSpec": _FREE_CARD},
        }, time.monotonic() + 10 * 60)
    except ColabError as exc:
        if exc.code == "ALREADY_EXISTS":  # an earlier try of this same call did open it
            return f"runtimes/{ours}"
        if exc.code not in ("DEADLINE_EXCEEDED", "UNAVAILABLE"):
            _remember(runtime=None)
        raise
    name = str(made.get("name") or f"runtimes/{ours}")
    _remember(runtime=name)
    return name


def _fetch(runtime: str, path: str, out: Path) -> None:
    """Bring one finished file back."""
    for last in (False, True):
        link = call("get_runtime", {"name": runtime}).get("connectionInfo") or {}
        url, token = str(link.get("url") or "").rstrip("/"), str(link.get("token") or "")
        if not token or not _safe_address(url):
            raise ColabError("Colab did not say where the finished file is")
        request = urllib.request.Request(
            f"{url}/files/{urllib.parse.quote(path.lstrip('/'))}", headers={"X-Colab-Runtime-Proxy-Token": token}
        )
        try:
            with _web.open(request, timeout=120) as answer:
                data = answer.read(_LARGEST_FILE + 1)
            break
        except urllib.error.HTTPError as exc:
            exc.close()
            if last or exc.code != 404:  # 404 also means the link ran out, so it is asked for once more
                raise ColabError(f"the finished file could not be fetched from Colab (HTTP {exc.code})") from None
        except (OSError, http.client.HTTPException):
            if last:
                raise ColabError("the finished file could not be fetched from Colab", "UNAVAILABLE") from None
    good = data.startswith(b"\x89PNG\r\n\x1a\n") if out.suffix == ".png" else data[4:8] == b"ftyp"
    if not good or len(data) > _LARGEST_FILE:
        raise ColabError("what came back from Colab is not a finished picture or clip")
    out.write_bytes(data)


# ------------------------------------------------------------ what it runs ----

#: Runs on the Colab machine, not here. `REQUEST` is set on the line before it.
_SCRIPT = r'''
import gc, importlib.util, json, subprocess, sys, tempfile
from pathlib import Path

needed = [n for n in ("diffusers", "transformers", "accelerate", "safetensors", "ftfy")
          if importlib.util.find_spec(n) is None]
if needed:
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", *needed], check=True)

import numpy as np
import torch
from huggingface_hub import snapshot_download


def folder(repo, revision, files):
    return Path(snapshot_download(repo, revision=revision, allow_patterns=files))


def refused(images):
    """The models have no check for explicit pictures of their own, so this one always runs."""
    from diffusers.pipelines.stable_diffusion.safety_checker import StableDiffusionSafetyChecker
    from transformers import CLIPImageProcessor
    at = folder("Lykon/dreamshaper-8-lcm", "4645d8bc6a8e6b106d21606d63e8460cdad4f1a6",
                ["safety_checker/config.json", "safety_checker/model.safetensors", "feature_extractor/*.json"])
    checker = StableDiffusionSafetyChecker.from_pretrained(at / "safety_checker")
    seen = CLIPImageProcessor.from_pretrained(at / "feature_extractor")(images, return_tensors="pt").pixel_values
    return any(checker(images=np.stack([np.asarray(i) for i in images]), clip_input=seen)[1])


def picture(ask, dice):
    from diffusers import AutoencoderKL, StableDiffusionXLPipeline
    vae = folder("madebyollin/sdxl-vae-fp16-fix", "207b116dae70ace3637169f1ddd2434b91b3a8cd",
                 ["config.json", "diffusion_pytorch_model.safetensors"])
    base = folder("stabilityai/stable-diffusion-xl-base-1.0", "462165984030d82259a11f4367a4eed129e94a7b",
                  ["model_index.json", "scheduler/*", "tokenizer/*", "tokenizer_2/*", "*/config.json",
                   "text_encoder/model.fp16.safetensors", "text_encoder_2/model.fp16.safetensors",
                   "unet/diffusion_pytorch_model.fp16.safetensors"])
    pipe = StableDiffusionXLPipeline.from_pretrained(
        base, vae=AutoencoderKL.from_pretrained(vae, torch_dtype=torch.float16),
        torch_dtype=torch.float16, variant="fp16", use_safetensors=True).to("cuda")
    pipe.set_progress_bar_config(disable=True)
    return pipe(ask["prompt"], negative_prompt="blurry, deformed, extra fingers, watermark, text, low quality",
                width=ask["width"], height=ask["height"], num_inference_steps=30, guidance_scale=6.0,
                generator=dice).images


def clip(ask, dice):
    from diffusers import AutoencoderKLWan, WanPipeline
    from transformers import AutoTokenizer, UMT5EncoderModel
    at = folder("Wan-AI/Wan2.1-T2V-1.3B-Diffusers", "0fad780a534b6463e45facd96134c9f345acfa5b",
                ["*.json", "*.safetensors", "*.model"])
    # The part that reads the description is 11 GB, so it goes straight to the card, works once and leaves.
    reader = UMT5EncoderModel.from_pretrained(at / "text_encoder", torch_dtype=torch.bfloat16, device_map={"": 0})
    pipe = WanPipeline.from_pretrained(at, text_encoder=reader, transformer=None, vae=None,
                                       tokenizer=AutoTokenizer.from_pretrained(at / "tokenizer"))
    with torch.no_grad():
        wanted, unwanted = pipe.encode_prompt(
            ask["prompt"], negative_prompt="blurry, distorted, static, watermark, text, low quality",
            do_classifier_free_guidance=True, device="cuda")
    del reader, pipe
    gc.collect()
    torch.cuda.empty_cache()
    pipe = WanPipeline.from_pretrained(
        at, text_encoder=None, tokenizer=None, torch_dtype=torch.float16,
        vae=AutoencoderKLWan.from_pretrained(at, subfolder="vae", torch_dtype=torch.float32))
    pipe.enable_model_cpu_offload()
    pipe.set_progress_bar_config(disable=True)
    return pipe(prompt_embeds=wanted, negative_prompt_embeds=unwanted, width=ask["width"], height=ask["height"],
                num_frames=ask["frames"], num_inference_steps=30, guidance_scale=5.0, generator=dice,
                output_type="pil").frames[0]


def main(ask):
    if not torch.cuda.is_available():
        return {"ok": False, "error": "this Colab machine has no graphics card"}
    dice = torch.Generator("cpu").manual_seed(ask["seed"])
    images = picture(ask, dice) if ask["kind"] == "image" else clip(ask, dice)
    if refused(images[:: max(1, len(images) // 4)]):
        return {"ok": False, "refused": True,
                "error": "the picture check refused this result; try a different description"}
    out = Path(ask["out"])
    out.parent.mkdir(parents=True, exist_ok=True)
    if ask["kind"] == "image":
        images[0].save(out)
    else:
        with tempfile.TemporaryDirectory() as frames:
            for i, image in enumerate(images):
                image.save(f"{frames}/{i:04d}.png")
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(ask["fps"]),
                            "-i", f"{frames}/%04d.png", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "17",
                            "-movflags", "+faststart", str(out)], check=True)
    return {"ok": True}


print("ORVIMA_RESULT " + json.dumps(main(REQUEST)))
'''


def _size(kind: str, width: int, height: int) -> tuple[int, int]:
    """The nearest size the model was made for, in the shape that was asked for."""
    shape = max(256, min(int(width), 4096)) / max(256, min(int(height), 4096))
    if kind == "video":
        return (832, 480) if shape > 1.2 else (480, 832) if shape < 1 / 1.2 else (624, 624)
    shape = max(0.5, min(shape, 2.0))
    return round(1024 * shape**0.5 / 64) * 64, round(1024 / shape**0.5 / 64) * 64


def _run_on(runtime: str, ask: dict[str, Any]) -> dict[str, Any]:
    """Run the script in a session of its own, which is closed afterwards."""
    session = call("create_session", {"parent": runtime, "sessionId": f"orvima-{uuid.uuid4().hex[:12]}"}).get("name")
    if not session:
        raise ColabError("Colab did not open a session")
    try:
        done = _call_until_done("execute_code", {
            "session": session, "executionId": str(uuid.uuid4()),
            "code": f"import json\nREQUEST = json.loads({json.dumps(ask)!r})\n{_SCRIPT}",
        }, time.monotonic() + _JOB_SECONDS[ask["kind"]])
    finally:
        with contextlib.suppress(ColabError):
            call("delete_session", {"name": session}, timeout=30)
    for line in reversed(str(done.get("stdout") or "").splitlines()):
        if line.startswith("ORVIMA_RESULT "):
            with contextlib.suppress(ValueError):
                said = json.loads(line.removeprefix("ORVIMA_RESULT "))
                if isinstance(said, dict):
                    return said
    wrong = done.get("executionError") or {}
    reason = f"{wrong.get('name') or 'error'}: {str(wrong.get('value') or 'no result')[:200]}"
    raise ColabError(f"the work stopped on the Colab machine ({reason})")


def make(kind: str, prompt: str, out: Path, *, width: int = 1024, height: int = 1024, seed: int = 0,
         spend_units: bool = False) -> dict[str, Any]:
    """Make one picture or clip on Colab and save it at `out`. Raises ColabError when Colab cannot."""
    if kind not in _JOB_SECONDS:
        raise ColabError("only pictures and clips are made on Colab")
    if not str(prompt or "").strip():
        return {"ok": False, "refused": True, "error": "prompt is empty"}
    if not _one_at_a_time.acquire(blocking=False):
        raise ColabError("Colab is already making something for you")
    try:
        if not spend_units and _plan() != _FREE_PLAN:
            raise ColabError("this Google account is not on Colab's free plan, so a card could use up paid units")
        width, height = _size(kind, width, height)
        seed = int(seed) or uuid.uuid4().int % (2**31 - 1) + 1
        name = f"/content/orvima/{uuid.uuid4().hex}{out.suffix}"
        ask = {
            "kind": kind, "prompt": str(prompt)[:2000], "out": name, "seed": seed, "width": width, "height": height,
            "frames": 49, "fps": 16,
        }
        runtime = _open_runtime()
        said = _run_on(runtime, ask)
        if said.get("ok") is not True:
            if said.get("refused") is True:
                return {"ok": False, "refused": True, "error": str(said.get("error"))[:300]}
            raise ColabError(str(said.get("error") or "Colab made nothing")[:300])
        _fetch(runtime, name, out)
        return {"ok": True, "file": str(out), "seed": seed, "width": width, "height": height}
    finally:
        _one_at_a_time.release()


# ------------------------------------------------------------ the switches ----


def status() -> dict[str, Any]:
    """Whether it is on, and what Colab says about the owner's account. Opens nothing."""
    told: dict[str, Any] = {"on": is_on(), "ok": False}
    try:
        plan = _plan()
        told |= {"plan": plan.removeprefix("SUBSCRIPTION_TIER_").lower() or "unknown",
                 "free_card": _free_card_offered(), "runtime": _own_runtime() or None, "ok": True}
    except ColabError as exc:
        told["error"] = str(exc)
    return told


def switch(on: bool, project: str = "") -> dict[str, Any]:
    """Send pictures and clips to Colab from now on, or stop doing so. It goes on only once the sign-in works.

    `project` is the Google Cloud project to use from now on, instead of the one the sign-in came with.
    """
    if project:
        _remember(project=project)
    told = status() if on else {"ok": True}
    if told["ok"]:
        _remember(on=on)
        told["on"] = on
    return told


def stop() -> str:
    """Give back the machine Orvima opened, with everything on it. Returns its name, or nothing if there was none."""
    name = str(_state().get("runtime") or "")
    if name:
        call("delete_runtime", {"name": name, "allowMissing": True}, timeout=120)
        _remember(runtime=None)
    return name
