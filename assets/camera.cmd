@echo off
rem CameraPro: installs the virtual camera other programs see (the driver of OBS Studio, in this folder)
rem and lets phones reach CameraPro through the firewall.  "camera.cmd /u" removes that camera.
rem Both need administrator rights: started with a double click, this asks Windows for them.
rem The driver is copied under Program Files first: other programs load it, for every user of the PC,
rem so it must not stay in a folder any program of this user can change.
rem The messages have no accents: the console's code page would garble them.
setlocal
set "SELF=%~f0"
set "CAM=%ProgramFiles%\CameraPro\virtualcam"
set "KEY=HKLM\SOFTWARE\Classes\CLSID\{A3FCE0F5-3493-419F-958A-ABA1250EC20B}"

net session >nul 2>&1
if errorlevel 1 (
    rem The space after the argument: PowerShell refuses an empty list when there is none.
    powershell -NoProfile -Command "Start-Process -Verb RunAs -FilePath $env:SELF -ArgumentList '%~1 '"
    exit /b
)
if /i "%~1"=="/u" goto remove

rem A camera already registered (by OBS Studio, or by CameraPro's classic installer) is the same driver: it is kept.
reg query "%KEY%" >nul 2>&1 && goto firewall
if /i not "%~dp0"=="%CAM%\" (
    mkdir "%CAM%" 2>nul
    copy /y "%~dp0*" "%CAM%\" >nul
)
rem For 64-bit then 32-bit programs, the same commands as OBS Studio's own script.
"%WINDIR%\System32\regsvr32.exe" /i /s "%CAM%\obs-virtualcam-module64.dll"
"%WINDIR%\SysWOW64\regsvr32.exe" /i /s "%CAM%\obs-virtualcam-module32.dll"

:firewall
netsh advfirewall firewall show rule name="CameraPro" >nul 2>&1 || netsh advfirewall firewall add rule name="CameraPro" dir=in action=allow protocol=TCP localport=8443 >nul
reg query "%KEY%" >nul 2>&1 && (echo Camera virtuelle : prete. Dans Teams, Zoom ou Discord, elle s'appelle OBS Virtual Camera.) || (echo ECHEC : la camera virtuelle n'a pas pu etre installee.)
netsh advfirewall firewall show rule name="CameraPro" >nul 2>&1 && (echo Pare-feu : port 8443 ouvert pour les telephones.) || (echo ECHEC : le port 8443 n'a pas pu etre ouvert.)
echo Relancez CameraPro s'il est ouvert.
goto end

:remove
rem Only CameraPro's own camera: OBS Studio's is left alone.
reg query "%KEY%\InprocServer32" /ve 2>nul | find /i "%CAM%" >nul
if errorlevel 1 (
    echo La camera virtuelle installee n'est pas celle de CameraPro : rien n'est retire.
    goto end
)
"%WINDIR%\System32\regsvr32.exe" /u /s "%CAM%\obs-virtualcam-module64.dll"
"%WINDIR%\SysWOW64\regsvr32.exe" /u /s "%CAM%\obs-virtualcam-module32.dll"
echo Camera virtuelle retiree.
if not defined CAMERAPRO_QUIET pause
rem The classic installer's copy keeps its files. This script may be one of those deleted:
rem "(goto)" ends it first, so that Windows does not look for its next line in a file that is gone.
if not exist "%ProgramFiles%\CameraPro\CameraPro.exe" (goto) 2>nul & rd /s /q "%CAM%" & rd "%ProgramFiles%\CameraPro" 2>nul
exit /b

:end
if not defined CAMERAPRO_QUIET pause
