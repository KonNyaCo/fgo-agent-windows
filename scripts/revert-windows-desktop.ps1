# Restore the source files touched by the Windows desktop trial to their pre-trial state,
# and remove the Windows-only entry files. The original Linux entries (fgo-agent app / view /
# runner) were never removed.
#
# The pre-trial backup (evidence\windows_desktop_backup_20261224) covers the files edited
# for the new entry and its Windows guards. Six further files only got `, encoding="utf-8"`
# added for Windows' default GBK; those are reversed textually here.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$backup = Join-Path $root 'evidence\windows_desktop_backup_20261224'
if (-not (Test-Path -LiteralPath $backup)) {
    throw "Backup not found: $backup"
}
$fromBackup = @(
    'src\fgo_agent\__init__.py',
    'src\fgo_agent\desktop\__init__.py',
    'src\fgo_agent\api.py',
    'src\fgo_agent\tasks.py',
    'src\fgo_agent\stream.py',
    'src\fgo_agent\device.py',
    'src\fgo_agent\view.py',
    'pyproject.toml',
    'README.md'
)
foreach ($f in $fromBackup) {
    $src = Join-Path $backup $f
    if (-not (Test-Path -LiteralPath $src)) { throw "Missing backup file: $src" }
    Copy-Item -LiteralPath $src -Destination (Join-Path $root $f) -Force
    Write-Output "restored $f"
}

$textOnly = @(
    'src\fgo_agent\memory.py',
    'src\fgo_agent\account.py',
    'src\fgo_agent\board.py',
    'src\fgo_agent\atlas.py',
    'src\fgo_agent\runner.py',
    'src\fgo_agent\server.py'
)
foreach ($f in $textOnly) {
    $p = Join-Path $root $f
    $text = [System.IO.File]::ReadAllText($p, [System.Text.UTF8Encoding]::new($false))
    $changed = $text.Replace(', encoding="utf-8"', '').Replace('(encoding="utf-8")', '()')
    [System.IO.File]::WriteAllText($p, $changed, [System.Text.UTF8Encoding]::new($false))
    Write-Output "removed UTF-8 patch from $f"
}

$boardHtml = Join-Path $root 'src\fgo_agent\board.html'
if (Test-Path -LiteralPath $boardHtml) {
    $html = [System.IO.File]::ReadAllText($boardHtml, [System.Text.UTF8Encoding]::new($false))
    $pattern = '(?s)\r?\nif \(B\.windows_snapshot\) \{.*?\r?\n\}\r?\n(?=renderHeader\(\);)'
    $newHtml = [regex]::Replace($html, $pattern, '')
    if ($newHtml.Length -eq $html.Length) {
        Write-Warning 'board.html snapshot branch was not found (already reverted?)'
    } else {
        [System.IO.File]::WriteAllText($boardHtml, $newHtml, [System.Text.UTF8Encoding]::new($false))
        Write-Output 'removed Windows snapshot branch from board.html'
    }
}

$bridge = Join-Path $root 'src\fgo_agent\bridge.py'
if (Test-Path -LiteralPath $bridge) {
    $bt = [System.IO.File]::ReadAllText($bridge, [System.Text.UTF8Encoding]::new($false))
    $bt = [regex]::Replace($bt, '(?m)^import shutil\r?\n', '')
    $start = $bt.IndexOf('        command = [str(BINARY)]')
    $end = $bt.IndexOf('        self._proc = subprocess.Popen(', $start)
    if ($start -ge 0 -and $end -gt $start) {
        $bt = $bt.Substring(0, $start) + $bt.Substring($end)
    } else {
        Write-Warning 'bridge.py direct-java block markers not found'
    }
    $bt = $bt.Replace('            command, stdin=subprocess.PIPE,', '            [str(BINARY)], stdin=subprocess.PIPE,')
    [System.IO.File]::WriteAllText($bridge, $bt, [System.Text.UTF8Encoding]::new($false))
    Write-Output 'reverted bridge.py Windows direct-java change'
}

$gitignore = Join-Path $root '.gitignore'
if (Test-Path -LiteralPath $gitignore) {
    $gi = [System.IO.File]::ReadAllText($gitignore, [System.Text.UTF8Encoding]::new($false))
    $gi = [regex]::Replace($gi, '(?m)^\.dsh-home/\r?\n^\.tmp/\r?\n', '')
    [System.IO.File]::WriteAllText($gitignore, $gi, [System.Text.UTF8Encoding]::new($false))
}

$newFiles = @(
    'src\fgo_agent\windows_desktop.py', 'src\fgo_agent\windows_data.py',
    'src\fgo_agent\windows_runner.py', 'src\fgo_agent\windows_controls.py',
    'scripts\fgo-agent-desktop.cmd', 'scripts\fgo_mcp_win.py', 'windows_headless.patch.yml'
)
foreach ($f in $newFiles) {
    $p = Join-Path $root $f
    if (Test-Path -LiteralPath $p) {
        Remove-Item -LiteralPath $p -Force
        Write-Output "removed $f"
    }
}
Write-Output 'Windows desktop trial reverted. The original Linux entries are restored.'
