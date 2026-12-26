"""Copy Orvima Chat and the IDE out of a finished web build into the Python package.

    cd web && npm ci && npm run build && cd .. && python scripts/build_chat.py
"""

import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT, INTO = ROOT / "web" / "out", ROOT / "src" / "orvima" / "chat_page"


def main() -> None:
    page = "".join((OUT / part / "index.html").read_text(encoding="utf-8") for part in ("chat", "ide"))
    wanted = set(re.findall(r"/((?:_next|glass)/[^\"\\\\ ]+)", page)) | {"glass/sky.js", "glass/hello.mp3"}
    wanted |= {f.relative_to(OUT).as_posix() for f in (OUT / "glass" / "fonts").glob("geologica-*")}
    wanted |= {f.relative_to(OUT).as_posix() for f in (OUT / "glass" / "fonts").glob("geist-*")}
    shutil.rmtree(INTO, ignore_errors=True)
    for name in ["chat/index.html", "ide/index.html", "icon.svg", *sorted(wanted)]:
        (INTO / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(OUT / name, INTO / name)
    size = sum(f.stat().st_size for f in INTO.rglob("*") if f.is_file())
    print(f"{len(wanted) + 3} files, {size / 1024:.0f} KB in {INTO}")


if __name__ == "__main__":
    main()
