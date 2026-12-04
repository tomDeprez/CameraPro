# CameraPro installer for Windows. No admin rights needed. Nothing goes through the browser, so the
# files are not marked "from the Internet" and Windows SmartScreen does not stop them.
#   install or update:  irm https://raw.githubusercontent.com/tomDeprez/CameraPro/main/install.ps1 | iex
#   uninstall:          & ([scriptblock]::Create((irm https://raw.githubusercontent.com/tomDeprez/CameraPro/main/install.ps1))) -Uninstall
param(
    [switch]$Uninstall,
    [switch]$NoStart      # install without starting CameraPro
)
$ErrorActionPreference = "Stop"
# The messages below have no accents on purpose: Windows PowerShell 5.1 reads a script file
# without a byte-order mark as ANSI, and would show them garbled.

$Repo = "tomDeprez/CameraPro"
$dir = Join-Path $env:LOCALAPPDATA "CameraPro"
$exe = Join-Path $dir "CameraPro.exe"
$programs = [Environment]::GetFolderPath("Programs")
$menu = Join-Path $programs "CameraPro.lnk"
# The two things that need admin rights are left to virtualcam\camera.cmd, started by the user from this
# shortcut: the virtual camera other programs see (the driver of OBS Studio, shipped with CameraPro) and
# the firewall rule for phones. This script never asks for these rights itself: security software stops
# a script fetched from the Internet that does.
$cameraMenu = Join-Path $programs "CameraPro, cam$([char]0xE9)ra virtuelle.lnk"
$cam = Join-Path $env:ProgramFiles "CameraPro\virtualcam"   # where camera.cmd puts the driver
$classic = Test-Path (Join-Path $env:ProgramFiles "CameraPro\CameraPro.exe")   # CameraPro-Setup.exe's copy, with its own driver
$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
$env:CAMERAPRO_QUIET = "1"   # camera.cmd, when this script runs it, does not wait for a key

function Get-CameraDriver {   # the file registered as "OBS Virtual Camera", by OBS Studio or by CameraPro; nothing when none
    (Get-ItemProperty "HKLM:\SOFTWARE\Classes\CLSID\{A3FCE0F5-3493-419F-958A-ABA1250EC20B}\InprocServer32" -ErrorAction SilentlyContinue).'(default)'
}
function Test-Rule { [bool](Get-NetFirewallRule -DisplayName "CameraPro" -ErrorAction SilentlyContinue) }
function New-Shortcut([string]$path, [string]$target) {
    $link = (New-Object -ComObject WScript.Shell).CreateShortcut($path)
    $link.TargetPath = $target
    $link.WorkingDirectory = Split-Path $target
    $link.Save()
}

Get-Process CameraPro -ErrorAction SilentlyContinue | Stop-Process -Force   # an update replaces its files

if ($Uninstall) {
    # Only the camera that camera.cmd installed is removed: not OBS Studio's, not the classic installer's.
    if (-not $classic -and (Get-CameraDriver) -like "$cam\*") {
        if ($admin) { & "$cam\camera.cmd" /u | Out-Host }
        else { Write-Host "La camera virtuelle reste installee. Pour la retirer, lancez :  `"$cam\camera.cmd`" /u" -ForegroundColor Yellow }
    }
    Remove-Item $menu, $cameraMenu -ErrorAction SilentlyContinue
    if (Test-Path $dir) { Remove-Item $dir -Recurse -Force }
    Write-Host "CameraPro est desinstalle. Vos reglages restent dans $env:APPDATA\CameraPro (supprimez ce dossier pour les oublier)."
    # The rule may serve another copy of CameraPro, so it is not removed here.
    if (Test-Rule) { Write-Host "La regle de pare-feu reste aussi. Pour la retirer, dans un PowerShell administrateur : Remove-NetFirewallRule -DisplayName CameraPro" }
    return
}

$local = if ($PSScriptRoot) { Join-Path $PSScriptRoot "dist\CameraPro-windows.zip" } else { "" }
if ($local -and (Test-Path $local)) {
    $zip = $local   # running from a checkout: install what was just built
} else {
    $zip = Join-Path $env:TEMP "CameraPro-windows.zip"
    Write-Host "Telechargement de CameraPro (environ 100 Mo)..."
    $ProgressPreference = "SilentlyContinue"   # the progress bar makes Invoke-WebRequest very slow
    Invoke-WebRequest "https://github.com/$Repo/releases/latest/download/CameraPro-windows.zip" -OutFile $zip -UseBasicParsing
}

Write-Host "Installation dans $dir..."
if (Test-Path $dir) { Remove-Item $dir -Recurse -Force }   # settings live elsewhere, in %APPDATA%\CameraPro
New-Item -ItemType Directory -Force $dir | Out-Null
if (Get-Command tar.exe -ErrorAction SilentlyContinue) {
    tar.exe -xf $zip -C $dir   # Windows' own tar reads zip files, far faster than Expand-Archive on thousands of files
    if ($LASTEXITCODE) { throw "extraction failed" }
} else {
    Expand-Archive $zip $dir -Force
}
if ($zip -ne $local) { Remove-Item $zip -ErrorAction SilentlyContinue }
if (-not (Test-Path $exe)) { throw "CameraPro.exe is missing after extraction" }

New-Shortcut $menu $exe
$camera = Join-Path $dir "virtualcam\camera.cmd"
if (-not (Test-Path $camera)) { throw "virtualcam\camera.cmd is missing after extraction" }
New-Shortcut $cameraMenu $camera

Write-Host ""
Write-Host "CameraPro est installe (menu Demarrer : CameraPro)."
if ($admin -and -not ((Get-CameraDriver) -and (Test-Rule))) { & $camera | Out-Host }   # already allowed to: do it now
if (-not (Get-CameraDriver)) {
    Write-Host "A FAIRE pour la camera virtuelle (Teams, Zoom, Discord) : menu Demarrer, lancez 'CameraPro, camera virtuelle'" -ForegroundColor Yellow
    Write-Host "  et acceptez la demande de Windows. Sans elle, CameraPro marche quand meme : sources, scenes et lives." -ForegroundColor Yellow
}
if (-not (Test-Rule)) {
    Write-Host "A FAIRE pour connecter un telephone : le meme raccourci ouvre le port 8443 du pare-feu." -ForegroundColor Yellow
}
if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
    Write-Host "A FAIRE pour les lives : installez FFmpeg avec la commande  winget install Gyan.FFmpeg" -ForegroundColor Yellow
}

if (-not $NoStart) {
    Write-Host "Demarrage : la regie s'ouvre dans votre navigateur."
    Start-Process $exe -WorkingDirectory $dir
}
