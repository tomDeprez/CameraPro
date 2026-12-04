# CameraPro installer for Windows. Nothing goes through the browser, so the files are not marked
# "from the Internet" and Windows SmartScreen does not stop them. CameraPro itself needs no admin rights.
# Windows asks once for them, for the virtual camera and the firewall: refusing only leaves these two out.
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
# The virtual camera's driver is loaded by other programs, for every user of the PC. So it is copied where
# only an administrator can write, not left in a folder any program of this user can change.
# shortcut: an update does not refresh this copy, uninstall then install to get a newer driver.
$cam = Join-Path $env:ProgramFiles "CameraPro\virtualcam"
$classic = Test-Path (Join-Path $env:ProgramFiles "CameraPro\CameraPro.exe")   # CameraPro-Setup.exe's copy, with its own driver and rule

function Get-CameraDriver {   # the file registered as "OBS Virtual Camera", by OBS Studio or by CameraPro; nothing when none
    (Get-ItemProperty "HKLM:\SOFTWARE\Classes\CLSID\{A3FCE0F5-3493-419F-958A-ABA1250EC20B}\InprocServer32" -ErrorAction SilentlyContinue).'(default)'
}
function Test-Rule { [bool](Get-NetFirewallRule -DisplayName "CameraPro" -ErrorAction SilentlyContinue) }
function Get-DriverCommands([string]$flags) {   # for 64-bit then 32-bit programs, as OBS Studio's own script does
    foreach ($bits in @("System32", "64"), @("SysWOW64", "32")) {
        'Start-Process "$env:WINDIR\{0}\regsvr32.exe" -Wait -ArgumentList ''{1} "{2}\obs-virtualcam-module{3}.dll"''' -f $bits[0], $flags, $cam, $bits[1]
    }
}
function Invoke-Admin([string[]]$commands) {   # everything that needs admin rights in one go: Windows asks once
    $code = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($commands -join "`n"))
    try { Start-Process powershell -Verb RunAs -Wait -WindowStyle Hidden -ArgumentList "-NoProfile", "-EncodedCommand", $code }
    catch { }   # refused: the caller looks at what is there afterwards
}

Get-Process CameraPro -ErrorAction SilentlyContinue | Stop-Process -Force   # an update replaces its files

if ($Uninstall) {
    # Only the driver this script installed is removed: not OBS Studio's, not the classic installer's.
    if (-not $classic -and (Get-CameraDriver) -like "$cam\*") {
        Write-Host "Windows demande une autorisation, pour retirer la camera virtuelle."
        Invoke-Admin (@(Get-DriverCommands "/u /s") + @(
            "Remove-Item '$cam' -Recurse -Force -ErrorAction SilentlyContinue",   # a driver another program still has loaded stays on disk, unregistered
            "if (-not (Get-ChildItem '$(Split-Path $cam)' -Force)) { Remove-Item '$(Split-Path $cam)' }"))
        if (Get-CameraDriver) { Write-Host "Autorisation refusee : la camera virtuelle reste en place." -ForegroundColor Yellow }
    }
    Remove-Item $menu -ErrorAction SilentlyContinue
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

$link = (New-Object -ComObject WScript.Shell).CreateShortcut($menu)
$link.TargetPath = $exe
$link.WorkingDirectory = $dir
$link.Save()

Write-Host ""
Write-Host "CameraPro est installe (menu Demarrer : CameraPro)."

# The two things that need admin rights: the virtual camera other programs see (the driver of OBS Studio,
# shipped in the "virtualcam" folder; OBS Studio's own is used when it is installed), and the firewall
# rule that lets phones reach CameraPro on port 8443.
$todo = @()
$driver = Join-Path $dir "virtualcam"
if (-not (Get-CameraDriver) -and (Test-Path $driver)) {
    $todo += "New-Item -ItemType Directory -Force '$cam' | Out-Null"
    $todo += "Copy-Item '$($driver.Replace("'", "''"))\*' '$cam' -Force"
    $todo += Get-DriverCommands "/i /s"
}
if (-not (Test-Rule)) {
    $todo += "New-NetFirewallRule -DisplayName CameraPro -Direction Inbound -Protocol TCP -LocalPort 8443 -Action Allow | Out-Null"
}
if ($todo) {
    Write-Host "Windows demande une autorisation : elle installe la camera virtuelle et laisse les telephones se connecter."
    Write-Host "Vous pouvez la refuser : CameraPro marche quand meme, sans ces deux choses."
    Invoke-Admin $todo
}
if (Get-CameraDriver) {
    Write-Host "Camera virtuelle : prete. Dans Teams, Zoom ou Discord, elle s'appelle OBS Virtual Camera."
} else {
    Write-Host "A FAIRE pour la camera virtuelle : relancez cette installation et acceptez la demande de Windows." -ForegroundColor Yellow
}
if (Test-Rule) {
    Write-Host "Pare-feu : port 8443 ouvert pour les telephones."
} else {
    Write-Host "A FAIRE pour connecter un telephone : relancez cette installation et acceptez la demande de Windows." -ForegroundColor Yellow
}
if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
    Write-Host "A FAIRE pour les lives : installez FFmpeg avec la commande  winget install Gyan.FFmpeg" -ForegroundColor Yellow
}

if (-not $NoStart) {
    Write-Host "Demarrage : la regie s'ouvre dans votre navigateur."
    Start-Process $exe -WorkingDirectory $dir
}
