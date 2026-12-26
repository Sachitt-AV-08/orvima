"""media_* tools: YouTube transcripts/search and music playback.

Uses yt-dlp (free, local) for YouTube data and Edge TTS / system player
for music. All operations are local-first.
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .browser_helpers import nobody_there


def _yt_trouble(done: subprocess.CompletedProcess) -> str:
    """What went wrong, without the advice about versions that yt-dlp prints first."""
    lines = done.stderr.strip().splitlines()
    return "\n".join([line for line in lines if line.startswith("ERROR")] or lines)[:500]


def _yt_dlp(*args: str, timeout: int = 60) -> subprocess.CompletedProcess:
    """Run yt-dlp, from the PATH or from this Python."""
    exe = shutil.which("yt-dlp")
    if exe is None and importlib.util.find_spec("yt_dlp") is None:
        raise FileNotFoundError("yt-dlp")
    return subprocess.run(
        [*([exe] if exe else [sys.executable, "-m", "yt_dlp"]), "--encoding", "utf-8", *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
    )


def youtube_transcript(url: str, language: str = "en") -> dict:
    """Fetch the transcript/subtitles of a YouTube video.

    Returns {"ok": True, "transcript": "...", "title": ..., "duration": ...}.
    """
    try:
        result = _yt_dlp("--dump-json", "--skip-download", "--no-playlist", "--", url)  # "--": never an option
        if result.returncode != 0:
            return {"ok": False, "error": _yt_trouble(result)}

        info = json.loads(result.stdout)
        title = info.get("title", "")
        duration = info.get("duration", 0)

        # The uploader's own subtitles if there are any, else YouTube's automatic ones.
        written = info.get("subtitles") or {}
        automatic = info.get("automatic_captions") or {}
        source = written if _pick_language(written, language) else automatic
        chosen = _pick_language(source, language)
        transcript = ""

        if chosen:
            # Download the subtitle file
            with tempfile.TemporaryDirectory() as tmpdir:
                fetched = _yt_dlp(
                    "--write-sub" if source is written else "--write-auto-sub", "--sub-lang", chosen,
                    "--sub-format", "vtt/srt/best", "--skip-download", "--no-playlist",
                    "-o", f"{tmpdir}/%(id)s.%(ext)s", "--", url,
                )
                # Find the subtitle file. Prefer VTT when both are present so
                # the SRT parse cannot overwrite a higher-quality VTT transcript.
                vtt_files = list(Path(tmpdir).glob("*.vtt"))
                srt_files = list(Path(tmpdir).glob("*.srt"))
                if vtt_files:
                    transcript = _parse_vtt(vtt_files[0].read_text(encoding="utf-8"))
                elif srt_files:
                    transcript = _parse_srt(srt_files[0].read_text(encoding="utf-8"))
                elif fetched.returncode != 0:
                    why = _yt_trouble(fetched) or f"yt-dlp stopped with code {fetched.returncode}"
                    return {"ok": False, "error": f"the {chosen} subtitles could not be fetched: {why}"}

        out = {"ok": True, "title": title, "duration": duration, "language": chosen, "transcript": transcript[:20000],
               "automatic": bool(chosen) and source is automatic, "truncated": len(transcript) > 20000}
        if not transcript:
            out["note"] = f"this video has no subtitles in {language!r}"
            out["languages"] = sorted({*written, *automatic})[:60]
        return out
    except FileNotFoundError:
        return {"ok": False, "error": "yt-dlp not installed: pip install yt-dlp"}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _pick_language(tracks: dict, language: str) -> str:
    """`en` should also find `en-US`."""
    if language in tracks:
        return language
    return next((k for k in sorted(tracks) if k.split("-")[0] == language.split("-")[0]), "")


def _parse_vtt(text: str) -> str:
    """Extract plain text from WebVTT subtitles."""
    lines = []
    # What comes before the first time stamp describes the file.
    head, stamp, cues = text.partition("-->")
    for line in (stamp + cues).splitlines():
        line = line.strip()
        if not line or "-->" in line or line.isdigit():
            continue
        # Remove VTT tags
        import re
        line = re.sub(r"<[^>]+>", "", line)
        if line and line not in lines:
            lines.append(line)
    return " ".join(lines)


def _parse_srt(text: str) -> str:
    """Extract plain text from SRT subtitles."""
    lines = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.isdigit() or "-->" in line:
            continue
        if line not in lines:
            lines.append(line)
    return " ".join(lines)


def youtube_search(query: str, limit: int = 5) -> dict:
    """Search YouTube and return top results (title, url, duration, channel)."""
    try:
        # Flat: read the list itself. Opening every video was slow, and one blocked video failed them all.
        result = _yt_dlp(
            f"ytsearch{max(1, min(int(limit), 50))}:{query}", "--dump-json", "--flat-playlist", "--no-warnings"
        )
        if result.returncode != 0:
            return {"ok": False, "error": _yt_trouble(result)}

        results = []
        for line in result.stdout.strip().splitlines():
            try:
                info = json.loads(line)
                results.append({
                    "title": info.get("title", ""),
                    "url": info.get("webpage_url") or info.get("url", ""),
                    "duration": info.get("duration", 0),
                    "channel": info.get("channel", info.get("uploader", "")),
                    "views": info.get("view_count", 0),
                })
            except json.JSONDecodeError:
                continue

        return {"ok": True, "query": query, "results": results}
    except FileNotFoundError:
        return {"ok": False, "error": "yt-dlp not installed: pip install yt-dlp"}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def music_search(query: str, limit: int = 5) -> dict:
    """Search YouTube for music and return playable results."""
    return youtube_search(f"{query} music", limit=limit)


def music_play(url: str) -> dict:
    """Play a YouTube video's audio using the system player.

    Downloads audio to a persistent file and plays it via the default media player.
    """
    try:
        # Use persistent directory so the file survives after function returns
        media_dir = Path.home() / ".orvima" / "media"
        media_dir.mkdir(parents=True, exist_ok=True)
        # One file per song: a shared name kept playing whichever came first.
        result = _yt_dlp(
            "-x", "--audio-format", "mp3", "--no-playlist", "--no-simulate", "--print", "after_move:filepath",
            "-o", str(media_dir / "%(id)s.%(ext)s"), "--", url, timeout=180,
        )
        if result.returncode != 0:
            return {"ok": False, "error": _yt_trouble(result)}
        lines = result.stdout.strip().splitlines()
        song = Path(lines[-1]) if lines else media_dir / "missing"
        if not song.is_file():
            return {"ok": False, "error": "no audio file downloaded"}

        # Play via system default
        import os
        if os.name == "nt":
            os.startfile(str(song))
        else:
            subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(song)])

        return {"ok": True, "url": url, "file": str(song)}
    except FileNotFoundError:
        return {"ok": False, "error": "yt-dlp not installed: pip install yt-dlp"}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _probe_nvidia_smi() -> tuple[bool, str, int, int]:
    import shutil  # noqa: PLC0415

    exe = shutil.which("nvidia-smi")
    if not exe:
        return False, "", 0, 0
    try:
        proc = subprocess.run(
            [exe, "--query-gpu=name,memory.total,memory.free", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=3, check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            parts = [p.strip() for p in proc.stdout.strip().splitlines()[0].split(",")]
            if len(parts) >= 3:
                return True, parts[0], int(float(parts[1])), int(float(parts[2]))
    except Exception:
        pass
    return False, "", 0, 0


def _resolve_media_worker(worker_url: str = "") -> str:
    import os  # noqa: PLC0415
    import urllib.request  # noqa: PLC0415

    explicit = (
        worker_url
        or os.environ.get("ORVIMA_MEDIA_WORKER_URL")
        or os.environ.get("BHAASM_MEDIA_WORKER_URL")
        or ""
    ).strip().rstrip("/")
    if "#" in explicit or "?" in explicit:
        return ""  # would send the request to another path than /health and /generate
    candidates = [explicit] if explicit else ["http://127.0.0.1:8766"]
    for url in candidates:
        try:
            if nobody_there(url):
                continue
            with urllib.request.urlopen(f"{url}/health", timeout=1.5) as r:  # noqa: S310
                data = json.loads(r.read().decode())
                if data.get("ok"):
                    return url
        except Exception:
            continue
    return ""


def media_capabilities(worker_url: str = "") -> dict:
    """Inspect local host and remote GPU worker capabilities for image/video/3D/voice."""
    try:
        from bhaasm.media.capabilities import probe_capabilities  # type: ignore  # noqa: PLC0415

        host = probe_capabilities().to_dict()
    except Exception:
        import os  # noqa: PLC0415
        import platform  # noqa: PLC0415
        import shutil  # noqa: PLC0415
        import socket  # noqa: PLC0415

        from . import picture_engine  # noqa: PLC0415

        cuda_ok, gpu_name, vram_total, vram_free = _probe_nvidia_smi()
        has_forma = bool(shutil.which("forma-3d") or shutil.which("forma") or _own_forma())
        has_ffmpeg = bool(shutil.which("ffmpeg"))
        has_diffusers = bool(picture_engine.python())
        has_edge = importlib.util.find_spec("edge_tts") is not None
        tier = "gpu_workstation" if (cuda_ok and vram_total >= 6000) else "edge_cpu"
        can_diff = cuda_ok and vram_total >= 6000 and has_diffusers
        host = {
            "hostname": socket.gethostname(),
            "os": platform.system(),
            "arch": platform.machine(),
            "cpu_count": os.cpu_count() or 1,
            "cuda_available": cuda_ok,
            "gpu_name": gpu_name,
            "vram_total_mb": vram_total,
            "vram_free_mb": vram_free,
            "has_forma": has_forma,
            "has_ffmpeg": has_ffmpeg,
            "has_diffusers": has_diffusers,
            "has_edge_tts": has_edge,
            "tier": tier,
            "modalities": {
                "text": {"ready": True, "mode": "local_llm"},
                "3d": {"ready": has_forma, "mode": "forma_3d" if has_forma else "unavailable"},
                "voice": {"ready": has_edge, "mode": "edge_tts" if has_edge else "unavailable"},
                "image": {
                    "ready": can_diff or has_forma,
                    "mode": "diffusion_cuda" if can_diff else ("forma_render_only" if has_forma else "unavailable"),
                },
                "video": {
                    "ready": (can_diff and has_ffmpeg) or (has_forma and has_ffmpeg),
                    "mode": (
                        "diffusion_frames_ffmpeg"
                        if (can_diff and has_ffmpeg)
                        else ("forma_turntable_ffmpeg" if (has_forma and has_ffmpeg) else "unavailable")
                    ),
                },
            },
        }

    live_worker = _resolve_media_worker(worker_url)
    worker_caps = None
    if live_worker:
        try:
            import urllib.request  # noqa: PLC0415

            with urllib.request.urlopen(f"{live_worker}/capabilities", timeout=2.0) as r:  # noqa: S310
                worker_caps = json.loads(r.read().decode())
        except Exception:
            worker_caps = None

    return {
        "ok": True,
        "host": host,
        "worker_url": live_worker or None,
        "worker": worker_caps,
    }


def media_generate(
    kind: str,
    prompt: str,
    forma_code: str = "",
    worker_url: str = "",
    caller_capabilities: dict | None = None,
    prefer: str = "auto",
    width: int = 512,
    height: int = 512,
    seed: int = 0,
    owner_here: bool = False,
) -> dict:
    """Generate image, video, 3D CAD, or voice routed by host/caller capabilities.

    `owner_here` says that this computer's owner is asking. Only then may it use their Google Colab.
    """
    norm_kind = kind.strip().lower()
    note = ""
    if owner_here and norm_kind in ("image", "video") and not forma_code and not worker_url:
        made, note = _from_colab(norm_kind, prompt, prefer, width, height, seed)
        if made:
            return made
    out = _generate_here(norm_kind, prompt, forma_code, worker_url, caller_capabilities, prefer, width, height, seed)
    if note:
        out["note"] = note
    return out


def _from_colab(kind: str, prompt: str, prefer: str, width: int, height: int, seed: int) -> tuple[dict | None, str]:
    """What the owner's Colab made, or nothing and the reason why not."""
    from . import colab  # noqa: PLC0415

    if prefer in ("local", "offload") or not colab.is_on():
        return None, ""
    out = _media_file(".png" if kind == "image" else ".mp4")
    try:
        made = colab.make(
            kind, prompt, out, width=width, height=height, seed=seed, spend_units=prefer == "colab",
        )
    except colab.ColabError as exc:
        return None, f"Google Colab did not make this: {exc}. It was tried without Colab instead."
    return {"kind": kind, "mode": "google_colab", "prompt": prompt, **made}, ""


def _generate_here(
    norm_kind: str, prompt: str, forma_code: str, worker_url: str, caller_capabilities: dict | None, prefer: str,
    width: int, height: int, seed: int,
) -> dict:
    """The same without Colab: this computer, or a worker of the owner's."""
    caps = media_capabilities(worker_url=worker_url)
    host_mods = (caps.get("host") or {}).get("modalities") or {}
    local_mod = host_mods.get(norm_kind, {})

    # 1. If local Python has bhaasm.media AND local host natively supports diffusion/modality, use it
    can_local_bhaasm = False
    try:
        from bhaasm.media import MediaDispatcher  # type: ignore  # noqa: PLC0415

        can_local_bhaasm = bool(local_mod.get("ready")) and (
            norm_kind in ("3d", "voice")
            or bool(local_mod.get("diffusion_local"))
            or (bool(forma_code) and local_mod.get("mode") != "unavailable")
        )
    except Exception:
        MediaDispatcher = None  # type: ignore[assignment]

    if can_local_bhaasm and prefer != "offload" and MediaDispatcher is not None:
        return MediaDispatcher().generate(
            norm_kind,
            prompt,
            caller_capabilities=caller_capabilities,
            worker_url=worker_url or None,
            prefer=prefer,
            forma_code=forma_code or None,
        )

    # 2. If a GPU / Bhaasm media worker is reachable, route heavy image/video generation to it
    target_worker = caps.get("worker_url") or (caller_capabilities or {}).get("worker_url") or ""
    if target_worker and prefer != "local":
        import os  # noqa: PLC0415
        import urllib.request  # noqa: PLC0415

        from .planner import _ollama_available  # noqa: PLC0415

        ollama_url, _ = _ollama_available()
        payload = json.dumps({
            "kind": norm_kind,
            "prompt": prompt,
            "forma_code": forma_code or None,
            "caller_capabilities": caller_capabilities or caps.get("host"),
            "bhaasm_url": ollama_url or os.environ.get("ORVIMA_BHAASM_URL") or None,
        }).encode("utf-8")
        req = urllib.request.Request(
            f"{str(target_worker).rstrip('/')}/generate",
            data=payload,
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=300) as r:  # noqa: S310
                out = json.loads(r.read().decode())
                if isinstance(out, dict):
                    out.setdefault("routed_via", target_worker)
                return out
        except Exception as exc:
            return {
                "ok": False,
                "kind": norm_kind,
                "error": f"worker {target_worker} failed: {exc}",
                "capabilities": caps,
            }

    # 3. This computer: Forma for anything given as 3D code, the graphics card for the rest.
    if forma_code and norm_kind in ("3d", "image", "video"):
        return _from_forma(norm_kind, forma_code)
    if norm_kind == "3d":
        return _forma_guide(prompt)
    if norm_kind in ("image", "video"):
        return _from_graphics_card(norm_kind, prompt, width, height, seed, caps)
    return {"ok": False, "kind": norm_kind, "reason": "no_capable_backend", "capabilities": caps}


def _media_file(suffix: str) -> Path:
    import uuid  # noqa: PLC0415

    folder = Path.home() / ".orvima" / "media"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{uuid.uuid4().hex[:10]}{suffix}"


#: The exact Forma that was checked: where npm keeps it, and its fingerprint.
_FORMA_AT = "https://registry.npmjs.org/forma-3d/-/forma-3d-0.4.6.tgz"
_FORMA_SHA512 = "Acy+KBhai/0CluGkdrvMLyMxEhLE7CorwxZWxgSiqtnmDtGrJv/CkrVmAP963ilFcwGaRASODvcy5VZ/VjIoxw=="


def _node() -> str:
    """Node, which Forma runs on. Playwright always brings one along."""
    if found := shutil.which("node"):
        return found
    spec = importlib.util.find_spec("playwright")
    for folder in (spec.submodule_search_locations or []) if spec else []:
        for name in ("node.exe", "node"):
            if (Path(folder) / "driver" / name).is_file():
                return str(Path(folder) / "driver" / name)
    return ""


def _own_forma() -> list[str]:
    """The command for Orvima's own copy of Forma, if it has fetched one."""
    start = Path.home() / ".orvima" / "tools" / "forma-3d-0.4.6" / "package" / "bin" / "forma.mjs"
    node = _node() if start.is_file() else ""
    return [node, str(start)] if node else []


def fetch_forma() -> None:
    """Get the free 3D tool (half a megabyte) when this computer has none."""
    if shutil.which("forma-3d") or _own_forma() or not _node():
        return
    import base64  # noqa: PLC0415
    import hashlib  # noqa: PLC0415
    import io  # noqa: PLC0415
    import tarfile  # noqa: PLC0415
    import urllib.request  # noqa: PLC0415

    with urllib.request.urlopen(_FORMA_AT, timeout=60) as r:  # noqa: S310
        packed = r.read(20_000_000)
    if base64.b64encode(hashlib.sha512(packed).digest()).decode() != _FORMA_SHA512:
        raise RuntimeError("the 3D tool did not arrive as expected, so it was not used")
    home = Path.home() / ".orvima" / "tools"
    home.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=home) as folder, tarfile.open(fileobj=io.BytesIO(packed)) as tar:
        tar.extractall(folder, filter="data")
        (home / "forma-3d-0.4.6").mkdir(exist_ok=True)
        if not (home / "forma-3d-0.4.6" / "package").exists():
            (Path(folder) / "package").rename(home / "forma-3d-0.4.6" / "package")


def _run_forma(*args: str) -> subprocess.CompletedProcess:
    # npm installs forma-3d as a .cmd file on Windows, which only runs by its full path.
    exe = shutil.which("forma-3d")
    return subprocess.run(
        [*([exe] if exe else _own_forma() or ["forma-3d"]), *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, check=False,
    )


_NO_FORMA = "the free 3D tool is not installed; run: npm install -g forma-3d"


def _forma_guide(prompt: str) -> dict:
    """What the AI needs to write the model itself: Forma turns code into shapes, not words."""
    try:
        guide = _run_forma("spec").stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return {"ok": False, "kind": "3d", "reason": "no_capable_backend", "error": _NO_FORMA}
    return {
        "ok": False,
        "kind": "3d",
        "reason": "needs_forma_code",
        "next": f"Write Forma code for {prompt!r} using this guide, then call this tool again with it as forma_code.",
        "guide": guide,
        "example": "base = box(2,1,0.2)\npole = cyl(0.1,1) | move(0,0,0.6)\n# the base ends where the pole starts",
    }


#: Put before the AI's own lines. Joining two points by hand with turns and moves is where models go wrong.
_FORMA_HELPERS = """\
def _lean(a,b,c,r0,r1) = cone(r0,r1,sqrt(a*a+b*b+c*c)) \
| rot(0,acos(c/sqrt(a*a+b*b+c*c))*180/pi,atan2(b,a)*180/pi)
def rod(x0,y0,z0,x1,y1,z1,r0,r1) = _lean(x1-x0,y1-y0,z1-z0,r0,r1) | move((x0+x1)/2,(y0+y1)/2,(z0+z1)/2)
def horn(x0,y0,z0,x1,y1,z1,x2,y2,z2,r) = sweep([(r*cos(i*pi/6),r*sin(i*pi/6)) for i in range(12)], \
bezier([(x0,y0,z0),(x1,y1,z1),(x2,y2,z2)], segs=12), scale_end=0.1)
"""

_WRITE_FORMA = """You turn a request into one good-looking 3D model by writing Forma code.
Reply with the code only: no explanation, no markdown.

The whole language:
{guide}

Two more shapes are ready to use. Do not define them again:
- rod(x0,y0,z0, x1,y1,z1, r0,r1): a straight limb from the first point to the second, r0 thick at the start and r1
  at the end. Use it for every leg, arm, stem, finger or branch: you give both ends, so it needs no rot or move.
- horn(x0,y0,z0, x1,y1,z1, x2,y2,z2, r): a curved limb from the first point to the last that narrows to a point and
  bends towards the middle one. Use it for claws, horns, tusks, tails, thorns and petals.

Rules:
- First decide the few points where parts meet, as numbers (hip_z = 0.8), and use them in both parts.
  Joined parts overlap.
- One statement per line. Give every part its own name: seat = ..., leg1 = ...
- z is up. The model stands on z=0, is 1 to 3 units across, and faces -y.
- box, cyl, cone, sphere and torus are centred on 0,0,0 until moved. sin and cos take radians; rot takes degrees.
- Give every part a fitting, natural colour as its last step: | mat("wood", color=(0.55,0.35,0.2), roughness=0.6)
- Aim for 6 to 25 parts, true proportions, and the details that make the thing easy to recognise.
- Use only names, operations and options listed above.

A small example, a desk lamp:
elbow_x = -0.35
elbow_z = 0.75
head_x = 0.3
head_z = 1.15
foot = cyl(0.32,0.05,48) | move(0,0,0.025) | mat("steel", color=(0.2,0.22,0.25), metallic=0.8, roughness=0.3)
lower = rod(0,0,0.04, elbow_x,0,elbow_z, 0.03,0.03) | mat("brass", color=(0.8,0.6,0.25), metallic=1, roughness=0.3)
elbow = sphere(0.05) | move(elbow_x,0,elbow_z) | mat("brass", color=(0.8,0.6,0.25), metallic=1, roughness=0.3)
upper = rod(elbow_x,0,elbow_z, head_x,0,head_z, 0.03,0.03) | mat("brass", color=(0.8,0.6,0.25), roughness=0.3)
shade = rod(head_x,0,head_z+0.05, head_x+0.18,0,head_z-0.25, 0.07,0.24) | mat("red", color=(0.75,0.15,0.1))"""

_LOOK_AGAIN = """The picture shows your model of: {prompt}
F is from the front, R from the right, T from above, and ISO from a corner.

Your code:
{code}
{loose}
Look at it as a strict sculptor would. Is it clearly and at first sight what was asked for? Are any parts floating,
pointing the wrong way, hidden, missing, or the wrong size?
If it is right, reply with the one word GOOD. Otherwise reply with the whole corrected code, and nothing else."""


def _only_code(reply: str) -> str:
    """The code in a model's reply, without its thoughts or the fence around it."""
    import re  # noqa: PLC0415

    text = re.sub(r"<think>[\s\S]*?</think>", "", str(reply))
    fenced = re.findall(r"```[\w-]*\n([\s\S]*?)```", text)
    text = (max(fenced, key=len) if fenced else text).replace("```", "").strip()
    return text if "=" in text else ""


def _loose_parts(script: Path, parts: list[str]) -> list[str]:
    """Parts that touch nothing the rest of the model hangs on."""
    try:
        done = _run_forma("eval", "--scene", "--json", "--critique", str(script))
        contacts = json.loads(done.stdout.strip().splitlines()[-1])["lint"]["contacts"]
    except (OSError, subprocess.SubprocessError, IndexError, KeyError, TypeError, ValueError):
        return []
    groups = [{p} for p in parts]
    for pair in contacts:
        touching = [g for g in groups if g & {pair.get("a"), pair.get("b")}]
        if len(touching) > 1:
            groups = [g for g in groups if g not in touching] + [set().union(*touching)]
    groups.sort(key=len, reverse=True)
    return sorted(p for g in groups[1:] for p in g)


def model_from_words(
    kind: str, prompt: str, ask: Callable[[str, str, str], str], *, sees: bool = True, tries: int = 6, looks: int = 2,
) -> dict:
    """Have an AI write the 3D model, show it each mistake and then the result, until the model is right.

    `ask(system, question, picture)` returns the AI's words; the picture is base64, or empty.
    An AI that uses Orvima's tools does not need this: it writes the code itself.
    """
    import base64  # noqa: PLC0415

    try:
        fetch_forma()
    except Exception as exc:  # noqa: BLE001 - no internet, most likely
        return {"ok": False, "kind": kind, "error": f"the free 3D tool could not be fetched: {exc}"}
    guide = _forma_guide(prompt)
    if "guide" not in guide:
        return guide
    system, wanted = _WRITE_FORMA.format(guide=guide["guide"]), f"Model this: {prompt}"
    question, picture, best, trouble = wanted, "", "", ""
    for _ in range(tries):
        try:
            code = _only_code(ask(system, question, picture))
        except Exception:
            if best:
                break  # a good model is already there; nobody was free to look it over
            raise
        if not code and best:
            break  # it is happy with what it sees
        made = _from_forma("3d", _FORMA_HELPERS + code) if code else {"ok": False, "error": "that was not Forma code"}
        picture = ""
        if not made["ok"]:
            trouble = str(made.get("error") or "")
            question = (
                f"{wanted}\n\nYour last code was:\n{code}\n\nForma refused it:\n{trouble[:1200]}\n"
                f"(Line numbers count {_FORMA_HELPERS.count(chr(10))} lines that come before yours.)\n\n"
                "Write the whole model again with that put right. Code only."
            )
            continue
        best, png = code, Path(made["preview_image"])
        loose = _loose_parts(png.with_suffix(".forma"), list(made["parts"]))
        if sees and png.is_file():
            picture = base64.b64encode(png.read_bytes()).decode()
        for suffix in (".forma", ".glb", ".png"):
            png.with_suffix(suffix).unlink(missing_ok=True)
        if looks <= 0 or not (picture or loose):
            break
        looks -= 1
        about = f"\nA check found parts that touch nothing: {', '.join(loose[:12])}. Join them.\n" if loose else ""
        question = _LOOK_AGAIN.format(prompt=prompt, code=code, loose=about)
        if not picture:
            question = (
                f"{wanted}\n\nYour last code was:\n{code}\n{about}\nWrite the whole model again with that put right."
            )
    if not best:
        return {
            "ok": False, "kind": kind, "reason": "model_not_solid", "details": trouble[:600],
            "error": "the AI could not get this shape right. Try a simpler description, or one thing at a time.",
        }
    made = _from_forma("video" if kind == "video" else "image", _FORMA_HELPERS + best)
    if kind != "video" and made["ok"]:
        from PIL import Image  # noqa: PLC0415

        with Image.open(made["preview_image"]) as shot:
            _no_label(shot.convert("RGB")).save(made["preview_image"])
    if kind == "3d" and made["ok"]:
        made.update(kind="3d", mode="forma_3d", file=made["model"])
    return {**made, "forma_code": best}


def _from_forma(kind: str, forma_code: str) -> dict:
    """A checked 3D model, a picture of it, or a clip of it turning round."""
    script = _media_file(".forma")
    glb, png = script.with_suffix(".glb"), script.with_suffix(".png")
    code = forma_code.lstrip("\ufeff").rstrip() + "\n"
    script.write_text(code, encoding="utf-8")
    try:
        proc = _run_forma(
            "eval", "--strict", "--scene", "--json", "--out", str(glb), "--render", str(png), "--size", "768",
            *(() if kind == "3d" else ("--view", "iso")), str(script),
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return {"ok": False, "kind": kind, "error": _NO_FORMA if isinstance(exc, OSError) else str(exc)}
    try:
        report = json.loads(proc.stdout.strip().splitlines()[-1])
    except (IndexError, ValueError):
        report = {}
    parts = report.get("parts") or {}
    ok = proc.returncode == 0 and bool(parts) and all(p.get("watertight") for p in parts.values())
    if not ok:
        why = proc.stderr.strip() or str(report.get("error") or report.get("text") or proc.stdout.strip())
        return {"ok": False, "kind": kind, "mode": "forma_3d", "file": None, "preview_image": None, "error": why[:1500]}
    out = {"ok": True, "kind": kind, "mode": "forma_3d", "file": str(glb), "preview_image": str(png), "error": None,
           "parts": {n: {"size": p.get("size"), "volume": p.get("volume")} for n, p in parts.items()}}
    if kind == "image":
        out.update(mode="forma_render", file=str(png), model=str(glb))
    if kind == "video":
        try:
            out.update(mode="forma_turntable", file=str(_turntable(code, list(parts), script)), model=str(glb))
        except Exception as exc:  # noqa: BLE001 - the model itself is fine and already saved
            return {**out, "ok": False, "file": None, "model": str(glb), "error": f"could not make the clip: {exc}"}
    return out


def _no_label(image: Any) -> Any:
    """Forma writes the name of the view, "ISO", in the corner. Cover it with the background beside it."""
    wide, high = round(image.width * 0.08), round(image.height * 0.05)
    image.paste(image.crop((wide, 0, 2 * wide, high)), (0, 0))
    return image


def _turntable(code: str, parts: list[str], script: Path, frames: int = 48) -> Path:
    """Render the model once per step of a full turn and join the pictures."""
    from concurrent.futures import ThreadPoolExecutor  # noqa: PLC0415

    from PIL import Image  # noqa: PLC0415

    from .picture_engine import frames_to_video  # noqa: PLC0415

    def shot(folder: str, i: int) -> Image.Image:
        turned = Path(folder) / f"{i}.forma"
        turn = "".join(f"{p} = {p} | rot(0,0,{360 * i / frames:.3f})\n" for p in parts)
        turned.write_text(code + turn, encoding="utf-8")
        png = turned.with_suffix(".png")
        done = _run_forma("render", "--scene", "--view", "iso", "--size", "640", "--out", str(png), str(turned))
        if not png.is_file():
            raise RuntimeError(done.stderr.strip()[:300] or "no picture came back")
        with Image.open(png) as image:
            return _no_label(image.convert("RGB"))

    out = script.with_suffix(".mp4")
    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(max_workers=6) as pool:
        frames_to_video(list(pool.map(lambda i: shot(folder, i), range(frames))), out, 16)
    return out


def _make_room_on_the_card(free_mb: int, needed_mb: int = 5000) -> None:
    """Ask Ollama to put down the model it keeps loaded after a chat. It picks it up again by itself."""
    if free_mb >= needed_mb:
        return
    import time  # noqa: PLC0415
    import urllib.request  # noqa: PLC0415

    ollama = "http://127.0.0.1:11434/api"

    def loaded() -> list[str]:
        with urllib.request.urlopen(f"{ollama}/ps", timeout=2) as r:
            return [str(m["name"]) for m in json.loads(r.read()).get("models") or [] if m.get("size_vram")]

    try:
        for name in loaded():
            body = json.dumps({"model": name, "keep_alive": 0}).encode()
            with urllib.request.urlopen(f"{ollama}/generate", data=body, timeout=10):
                pass
        for _ in range(20):
            if not loaded():
                return
            time.sleep(0.25)
    except (OSError, ValueError, KeyError):
        return  # no Ollama here, or it is busy; the engine says so itself if there is too little room


def _from_graphics_card(kind: str, prompt: str, width: int, height: int, seed: int, caps: dict) -> dict:
    from . import picture_engine  # noqa: PLC0415

    host = caps.get("host") or {}
    problem = ""
    if not str(prompt or "").strip():
        problem = "prompt is empty"
    elif not host.get("cuda_available") or (host.get("vram_total_mb") or 0) < 6000:
        problem = "making pictures needs an NVIDIA graphics card with 6 GB of memory or more"
    elif not host.get("has_diffusers"):
        problem = "the picture engine is not installed; run: pip install orvima[image]"
    elif not picture_engine.ready():
        problem = "the free picture models are not downloaded yet (4.5 GB, once); run: orvima media setup"
    elif kind == "video" and not host.get("has_ffmpeg"):
        problem = "clips need ffmpeg, which is not installed"
    if problem:
        return {
            "ok": False,
            "kind": kind,
            "reason": "no_capable_backend",
            "error": problem,
            "hint": "ORVIMA_MEDIA_WORKER_URL can point to another computer that makes them. "
                    "For a drawing of a solid object, pass Forma code as forma_code instead.",
            "capabilities": caps,
        }
    _make_room_on_the_card(int(host.get("vram_free_mb") or 0))
    limit = 1024 if kind == "image" else 640
    out = _media_file(".png" if kind == "image" else ".mp4")
    made = picture_engine.run({
        "kind": kind, "prompt": prompt, "out": str(out), "seed": seed,
        "width": max(256, min(int(width), limit)), "height": max(256, min(int(height), limit)),
    })
    return {"kind": kind, "mode": "diffusion_cuda", "prompt": prompt, **made}


def media_generate_image(
    prompt: str, forma_code: str = "", worker_url: str = "", width: int = 512, height: int = 512, seed: int = 0
) -> dict:
    """Make a picture from a description, on this computer's graphics card; returns the PNG's path.

    If the user switched on Google Colab (`orvima colab on`), it is made there, larger; the first one takes minutes.

    With forma_code, renders that 3D model instead. The same seed gives the same picture.
    """
    return media_generate(
        "image", prompt, forma_code=forma_code, worker_url=worker_url, width=width, height=height, seed=seed,
        owner_here=True,
    )


def media_generate_video(
    prompt: str, forma_code: str = "", worker_url: str = "", width: int = 512, height: int = 512, seed: int = 0
) -> dict:
    """Make a two-second silent clip from a description, on this computer's graphics card; returns the MP4's path.

    If the user switched on Google Colab (`orvima colab on`), it is made there: three seconds, taking many minutes.

    With forma_code, films that 3D model turning round instead.
    """
    return media_generate(
        "video", prompt, forma_code=forma_code, worker_url=worker_url, width=width, height=height, seed=seed,
        owner_here=True,
    )


def media_generate_3d(prompt: str, forma_code: str = "", worker_url: str = "") -> dict:
    """Build a 3D model (.glb, with a preview .png) from Forma code and check it is solid.

    Call it without forma_code first to get the short Forma guide; then write the
    code for what is wanted and call again with it.
    """
    return media_generate("3d", prompt, forma_code=forma_code, worker_url=worker_url)


MEDIA_TOOLS = (
    youtube_transcript,
    youtube_search,
    music_search,
    music_play,
    media_capabilities,
    media_generate_image,
    media_generate_video,
    media_generate_3d,
)
