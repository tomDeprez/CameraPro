@echo off
rem Starts the server and opens the control panel (http://localhost:8444). Needs ffmpeg for live streams.
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe python -m venv .venv || exit /b 1
.venv\Scripts\python -c "import aiohttp, av, numpy, pyvirtualcam, cryptography, segno, sounddevice, cv2, PIL, TikTokLive" 2>nul || .venv\Scripts\python -m pip install -q -r requirements.txt || exit /b 1
.venv\Scripts\python server.py %*
