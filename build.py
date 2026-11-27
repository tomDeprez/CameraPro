"""Builds dist\\CameraPro-Setup.exe: the program with PyInstaller, then its installer with Inno Setup.

    .venv\\Scripts\\python -m pip install pyinstaller
    .venv\\Scripts\\python build.py

To publish it (the installed copies then offer the update at their next start):
bump VERSION in server.py, build, and
    gh release create v<VERSION> dist\\CameraPro-Setup.exe --title "CameraPro <VERSION>" --generate-notes
"""
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parent
PAGES = ("index.html", "panel.html", "editor.js", "editor.css")  # served to browsers, so shipped beside the code
COMPILERS = (Path(os.environ.get("LOCALAPPDATA", "")) / "Programs/Inno Setup 6/ISCC.exe",
             Path(os.environ.get("ProgramFiles(x86)", "")) / "Inno Setup 6/ISCC.exe")

version = re.search(r'^VERSION = "([\d.]+)"', (ROOT / "server.py").read_text("utf-8"), re.M).group(1)
compiler = next((path for path in COMPILERS if path.exists()), None)
if compiler is None:
    sys.exit("Inno Setup 6 is missing: winget install JRSoftware.InnoSetup")

subprocess.run([sys.executable, "assets/make_art.py"], cwd=ROOT, check=True)
subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed", "--name", "CameraPro",
                "--icon", "assets/icon.ico", *(arg for page in PAGES for arg in ("--add-data", f"{page};.")),
                "--add-data", "assets/face_detection_yunet_2023mar.onnx;assets",  # faces.py reads it at start
                "server.py"], cwd=ROOT, check=True)
subprocess.run([str(compiler), f"/DAppVersion={version}", "installer.iss"], cwd=ROOT, check=True)
print(f"\nCameraPro {version}: {ROOT / 'dist' / 'CameraPro-Setup.exe'}")
