# Build the self-contained Windows desktop app with PyInstaller (onedir).
# Run from anywhere:  powershell -ExecutionPolicy Bypass -File scripts\build_windows_exe.ps1
param(
    [string]$AdbSource = $env:FGO_ADB_SOURCE
)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$py = Join-Path $root '.venv\Scripts\python.exe'
$distRoot = Join-Path $root 'dist'
$appDir = Join-Path $distRoot 'fgo-agent'
if (-not (Test-Path -LiteralPath $py)) { throw "venv python missing: $py" }
$version = (& $py -c "import sys; sys.path.insert(0, r'$root\src'); from fgo_agent.version import APP_VERSION; print(APP_VERSION)").Trim()
if (-not $version) { throw "could not read APP_VERSION" }

Push-Location $root
try {
    if (Test-Path -LiteralPath $appDir) {
        $resolved = (Resolve-Path -LiteralPath $appDir).Path
        if ($resolved -ne $appDir) { throw "refusing to remove unexpected path: $resolved" }
        Remove-Item -LiteralPath $appDir -Recurse -Force
    }
    & $py -m PyInstaller --noconfirm --clean --workpath (Join-Path $root '.tmp\pyi-build') --distpath $distRoot (Join-Path $root 'fgo_agent_windows.spec')
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed: $LASTEXITCODE" }
    if (-not (Test-Path -LiteralPath (Join-Path $appDir 'fgo-agent.exe'))) { throw 'fgo-agent.exe was not created' }

    function Copy-Tree([string]$rel) {
        $src = Join-Path $root $rel
        if (-not (Test-Path -LiteralPath $src)) { Write-Output "skip missing $rel"; return }
        $dst = Join-Path $appDir $rel
        $parent = Split-Path -Parent $dst
        New-Item -ItemType Directory -Force -Path $parent | Out-Null
        Copy-Item -LiteralPath $src -Destination $dst -Recurse -Force
        Write-Output "copied $rel"
    }

    # Runtime-only Java bridge and FGA image assets referenced relative to PROJECT (exe dir).
    Copy-Tree 'bridge\build\install\fga-bridge'
    Copy-Tree 'vendor\FGA\app\src\main\assets'

    # Bundled Java 21 runtime and a minimal adb so friends do not need to install either.
    $jdkRel = '.gradle-home\jdks\jdk-21.0.13.1+2'
    if (Test-Path -LiteralPath (Join-Path $root $jdkRel)) { Copy-Tree $jdkRel }
    else { Write-Warning "JDK not found: $jdkRel" }
    if (-not $AdbSource) {
        $adbCmd = Get-Command adb.exe -ErrorAction SilentlyContinue
        if ($adbCmd) { $AdbSource = Split-Path -Parent $adbCmd.Source }
    }
    if (-not $AdbSource -or -not (Test-Path -LiteralPath (Join-Path $AdbSource 'adb.exe'))) {
        throw 'adb.exe source not found. Install Android platform-tools or set FGO_ADB_SOURCE.'
    }
    $adbSrc = $AdbSource
    $adbDst = Join-Path $appDir 'adb'
    New-Item -ItemType Directory -Force -Path $adbDst | Out-Null
    foreach ($name in 'adb.exe','AdbWinApi.dll','AdbWinUsbApi.dll') {
        $srcFile = Join-Path $adbSrc $name
        if (Test-Path -LiteralPath $srcFile) { Copy-Item -LiteralPath $srcFile -Destination (Join-Path $adbDst $name) -Force }
        else { Write-Warning "adb file not found: $srcFile" }
    }
    # adb.exe imports the UCRT (api-ms-win-crt-*.dll / ucrtbase.dll) and may need the VC++
    # runtime DLLs.  MuMu's shell folder has a full set; ours must not rely on the developer PC.
    # Missing these caused the friend's "adb.exe - Application Error 0xc0000142".
    if (Test-Path -LiteralPath $adbSrc) {
        Get-ChildItem -LiteralPath $adbSrc -File | Where-Object {
            $_.Name -match '^(api-ms-win-crt-.*|ucrtbase|vcruntime140.*|msvcp140.*|concrt140|libwinpthread-1|zlib1|libcrypto.*|libssl.*)\.dll$'
        } | ForEach-Object { Copy-Item -LiteralPath $_.FullName -Destination (Join-Path $adbDst $_.Name) -Force }
    }
    if (Test-Path -LiteralPath (Join-Path $root 'CLAUDE.md')) {
        Copy-Item -LiteralPath (Join-Path $root 'CLAUDE.md') -Destination (Join-Path $appDir 'CLAUDE.md') -Force
    }
    # Never copy the live accounts registry (it has the user's account list/active id).
    # The shipped default only has the main + JP seed accounts.
    if (Test-Path -LiteralPath (Join-Path $root 'accounts.default.json')) {
        Copy-Item -LiteralPath (Join-Path $root 'accounts.default.json') -Destination (Join-Path $appDir 'accounts.json') -Force
    }
    $readme = Join-Path $root 'docs\WINDOWS_EXE_README.md'
    if (Test-Path -LiteralPath $readme) {
        Copy-Item -LiteralPath $readme -Destination (Join-Path $appDir 'README_WINDOWS.md') -Force
    }
    Set-Content -LiteralPath (Join-Path $appDir 'VERSION.txt') -Value "fgo-agent v$version" -Encoding UTF8

    # Public seed data only. NEVER copy data\capture, roster, ces, llm_settings.json, queue,
    # live_events, farms, evidence or .dsh-home into a distributable folder.
    $seedDir = Join-Path $appDir 'data'
    New-Item -ItemType Directory -Force -Path $seedDir | Out-Null
    # Only public static data is seed data. team_presets, bond_preferences, and bbc_templates
    # are the user's personal account/team config. Never ship them in a distributable package.
    foreach ($name in 'bbc_servant_ids.json','model_api_catalog.json') {
        $p = Join-Path $root "data\$name"
        if (Test-Path -LiteralPath $p) { Copy-Item -LiteralPath $p -Destination (Join-Path $seedDir $name) -Force }
    }
    # Public default scripts shipped with a base package. Do NOT copy the whole live
    # data/index (it also contains personal templates, event logs, results, etc.).
    $idxSeed = Join-Path $seedDir 'index'
    New-Item -ItemType Directory -Force -Path $idxSeed | Out-Null
    foreach ($name in 'enemy_scripts.json','bbc_assets_local.json','enemy_script_rules.json') {
        $p = Join-Path $root "data\index\$name"
        if (Test-Path -LiteralPath $p) { Copy-Item -LiteralPath $p -Destination (Join-Path $idxSeed $name) -Force }
    }
    if (Test-Path -LiteralPath (Join-Path $root '.atlas-cache')) {
        Copy-Item -LiteralPath (Join-Path $root '.atlas-cache') -Destination (Join-Path $appDir '.atlas-cache') -Recurse -Force
    }

    Write-Output ''
    Write-Output "BUILT: $appDir"
    Get-ChildItem -LiteralPath $appDir | Select-Object Mode,Length,Name | Format-Table -AutoSize
    $bytes = (Get-ChildItem -LiteralPath $appDir -Recurse -File -ErrorAction SilentlyContinue | Measure-Object Length -Sum).Sum
    Write-Output ("TOTAL {0:N1} MB" -f ($bytes / 1MB))
    Write-Output ("EXE SHA256 " + (Get-FileHash -LiteralPath (Join-Path $appDir 'fgo-agent.exe') -Algorithm SHA256).Hash)
    $zip = Join-Path $distRoot "fgo-agent-windows-x64-v$version.zip"
    if (Test-Path -LiteralPath $zip) { Remove-Item -LiteralPath $zip -Force }
    Compress-Archive -Path $appDir -DestinationPath $zip -CompressionLevel Optimal -Force
    Write-Output ("VERSION v{0}" -f $version)
    Write-Output ("ZIP {0}" -f $zip)
    Write-Output ("ZIP SHA256 " + (Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash)
} finally {
    Pop-Location
}
