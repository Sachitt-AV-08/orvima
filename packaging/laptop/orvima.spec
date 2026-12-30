# The laptop app: Orvima.exe (a window) and orvima-cli.exe (the same commands as `orvima`), sharing one folder.
#   pip install ".[app,mcp,voice,cache]" yt-dlp pyinstaller && python packaging/laptop/build.py
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_submodules, copy_metadata

ROOT = Path(SPECPATH).parents[1]
sys.path.insert(0, str(ROOT / "src"))
BUILD = Path(SPECPATH) / "build"

datas, binaries, hidden = [], [], collect_submodules("orvima")
for part in ("chat_page", "models", "templates", "overlay_fonts", "know_how"):
    datas.append((str(ROOT / "src" / "orvima" / part), f"orvima/{part}"))
for name in ("call_room.html", "meeting.html", "picture_engine.py"):  # the last runs in another Python, which needs the file
    datas.append((str(ROOT / "src" / "orvima" / name), "orvima"))
for name in ("playwright", "yt_dlp", "faster_whisper"):
    more = collect_all(name)
    datas += more[0]; binaries += more[1]; hidden += more[2]
hidden += collect_submodules("uvicorn") + collect_submodules("mcp.server") + ["edge_tts", "sounddevice", "soundfile", "redis",
    "segno", "cryptography.hazmat.bindings._rust", "cryptography.hazmat.primitives.asymmetric.ec"]
for name in ("orvima", "mcp"):
    datas += copy_metadata(name)

common = dict(
    pathex=[str(ROOT / "src")], binaries=binaries, datas=datas, hiddenimports=hidden,
    excludes=["torch", "diffusers", "transformers", "matplotlib", "pytest", "IPython", "scipy.io.matlab"],
)
app = Analysis([str(Path(SPECPATH) / "start_app.py")], **common)
cli = Analysis([str(Path(SPECPATH) / "start_cli.py")], **common)
look = dict(icon=str(BUILD / "orvima.ico"), version=str(BUILD / "version.txt"), upx=False)
app_exe = EXE(PYZ(app.pure), app.scripts, [], exclude_binaries=True, name="Orvima", console=False, **look)
cli_exe = EXE(PYZ(cli.pure), cli.scripts, [], exclude_binaries=True, name="orvima-cli", console=True, **look)
COLLECT(app_exe, app.binaries, app.datas, cli_exe, cli.binaries, cli.datas, name="Orvima", upx=False)
