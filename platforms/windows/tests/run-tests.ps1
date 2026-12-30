param(
    [string]$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$testRoot = Join-Path ([System.IO.Path]::GetTempPath()) ("codex-switcher-win-test-" + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Force -Path $testRoot | Out-Null

$binDir = Join-Path $testRoot 'bin'
$codexHome = Join-Path $testRoot 'codex-home'
$libDir = Join-Path $testRoot 'lib'
$compDir = Join-Path $testRoot 'completions'
$psProfile = Join-Path $testRoot 'profile.ps1'

$savedEnv = @{}
foreach ($k in @('CODEX_SWITCHER_BIN_DIR', 'CODEX_SWITCHER_CODEX_HOME', 'CODEX_SWITCHER_LIB_DIR', 'CODEX_SWITCHER_COMPLETIONS_DIR', 'CODEX_SWITCHER_PS_PROFILE', 'CODEX_SWITCHER_NO_PATH', 'CODEX_SWITCHER_TEST_CMD')) {
    $savedEnv[$k] = [Environment]::GetEnvironmentVariable($k)
}

try {
    $env:CODEX_SWITCHER_BIN_DIR = $binDir
    $env:CODEX_SWITCHER_CODEX_HOME = $codexHome
    $env:CODEX_SWITCHER_LIB_DIR = $libDir
    $env:CODEX_SWITCHER_COMPLETIONS_DIR = $compDir
    $env:CODEX_SWITCHER_PS_PROFILE = $psProfile
    $env:CODEX_SWITCHER_NO_PATH = '1'

    & (Join-Path $RepoRoot 'install.ps1') -SkipCodex
    $cmdPath = Join-Path $binDir 'codex-switcher.cmd'
    $cswPath = Join-Path $binDir 'csw.cmd'
    if (-not (Test-Path -LiteralPath $cmdPath -PathType Leaf)) { throw "missing $cmdPath" }
    if (-not (Test-Path -LiteralPath $cswPath -PathType Leaf)) { throw "missing $cswPath" }
    if (-not (Test-Path -LiteralPath (Join-Path $libDir 'codex_switcher\__main__.py') -PathType Leaf)) { throw 'missing installed python package' }
    if (-not (Test-Path -LiteralPath (Join-Path $libDir 'codex_switcher\skills\codex-switcher\SKILL.md') -PathType Leaf)) { throw 'missing bundled skill in lib' }
    if (-not (Test-Path -LiteralPath (Join-Path $libDir 'codex_switcher\skills\codex-switcher\scripts\csw_call.py') -PathType Leaf)) { throw 'missing bundled skill script in lib' }
    if (-not (Test-Path -LiteralPath (Join-Path $codexHome 'skills\codex-switcher\SKILL.md') -PathType Leaf)) { throw 'missing installed skill in codex home' }
    if (-not (Test-Path -LiteralPath (Join-Path $codexHome 'skills\codex-switcher\scripts\csw_call.py') -PathType Leaf)) { throw 'missing installed skill script in codex home' }
    $verOut = & $cmdPath --version
    if ($LASTEXITCODE -ne 0 -or ($verOut -join '') -notmatch '5\.1\.0') { throw "unexpected version output: $verOut" }
    $cswVer = & $cswPath --version
    if ($LASTEXITCODE -ne 0 -or ($cswVer -join '') -notmatch '5\.1\.0') { throw "unexpected csw version output: $cswVer" }

    $pyExe = if (Get-Command py -ErrorAction SilentlyContinue) { 'py' } else { 'python' }
    $pyArgs = if ($pyExe -eq 'py') { @('-3') } else { @() }

    & $pyExe @pyArgs -m unittest discover -s (Join-Path $RepoRoot 'tests\unit') -v
    if ($LASTEXITCODE -ne 0) { throw 'unit tests failed' }

    $env:CODEX_SWITCHER_TEST_CMD = $cmdPath
    $env:CODEX_SWITCHER_LIB_DIR = $libDir
    & $pyExe @pyArgs -m unittest discover -s (Join-Path $RepoRoot 'tests\contract') -v
    if ($LASTEXITCODE -ne 0) { throw 'contract tests failed' }

    # User profile must survive uninstall
    $keepFile = Join-Path $codexHome 'keepme.config.toml'
    [System.IO.File]::WriteAllText($keepFile, "model = `"gpt-5.5`"`r`n", (New-Object System.Text.UTF8Encoding($false)))

    & (Join-Path $RepoRoot 'uninstall.ps1')
    if (Test-Path -LiteralPath $cmdPath) { throw 'cmd launcher not removed' }
    if (Test-Path -LiteralPath $cswPath) { throw 'csw launcher not removed' }
    if (Test-Path -LiteralPath (Join-Path $libDir 'codex_switcher')) { throw 'python package not removed' }
    if (Test-Path -LiteralPath (Join-Path $codexHome 'skills\codex-switcher\SKILL.md')) { throw 'skill not removed' }
    if (Test-Path -LiteralPath (Join-Path $codexHome 'skills\codex-switcher\scripts\csw_call.py')) { throw 'skill script not removed' }
    if (-not (Test-Path -LiteralPath $keepFile -PathType Leaf)) { throw 'user profile was deleted!' }

    Write-Host 'PASS Windows install, unit/contract tests and uninstall'
} finally {
    foreach ($k in $savedEnv.Keys) {
        [Environment]::SetEnvironmentVariable($k, $savedEnv[$k])
    }
    if (Test-Path -LiteralPath $testRoot) {
        Remove-Item -LiteralPath $testRoot -Recurse -Force -ErrorAction SilentlyContinue
    }
}
