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
$menu = Join-Path ([Environment]::GetFolderPath("Programs")) "CameraPro.lnk"

Get-Process CameraPro -ErrorAction SilentlyContinue | Stop-Process -Force   # an update replaces its files

if ($Uninstall) {
    Remove-Item $menu -ErrorAction SilentlyContinue
    if (Test-Path $dir) { Remove-Item $dir -Recurse -Force }
    Write-Host "CameraPro est desinstalle. Vos reglages restent dans $env:APPDATA\CameraPro (supprimez ce dossier pour les oublier)."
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

$link = (New-Object -ComObject WScript.Shell).CreateShortcut($menu)
$link.TargetPath = $exe
$link.WorkingDirectory = $dir
$link.Save()

Write-Host ""
Write-Host "CameraPro est installe (menu Demarrer : CameraPro)."
# CameraPro shows its picture through OBS Studio's virtual camera driver.
if (-not (Test-Path "HKLM:\SOFTWARE\Classes\CLSID\{A3FCE0F5-3493-419F-958A-ABA1250EC20B}")) {
    Write-Host "A FAIRE : installez OBS Studio (https://obsproject.com), CameraPro utilise sa camera virtuelle." -ForegroundColor Yellow
}
if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
    Write-Host "A FAIRE pour les lives : installez FFmpeg avec la commande  winget install Gyan.FFmpeg" -ForegroundColor Yellow
}
# Phones reach CameraPro on port 8443; opening it needs admin rights, which this installer does not ask for.
if (-not (Get-NetFirewallRule -DisplayName "CameraPro" -ErrorAction SilentlyContinue)) {
    $admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
        [Security.Principal.WindowsBuiltInRole]::Administrator)
    if ($admin) {
        New-NetFirewallRule -DisplayName "CameraPro" -Direction Inbound -Protocol TCP -LocalPort 8443 -Action Allow | Out-Null
        Write-Host "Pare-feu : port 8443 ouvert pour les telephones."
    } else {
        Write-Host "A FAIRE pour connecter un telephone : dans un PowerShell administrateur, lancez" -ForegroundColor Yellow
        Write-Host '  New-NetFirewallRule -DisplayName "CameraPro" -Direction Inbound -Protocol TCP -LocalPort 8443 -Action Allow'
    }
}

if (-not $NoStart) {
    Write-Host "Demarrage : la regie s'ouvre dans votre navigateur."
    Start-Process $exe -WorkingDirectory $dir
}
