"""media_* tools: YouTube transcripts/search and music playback.

Uses yt-dlp (free, local) for YouTube data and Edge TTS / system player
for music. All operations are local-first.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from pathlib import Path


def youtube_transcript(url: str, language: str = "en") -> dict:
    """Fetch the transcript/subtitles of a YouTube video.

    Returns {"ok": True, "transcript": "...", "title": ..., "duration": ...}.
    """
    try:
        result = subprocess.run(
            ["yt-dlp", "--dump-json", "--skip-download", url],
            capture_output=True, text=True, timeout=60,
        )
        if result.returncode != 0:
            return {"ok": False, "error": result.stderr.strip()[:500]}

        info = json.loads(result.stdout)
        title = info.get("title", "")
        duration = info.get("duration", 0)

        # Try to get subtitles
        subs = info.get("subtitles", {}) or info.get("automatic_captions", {})
        lang_subs = subs.get(language, [])
        transcript = ""

        if lang_subs:
            # Download the subtitle file
            with tempfile.TemporaryDirectory() as tmpdir:
                subprocess.run(
                    ["yt-dlp", "--write-sub", "--sub-lang", language, "--skip-download",
                     "-o", f"{tmpdir}/%(id)s.%(ext)s", url],
                    capture_output=True, text=True, timeout=60,
                )
                # Find the subtitle file. Prefer VTT when both are present so
                # the SRT parse cannot overwrite a higher-quality VTT transcript.
                vtt_files = list(Path(tmpdir).glob("*.vtt"))
                srt_files = list(Path(tmpdir).glob("*.srt"))
                if vtt_files:
                    transcript = _parse_vtt(vtt_files[0].read_text(encoding="utf-8"))
                elif srt_files:
                    transcript = _parse_srt(srt_files[0].read_text(encoding="utf-8"))

        return {"ok": True, "title": title, "duration": duration, "transcript": transcript[:5000]}
    except FileNotFoundError:
        return {"ok": False, "error": "yt-dlp not installed: pip install yt-dlp"}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _parse_vtt(text: str) -> str:
    """Extract plain text from WebVTT subtitles."""
    lines = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("WEBVTT") or "-->" in line or line.isdigit():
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
        result = subprocess.run(
            ["yt-dlp", f"ytsearch{limit}:{query}", "--dump-json", "--skip-download", "--no-warnings"],
            capture_output=True, text=True, timeout=60,
        )
        if result.returncode != 0:
            return {"ok": False, "error": result.stderr.strip()[:500]}

        results = []
        for line in result.stdout.strip().splitlines():
            try:
                info = json.loads(line)
                results.append({
                    "title": info.get("title", ""),
                    "url": info.get("webpage_url", ""),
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
        out_path = media_dir / "audio.mp3"

        result = subprocess.run(
            ["yt-dlp", "-x", "--audio-format", "mp3", "-o", str(out_path), url],
            capture_output=True, text=True, timeout=120,
        )
        if result.returncode != 0:
            return {"ok": False, "error": result.stderr.strip()[:500]}

        # Find the downloaded file
        audio_files = list(media_dir.glob("*.mp3"))
        if not audio_files:
            return {"ok": False, "error": "no audio file downloaded"}

        # Play via system default
        import os
        if os.name == "nt":
            os.startfile(str(audio_files[0]))
        else:
            subprocess.Popen(["xdg-open", str(audio_files[0])])

        return {"ok": True, "url": url, "file": str(audio_files[0])}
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
        # npm installs forma-3d as a .cmd file on Windows, which only runs by its full path.
        exe = shutil.which("forma-3d") or "forma-3d"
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
    candidates = [explicit] if explicit else ["http://127.0.0.1:8766"]
    for url in candidates:
        try:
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
        import importlib.util  # noqa: PLC0415
        import os  # noqa: PLC0415
        import platform  # noqa: PLC0415
        import shutil  # noqa: PLC0415
        import socket  # noqa: PLC0415

        cuda_ok, gpu_name, vram_total, vram_free = _probe_nvidia_smi()
        has_forma = bool(shutil.which("forma-3d") or shutil.which("forma"))
        has_ffmpeg = bool(shutil.which("ffmpeg"))
        has_diffusers = importlib.util.find_spec("diffusers") is not None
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
) -> dict:
    """Generate image, video, 3D CAD, or voice routed by host/caller capabilities."""
    norm_kind = kind.strip().lower()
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

    # 3. Direct forma-3d fallback on host without bhaasm package if forma_code is supplied
    if norm_kind == "3d" and forma_code:
        import uuid  # noqa: PLC0415

        out_dir = Path.home() / ".orvima" / "media"
        out_dir.mkdir(parents=True, exist_ok=True)
        stem = uuid.uuid4().hex[:10]
        script = out_dir / f"{stem}.forma"
        glb = out_dir / f"{stem}.glb"
        png = out_dir / f"{stem}.png"
        script.write_text(forma_code.lstrip("\ufeff"), encoding="utf-8")
        # npm installs forma-3d as a .cmd file on Windows, which only runs by its full path.
        exe = shutil.which("forma-3d") or "forma-3d"
        proc = subprocess.run(
            [exe, "eval", "--strict", "--out", str(glb), "--render", str(png), str(script)],
            capture_output=True, text=True, timeout=60, check=False,
        )
        ok = proc.returncode == 0 and "WT=ok" in proc.stdout
        return {
            "ok": ok,
            "kind": "3d",
            "mode": "forma_3d",
            "file": str(glb) if ok else None,
            "preview_image": str(png) if ok else None,
            "error": None if ok else (proc.stderr or proc.stdout),
        }

    return {
        "ok": False,
        "kind": norm_kind,
        "reason": "no_capable_backend",
        "hint": "Start the CUDA worker (`python -m bhaasm.media.server --port 8766`) or set ORVIMA_MEDIA_WORKER_URL.",
        "capabilities": caps,
    }


def media_generate_image(prompt: str, forma_code: str = "", worker_url: str = "") -> dict:
    """Generate an image (CUDA diffusion or 3D CAD render) based on host/worker capabilities."""
    return media_generate("image", prompt, forma_code=forma_code, worker_url=worker_url)


def media_generate_video(prompt: str, forma_code: str = "", worker_url: str = "") -> dict:
    """Generate a video (CUDA diffusion MP4 or Forma turntable MP4) based on capabilities."""
    return media_generate("video", prompt, forma_code=forma_code, worker_url=worker_url)


def media_generate_3d(prompt: str, forma_code: str = "", worker_url: str = "") -> dict:
    """Generate and strictly verify a watertight 3D CAD mesh (.glb + .png) via Forma."""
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
