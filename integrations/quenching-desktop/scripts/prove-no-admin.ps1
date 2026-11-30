# Proves that the quenching desktop app installs, runs and uninstalls per user on Windows, with no
# administrator rights (epic 732, D12):
#   1. the NSIS installer's manifest asks for no elevation (asInvoker);
#   2. a silent install lands in %LOCALAPPDATA%\quenching, with its uninstall entry under HKCU and
#      none under HKLM;
#   3. the installed app starts (`--check-service` exits 0, 1 or 2: 2 only means no `cq` on PATH);
#   4. the silent uninstall removes the executable and the HKCU entry;
#   5. with -Portable, the zip runs from a plain folder, carries the `portable` marker and adds
#      no uninstall entry.
# The release workflow runs it on every Windows build; its runner is an administrator, so there
# it proves where the app goes. Run it on a corporate machine without administrator rights to
# prove the rest: a non-zero exit there names the step that was blocked.
#
# Usage: powershell -NoProfile -File integrations/quenching-desktop/scripts/prove-no-admin.ps1 `
#          -Installer <quenching_X.Y.Z_x64-setup.exe> [-Portable <quenching_X.Y.Z_x64-portable.zip>]
param(
    [Parameter(Mandatory = $true)][string]$Installer,
    [string]$Portable
)

$ErrorActionPreference = "Stop"
$name = "quenching"
$exe = Join-Path $env:LOCALAPPDATA "$name\quenching-desktop.exe"
$uninstallPath = "Software\Microsoft\Windows\CurrentVersion\Uninstall"

function Step([string]$text) { Write-Host "== $text" }
function Fail([string]$text) { Write-Host "!! $text"; exit 1 }

# The uninstall entries whose DisplayName is the app's, under one registry hive.
function Entries([string]$hive) {
    $roots = @("${hive}:\$uninstallPath")
    if ($hive -eq "HKLM") { $roots += "HKLM:\Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall" }
    $found = @()
    foreach ($root in $roots) {
        if (-not (Test-Path $root)) { continue }
        foreach ($key in Get-ChildItem $root) {
            $props = Get-ItemProperty $key.PSPath
            if ($props.PSObject.Properties["DisplayName"] -and $props.DisplayName -eq $name) { $found += $key.PSPath }
        }
    }
    return , $found
}

# Starts the app with --check-service and returns its exit code.
function Check-Service([string]$path) {
    $run = Start-Process $path -ArgumentList "--check-service" -Wait -PassThru
    return $run.ExitCode
}

# Repeats `condition` every second until it is true, or fails with `description`.
function Wait-For([scriptblock]$condition, [int]$seconds, [string]$description) {
    $deadline = (Get-Date).AddSeconds($seconds)
    while ((Get-Date) -lt $deadline) {
        if (& $condition) { return }
        Start-Sleep -Seconds 1
    }
    Fail "timed out: $description"
}

$principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
$elevated = $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
Write-Host "   elevated token: $elevated (a proof without administrator rights runs with False)"

Step "1. the installer asks for no elevation"
$text = [Text.Encoding]::ASCII.GetString([IO.File]::ReadAllBytes($Installer))
$level = [regex]::Match($text, 'requestedExecutionLevel level="([A-Za-z]+)"').Groups[1].Value
Write-Host "   requestedExecutionLevel: $level"
if ($level -ne "asInvoker") { Fail "the installer asks for '$level', not asInvoker" }

Step "2. silent per-user install"
$install = Start-Process $Installer -ArgumentList "/S" -Wait -PassThru
if ($install.ExitCode -ne 0) { Fail "the installer exited $($install.ExitCode)" }
if (-not (Test-Path $exe)) { Fail "no $exe after the install" }
$user = Entries "HKCU"
$machine = Entries "HKLM"
Write-Host "   installed: $exe; HKCU entries: $($user.Count); HKLM entries: $($machine.Count)"
if ($user.Count -eq 0) { Fail "no uninstall entry under HKCU" }
if ($machine.Count -ne 0) { Fail "an uninstall entry under HKLM: the install was per machine" }

Step "3. the installed app starts"
$code = Check-Service $exe
Write-Host "   --check-service exited $code"
if ($code -notin 0, 1, 2) { Fail "the installed app did not start (exit $code)" }

Step "4. silent uninstall"
$uninstaller = Join-Path $env:LOCALAPPDATA "$name\uninstall.exe"
Start-Process $uninstaller -ArgumentList "/S" -Wait | Out-Null
# The NSIS uninstaller copies itself to a temporary folder and returns before it finishes.
Wait-For { -not (Test-Path $exe) -and (Entries "HKCU").Count -eq 0 } 60 "the uninstall to remove $exe and its HKCU entry"
Write-Host "   removed"

if ($Portable) {
    Step "5. portable zip"
    $folder = Join-Path ([IO.Path]::GetTempPath()) "quenching-portable-proof"
    if (Test-Path $folder) { Remove-Item -Recurse -Force $folder }
    Expand-Archive -Path $Portable -DestinationPath $folder
    if (-not (Test-Path (Join-Path $folder "portable"))) { Fail "the zip carries no 'portable' marker" }
    $code = Check-Service (Join-Path $folder "quenching-desktop.exe")
    Write-Host "   --check-service exited $code"
    if ($code -notin 0, 1, 2) { Fail "the portable app did not start (exit $code)" }
    if ((Entries "HKCU").Count -ne 0) { Fail "the portable app added an uninstall entry" }
    Remove-Item -Recurse -Force $folder
}

Write-Host "== per-user proof: ok (elevated token: $elevated)"
exit 0
