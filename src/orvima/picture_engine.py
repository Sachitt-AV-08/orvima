"""Makes pictures and short clips on this computer's own graphics card.

Runs as its own process (`python -m orvima.picture_engine`), so the card's
memory is free again as soon as the picture is done. Reads one JSON request on
stdin and writes one JSON answer as its last line.

The models are free to download and use: DreamShaper 8 LCM (CreativeML Open
RAIL-M) for pictures and AnimateLCM (MIT) for movement. `orvima media setup`
fetches them once, about 4.5 GB; after that nothing leaves this computer.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

#: (repository, the exact version checked, the files used)
_PICTURES = (
    "Lykon/dreamshaper-8-lcm",
    "4645d8bc6a8e6b106d21606d63e8460cdad4f1a6",
    ("DreamShaper8_LCM.safetensors", "*.json", "*.txt", "safety_checker/model.safetensors"),
)
_MOVEMENT = (
    "wangfuyun/AnimateLCM",
    "3d4d00fc113225e1040f4d3bec504b6ec750c10c",
    ("config.json", "diffusion_pytorch_model.fp16.safetensors", "AnimateLCM_sd15_t2v_lora.safetensors"),
)
_AVOID = "blurry, deformed, extra fingers, watermark, text, low quality"
FRAMES = 16
FPS = 8


def _folder(model: tuple, *, download: bool = False) -> Path:
    from huggingface_hub import snapshot_download  # noqa: PLC0415

    repo, revision, files = model
    return Path(snapshot_download(repo, revision=revision, allow_patterns=list(files), local_files_only=not download))


def ready() -> bool:
    """Whether the models are already on this computer."""
    try:
        pictures, movement = _folder(_PICTURES), _folder(_MOVEMENT)
    except Exception:  # noqa: BLE001 - not installed, or not downloaded
        return False
    return (pictures / _PICTURES[2][0]).is_file() and (movement / _MOVEMENT[2][1]).is_file()


def download() -> None:
    for model in (_PICTURES, _MOVEMENT):
        _folder(model, download=True)


def _checker(folder: Path, torch: Any) -> dict[str, Any]:
    from diffusers.pipelines.stable_diffusion.safety_checker import (  # noqa: PLC0415
        StableDiffusionSafetyChecker,
    )
    from transformers import CLIPImageProcessor  # noqa: PLC0415

    return {
        "safety_checker": StableDiffusionSafetyChecker.from_pretrained(
            folder / "safety_checker", torch_dtype=torch.float16
        ),
        "feature_extractor": CLIPImageProcessor.from_pretrained(folder / "feature_extractor"),
    }


def _refused(pipe: Any, images: list, torch: Any) -> bool:
    """The model's own check for explicit pictures. It stays on."""
    import numpy as np  # noqa: PLC0415

    seen = pipe["feature_extractor"](images, return_tensors="pt").pixel_values.to(torch.float16)
    _, flags = pipe["safety_checker"](images=np.stack([np.asarray(i) for i in images]), clip_input=seen)
    return any(flags)


def make(request: dict[str, Any]) -> dict[str, Any]:
    import torch  # noqa: PLC0415
    from diffusers import LCMScheduler, StableDiffusionPipeline  # noqa: PLC0415

    kind, prompt, out = request["kind"], request["prompt"], Path(request["out"])
    width, height = (int(request.get(k) or 512) // 8 * 8 for k in ("width", "height"))
    seed = int(request.get("seed") or 0) or int(torch.randint(1, 2**31 - 1, (1,)))
    # Stop at what is free. Past that, Windows borrows ordinary memory and a clip takes an hour.
    free, total = torch.cuda.mem_get_info()
    torch.cuda.set_per_process_memory_fraction(max(0.1, (free - 200 * 2**20) / total))
    folder = _folder(_PICTURES)
    check = _checker(folder, torch)
    pipe = StableDiffusionPipeline.from_single_file(
        str(folder / _PICTURES[2][0]), config=str(folder), torch_dtype=torch.float16, local_files_only=True,
        # Checked below, once per clip instead of once per frame.
        safety_checker=None, requires_safety_checker=False, feature_extractor=check["feature_extractor"],
    )
    pipe.scheduler = LCMScheduler.from_config(pipe.scheduler.config)
    dice = torch.Generator("cpu").manual_seed(seed)
    if kind == "image":
        pipe.to("cuda")
        images = pipe(
            prompt, negative_prompt=_AVOID, width=width, height=height, num_inference_steps=8, guidance_scale=2.0,
            generator=dice,
        ).images
    else:
        from diffusers import AnimateDiffPipeline, MotionAdapter  # noqa: PLC0415

        movement = _folder(_MOVEMENT)
        adapter = MotionAdapter.from_pretrained(movement, variant="fp16", torch_dtype=torch.float16)
        pipe = AnimateDiffPipeline.from_pipe(pipe, motion_adapter=adapter, torch_dtype=torch.float16)
        pipe.scheduler = LCMScheduler.from_config(pipe.scheduler.config, beta_schedule="linear")
        pipe.load_lora_weights(str(movement), weight_name=_MOVEMENT[2][2], adapter_name="lcm")
        pipe.set_adapters(["lcm"], [0.8])
        pipe.vae.enable_slicing()
        pipe.enable_model_cpu_offload()
        images = pipe(
            # Guidance above 1 runs every frame twice, which does not fit beside other programs in 8 GB.
            prompt, width=width, height=height, num_frames=FRAMES, num_inference_steps=8, guidance_scale=1.0,
            generator=dice, decode_chunk_size=2,
        ).frames[0]
    if _refused(check, images[:: max(1, len(images) // 4)], torch):
        return {"ok": False, "error": "the picture check refused this result; try a different description"}
    if kind == "image":
        images[0].save(out)
    else:
        frames_to_video(images, out, FPS)
    return {"ok": True, "file": str(out), "seed": seed, "width": width, "height": height}


def frames_to_video(images: list, out: Path, fps: int) -> None:
    """Join pictures into an MP4 that plays everywhere."""
    exe = shutil.which("ffmpeg")
    if exe is None:
        raise RuntimeError("ffmpeg is not installed; it joins the pictures into a video")
    with tempfile.TemporaryDirectory() as folder:
        for i, image in enumerate(images):
            image.convert("RGB").save(Path(folder) / f"{i:04d}.png")
        done = subprocess.run(
            [exe, "-y", "-loglevel", "error", "-framerate", str(fps), "-i", str(Path(folder) / "%04d.png"),
             "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "17", "-movflags", "+faststart", str(out)],
            capture_output=True, text=True, timeout=120, check=False,
        )
    if done.returncode != 0:
        raise RuntimeError(done.stderr.strip()[:300] or f"ffmpeg stopped with code {done.returncode}")


def run(request: dict[str, Any], timeout: int = 600) -> dict[str, Any]:
    """Make one picture or clip in a process of its own."""
    done = subprocess.run(
        [sys.executable, "-m", "orvima.picture_engine"], input=json.dumps(request), capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=timeout, check=False,
    )
    try:
        return json.loads(done.stdout.strip().splitlines()[-1])
    except (IndexError, ValueError):
        return {"ok": False, "error": (done.stderr.strip().splitlines() or ["the picture engine stopped"])[-1][:400]}


if __name__ == "__main__":
    try:
        answer = make(json.loads(sys.stdin.read()))
    except Exception as exc:  # noqa: BLE001 - the caller reads JSON, not a traceback
        problem = f"{type(exc).__name__}: {exc}"[:600]
        if "OutOfMemory" in problem:
            problem = "not enough free graphics memory; close other programs using the card, or ask for a smaller size"
        answer = {"ok": False, "error": problem}
    print(json.dumps(answer), flush=True)
