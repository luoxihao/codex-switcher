[CmdletBinding()]
param(
    [switch]$InstallCodex,
    [switch]$SkipCodex
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[System.Net.ServicePointManager]::SecurityProtocol = [System.Net.ServicePointManager]::SecurityProtocol -bor [System.Net.SecurityProtocolType]::Tls12

$platformDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$repoRoot = Split-Path -Parent (Split-Path -Parent $platformDir)
$binDir = if (-not [string]::IsNullOrWhiteSpace($env:CODEX_SWITCHER_BIN_DIR)) {
    $env:CODEX_SWITCHER_BIN_DIR.TrimEnd('\')
} else {
    Join-Path $env:USERPROFILE '.local\bin'
}
$codexHome = if (-not [string]::IsNullOrWhiteSpace($env:CODEX_SWITCHER_CODEX_HOME)) {
    $env:CODEX_SWITCHER_CODEX_HOME.TrimEnd('\')
} else {
    Join-Path $env:USERPROFILE '.codex'
}
$libDir = if (-not [string]::IsNullOrWhiteSpace($env:CODEX_SWITCHER_LIB_DIR)) {
    $env:CODEX_SWITCHER_LIB_DIR.TrimEnd('\')
} else {
    Join-Path $env:LOCALAPPDATA 'codex-switcher\lib'
}

# Verify Python 3.8+
$pyExe = $null
$pyArgs = @()
if (-not [string]::IsNullOrWhiteSpace($env:CODEX_SWITCHER_PYTHON)) {
    $pyExe = $env:CODEX_SWITCHER_PYTHON
} elseif (Get-Command py -ErrorAction SilentlyContinue) {
    $pyExe = 'py'
    $pyArgs = @('-3')
} elseif (Get-Command python -ErrorAction SilentlyContinue) {
    $pyExe = 'python'
}
if ($null -eq $pyExe) {
    throw '未找到 Python 3（codex-switcher 4.0 需要 Python 3.8+）。请先运行：winget install Python.Python.3.12'
}
& $pyExe @pyArgs -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 8) else 1)'
if ($LASTEXITCODE -ne 0) {
    throw 'Python 版本过低，codex-switcher 4.0 需要 Python 3.8+。'
}

$srcPkg = Join-Path $repoRoot 'src\codex_switcher'
$sourceCmd = Join-Path $platformDir 'bin\codex-switcher.cmd'
if (-not (Test-Path -LiteralPath $srcPkg -PathType Container) -or -not (Test-Path -LiteralPath $sourceCmd -PathType Leaf)) {
    throw "找不到核心源码目录或启动器：$srcPkg 或 $sourceCmd"
}

New-Item -ItemType Directory -Force -Path $binDir, $codexHome, $libDir | Out-Null

$destPkg = Join-Path $libDir 'codex_switcher'
if (Test-Path -LiteralPath $destPkg) {
    Remove-Item -LiteralPath $destPkg -Recurse -Force
}
New-Item -ItemType Directory -Force -Path $destPkg | Out-Null
Get-ChildItem -LiteralPath $srcPkg -Filter '*.py' -File | ForEach-Object {
    Copy-Item -LiteralPath $_.FullName -Destination (Join-Path $destPkg $_.Name) -Force
}
$skillSrc = Join-Path $srcPkg 'skills\codex-switcher\SKILL.md'
$skillCallSrc = Join-Path $srcPkg 'skills\codex-switcher\scripts\csw_call.py'
if (Test-Path -LiteralPath $skillSrc -PathType Leaf) {
    $destPkgSkillDir = Join-Path $destPkg 'skills\codex-switcher'
    New-Item -ItemType Directory -Force -Path $destPkgSkillDir | Out-Null
    Copy-Item -LiteralPath $skillSrc -Destination (Join-Path $destPkgSkillDir 'SKILL.md') -Force
    if (Test-Path -LiteralPath $skillCallSrc -PathType Leaf) {
        $destPkgSkillScriptsDir = Join-Path $destPkgSkillDir 'scripts'
        New-Item -ItemType Directory -Force -Path $destPkgSkillScriptsDir | Out-Null
        Copy-Item -LiteralPath $skillCallSrc -Destination (Join-Path $destPkgSkillScriptsDir 'csw_call.py') -Force
    }
}
Write-Output "已安装核心模块：$destPkg"

Copy-Item -LiteralPath $sourceCmd -Destination (Join-Path $binDir 'codex-switcher.cmd') -Force
Copy-Item -LiteralPath $sourceCmd -Destination (Join-Path $binDir 'csw.cmd') -Force
foreach ($stale in @('codex-switcher-main.ps1', 'codex-switcher.ps1')) {
    $stalePath = Join-Path $binDir $stale
    if (Test-Path -LiteralPath $stalePath -PathType Leaf) {
        Remove-Item -LiteralPath $stalePath -Force
        Write-Output "已移除旧版：$stalePath"
    }
}
Write-Output "已安装命令：$(Join-Path $binDir 'codex-switcher.cmd')（简写：csw）"

foreach ($relativeDir in @('bin', 'codex-switcher-package\bin')) {
    $targetDir = Join-Path $codexHome $relativeDir
    if (Test-Path -LiteralPath $targetDir -PathType Container) {
        Copy-Item -LiteralPath $sourceCmd -Destination (Join-Path $targetDir 'codex-switcher.cmd') -Force
        Copy-Item -LiteralPath $sourceCmd -Destination (Join-Path $targetDir 'csw.cmd') -Force
        foreach ($stale in @('codex-switcher-main.ps1', 'codex-switcher.ps1')) {
            $staleTarget = Join-Path $targetDir $stale
            if (Test-Path -LiteralPath $staleTarget -PathType Leaf) {
                Remove-Item -LiteralPath $staleTarget -Force
                Write-Output "已移除旧版：$staleTarget"
            }
        }
        Write-Output "已同步 Codex 内部命令：$(Join-Path $targetDir 'codex-switcher.cmd')"
    }
}

$sourceAsset = Join-Path $repoRoot 'assets\deepseek-models.json'
if (Test-Path -LiteralPath $sourceAsset -PathType Leaf) {
    $targetAsset = Join-Path $codexHome 'deepseek-models.json'
    if (Test-Path -LiteralPath $targetAsset -PathType Leaf) {
        Write-Output "已存在 DeepSeek 模型来源目录，保留现有内容不覆盖：$targetAsset"
    } else {
        Copy-Item -LiteralPath $sourceAsset -Destination $targetAsset -Force
        Write-Output "已安装 DeepSeek 模型来源目录：$targetAsset"
    }
}

if ($env:CODEX_SWITCHER_NO_SKILL -ne '1' -and (Test-Path -LiteralPath $skillSrc -PathType Leaf)) {
    $targetSkillDir = Join-Path $codexHome 'skills\codex-switcher'
    New-Item -ItemType Directory -Force -Path $targetSkillDir | Out-Null
    $targetSkill = Join-Path $targetSkillDir 'SKILL.md'
    Copy-Item -LiteralPath $skillSrc -Destination $targetSkill -Force
    if (Test-Path -LiteralPath $skillCallSrc -PathType Leaf) {
        $targetSkillScriptsDir = Join-Path $targetSkillDir 'scripts'
        New-Item -ItemType Directory -Force -Path $targetSkillScriptsDir | Out-Null
        Copy-Item -LiteralPath $skillCallSrc -Destination (Join-Path $targetSkillScriptsDir 'csw_call.py') -Force
    }
    Write-Output "已安装配套 Skill：$targetSkill"
}

if ($env:CODEX_SWITCHER_NO_PATH -ne '1') {
    $userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
    $needle = $binDir.TrimEnd('\')
    $already = @($userPath -split ';' | Where-Object { $_.TrimEnd('\') -ieq $needle }).Count -gt 0
    if (-not $already) {
        $newPath = if ([string]::IsNullOrWhiteSpace($userPath)) { $binDir } else { "$binDir;$userPath" }
        [Environment]::SetEnvironmentVariable('Path', $newPath, 'User')
        $env:Path = "$binDir;$env:Path"
        $markerDir = Join-Path $env:LOCALAPPDATA 'codex-switcher'
        New-Item -ItemType Directory -Force -Path $markerDir | Out-Null
        [System.IO.File]::WriteAllText((Join-Path $markerDir 'path-added.txt'), $binDir, (New-Object System.Text.UTF8Encoding($false)))
        Write-Output "已将 $binDir 加入用户 PATH"
    } else {
        Write-Output "$binDir 已在用户 PATH 中"
    }
}

if ($env:CODEX_SWITCHER_NO_COMPLETION -ne '1') {
    $completionSource = Join-Path $platformDir 'completions\codex-switcher-completion.ps1'
    if (Test-Path -LiteralPath $completionSource -PathType Leaf) {
        $completionDir = if (-not [string]::IsNullOrWhiteSpace($env:CODEX_SWITCHER_COMPLETIONS_DIR)) {
            $env:CODEX_SWITCHER_COMPLETIONS_DIR
        } else {
            Join-Path $env:LOCALAPPDATA 'codex-switcher\completions'
        }
        New-Item -ItemType Directory -Force -Path $completionDir | Out-Null
        $completionTarget = Join-Path $completionDir 'codex-switcher-completion.ps1'
        Copy-Item -LiteralPath $completionSource -Destination $completionTarget -Force
        Write-Output "已安装补全文件：$completionTarget"

        $profilePath = if (-not [string]::IsNullOrWhiteSpace($env:CODEX_SWITCHER_PS_PROFILE)) {
            $env:CODEX_SWITCHER_PS_PROFILE
        } else {
            $PROFILE.CurrentUserAllHosts
        }
        if (-not (Test-Path -LiteralPath $profilePath -PathType Leaf)) {
            $profileDir = Split-Path -Parent $profilePath
            if (-not (Test-Path -LiteralPath $profileDir -PathType Container)) {
                New-Item -ItemType Directory -Force -Path $profileDir | Out-Null
            }
            New-Item -ItemType File -Force -Path $profilePath | Out-Null
        }
        $profileContent = Get-Content -LiteralPath $profilePath -Raw -Encoding UTF8 -ErrorAction SilentlyContinue
        $marker = '# codex-switcher completions'
        if ($null -eq $profileContent -or $profileContent -notmatch [regex]::Escape($marker)) {
            $sourceLine = '. "' + $completionTarget + '"'
            Add-Content -LiteralPath $profilePath -Value ("`n$marker`n$sourceLine`n") -Encoding UTF8
            Write-Output "已在 PowerShell Profile 启用补全：$profilePath"
        }
    }
}

if ($env:CODEX_SWITCHER_MENU_COMPLETE -eq '1') {
    $profilePath = if (-not [string]::IsNullOrWhiteSpace($env:CODEX_SWITCHER_PS_PROFILE)) {
        $env:CODEX_SWITCHER_PS_PROFILE
    } else {
        $PROFILE.CurrentUserAllHosts
    }
    if (-not (Test-Path -LiteralPath $profilePath -PathType Leaf)) {
        $profileDir = Split-Path -Parent $profilePath
        if (-not (Test-Path -LiteralPath $profileDir -PathType Container)) {
            New-Item -ItemType Directory -Force -Path $profileDir | Out-Null
        }
        New-Item -ItemType File -Force -Path $profilePath | Out-Null
    }
    $profileContent = Get-Content -LiteralPath $profilePath -Raw -Encoding UTF8 -ErrorAction SilentlyContinue
    $marker = '# codex-switcher menu-complete'
    if ($null -eq $profileContent -or $profileContent -notmatch [regex]::Escape($marker)) {
        Add-Content -LiteralPath $profilePath -Value ("`n$marker`nSet-PSReadLineKeyHandler -Key Tab -Function MenuComplete`n") -Encoding UTF8
        Write-Output "已在 PowerShell Profile 启用 Tab 循环补全（MenuComplete）"
    }
}

$existingCodex = Get-Command codex -ErrorAction SilentlyContinue | Select-Object -First 1
if ($SkipCodex) {
    Write-Output '已跳过 Codex CLI 安装。'
} elseif (-not $InstallCodex -and $null -ne $existingCodex) {
    Write-Output "检测到现有 Codex CLI：$($existingCodex.Source)"
} else {
    Write-Output '正在下载官方 Codex CLI 安装器...'
    $installer = Join-Path $env:TEMP ("codex-install-" + [guid]::NewGuid().ToString('N') + '.ps1')
    Invoke-WebRequest -UseBasicParsing -Uri 'https://chatgpt.com/codex/install.ps1' -OutFile $installer
    $oldNonInteractive = $env:CODEX_NON_INTERACTIVE
    $oldCodexHome = $env:CODEX_HOME
    $env:CODEX_NON_INTERACTIVE = '1'
    $env:CODEX_HOME = $codexHome
    try {
        & $installer
        if ($LASTEXITCODE -ne 0) {
            throw "Codex CLI 安装失败（退出码 $LASTEXITCODE）"
        }
    } finally {
        if ($null -eq $oldNonInteractive) {
            Remove-Item Env:CODEX_NON_INTERACTIVE -ErrorAction SilentlyContinue
        } else {
            $env:CODEX_NON_INTERACTIVE = $oldNonInteractive
        }
        if ($null -eq $oldCodexHome) {
            Remove-Item Env:CODEX_HOME -ErrorAction SilentlyContinue
        } else {
            $env:CODEX_HOME = $oldCodexHome
        }
        Remove-Item -LiteralPath $installer -Force -ErrorAction SilentlyContinue
    }
    Write-Output 'Codex CLI 安装完成。'
}

Write-Output 'codex-switcher Windows 版安装完成。'
Write-Output '新开一个 PowerShell 窗口，或执行：codex-switcher --help'
