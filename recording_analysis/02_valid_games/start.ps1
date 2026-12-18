<#
Launch the valid-side scatter explorer, reusing the activity explorer bootstrap and its private tools.
From repo root: powershell -NoProfile -ExecutionPolicy Bypass -File recording_analysis/02_valid_games/start.ps1
Custom port: powershell -NoProfile -ExecutionPolicy Bypass -File recording_analysis/02_valid_games/start.ps1 -Port 4320
Explicit Python: powershell -NoProfile -ExecutionPolicy Bypass -File recording_analysis/02_valid_games/start.ps1 -PythonPath C:/Python313/python.exe
Readiness check, no downloads: powershell -NoProfile -ExecutionPolicy Bypass -File recording_analysis/02_valid_games/start.ps1 -Port 4321 -Check -NoInstall
Server only: add -NoBrowser. Explicit Node: add -NodePath C:/node/node.exe.
#>
param(
    [ValidateRange(1024,65535)][int]$Port = 4320, # Loopback port; override for independent tests.
    [string]$NodePath = '', # Optional existing Node; otherwise discovered or installed in .tools.
    [string]$PythonPath = '', # Optional Python; missing packages go in a private environment.
    [switch]$NoBrowser, # Run without opening the browser.
    [switch]$Check, # Verify HTTP and real Parquet reads, then stop the owned server.
    [switch]$NoInstall # Fail if tools are missing; no network is required when dependencies exist.
)
$ErrorActionPreference = 'Stop' # Installation/source failures remain visible in the launcher window.
$manifest = Join-Path $PSScriptRoot '..\01_intermediates\data\manifest.parquet' # Required source, never downloaded automatically.
if (-not (Test-Path -LiteralPath $manifest)) { throw 'Layer 1 data is missing. Copy/build 01_intermediates/data beside this explorer first.' }
if (-not (Test-Path -LiteralPath (Join-Path $PSScriptRoot '..\01_intermediates\intermediates.ini'))) { throw 'Layer 1 intermediates.ini is missing beside its data folder.' }
. (Join-Path $PSScriptRoot '..\01_activity_filter_explorer\setup-tools.ps1')
$runtimes = Resolve-ExplorerTools $NodePath $PythonPath ([bool]$NoInstall) # Reuse compatible installed tools first.
$NodePath = $runtimes.Node
$PythonPath = $runtimes.Python
Write-Host "Node: $NodePath"
Write-Host "Python: $PythonPath"
$existing = $null # Reuse only this app; never stop another application's listener.
try { $existing = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/health" -TimeoutSec 1 } catch { }
if ($existing) {
    if ($existing.app -ne 'valid-games-explorer' -or $existing.root -ne $PSScriptRoot) { throw "Port $Port belongs to another server. Close it or choose another -Port." }
    Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/settings" -TimeoutSec 60 | Out-Null
    if (-not $NoBrowser -and -not $Check) { Start-Process "http://127.0.0.1:$Port" }
    Write-Host 'Existing explorer is healthy.'; exit 0
}
$startInfo = New-Object System.Diagnostics.ProcessStartInfo # Hidden owned Node process, with private environment settings.
$startInfo.FileName = $NodePath
$startInfo.Arguments = '"' + (Join-Path $PSScriptRoot 'server.mjs') + '" --port ' + $Port
$startInfo.WorkingDirectory = $PSScriptRoot
$startInfo.UseShellExecute = $false
$startInfo.CreateNoWindow = $true
$startInfo.WindowStyle = [System.Diagnostics.ProcessWindowStyle]::Hidden
$startInfo.EnvironmentVariables['ACTIVITY_EXPLORER_PYTHON'] = $PythonPath
if ([IO.Path]::GetFileName($NodePath) -ieq 'Code.exe') { $startInfo.EnvironmentVariables['ELECTRON_RUN_AS_NODE'] = '1' }
$ownedServer = [System.Diagnostics.Process]::Start($startInfo) # This launcher owns only this new server.
try {
    $ready = $false # Finite readiness poll before asking Python for the library.
    for ($attempt=0; $attempt -lt 100; $attempt++) {
        if ($ownedServer.HasExited) { throw 'Node exited before readiness. Check the runtime and port.' }
        try { $ready = (Invoke-RestMethod -Uri "http://127.0.0.1:$Port/health" -TimeoutSec 1).ok } catch { }
        if ($ready) { break }; Start-Sleep -Milliseconds 100
    }
    if (-not $ready) { throw 'Explorer did not become ready.' }
    $settings = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/settings" -TimeoutSec 60 # Probe real dependency imports and Layer 1 data.
    Write-Host "Explorer ready: http://127.0.0.1:$Port"
    if ($Check) { $data = Invoke-RestMethod -Uri ("http://127.0.0.1:$Port/api/data?speed=" + $settings.low_interval.speed_dps) -TimeoutSec 600; Write-Host "HTTP and metrics checks passed: $($data.rows.Count) sides"; return }
    if (-not $NoBrowser) { Start-Process "http://127.0.0.1:$Port" }
    Write-Host 'Keep this window open. Ctrl+C stops this server and its reader.'
    while (-not $ownedServer.HasExited) { Start-Sleep -Milliseconds 300 }
} finally {
    if (-not $ownedServer.HasExited) { Stop-Process -Id $ownedServer.Id -Force } # Reader exits when its parent pipe closes.
}
