<#
App-local runtime bootstrap, loaded by start.ps1 (or double-click start.cmd).
No direct invocation is required. For offline reuse: start.ps1 -NoInstall.
#>
function Test-ReaderPython([string]$Candidate, [bool]$Packages) {
    # Probe Python without modifying it; called during discovery and after private installation.
    if (-not $Candidate -or -not (Test-Path -LiteralPath $Candidate)) { return $false }
    $probe = if ($Packages) { 'import sys,numpy,pyarrow; assert sys.version_info >= (3,11); assert int(pyarrow.__version__.split(chr(46))[0]) >= 19' } else { 'import sys; assert (3,11) <= sys.version_info[:2] < (3,14)' } # Bootstrap fallback targets Python 3.13.
    try { & $Candidate -c $probe 2>$null | Out-Null; return ($LASTEXITCODE -eq 0) } catch { return $false }
}

function Get-NodeMajor([string]$Candidate) {
    # Probe normal Node or VS Code's GUI-subsystem executable with an explicitly captured, hidden process.
    if (-not $Candidate -or -not (Test-Path -LiteralPath $Candidate)) { return 0 }
    try {
        $info = New-Object System.Diagnostics.ProcessStartInfo # Avoid PowerShell returning early for GUI executables.
        $info.FileName = $Candidate
        $info.WorkingDirectory = $PSScriptRoot # Any optional runtime diagnostic log stays inside the app.
        $info.Arguments = '--eval "console.log(process.versions.node)"'
        $info.UseShellExecute = $false
        $info.CreateNoWindow = $true
        $info.WindowStyle = [System.Diagnostics.ProcessWindowStyle]::Hidden
        $info.RedirectStandardOutput = $true
        $info.RedirectStandardError = $true
        if ([IO.Path]::GetFileName($Candidate) -ieq 'Code.exe') { $info.EnvironmentVariables['ELECTRON_RUN_AS_NODE'] = '1' }
        $probe = [System.Diagnostics.Process]::Start($info) # Temporary version probe, never a visible editor process.
        $output = $probe.StandardOutput.ReadToEnd()
        $null = $probe.StandardError.ReadToEnd()
        $probe.WaitForExit()
        if ($probe.ExitCode -eq 0 -and $output -match '^(\d+)\.') { return [int]$Matches[1] }
    } catch { }
    return 0
}

function Install-LocalNode([string]$Tools) {
    # Download official Node 24 x64, verify its published SHA256, then extract beside this app.
    $base = 'https://nodejs.org/download/release/latest-v24.x/' # LTS ZIP; no MSI, administrator account or PATH edits.
    $sums = (Invoke-WebRequest -Uri ($base + 'SHASUMS256.txt') -UseBasicParsing).Content
    $match = [regex]::Match($sums, '(?m)^([a-f0-9]{64})\s+(node-v24\.\d+\.\d+-win-x64\.zip)\s*$')
    if (-not $match.Success) { throw 'Official Node checksum list has no matching Windows ZIP.' }
    $archive = Join-Path $Tools $match.Groups[2].Value # All downloads stay inside .tools.
    Write-Host 'Installing app-local Node from nodejs.org...'
    Invoke-WebRequest -Uri ($base + $match.Groups[2].Value) -OutFile $archive -UseBasicParsing
    if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash.ToLowerInvariant() -ne $match.Groups[1].Value) { throw 'Node checksum mismatch.' }
    Expand-Archive -LiteralPath $archive -DestinationPath $Tools -Force
    return Join-Path (Join-Path $Tools ([IO.Path]::GetFileNameWithoutExtension($archive))) 'node.exe'
}

function Install-LocalPython([string]$Tools) {
    # Select the newest official Python 3.13 full x64 installer available; source-only releases are skipped.
    $listing = (Invoke-WebRequest -Uri 'https://www.python.org/ftp/python/' -UseBasicParsing).Content
    $versions = [regex]::Matches($listing, 'href="(3\.13\.\d+)/"') | ForEach-Object { $_.Groups[1].Value } | Sort-Object { [version]$_ } -Descending -Unique
    $download = $null # Never substitute an unofficial runtime source after a download failure.
    foreach ($version in $versions) {
        $candidate = "https://www.python.org/ftp/python/$version/python-$version-amd64.exe"
        try { Invoke-WebRequest -Uri $candidate -Method Head -UseBasicParsing -TimeoutSec 10 | Out-Null; $download = $candidate; break } catch { }
    }
    if (-not $download) { throw 'Cannot find an official Python 3.13 installer. Check internet access or supply -PythonPath.' }
    $installer = Join-Path $Tools 'python-installer.exe' # Verify the downloaded publisher before execution.
    Write-Host 'Installing app-local Python from python.org...'
    Invoke-WebRequest -Uri $download -OutFile $installer -UseBasicParsing
    $signature = Get-AuthenticodeSignature -LiteralPath $installer
    if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notmatch 'Python Software Foundation') { throw 'Python installer signature/publisher verification failed.' }
    $target = Join-Path $Tools 'python' # Per-user installation with no PATH, shortcuts or file-association changes.
    $options = @('/quiet','InstallAllUsers=0',('TargetDir="' + $target + '"'),'PrependPath=0','AppendPath=0','Include_launcher=0','Include_pip=1','AssociateFiles=0','Shortcuts=0','Include_doc=0','Include_test=0','Include_tcltk=0')
    $installation = Start-Process -FilePath $installer -ArgumentList $options -WindowStyle Hidden -Wait -PassThru
    if ($installation.ExitCode -notin @(0,3010)) { throw "Python installation failed: $($installation.ExitCode)" }
    return Join-Path $target 'python.exe'
}

function Resolve-ExplorerTools([string]$NodePath, [string]$PythonPath, [bool]$NoInstall) {
    # Called once by start.ps1; reuse compatible tools and isolate all newly installed dependencies.
    $tools = Join-Path $PSScriptRoot '.tools' # Disposable private runtimes/environment; never use global pip.
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    $nodes = @($NodePath) # An explicit compatible executable takes priority.
    $command = Get-Command node -ErrorAction SilentlyContinue
    if ($command) { $nodes += $command.Source }
    $nodes += @(Get-ChildItem -LiteralPath $tools -Directory -Filter 'node-v*-win-x64' -ErrorAction SilentlyContinue | ForEach-Object { Join-Path $_.FullName 'node.exe' })
    $nodes += @((Join-Path $env:LOCALAPPDATA 'Programs\Microsoft VS Code\Code.exe'),'C:\Program Files\Microsoft VS Code\Code.exe')
    $NodePath = $nodes | Where-Object { (Get-NodeMajor $_) -ge 22 } | Select-Object -First 1
    if (-not $NodePath) {
        if ($NoInstall) { throw 'Node 22+ missing. Supply -NodePath or allow automatic local installation.' }
        New-Item -ItemType Directory -Path $tools -Force | Out-Null
        $NodePath = Install-LocalNode $tools
    }
    $pythons = @($PythonPath,(Join-Path $tools 'venv\Scripts\python.exe'),(Join-Path $tools 'python\python.exe'),$env:ACTIVITY_EXPLORER_PYTHON)
    if ($env:CONDA_PREFIX) { $pythons += Join-Path $env:CONDA_PREFIX 'python.exe' }
    $pythons += Join-Path $env:USERPROFILE 'miniconda3\envs\game\python.exe' # Existing repository environment, if available.
    $command = Get-Command python -ErrorAction SilentlyContinue
    if ($command -and $command.Source -notmatch 'WindowsApps') { $pythons += $command.Source }
    $pythons += @(Get-ChildItem -Path (Join-Path $env:LOCALAPPDATA 'Programs\Python\Python3*') -Directory -ErrorAction SilentlyContinue | ForEach-Object { Join-Path $_.FullName 'python.exe' })
    $PythonPath = $pythons | Where-Object { Test-ReaderPython $_ $true } | Select-Object -First 1
    if (-not $PythonPath) {
        if ($NoInstall) { throw 'Reader packages missing. Supply Python with numpy/pyarrow, or allow automatic local installation.' }
        New-Item -ItemType Directory -Path $tools -Force | Out-Null
        $basePython = $pythons | Where-Object { Test-ReaderPython $_ $false } | Select-Object -First 1 # Existing environments remain untouched.
        if (-not $basePython) { $basePython = Install-LocalPython $tools }
        $venv = Join-Path $tools 'venv' # All new packages are confined to this private virtual environment.
        & $basePython -m venv $venv
        if ($LASTEXITCODE -ne 0) { throw 'Could not create the private Python environment.' }
        $PythonPath = Join-Path $venv 'Scripts\python.exe'
        & $PythonPath -m pip install --disable-pip-version-check --only-binary=:all: -r (Join-Path $PSScriptRoot 'requirements-reader.txt') | Out-Host
        if ($LASTEXITCODE -ne 0 -or -not (Test-ReaderPython $PythonPath $true)) { throw 'Reader package installation failed. See the output above.' }
    }
    if ((Get-NodeMajor $NodePath) -lt 22) { throw 'The installed Node runtime is incompatible.' }
    return @{ Node=$NodePath; Python=$PythonPath }
}
