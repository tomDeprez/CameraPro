"""Builds dist\\CameraPro-Setup.exe: the program with PyInstaller, then its installer with Inno Setup.

    .venv\\Scripts\\python -m pip install pyinstaller
    .venv\\Scripts\\python build.py

To publish it (the installed copies then offer the update at their next start):
bump VERSION in server.py, build, and
    gh release create v<VERSION> dist\\CameraPro-Setup.exe dist\\CameraPro-windows.zip --title "CameraPro <VERSION>" --generate-notes
Both files must keep these names: install.ps1 and the README's link fetch them from the latest release.

OBS Studio must be installed on the PC that builds: its virtual camera driver is shipped with CameraPro,
so that users do not have to install OBS.
"""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pefile  # comes with PyInstaller

ROOT = Path(__file__).parent
PAGES = ("index.html", "panel.html", "editor.js", "editor.css")  # served to browsers, so shipped beside the code
COMPILERS = (Path(os.environ.get("LOCALAPPDATA", "")) / "Programs/Inno Setup 6/ISCC.exe",
             Path(os.environ.get("ProgramFiles(x86)", "")) / "Inno Setup 6/ISCC.exe")

version = re.search(r'^VERSION = "([\d.]+)"', (ROOT / "server.py").read_text("utf-8"), re.M).group(1)
compiler = next((path for path in COMPILERS if path.exists()), None)
if compiler is None:
    sys.exit("Inno Setup 6 is missing: winget install JRSoftware.InnoSetup")
OBS = Path(os.environ.get("ProgramFiles", "")) / "obs-studio"
DRIVER = [OBS / "core/win-dshow/data" / f"obs-virtualcam-module{bits}.dll" for bits in (64, 32)]
if not all(path.exists() for path in DRIVER):
    sys.exit("OBS Studio is missing: winget install OBSProject.OBSStudio (its virtual camera driver is shipped)")

subprocess.run([sys.executable, "assets/make_art.py"], cwd=ROOT, check=True)
subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed", "--name", "CameraPro",
                "--icon", "assets/icon.ico", *(arg for page in PAGES for arg in ("--add-data", f"{page};.")),
                "--add-data", "assets/face_detection_yunet_2023mar.onnx;assets",  # faces.py reads it at start
                "server.py"], cwd=ROOT, check=True)
# The virtual camera's driver, unchanged from OBS Studio. It is GPL 2: its licence and the address of its
# source go with it. The installers register it. placeholder.png is what it shows while CameraPro is closed.
cam = ROOT / "dist" / "CameraPro" / "virtualcam"
cam.mkdir()
for path in DRIVER:
    shutil.copy2(path, cam)
for name in ("placeholder.png", "camera.cmd"):  # camera.cmd registers the driver where install.ps1 installed
    shutil.copy2(ROOT / "assets" / name, cam)
shutil.copy2(OBS / "data/obs-studio/license/gplv2.txt", cam / "LICENSE.txt")
info = pefile.PE(str(DRIVER[0])).VS_FIXEDFILEINFO[0]
obs = f"{info.FileVersionMS >> 16}.{info.FileVersionMS & 0xFFFF}.{info.FileVersionLS >> 16}"
(cam / "README.txt").write_text(
    f"obs-virtualcam-module64.dll and obs-virtualcam-module32.dll are the virtual camera of OBS Studio {obs},\n"
    "unmodified, copyright the OBS Project, under the GNU General Public License version 2 (LICENSE.txt).\n"
    f"Their source code: https://github.com/obsproject/obs-studio/tree/{obs}/plugins/win-dshow/virtualcam-module\n",
    "utf-8")
subprocess.run([str(compiler), f"/DAppVersion={version}", "installer.iss"], cwd=ROOT, check=True)
# The same program as a plain zip, for install.ps1: fetched by PowerShell instead of a browser,
# it is not marked "from the Internet", so SmartScreen does not stop it and no admin right is needed.
shutil.make_archive(str(ROOT / "dist" / "CameraPro-windows"), "zip", ROOT / "dist" / "CameraPro")
print(f"\nCameraPro {version}: {ROOT / 'dist' / 'CameraPro-Setup.exe'} and CameraPro-windows.zip")
