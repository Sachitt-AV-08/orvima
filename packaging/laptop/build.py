"""Build the laptop app, and its installer when Inno Setup's ISCC.exe is on the PATH or in ISCC.

    python packaging/laptop/build.py [--no-installer]
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "src"))

from orvima import __version__, laptop  # noqa: E402

VERSION = """VSVersionInfo(
  ffi=FixedFileInfo(filevers={n}, prodvers={n}),
  kids=[StringFileInfo([StringTable("040904B0", [
    StringStruct("CompanyName", "Orvima"), StringStruct("FileDescription", "Orvima"),
    StringStruct("FileVersion", "{v}"), StringStruct("ProductName", "Orvima"), StringStruct("ProductVersion", "{v}"),
    StringStruct("LegalCopyright", "MIT License")])]), VarFileInfo([VarStruct("Translation", [1033, 1200])])])
"""


def main() -> None:
    build = HERE / "build"
    build.mkdir(exist_ok=True)
    sizes = [(n, n) for n in (16, 20, 24, 32, 40, 48, 64, 128, 256)]
    laptop._picture().save(build / "orvima.ico", sizes=sizes)
    numbers = tuple([*(int(p) for p in __version__.split(".")[:3]), 0])
    (build / "version.txt").write_text(VERSION.format(n=numbers, v=__version__), encoding="utf-8")
    subprocess.run(
        [sys.executable, "-m", "PyInstaller", "--noconfirm", "--log-level", "WARN", "--distpath", str(HERE / "dist"),
         "--workpath", str(build / "work"), str(HERE / "orvima.spec")], check=True, cwd=ROOT,
    )
    if "--no-installer" in sys.argv:
        return
    iscc = os.environ.get("ISCC") or shutil.which("ISCC")
    if not iscc:
        sys.exit("ISCC.exe (Inno Setup 6) was not found, so there is no installer. Set ISCC to its path.")
    subprocess.run([iscc, "/Qp", f"/DVersion={__version__}", str(HERE / "orvima.iss")], check=True)


if __name__ == "__main__":
    main()
