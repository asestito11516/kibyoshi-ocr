param([switch]$SetupOnly, [switch]$NoBrowser, [int]$Port = 8765)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

function Get-DownloadChecksum([string]$Path) {
    $hasher = [Security.Cryptography.SHA256]::Create()
    try { $digest = $hasher.ComputeHash([IO.File]::ReadAllBytes($Path)) } finally { $hasher.Dispose() }
    return ([BitConverter]::ToString($digest)).Replace('-', '').ToLowerInvariant()
}

try {
    if (-not [Environment]::Is64BitOperatingSystem) {
        throw 'Kibyoshi OCR needs 64-bit Windows 10 or newer.'
    }
    $project = Split-Path -Parent $PSScriptRoot
    $appHome = if ($env:KIBYOSHI_HOME) { $env:KIBYOSHI_HOME } else { Join-Path $env:LOCALAPPDATA 'KibyoshiOCR' }
    $runtime = Join-Path $appHome 'runtime'
    $tools = Join-Path $runtime 'tools'
    New-Item -ItemType Directory -Path $tools -Force | Out-Null
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    $uv = Join-Path $tools 'uv.exe'
    if (-not (Test-Path -LiteralPath $uv)) {
        Write-Host 'First-time setup: downloading the Python setup tool...'
        $archive = Join-Path $tools 'uv.zip'
        Invoke-WebRequest -UseBasicParsing -Uri 'https://github.com/astral-sh/uv/releases/download/0.13.15/uv-x86_64-pc-windows-msvc.zip' -OutFile $archive
        if ((Get-DownloadChecksum $archive) -ne 'acd56d3aa1f34368c52f7f5d3230abdf3e17f43247c396c0096821f5219b5c6c') {
            throw 'The setup tool download is incomplete or changed. Run Start-Windows again.'
        }
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        $zip = [IO.Compression.ZipFile]::OpenRead($archive)
        try {
            $entry = $zip.GetEntry('uv.exe')
            if (-not $entry) { throw 'The setup tool archive does not contain uv.exe.' }
            [IO.Compression.ZipFileExtensions]::ExtractToFile($entry, "$uv.part", $true)
        } finally { $zip.Dispose() }
        Move-Item -LiteralPath "$uv.part" -Destination $uv -Force
        Remove-Item -LiteralPath $archive
    }
    # Everything is private to this app; do not register Python or change PATH.
    $env:UV_PYTHON_INSTALL_DIR = Join-Path $runtime 'python'
    $env:UV_DATA_DIR = Join-Path $runtime 'uv-data'
    $env:UV_PYTHON_BIN_DIR = Join-Path $runtime 'bin'
    $env:UV_CACHE_DIR = Join-Path $runtime 'cache'
    $env:UV_LINK_MODE = 'copy'
    $env:UV_PYTHON_INSTALL_REGISTRY = '0'
    $env:PYTHONUTF8 = '1'
    Remove-Item Env:PYTHONHOME, Env:PYTHONPATH, Env:UV_PYTHON_PREFERENCE -ErrorAction SilentlyContinue
    $basePython = Join-Path $runtime 'python\python.exe'
    $pythonReady = Join-Path $runtime 'python-installed'
    if (-not (Test-Path -LiteralPath $basePython) -or -not (Test-Path -LiteralPath $pythonReady)) {
        Write-Host 'First-time setup: downloading a private Python runtime...'
        # Extract directly: this needs no installer, registry entry or directory junction.
        $archive = Join-Path $tools 'python.tar.gz'
        Invoke-WebRequest -UseBasicParsing -Uri 'https://github.com/astral-sh/python-build-standalone/releases/download/20250918/cpython-3.13.7%2B20250918-x86_64-pc-windows-msvc-install_only_stripped.tar.gz' -OutFile $archive
        if ((Get-DownloadChecksum $archive) -ne 'bc229e5364699a8456b6ceabde8348c75e62312ffd62631dd1e494a1755a45ed') {
            throw 'The Python download is incomplete or changed. Run Start-Windows again.'
        }
        & "$env:SystemRoot\System32\tar.exe" -xzf $archive -C $runtime
        if ($LASTEXITCODE -ne 0) { throw 'Could not extract Python. Run Start-Windows again.' }
        & $basePython -c "import sys, tkinter; assert sys.version_info[:3] == (3, 13, 7); tkinter.Tcl().eval('info patchlevel')"
        if ($LASTEXITCODE -ne 0) { throw 'Python setup is incomplete. Run Start-Windows again.' }
        Set-Content -LiteralPath $pythonReady -Value '3.13.7' -Encoding Ascii
        Remove-Item -LiteralPath $archive
    }
    $environment = Join-Path $runtime 'env'
    $python = Join-Path $environment 'Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $python)) {
        & $uv --no-config venv --no-managed-python --no-python-downloads --python $basePython $environment
        if ($LASTEXITCODE -ne 0) { throw 'Python setup failed. Check your connection and run Start-Windows again.' }
    }
    $arguments = @((Join-Path $project 'scripts\start_editor.py'), '--uv', $uv, '--port', "$Port")
    if ($SetupOnly) { $arguments += '--setup-only' }
    if ($NoBrowser) { $arguments += '--no-browser' }
    & $python @arguments
    if ($LASTEXITCODE -ne 0) { throw 'The editor could not finish starting. See the message above.' }
} catch {
    Write-Host "`n$($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
