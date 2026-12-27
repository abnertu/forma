# Installs the WinBoat guest server on a disposable Windows runner, for Windows
# PowerShell 5.1 with administrator rights. The first scenario installs the
# patched server as a new guest does. The second installs the upstream server
# and sends it the patched one as WinBoat does after an update.
param(
    # Holds patched, upstream and version (modules/winboat/tests/guest-server.nix).
    [Parameter(Mandatory = $true)][string]$PayloadDirectory
)

Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'

$Server = 'http://127.0.0.1:7148'
# A synthetic password and its argon2id hash, as WinBoat writes it for the guest.
$Password = 'fixture-password'
$PasswordHash = '$argon2id$v=19$m=4096,t=3,p=1$bmFjcmUtZml4dHVyZS1zYWx0$8lSnWGwbM7PUcBZ/TttSdTFyQeqT4T7yrsRPA2qVeE0'
$Install = 'C:\Program Files\WinBoat'
$Oem = 'C:\OEM'
$Patched = [System.IO.File]::ReadAllText((Join-Path $PayloadDirectory 'version')).Trim()

function Get-Version {
    try { (Invoke-RestMethod -Uri "$Server/version" -TimeoutSec 5).version } catch { $null }
}

function Wait-Version([string]$Expected, [int]$Seconds) {
    $deadline = [DateTime]::UtcNow.AddSeconds($Seconds)
    do {
        $version = Get-Version
        if ($version -ceq $Expected) { return }
        Start-Sleep -Seconds 1
    } while ([DateTime]::UtcNow -lt $deadline)
    throw "the guest server has version '$version' after $Seconds s, expected '$Expected'"
}

# Runs install.bat of one payload from C:\OEM, as Dockur does at the first desktop.
function Install-Server([string]$Payload) {
    Copy-Item -LiteralPath (Join-Path $PayloadDirectory $Payload) -Destination $Oem -Recurse
    [System.IO.File]::WriteAllText((Join-Path $Oem 'auth.hash'), $PasswordHash)
    $process = Start-Process -FilePath 'cmd.exe' -ArgumentList '/c', "$Oem\install.bat" -Wait -PassThru -NoNewWindow
    Write-Host "install.bat of $Payload exited with $($process.ExitCode)"
}

function Remove-Server {
    & "$Install\nssm.exe" stop WinBoatGuestServer | Out-Null
    & "$Install\nssm.exe" remove WinBoatGuestServer confirm | Out-Null
    # install.bat asks before it replaces a task.
    schtasks.exe /delete /tn TimeSyncTask /f | Out-Null
    Remove-Item -LiteralPath $Install, $Oem -Recurse -Force
}

Install-Server 'patched'
Wait-Version $Patched 60
$health = (Invoke-RestMethod -Uri "$Server/health" -TimeoutSec 5).status
if ($health -cne 'ok') { throw "/health answers '$health'" }
$result = [System.IO.File]::ReadAllText("$Oem\nix-config\result.json") | ConvertFrom-Json
if ($result.manifest -cne 'valid') { throw "the provisioner reports the manifest as $($result.manifest)" }
# This machine has no share of a host, which is no problem of the installation.
if (@($result.warnings) -contains 'host-report-failed') { throw 'the provisioner warns about a missing host share' }
Write-Host "PASS new installation of $Patched"
Remove-Server

Install-Server 'upstream'
Wait-Version $Patched.Split('-')[0] 60
$status = curl.exe --silent --show-error --output NUL --write-out '%{http_code}' --max-time 60 `
    --form-string "password=$Password" --form "updateFile=@$PayloadDirectory\patched\winboat_guest_server.zip" "$Server/update"
if ($LASTEXITCODE -ne 0 -or $status -cne '200') { throw "POST /update answers $status, curl exit status $LASTEXITCODE" }
try { Wait-Version $Patched 180 }
catch {
    Get-ChildItem -Path "$env:SystemRoot\Temp\winboat-update*\logs.txt", "$env:SystemRoot\SystemTemp\winboat-update*\logs.txt" -ErrorAction SilentlyContinue |
        ForEach-Object { Get-Content -LiteralPath $_.FullName }
    throw
}
# NSSM reports the start only after its program ran for a moment.
(Get-Service -Name WinBoatGuestServer).WaitForStatus('Running', [TimeSpan]::FromSeconds(60))
Write-Host "PASS update of the upstream server to $Patched"
