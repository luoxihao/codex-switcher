Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$script:SwitcherScriptDir = if ($PSScriptRoot) { $PSScriptRoot } else { Split-Path -Parent $MyInvocation.MyCommand.Path }

function Get-CodexHome {
    if (-not [string]::IsNullOrWhiteSpace($env:CODEX_SWITCHER_CODEX_HOME)) {
        return $env:CODEX_SWITCHER_CODEX_HOME.TrimEnd('\')
    }
    return Join-Path $env:USERPROFILE '.codex'
}

function Get-SwitchedBinDir {
    if (-not [string]::IsNullOrWhiteSpace($env:CODEX_SWITCHER_BIN_DIR)) {
        return $env:CODEX_SWITCHER_BIN_DIR.TrimEnd('\')
    }
    return Join-Path $env:USERPROFILE '.local\bin'
}

function Find-Codex {
    if (-not [string]::IsNullOrWhiteSpace($env:CODEX_SWITCHER_CODEX_BIN)) {
        if (Test-Path -LiteralPath $env:CODEX_SWITCHER_CODEX_BIN -PathType Leaf) {
            return $env:CODEX_SWITCHER_CODEX_BIN
        }
    }

    $cmd = Get-Command codex -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($null -ne $cmd -and -not [string]::IsNullOrWhiteSpace($cmd.Source)) {
        return $cmd.Source
    }

    foreach ($candidate in @(
        (Join-Path $env:LOCALAPPDATA 'Programs\OpenAI\Codex\bin\codex.exe'),
        (Join-Path $env:APPDATA 'npm\codex.cmd'),
        (Join-Path $env:USERPROFILE '.codex\packages\standalone\current\bin\codex.exe')
    )) {
        if (Test-Path -LiteralPath $candidate -PathType Leaf) {
            return $candidate
        }
    }

    foreach ($root in @(
        (Join-Path $env:USERPROFILE '.vscode'),
        (Join-Path $env:USERPROFILE '.vscode-insiders')
    )) {
        if (-not (Test-Path -LiteralPath $root -PathType Container)) {
            continue
        }
        foreach ($ext in Get-ChildItem -LiteralPath $root -Directory -Filter 'openai.chatgpt-*' -ErrorAction SilentlyContinue) {
            foreach ($arch in @('windows-x86_64', 'windows-aarch64', 'windows-arm64')) {
                $candidate = Join-Path $ext.FullName "bin\$arch\codex.exe"
                if (Test-Path -LiteralPath $candidate -PathType Leaf) {
                    return $candidate
                }
            }
        }
    }

    throw '找不到 Codex CLI。请先安装 Codex，或设置 CODEX_SWITCHER_CODEX_BIN。'
}

function Find-VsCode {
    if (-not [string]::IsNullOrWhiteSpace($env:CODEX_SWITCHER_VSCODE_BIN)) {
        if (Test-Path -LiteralPath $env:CODEX_SWITCHER_VSCODE_BIN -PathType Leaf) {
            return $env:CODEX_SWITCHER_VSCODE_BIN
        }
    }

    foreach ($commandName in @('code', 'code-insiders')) {
        $cmd = Get-Command $commandName -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($null -ne $cmd -and -not [string]::IsNullOrWhiteSpace($cmd.Source)) {
            return $cmd.Source
        }
    }

    foreach ($candidate in @(
        (Join-Path $env:ProgramFiles 'Microsoft VS Code\bin\code.cmd'),
        (Join-Path $env:LOCALAPPDATA 'Programs\Microsoft VS Code\bin\code.cmd'),
        (Join-Path ${env:ProgramFiles(x86)} 'Microsoft VS Code\bin\code.cmd'),
        (Join-Path $env:ProgramFiles 'Microsoft VS Code Insiders\bin\code-insiders.cmd'),
        (Join-Path $env:LOCALAPPDATA 'Programs\Microsoft VS Code Insiders\bin\code-insiders.cmd')
    )) {
        if (Test-Path -LiteralPath $candidate -PathType Leaf) {
            return $candidate
        }
    }

    throw '找不到 VS Code 命令。请安装 code 命令，或设置 CODEX_SWITCHER_VSCODE_BIN。'
}

function Get-TomlValue {
    param(
        [string]$Path,
        [string]$Key
    )

    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        return $null
    }
    $pattern = '^\s*' + [regex]::Escape($Key) + '\s*=\s*"([^"]*)"\s*$'
    foreach ($line in Get-Content -LiteralPath $Path -Encoding UTF8) {
        if ($line -match $pattern) {
            return $Matches[1]
        }
    }
    return $null
}

function Test-PlaceholderKey {
    param([string]$Key)

    if ([string]::IsNullOrWhiteSpace($Key)) {
        return $true
    }
    if ($Key -like 'PASTE_*' -or $Key -like 'REPLACE_*' -or $Key -like 'YOUR_*' -or $Key.StartsWith('<') -or $Key.Length -lt 10) {
        return $true
    }
    return $false
}

function Write-Utf8File {
    param(
        [string]$Path,
        [string]$Content
    )

    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllText($Path, $Content, $utf8NoBom)
}

function New-ProfileTemplate {
    param(
        [string]$Name,
        [string]$CodexHome
    )

    $target = Join-Path $CodexHome "$Name.config.toml"
    if (Test-Path -LiteralPath $target) {
        throw "profile 已存在，不会覆盖：$target"
    }
    New-Item -ItemType Directory -Force -Path $CodexHome | Out-Null
    $providerSection = if ($Name.Contains('.')) { "`"$Name`"" } else { $Name }
    $content = @"
model_provider = "$Name"
model = "gpt-5.5"
review_model = "gpt-5.5"
model_reasoning_effort = "high"
disable_response_storage = true
network_access = "enabled"
model_catalog_json = "$Name-models.json"
plan_mode_reasoning_effort = "high"
approvals_reviewer = "auto_review"

[model_providers.$providerSection]
name = "$Name"
base_url = "https://你的中转站/v1"
wire_api = "responses"
requires_openai_auth = true
experimental_bearer_token = "<你的Key>"
"@
    Write-Utf8File -Path $target -Content $content
}

function Get-ProfileHomeDir {
    param(
        [string]$CodexHome,
        [string]$Name
    )

    return Join-Path (Join-Path $CodexHome 'profiles') $Name
}

function Sync-ProfileConfig {
    param(
        [string]$SourcePath,
        [string]$DestPath,
        [string]$BasePath
    )

    $splitSections = {
        param([string]$Text)
        $header = New-Object System.Collections.Generic.List[string]
        $sections = New-Object System.Collections.Generic.List[object]
        $curName = $null
        $curLines = New-Object System.Collections.Generic.List[string]
        foreach ($line in ($Text -split "`r?`n")) {
            if ($line -match '^\s*\[([^\]]+)\]\s*(?:#.*)?$') {
                if ($null -eq $curName) {
                    $header = $curLines
                } else {
                    $sections.Add([pscustomobject]@{ Name = $curName.Trim(); Lines = $curLines })
                }
                $curName = $Matches[1]
                $curLines = New-Object System.Collections.Generic.List[string]
                $curLines.Add($line)
            } else {
                $curLines.Add($line)
            }
        }
        if ($null -eq $curName) {
            $header = $curLines
        } else {
            $sections.Add([pscustomobject]@{ Name = $curName.Trim(); Lines = $curLines })
        }
        return [pscustomobject]@{ Header = $header; Sections = $sections }
    }

    $srcParsed = & $splitSections (Get-Content -LiteralPath $SourcePath -Raw -Encoding UTF8)
    $seen = New-Object 'System.Collections.Generic.HashSet[string]'
    foreach ($sec in $srcParsed.Sections) { [void]$seen.Add($sec.Name) }

    $preserved = New-Object System.Collections.Generic.List[object]
    foreach ($cand in @($DestPath, $BasePath)) {
        if ([string]::IsNullOrWhiteSpace($cand) -or -not (Test-Path -LiteralPath $cand -PathType Leaf)) {
            continue
        }
        try {
            $parsed = & $splitSections (Get-Content -LiteralPath $cand -Raw -Encoding UTF8)
        } catch {
            continue
        }
        foreach ($sec in $parsed.Sections) {
            $isPreservable = ($sec.Name -eq 'projects' -or $sec.Name.StartsWith('projects.') -or $sec.Name -eq 'tui' -or $sec.Name.StartsWith('tui.'))
            if ($isPreservable -and -not $seen.Contains($sec.Name)) {
                [void]$seen.Add($sec.Name)
                $preserved.Add($sec)
            }
        }
    }

    $outLines = New-Object System.Collections.Generic.List[string]
    foreach ($l in $srcParsed.Header) { $outLines.Add($l) }
    foreach ($sec in $srcParsed.Sections) {
        foreach ($l in $sec.Lines) { $outLines.Add($l) }
    }
    foreach ($sec in $preserved) {
        if ($outLines.Count -gt 0 -and -not [string]::IsNullOrWhiteSpace($outLines[$outLines.Count - 1])) {
            $outLines.Add('')
        }
        foreach ($l in $sec.Lines) { $outLines.Add($l) }
    }
    Write-Utf8File -Path $DestPath -Content (($outLines -join "`r`n").TrimEnd() + "`r`n")
}

function Link-SharedAsset {
    param(
        [string]$SourcePath,
        [string]$DestPath
    )

    if (-not (Test-Path -LiteralPath $SourcePath)) {
        return
    }
    $isDir = Test-Path -LiteralPath $SourcePath -PathType Container
    if (Test-Path -LiteralPath $DestPath) {
        $item = Get-Item -LiteralPath $DestPath -Force -ErrorAction SilentlyContinue
        if ($null -ne $item -and $item.Attributes.HasFlag([System.IO.FileAttributes]::ReparsePoint)) {
            return
        }
        if ($isDir -and (Get-ChildItem -LiteralPath $DestPath -Force -ErrorAction SilentlyContinue | Measure-Object).Count -eq 0) {
            Remove-Item -LiteralPath $DestPath -Force -ErrorAction SilentlyContinue
        } else {
            return
        }
    }
    try {
        if ($isDir) {
            New-Item -ItemType Junction -Path $DestPath -Target $SourcePath | Out-Null
        } else {
            New-Item -ItemType HardLink -Path $DestPath -Target $SourcePath | Out-Null
        }
    } catch {
        if (-not $isDir) {
            Copy-Item -LiteralPath $SourcePath -Destination $DestPath -Force
        }
    }
}

function Initialize-ProfileHome {
    param(
        [string]$CodexHome,
        [string]$Name
    )

    $profilePath = Join-Path $CodexHome "$Name.config.toml"
    if (-not (Test-Path -LiteralPath $profilePath -PathType Leaf)) {
        throw "不存在 profile：$Name"
    }
    $pHome = Get-ProfileHomeDir -CodexHome $CodexHome -Name $Name
    New-Item -ItemType Directory -Force -Path $pHome | Out-Null

    Sync-ProfileConfig -SourcePath $profilePath -DestPath (Join-Path $pHome 'config.toml') -BasePath (Join-Path $CodexHome 'config.toml')

    $catalog = Get-TomlValue -Path $profilePath -Key 'model_catalog_json'
    if ([string]::IsNullOrWhiteSpace($catalog)) { $catalog = "$Name-models.json" }
    $catSrc = Join-Path $CodexHome $catalog
    $catDst = Join-Path $pHome $catalog
    if (Test-Path -LiteralPath $catSrc -PathType Leaf) {
        Copy-Item -LiteralPath $catSrc -Destination $catDst -Force
    }

    foreach ($asset in @('auth.json', 'AGENTS.md', 'models_cache.json', 'skills', 'rules', 'plugins', 'vendor_imports')) {
        Link-SharedAsset -SourcePath (Join-Path $CodexHome $asset) -DestPath (Join-Path $pHome $asset)
    }
    return $pHome
}

function Get-ProfileList {
    param([string]$CodexHome)

    if (-not (Test-Path -LiteralPath $CodexHome -PathType Container)) {
        return @()
    }
    return @(
        Get-ChildItem -LiteralPath $CodexHome -Filter '*.config.toml' -File -ErrorAction SilentlyContinue |
            ForEach-Object { [System.IO.Path]::GetFileNameWithoutExtension($_.Name) } |
            Sort-Object -Unique
    )
}

function Get-ProfileListJson {
    $codexHome = Get-CodexHome
    $rows = @()
    foreach ($name in (Get-ProfileList -CodexHome $codexHome)) {
        $profilePath = Join-Path $codexHome "$name.config.toml"
        $model = Get-TomlValue -Path $profilePath -Key 'model'
        $baseUrl = Get-TomlValue -Path $profilePath -Key 'base_url'
        $catalog = Get-TomlValue -Path $profilePath -Key 'model_catalog_json'
        $key = Get-TomlValue -Path $profilePath -Key 'experimental_bearer_token'
        $keyOk = -not [string]::IsNullOrWhiteSpace($key) -and -not (Test-PlaceholderKey -Key $key)
        $pHome = Get-ProfileHomeDir -CodexHome $codexHome -Name $name
        $sDir = Join-Path $pHome 'sessions'
        $sCount = if (Test-Path -LiteralPath $sDir -PathType Container) {
            @(Get-ChildItem -LiteralPath $sDir -Recurse -Filter '*.jsonl' -File -ErrorAction SilentlyContinue).Count
        } else { 0 }
        $rows += [pscustomobject]@{
            name = $name
            model = $(if ($null -eq $model) { '' } else { $model })
            base_url = $(if ($null -eq $baseUrl) { '' } else { $baseUrl })
            catalog = $(if ($null -eq $catalog) { '' } else { $catalog })
            key_ok = $keyOk
            home = $pHome
            sessions = $sCount
        }
    }
    $rows | ConvertTo-Json -Depth 3
}

function Get-ProfileModels {
    param([string]$Name)

    $codexHome = Get-CodexHome
    $profilePath = Join-Path $codexHome "$Name.config.toml"
    if (-not (Test-Path -LiteralPath $profilePath -PathType Leaf)) {
        throw "不存在 profile：$Name"
    }
    $catalog = Get-TomlValue -Path $profilePath -Key 'model_catalog_json'
    if ([string]::IsNullOrWhiteSpace($catalog)) {
        $catalog = "$Name-models.json"
    }
    $catalogPath = Join-Path $codexHome $catalog
    if (-not (Test-Path -LiteralPath $catalogPath -PathType Leaf)) {
        throw "模型目录不存在：$catalogPath；请先执行 codex-switcher sync-models $Name"
    }
    try {
        $d = Get-Content -LiteralPath $catalogPath -Raw -Encoding UTF8 | ConvertFrom-Json
    } catch {
        throw "无法解析模型目录：$catalogPath"
    }
    $models = if ($null -ne $d -and $null -ne $d.models) { @($d.models) } else { @($d) }
    foreach ($m in $models) {
        if ($m -is [string]) {
            $m
        } elseif ($null -ne $m -and -not [string]::IsNullOrWhiteSpace($m.slug)) {
            [string]$m.slug
        }
    }
}

function Set-ProfileModel {
    param(
        [string]$Name,
        [string]$NewModel
    )

    $path = Join-Path (Get-CodexHome) "$Name.config.toml"
    $lines = Get-Content -LiteralPath $path -Encoding UTF8
    $replaced = $false
    $out = foreach ($line in $lines) {
        if ($line -match '^model\s*=') {
            $replaced = $true
            'model = "' + $NewModel + '"'
        } else {
            $line
        }
    }
    if (-not $replaced) {
        $out = @('model = "' + $NewModel + '"') + @($out)
    }
    Write-Utf8File -Path $path -Content ($out -join "`r`n")
}

function Test-ValidName {
    param([string]$Name)

    if ($Name -notmatch '^[A-Za-z0-9._-]+$') {
        throw '名称只能包含字母、数字、点、下划线和短横线。'
    }
}

function Test-ReservedName {
    param([string]$Name)

    if ($Name -in @('list', 'create', 'edit', 'delete', 'remove', 'rm', 'sync-models', 'sessions', 'model', 'doctor', 'stats', 'test', 'vscode', 'official', 'default', 'reset', 'restore', 'help', 'version', 'completion', '__complete')) {
        throw "'$Name' 是保留命令名，请换一个 profile 名称。"
    }
}

function Sync-ModelCatalog {
    param(
        [string]$CodexHome,
        [string]$Name,
        [string[]]$Ids,
        [string]$BundledCatalogPath
    )

    $catalogPath = Join-Path $CodexHome "$Name-models.json"
    $sourceFiles = @()
    if (-not [string]::IsNullOrWhiteSpace($BundledCatalogPath)) {
        $sourceFiles += $BundledCatalogPath
    }
    $sourceFiles += @(
        (Join-Path $CodexHome 'models_cache.json'),
        (Join-Path $CodexHome 'deepseek-models.json'),
        $catalogPath
    )

    $bySlug = @{}
    foreach ($sourceFile in $sourceFiles) {
        if (-not (Test-Path -LiteralPath $sourceFile -PathType Leaf)) {
            continue
        }
        try {
            $models = @((Get-Content -LiteralPath $sourceFile -Raw -Encoding UTF8 | ConvertFrom-Json).models)
        } catch {
            continue
        }
        foreach ($model in $models) {
            $slug = [string]$model.slug
            if (-not [string]::IsNullOrWhiteSpace($slug) -and -not $bySlug.ContainsKey($slug)) {
                $bySlug[$slug] = $model
            }
        }
    }

    $existing = @{}
    if (Test-Path -LiteralPath $catalogPath -PathType Leaf) {
        try {
            foreach ($model in @((Get-Content -LiteralPath $catalogPath -Raw -Encoding UTF8 | ConvertFrom-Json).models)) {
                $slug = [string]$model.slug
                if (-not [string]::IsNullOrWhiteSpace($slug)) {
                    $existing[$slug] = $model
                }
            }
        } catch {
            throw "模型目录 JSON 无法解析：$catalogPath"
        }
    }

    $generatedDescriptionPrefix = 'Auto-discovered provider model; metadata template: '
    $excluded = @('codex-auto-review')
    $desired = @{}
    $added = @()
    $generated = @()
    $refreshed = @()
    $ignored = @()
    foreach ($id in $Ids) {
        $sourceEntry = if ($bySlug.ContainsKey($id)) { $bySlug[$id] } else { $null }
        $sourceVisibility = if ($null -ne $sourceEntry -and $null -ne $sourceEntry.PSObject.Properties['visibility']) {
            [string]$sourceEntry.visibility
        } else {
            ''
        }
        if ($excluded -contains $id -or $sourceVisibility -eq 'hide') {
            $ignored += $id
            continue
        }
        if ($existing.ContainsKey($id)) {
            $current = $existing[$id]
            $currentDescription = if ($null -ne $current.PSObject.Properties['description']) {
                [string]$current.description
            } else {
                ''
            }
            $sourceDescription = if ($null -ne $sourceEntry -and $null -ne $sourceEntry.PSObject.Properties['description']) {
                [string]$sourceEntry.description
            } else {
                ''
            }
            if ($currentDescription.StartsWith($generatedDescriptionPrefix, [System.StringComparison]::Ordinal) -and
                $null -ne $sourceEntry -and
                -not $sourceDescription.StartsWith($generatedDescriptionPrefix, [System.StringComparison]::Ordinal)) {
                $desired[$id] = $sourceEntry
                $refreshed += $id
            } else {
                $desired[$id] = $current
            }
            continue
        }
        if ($null -eq $sourceEntry) {
            $candidates = @($bySlug.Values | Where-Object {
                $visibility = if ($null -ne $_.PSObject.Properties['visibility']) { [string]$_.visibility } else { '' }
                $description = if ($null -ne $_.PSObject.Properties['description']) { [string]$_.description } else { '' }
                $visibility -ne 'hide' -and -not $description.StartsWith($generatedDescriptionPrefix, [System.StringComparison]::Ordinal)
            })
            if ($candidates.Count -eq 0) {
                throw '没有可用于生成模型元数据的 Codex 模板条目。'
            }
            $sourceEntry = $candidates | Sort-Object @{
                Expression = {
                    $candidateSlug = [string]$_.slug
                    $limit = [Math]::Min($id.Length, $candidateSlug.Length)
                    $prefixLength = 0
                    while ($prefixLength -lt $limit -and
                           [char]::ToLowerInvariant($id[$prefixLength]) -eq [char]::ToLowerInvariant($candidateSlug[$prefixLength])) {
                        $prefixLength += 1
                    }
                    $prefixLength
                }
                Descending = $true
            }, @{
                Expression = {
                    if ($null -ne $_.PSObject.Properties['priority'] -and $null -ne $_.priority) { [int]$_.priority } else { 0 }
                }
                Descending = $true
            } | Select-Object -First 1
            $templateSlug = [string]$sourceEntry.slug
            $sourceEntry = $sourceEntry | ConvertTo-Json -Depth 100 | ConvertFrom-Json
            $displayParts = foreach ($part in ($id -split '-')) {
                if ($part.ToLowerInvariant() -in @('api', 'gpt', 'oss')) { $part.ToUpperInvariant() } else { $part.Substring(0, 1).ToUpperInvariant() + $part.Substring(1) }
            }
            $sourceEntry.slug = $id
            $sourceEntry.display_name = $displayParts -join '-'
            $sourceEntry.description = "$generatedDescriptionPrefix$templateSlug"
            $sourceEntry.visibility = 'list'
            $sourceEntry.supported_in_api = $true
            $sourceEntry.priority = 0
            if ($null -ne $sourceEntry.PSObject.Properties['upgrade']) {
                $sourceEntry.upgrade = $null
            }
            $generated += $id
        }
        $desired[$id] = $sourceEntry
        $added += $id
    }

    $removed = @($existing.Keys | Where-Object { -not $desired.ContainsKey([string]$_) } | Sort-Object)
    $models = @($desired.Values | Sort-Object @{
        Expression = {
            $priorityProperty = $_.PSObject.Properties['priority']
            if ($null -ne $priorityProperty -and $null -ne $priorityProperty.Value) {
                [int]$priorityProperty.Value
            } else {
                0
            }
        }
        Descending = $true
    }, @{ Expression = { [string]$_.slug } })

    if ($added.Count -gt 0 -or $refreshed.Count -gt 0 -or $removed.Count -gt 0 -or -not (Test-Path -LiteralPath $catalogPath -PathType Leaf)) {
        if (Test-Path -LiteralPath $catalogPath -PathType Leaf) {
            Copy-Item -LiteralPath $catalogPath -Destination "$catalogPath.bak" -Force
        }
        $payload = [pscustomobject]@{ models = @($models) }
        $json = $payload | ConvertTo-Json -Depth 100
        Write-Utf8File -Path $catalogPath -Content $json
    }

    if ($added.Count -gt 0) {
        Write-Output "新增 $($added.Count) 个模型：$($added -join '、')"
    } else {
        Write-Output '没有需要新增的模型。'
    }
    if ($generated.Count -gt 0) {
        Write-Output "自动生成 $($generated.Count) 个模型条目：$($generated -join '、')"
    }
    if ($refreshed.Count -gt 0) {
        Write-Output "更新 $($refreshed.Count) 个自动生成条目：$($refreshed -join '、')"
    }
    if ($removed.Count -gt 0) {
        Write-Output "删除 $($removed.Count) 个远端已下架模型：$($removed -join '、')"
    } else {
        Write-Output '没有需要删除的模型。'
    }
    if ($ignored.Count -gt 0) {
        Write-Output "忽略 $($ignored.Count) 个非用户可选模型：$($ignored -join '、')"
    }
    Write-Output "模型目录：$catalogPath（共 $($models.Count) 个）"
    Write-Output "/model 可用模型：$(($models | ForEach-Object { [string]$_.slug }) -join '、')"
}

function Sync-Models {
    param([string]$Name)

    $codexHome = Get-CodexHome
    if ($Name -in @('official', 'default', 'reset', 'restore')) {
        throw '内置 Profile 不需要同步模型。'
    }

    $profilePath = Join-Path $codexHome "$Name.config.toml"
    if (-not (Test-Path -LiteralPath $profilePath -PathType Leaf)) {
        throw "不存在 profile：$Name"
    }

    $baseUrl = Get-TomlValue -Path $profilePath -Key 'base_url'
    if ([string]::IsNullOrWhiteSpace($baseUrl)) {
        throw "Profile $Name 未配置 base_url，请先 codex-switcher edit $Name 填写中转站地址。"
    }

    $key = Get-TomlValue -Path $profilePath -Key 'experimental_bearer_token'
    if (Test-PlaceholderKey -Key $key) {
        $envKeyName = Get-TomlValue -Path $profilePath -Key 'env_key'
        if (-not [string]::IsNullOrWhiteSpace($envKeyName)) {
            $key = [Environment]::GetEnvironmentVariable($envKeyName)
        }
    }
    if (Test-PlaceholderKey -Key $key) {
        throw "Profile $Name 未配置有效 Key（experimental_bearer_token 或 env_key）。"
    }

    $baseUrl = $baseUrl.TrimEnd('/')
    $modelsUrl = "$baseUrl/models"
    Write-Output "正在查询模型列表：$modelsUrl"

    try {
        $webResponse = Invoke-WebRequest -UseBasicParsing -Uri $modelsUrl -Headers @{ Authorization = "Bearer $key" } -TimeoutSec 20
    } catch {
        $status = 0
        if ($_.Exception -is [System.Net.WebException] -and $null -ne $_.Exception.Response) {
            $status = [int]$_.Exception.Response.StatusCode
        }
        if ($status -eq 404) {
            throw "查询 $modelsUrl 失败（HTTP 404）。该中转站未实现 GET /models；本工具要求中转站支持 OpenAI 兼容的 /models 接口。"
        }
        if ($status -eq 401 -or $status -eq 403) {
            throw "查询 $modelsUrl 失败（HTTP $status）。中转站拒绝访问：Key 无效或没有权限，请检查 experimental_bearer_token。"
        }
        if ($status -gt 0) {
            throw "查询 $modelsUrl 失败（HTTP $status）。"
        }
        throw "无法连接 $modelsUrl（网络/代理/DNS）。$($_.Exception.Message)"
    }

    try {
        $webContent = $webResponse.Content
        if ($webContent -is [byte[]]) {
            $jsonText = [System.Text.Encoding]::UTF8.GetString([byte[]]$webContent)
        } else {
            $jsonText = [string]$webContent
        }
        if ($jsonText.Length -gt 0 -and $jsonText[0] -eq [char]0xFEFF) {
            $jsonText = $jsonText.Substring(1)
        }
        $response = $jsonText | ConvertFrom-Json
    } catch {
        throw "无法解析 $modelsUrl 的响应（不是标准 OpenAI /models JSON）。"
    }

    try {
        $ids = @($response.data | Where-Object { $_.id } | ForEach-Object { [string]$_.id })
    } catch {
        throw "无法解析 $modelsUrl 的响应（不是标准 OpenAI /models JSON）。"
    }
    if ($ids.Count -eq 0) {
        throw "$modelsUrl 返回的模型列表为空（data 为空）。"
    }

    $bundledCatalogPath = Join-Path $codexHome ".$Name-bundled-$PID.json"
    try {
        try {
            $codexBin = Find-Codex
            $bundledJson = (& $codexBin debug models --bundled 2>$null | Out-String)
            if ($LASTEXITCODE -eq 0 -and -not [string]::IsNullOrWhiteSpace($bundledJson)) {
                $null = $bundledJson | ConvertFrom-Json
                Write-Utf8File -Path $bundledCatalogPath -Content $bundledJson
            }
        } catch {
            Remove-Item -LiteralPath $bundledCatalogPath -Force -ErrorAction SilentlyContinue
        }
        Sync-ModelCatalog -CodexHome $codexHome -Name $Name -Ids $ids -BundledCatalogPath $bundledCatalogPath
    } finally {
        Remove-Item -LiteralPath $bundledCatalogPath -Force -ErrorAction SilentlyContinue
    }

    if (-not (Select-String -LiteralPath $profilePath -Pattern '^\s*model_catalog_json\s*=' -Quiet)) {
        Copy-Item -LiteralPath $profilePath -Destination "$profilePath.bak" -Force
        $original = Get-Content -LiteralPath $profilePath -Raw -Encoding UTF8
        $updated = "model_catalog_json = `"$Name-models.json`"`r`n$original"
        Write-Utf8File -Path $profilePath -Content $updated
        Write-Output "已为 $profilePath 补上 model_catalog_json 配置。"
    }
}

function Resolve-EditorPath {
    param([string]$Editor)

    if (Test-Path -LiteralPath $Editor -PathType Leaf) {
        return $Editor
    }
    $cmd = Get-Command $Editor -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($null -ne $cmd -and -not [string]::IsNullOrWhiteSpace($cmd.Source)) {
        return $cmd.Source
    }
    throw "找不到编辑器 '$Editor'。可设置 CODEX_SWITCHER_EDITOR，或使用 notepad。"
}

function Edit-Profile {
    param([string]$Name)

    $codexHome = Get-CodexHome
    $builtIn = $Name -in @('official', 'default', 'reset', 'restore')
    if ($builtIn) {
        $target = Join-Path $codexHome 'config.toml'
    } else {
        $target = Join-Path $codexHome "$Name.config.toml"
    }
    if (-not (Test-Path -LiteralPath $target -PathType Leaf)) {
        throw "找不到配置文件：$target"
    }

    $editor = $env:CODEX_SWITCHER_EDITOR
    if ([string]::IsNullOrWhiteSpace($editor)) {
        $editor = $env:VISUAL
    }
    if ([string]::IsNullOrWhiteSpace($editor)) {
        $editor = $env:EDITOR
    }
    if ([string]::IsNullOrWhiteSpace($editor)) {
        $editor = 'notepad'
    }

    $editorPath = Resolve-EditorPath -Editor $editor
    if ($editorPath -match '\.ps1$') {
        & $editorPath $target
        $exitCode = $LASTEXITCODE
    } else {
        $process = Start-Process -FilePath $editorPath -ArgumentList @($target) -Wait -PassThru
        $exitCode = $process.ExitCode
    }
    if ($exitCode -ne 0) {
        throw "编辑器退出码：$exitCode"
    }
    if (-not $builtIn -and $env:CODEX_SWITCHER_NO_AUTO_SYNC -ne '1') {
        Write-Output '编辑完成，正在同步模型目录...'
        Sync-Models -Name $Name
        Write-Output '模型目录同步完成。'
    }
}

function Sync-AllModels {
    $codexHome = Get-CodexHome
    $profiles = @(Get-ProfileList -CodexHome $codexHome)
    if ($profiles.Count -eq 0) {
        throw '没有任何 profile；先运行：codex-switcher create <名称>'
    }
    $ok = 0
    $fail = 0
    foreach ($p in $profiles) {
        Write-Output "==== 同步 profile：$p ===="
        try {
            Sync-Models -Name $p
            $ok++
        } catch {
            Write-Output "错误：$($_.Exception.Message)"
            $fail++
        }
    }
    Write-Output "批量同步完成：成功 $ok 个，失败 $fail 个。"
    if ($fail -gt 0) {
        $global:SwitcherExitCode = 1
    }
}

function Remove-Profile {
    param(
        [string]$Name,
        [switch]$Yes,
        [switch]$Purge
    )

    $codexHome = Get-CodexHome
    $target = Join-Path $codexHome "$Name.config.toml"
    if (-not (Test-Path -LiteralPath $target -PathType Leaf)) {
        throw "不存在 profile：$Name"
    }
    $pHome = Get-ProfileHomeDir -CodexHome $codexHome -Name $Name
    if (-not $Yes) {
        $prompt = if ($Purge) {
            "确定彻底删除 profile '$Name' 及其独立会话目录与模型目录？[y/N] "
        } else {
            "确定删除 profile '$Name'？只删除配置文件，保留独立会话目录与 auth.json。[y/N] "
        }
        $answer = Read-Host $prompt
        if ($answer -notmatch '^(y|yes)$') {
            Write-Output '已取消。'
            return
        }
    }
    Remove-Item -LiteralPath $target -Force
    if ($Purge) {
        foreach ($f in @("$Name-models.json", "$Name-models.json.bak")) {
            $fp = Join-Path $codexHome $f
            if (Test-Path -LiteralPath $fp -PathType Leaf) { Remove-Item -LiteralPath $fp -Force }
        }
        if (Test-Path -LiteralPath $pHome -PathType Container) {
            Remove-Item -LiteralPath $pHome -Recurse -Force
        }
        Write-Output "已彻底删除 profile：$Name（含独立会话目录与模型目录）"
    } else {
        Write-Output "已删除 profile：$Name"
        if (Test-Path -LiteralPath $pHome -PathType Container) {
            Write-Output "提示：该 profile 的独立会话目录已保留在 $pHome；如需一并清理可加 --purge。"
        }
    }
}

function Get-SessionTopic {
    param([string]$SessionPath)

    $nameFile = "$SessionPath.name"
    if (Test-Path -LiteralPath $nameFile -PathType Leaf) {
        $line = Get-Content -LiteralPath $nameFile -Encoding UTF8 -TotalCount 1 -ErrorAction SilentlyContinue
        if ($null -ne $line -and -not [string]::IsNullOrWhiteSpace($line)) {
            return $line.Trim()
        }
    }

    foreach ($line in [System.IO.File]::ReadLines($SessionPath)) {
        if ([string]::IsNullOrWhiteSpace($line)) {
            continue
        }
        try {
            $obj = $line | ConvertFrom-Json
        } catch {
            continue
        }
        if ($null -eq $obj) {
            continue
        }
        if ($obj.type -eq 'event_msg' -and $null -ne $obj.payload -and $obj.payload.type -eq 'user_message' -and -not [string]::IsNullOrWhiteSpace($obj.payload.message)) {
            $topic = ($obj.payload.message -replace '\s+', ' ').Trim()
            if ($topic.Length -gt 60) {
                $topic = $topic.Substring(0, 57) + '...'
            }
            return $topic
        }
    }
    return ''
}

function Get-SessionRoots {
    $codexHome = Get-CodexHome
    $roots = @()
    $roots += [pscustomobject]@{ Profile = 'official'; Path = (Join-Path $codexHome 'sessions') }
    $profilesDir = Join-Path $codexHome 'profiles'
    if (Test-Path -LiteralPath $profilesDir -PathType Container) {
        foreach ($d in (Get-ChildItem -LiteralPath $profilesDir -Directory -ErrorAction SilentlyContinue | Sort-Object Name)) {
            $sdir = Join-Path $d.FullName 'sessions'
            if (Test-Path -LiteralPath $sdir -PathType Container) {
                $roots += [pscustomobject]@{ Profile = $d.Name; Path = $sdir }
            }
        }
    }
    $legacyDir = Join-Path $codexHome 'codex-switcher-vscode'
    if (Test-Path -LiteralPath $legacyDir -PathType Container) {
        foreach ($d in (Get-ChildItem -LiteralPath $legacyDir -Directory -ErrorAction SilentlyContinue | Sort-Object Name)) {
            $sdir = Join-Path $d.FullName 'sessions'
            if (Test-Path -LiteralPath $sdir -PathType Container) {
                $roots += [pscustomobject]@{ Profile = "vscode:$($d.Name)"; Path = $sdir }
            }
        }
    }
    return $roots
}

function Get-SessionRecord {
    param([string]$SessionId)

    if ([string]::IsNullOrWhiteSpace($SessionId)) {
        return $null
    }
    foreach ($root in (Get-SessionRoots)) {
        if (-not (Test-Path -LiteralPath $root.Path -PathType Container)) {
            continue
        }
        foreach ($p in Get-ChildItem -LiteralPath $root.Path -Recurse -Filter '*.jsonl' -File -ErrorAction SilentlyContinue) {
            if ($p.Name -like "*-$SessionId.jsonl") {
                return [pscustomobject]@{ Profile = $root.Profile; Root = $root.Path; Path = $p.FullName }
            }
            foreach ($line in [System.IO.File]::ReadLines($p.FullName)) {
                if ([string]::IsNullOrWhiteSpace($line)) { continue }
                try { $obj = $line | ConvertFrom-Json } catch { continue }
                if ($null -ne $obj -and $obj.type -eq 'session_meta' -and $null -ne $obj.payload) {
                    if ($obj.payload.session_id -eq $SessionId -or $obj.payload.id -eq $SessionId) {
                        return [pscustomobject]@{ Profile = $root.Profile; Root = $root.Path; Path = $p.FullName }
                    }
                    break
                }
            }
        }
    }
    return $null
}

function Get-SessionFile {
    param([string]$SessionId)

    $rec = Get-SessionRecord -SessionId $SessionId
    if ($null -eq $rec) { return $null }
    return $rec.Path
}

function Format-LocalSessionTime {
    param([string]$Ts)

    if ([string]::IsNullOrWhiteSpace($Ts)) {
        return '未知'
    }
    try {
        return ([DateTime]::Parse($Ts).ToLocalTime()).ToString('yyyy-MM-dd HH:mm')
    } catch {
        if ($Ts.Length -ge 16) {
            return $Ts.Substring(0, 16).Replace('T', ' ')
        }
        return $Ts
    }
}

function Format-LocalSessionDate {
    param([string]$Ts)

    if ([string]::IsNullOrWhiteSpace($Ts)) {
        return ''
    }
    try {
        return ([DateTime]::Parse($Ts).ToLocalTime()).ToString('yyyy-MM-dd')
    } catch {
        if ($Ts.Length -ge 10) {
            return $Ts.Substring(0, 10)
        }
        return ''
    }
}

function Invoke-Sessions {
    param([string]$ProfileFilter = '')

    $codexHome = Get-CodexHome
    $rows = @()
    foreach ($root in (Get-SessionRoots)) {
        if (-not [string]::IsNullOrWhiteSpace($ProfileFilter) -and $root.Profile -ne $ProfileFilter) {
            continue
        }
        if (-not (Test-Path -LiteralPath $root.Path -PathType Container)) {
            continue
        }
        foreach ($p in Get-ChildItem -LiteralPath $root.Path -Recurse -Filter '*.jsonl' -File -ErrorAction SilentlyContinue) {
            $ts = $null
            $sid = $null
            $cwd = $null
            $provider = $null
            $topic = $null

            $nameFile = "$($p.FullName).name"
            if (Test-Path -LiteralPath $nameFile -PathType Leaf) {
                $topic = Get-Content -LiteralPath $nameFile -Encoding UTF8 -TotalCount 1 -ErrorAction SilentlyContinue
                if ($null -ne $topic) { $topic = $topic.Trim() }
                if ([string]::IsNullOrWhiteSpace($topic)) { $topic = $null }
            }

            foreach ($line in [System.IO.File]::ReadLines($p.FullName)) {
                if ([string]::IsNullOrWhiteSpace($line)) { continue }
                try { $obj = $line | ConvertFrom-Json } catch { continue }
                if ($null -eq $obj) { continue }
                if ($obj.type -eq 'session_meta') {
                    if ($null -eq $obj.payload) { continue }
                    $pl = $obj.payload
                    if ([string]::IsNullOrWhiteSpace($sid)) {
                        $sid = $pl.session_id
                        if ([string]::IsNullOrWhiteSpace($sid)) { $sid = $pl.id }
                    }
                    if ([string]::IsNullOrWhiteSpace($cwd)) { $cwd = $pl.cwd }
                    if ([string]::IsNullOrWhiteSpace($provider)) { $provider = $pl.model_provider }
                    if ([string]::IsNullOrWhiteSpace($ts)) { $ts = $pl.timestamp }
                }
                elseif ($null -eq $topic -and $obj.type -eq 'event_msg' -and $null -ne $obj.payload -and $obj.payload.type -eq 'user_message' -and -not [string]::IsNullOrWhiteSpace($obj.payload.message)) {
                    $topic = ($obj.payload.message -replace '\s+', ' ').Trim()
                    if ($topic.Length -gt 60) { $topic = $topic.Substring(0, 57) + '...' }
                }
                if (-not [string]::IsNullOrWhiteSpace($sid) -and -not [string]::IsNullOrWhiteSpace($ts) -and $null -ne $topic) {
                    break
                }
            }

            if ([string]::IsNullOrWhiteSpace($sid)) { $sid = $p.Name }
            if ($null -eq $topic) { $topic = '' }
            $folderDate = ''
            $m = [regex]::Match($p.FullName, '(\\|/)sessions(\\|/)(\d{4})(\\|/)(\d{2})(\\|/)(\d{2})(\\|/)')
            if ($m.Success) { $folderDate = "$($m.Groups[3].Value)-$($m.Groups[5].Value)-$($m.Groups[7].Value)" }
            $size = try { (Get-Item -LiteralPath $p.FullName -ErrorAction Stop).Length } catch { 0 }
            $sortTs = if ([string]::IsNullOrWhiteSpace($ts)) { $folderDate } else { $ts }
            $rows += [pscustomobject]@{
                Profile = $root.Profile
                SortTs = $sortTs
                Ts = $ts
                Sid = $sid
                Provider = $provider
                Cwd = $cwd
                Size = $size
                Topic = $topic
            }
        }
    }

    if ($rows.Count -eq 0) {
        if (-not [string]::IsNullOrWhiteSpace($ProfileFilter)) {
            Write-Output "没有找到 profile '$ProfileFilter' 的会话。"
        } else {
            Write-Output "没有找到会话：$(Join-Path $codexHome 'sessions') 不存在或为空"
        }
        return
    }

    $rows = $rows | Sort-Object { $_.SortTs }
    Write-Output ('{0,-17} {1,-14} {2,-36} {3,-14} {4,8}  {5,-22} {6}' -f '时间', 'Profile', '会话 ID', 'Provider', '大小', '目录', '主题')
    foreach ($r in $rows) {
        Write-Output ('{0,-17} {1,-14} {2,-36} {3,-14} {4,6}KB  {5,-22} {6}' -f (Format-LocalSessionTime $r.Ts), $r.Profile, $r.Sid, $r.Provider, [int]($r.Size / 1024), $r.Cwd, $r.Topic)
    }
}

function Invoke-Stats {
    $codexHome = Get-CodexHome
    $rows = @()
    foreach ($root in (Get-SessionRoots)) {
        if (-not (Test-Path -LiteralPath $root.Path -PathType Container)) { continue }
        foreach ($p in Get-ChildItem -LiteralPath $root.Path -Recurse -Filter '*.jsonl' -File -ErrorAction SilentlyContinue) {
            $provider = ''
            $ts = ''
            foreach ($line in [System.IO.File]::ReadLines($p.FullName)) {
                if ([string]::IsNullOrWhiteSpace($line)) { continue }
                try { $obj = $line | ConvertFrom-Json } catch { continue }
                if ($null -ne $obj -and $obj.type -eq 'session_meta' -and $null -ne $obj.payload) {
                    if ([string]::IsNullOrWhiteSpace($provider)) { $provider = $obj.payload.model_provider }
                    if ([string]::IsNullOrWhiteSpace($ts)) { $ts = $obj.payload.timestamp }
                    break
                }
            }
            if ([string]::IsNullOrWhiteSpace($provider)) { $provider = '未知' }
            $size = try { (Get-Item -LiteralPath $p.FullName -ErrorAction Stop).Length } catch { 0 }
            $rows += [pscustomobject]@{ Profile = $root.Profile; Provider = $provider; Ts = $ts; Size = $size }
        }
    }
    if ($rows.Count -eq 0) {
        Write-Output "没有找到会话：$(Join-Path $codexHome 'sessions') 不存在或为空"
        return
    }
    $totalSize = ($rows | Measure-Object -Property Size -Sum).Sum
    Write-Output ("会话统计：{0} 个会话，{1:N1} MB" -f $rows.Count, ($totalSize / 1MB))
    foreach ($pair in @(@('按 Profile：', 'Profile'), @('按 Provider：', 'Provider'))) {
        Write-Output $pair[0]
        $prop = $pair[1]
        $rows | Group-Object $prop | Sort-Object { $_.Count } -Descending | ForEach-Object {
            $sorted = @($_.Group | Sort-Object Ts)
            $first = $sorted | Select-Object -First 1
            $last = $sorted | Select-Object -Last 1
            $firstD = Format-LocalSessionDate $first.Ts
            $lastD = Format-LocalSessionDate $last.Ts
            $span = if ($firstD) { "$firstD ~ $lastD" } else { '' }
            $sum = ($_.Group | Measure-Object -Property Size -Sum).Sum
            Write-Output ("  {0,-16} {1,3} 个会话 {2,8:N1} MB  {3}" -f $_.Name, $_.Count, ($sum / 1MB), $span)
        }
    }
}

function Transfer-Session {
    param(
        [string]$Mode,
        [string]$SessionId,
        [string]$TargetProfile
    )

    if ([string]::IsNullOrWhiteSpace($SessionId) -or [string]::IsNullOrWhiteSpace($TargetProfile)) {
        throw "用法：codex-switcher sessions $Mode <会话ID> <目标profile>"
    }
    Test-ValidName -Name $TargetProfile
    $codexHome = Get-CodexHome
    $rec = Get-SessionRecord -SessionId $SessionId
    if ($null -eq $rec) {
        throw "未找到会话：$SessionId"
    }
    $builtIn = $TargetProfile -in @('official', 'default', 'reset', 'restore')
    if ($builtIn) {
        $dstProf = 'official'
        $dstRoot = Join-Path $codexHome 'sessions'
        $targetProvider = 'openai'
    } else {
        Test-ReservedName -Name $TargetProfile
        $destFile = Join-Path $codexHome "$TargetProfile.config.toml"
        if (-not (Test-Path -LiteralPath $destFile -PathType Leaf)) {
            throw "不存在目标 profile：$TargetProfile"
        }
        $dstHome = Initialize-ProfileHome -CodexHome $codexHome -Name $TargetProfile
        $dstProf = $TargetProfile
        $dstRoot = Join-Path $dstHome 'sessions'
        $targetProvider = Get-TomlValue -Path $destFile -Key 'model_provider'
        if ([string]::IsNullOrWhiteSpace($targetProvider)) { $targetProvider = $TargetProfile }
    }
    if ($rec.Profile -eq $dstProf) {
        throw "会话 $SessionId 已经在 $dstProf 中。"
    }

    $rel = $rec.Path.Substring($rec.Root.Length).TrimStart('\', '/')
    $dstPath = Join-Path $dstRoot $rel
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $dstPath) | Out-Null

    $lines = Get-Content -LiteralPath $rec.Path -Encoding UTF8
    $rewritten = $false
    $out = foreach ($line in $lines) {
        if (-not $rewritten -and -not [string]::IsNullOrWhiteSpace($line)) {
            try {
                $obj = $line | ConvertFrom-Json
                if ($null -ne $obj -and $obj.type -eq 'session_meta' -and $null -ne $obj.payload) {
                    $obj.payload.model_provider = $targetProvider
                    $rewritten = $true
                    $obj | ConvertTo-Json -Depth 12 -Compress
                    continue
                }
            } catch { }
        }
        $line
    }
    Write-Utf8File -Path $dstPath -Content (($out -join "`n") + "`n")
    if (Test-Path -LiteralPath "$($rec.Path).name" -PathType Leaf) {
        Copy-Item -LiteralPath "$($rec.Path).name" -Destination "$dstPath.name" -Force
    }
    if ($Mode -eq 'move') {
        Remove-Item -LiteralPath $rec.Path -Force
        if (Test-Path -LiteralPath "$($rec.Path).name" -PathType Leaf) {
            Remove-Item -LiteralPath "$($rec.Path).name" -Force
        }
        $verb = '移动'
    } else {
        $verb = '复制'
    }
    Write-Output "已将会话 $SessionId 从 $($rec.Profile) ${verb}到 $dstProf（model_provider=$targetProvider）。"
    Write-Output "恢复方式：codex-switcher $dstProf resume $SessionId"
}

function Invoke-TestProfiles {
    param([string[]]$TestArgs)

    $allModels = $false
    $only = ''
    foreach ($a in $TestArgs) {
        if ($a -eq '--all-models') {
            $allModels = $true
        } elseif ($a.StartsWith('-')) {
            throw "test 不支持参数：$a（用法：codex-switcher test [profile] [--all-models]）"
        } else {
            if (-not [string]::IsNullOrWhiteSpace($only)) { throw 'test 最多指定一个 profile 名称。' }
            $only = $a
        }
    }
    $codexHome = Get-CodexHome
    if (-not [string]::IsNullOrWhiteSpace($only)) {
        Test-ValidName -Name $only
        Test-ReservedName -Name $only
        if (-not (Test-Path -LiteralPath (Join-Path $codexHome "$only.config.toml") -PathType Leaf)) {
            throw "不存在 profile：$only"
        }
        $targets = @($only)
    } else {
        $targets = @(Get-ProfileList -CodexHome $codexHome)
        if ($targets.Count -eq 0) { throw '没有任何 profile；先运行：codex-switcher create <名称>' }
    }

    $failures = 0
    foreach ($name in $targets) {
        $pPath = Join-Path $codexHome "$name.config.toml"
        $baseUrl = Get-TomlValue -Path $pPath -Key 'base_url'
        $model = Get-TomlValue -Path $pPath -Key 'model'
        $key = Get-TomlValue -Path $pPath -Key 'experimental_bearer_token'
        if (Test-PlaceholderKey -Key $key) {
            $envKey = Get-TomlValue -Path $pPath -Key 'env_key'
            if (-not [string]::IsNullOrWhiteSpace($envKey)) {
                $key = [Environment]::GetEnvironmentVariable($envKey)
            }
        }
        Write-Output "==== profile：$name ===="
        if ([string]::IsNullOrWhiteSpace($baseUrl) -or (Test-PlaceholderKey -Key $key)) {
            Write-Output '  [跳过] 缺少有效 base_url 或 API Key'
            $failures++
            continue
        }
        $baseUrl = $baseUrl.TrimEnd('/')
        $headers = @{ Authorization = "Bearer $key"; Accept = 'application/json' }
        $sw = [System.Diagnostics.Stopwatch]::StartNew()
        try {
            $resp = Invoke-RestMethod -Uri "$baseUrl/models" -Headers $headers -TimeoutSec 20 -ErrorAction Stop
            $sw.Stop()
            $cnt = if ($null -ne $resp.data) { @($resp.data).Count } else { 0 }
            Write-Output ("  [OK] GET /models ({0}ms, {1} 个模型)" -f $sw.ElapsedMilliseconds, $cnt)
        } catch {
            $sw.Stop()
            Write-Output ("  [警告] GET /models ({0}ms) -> {1}" -f $sw.ElapsedMilliseconds, $_.Exception.Message)
        }

        $modelsToTest = @()
        if (-not [string]::IsNullOrWhiteSpace($model)) { $modelsToTest += $model }
        if ($allModels) {
            try {
                foreach ($m in (Get-ProfileModels -Name $name)) {
                    if ($modelsToTest -notcontains $m) { $modelsToTest += $m }
                }
            } catch { }
        }
        if ($modelsToTest.Count -eq 0) {
            Write-Output '  [警告] 未配置默认 model'
            $failures++
            continue
        }
        $isFirst = $true
        foreach ($m in $modelsToTest) {
            $body = @{ model = $m; input = 'Reply OK only.'; max_output_tokens = 16 } | ConvertTo-Json -Compress
            $sw = [System.Diagnostics.Stopwatch]::StartNew()
            try {
                $null = Invoke-RestMethod -Uri "$baseUrl/responses" -Method Post -Headers $headers -ContentType 'application/json' -Body $body -TimeoutSec 20 -ErrorAction Stop
                $sw.Stop()
                if ($isFirst) {
                    Write-Output ("  [OK] POST /responses 默认模型 {0} ({1}ms)" -f $m, $sw.ElapsedMilliseconds)
                } else {
                    Write-Output ("    [OK] {0,-26} ({1}ms)" -f $m, $sw.ElapsedMilliseconds)
                }
            } catch {
                $sw.Stop()
                if ($isFirst) {
                    Write-Output ("  [FAIL] POST /responses 默认模型 {0} ({1}ms): {2}" -f $m, $sw.ElapsedMilliseconds, $_.Exception.Message)
                    $failures++
                } else {
                    Write-Output ("    [FAIL] {0,-26} ({1}ms): {2}" -f $m, $sw.ElapsedMilliseconds, $_.Exception.Message)
                }
            }
            $isFirst = $false
        }
    }
    if ($failures -gt 0) { $global:SwitcherExitCode = 1 }
}

function Remove-Session {
    param([string]$SessionId)

    if ([string]::IsNullOrWhiteSpace($SessionId)) {
        throw '请指定要删除的会话 ID，例如：codex-switcher sessions remove <会话ID>'
    }
    $target = Get-SessionFile -SessionId $SessionId
    if ($null -eq $target) {
        throw "未找到会话：$SessionId"
    }

    $topic = Get-SessionTopic -SessionPath $target
    if ([string]::IsNullOrWhiteSpace($topic)) {
        $topic = '（无主题）'
    }
    Write-Output "会话 $SessionId"
    Write-Output "主题：$topic"
    $answer = Read-Host '确定删除该会话文件？[y/N] '
    if ($answer -notmatch '^(y|yes)$') {
        Write-Output '已取消。'
        return
    }
    Remove-Item -LiteralPath $target -Force
    if (Test-Path -LiteralPath "$target.name" -PathType Leaf) {
        Remove-Item -LiteralPath "$target.name" -Force
    }
    Write-Output "已删除会话：$SessionId"
}

function Rename-Session {
    param(
        [string]$SessionId,
        [string]$Topic
    )

    if ([string]::IsNullOrWhiteSpace($SessionId)) {
        throw '请指定会话 ID，例如：codex-switcher sessions rename <会话ID> 新主题'
    }
    $target = Get-SessionFile -SessionId $SessionId
    if ($null -eq $target) {
        throw "未找到会话：$SessionId"
    }
    if (-not [string]::IsNullOrWhiteSpace($Topic)) {
        $clean = ($Topic -replace '\s+', ' ').Trim()
        if ([string]::IsNullOrWhiteSpace($clean)) {
            throw '主题不能为空。'
        }
        [System.IO.File]::WriteAllText("$target.name", $clean + "`r`n", (New-Object System.Text.UTF8Encoding($false)))
        Write-Output "已将会话 $SessionId 重命名为：$clean"
    } else {
        if (Test-Path -LiteralPath "$target.name" -PathType Leaf) {
            Remove-Item -LiteralPath "$target.name" -Force
        }
        Write-Output "已清除会话 $SessionId 的自定义名称。"
    }
}

function Get-SessionCompletions {
    $rows = @()
    foreach ($root in (Get-SessionRoots)) {
        if (-not (Test-Path -LiteralPath $root.Path -PathType Container)) { continue }
        foreach ($p in Get-ChildItem -LiteralPath $root.Path -Recurse -Filter '*.jsonl' -File -ErrorAction SilentlyContinue) {
            $stem = [System.IO.Path]::GetFileNameWithoutExtension($p.Name)
            $m = [regex]::Match($stem, '[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}')
            $sid = if ($m.Success) { $m.Value } else { $stem.Substring($stem.LastIndexOf('-') + 1) }
            $topic = Get-SessionTopic -SessionPath $p.FullName
            if ($null -eq $topic) { $topic = '' }
            $desc = ("[$($root.Profile)] $topic" -replace "`t", ' ').Trim()
            $rows += [pscustomobject]@{ Sid = $sid; Topic = $desc }
        }
    }
    foreach ($r in ($rows | Sort-Object { $_.Sid })) {
        Write-Output ("{0}`t{1}" -f $r.Sid, $r.Topic)
    }
}

function Get-CompletionCandidates {
    param([string[]]$Words)

    if ($Words.Count -le 1) {
        Write-Output @('list', 'create', 'edit', 'delete', 'remove', 'rm', 'sync-models', 'sessions', 'model', 'doctor', 'stats', 'test', 'vscode', 'official', 'default', 'reset', 'restore', 'help', 'version', 'completion', '-h', '--help', '-V', '--version')
        Get-ProfileList -CodexHome (Get-CodexHome)
        return
    }
    $first = $Words[0].ToLowerInvariant()
    switch ($first) {
        'create' { return }
        'official' { return }
        'default' { return }
        'reset' { return }
        'restore' { return }
        'list' { if ($Words.Count -eq 2) { Write-Output '--json' }; return }
        'help' { return }
        'version' { return }
        '__complete' { return }
        'edit' { if ($Words.Count -eq 2) { Get-ProfileList -CodexHome (Get-CodexHome) }; return }
        'sync-models' {
            if ($Words.Count -eq 2) {
                Write-Output '--all'
                Get-ProfileList -CodexHome (Get-CodexHome)
            }
            return
        }
        'model' {
            if ($Words.Count -eq 2) {
                Get-ProfileList -CodexHome (Get-CodexHome)
            } elseif ($Words.Count -eq 3) {
                try { Get-ProfileModels -Name $Words[1] } catch { }
            }
            return
        }
        'doctor' {
            if ($Words.Count -eq 2) {
                Get-ProfileList -CodexHome (Get-CodexHome)
            }
            return
        }
        'test' {
            if ($Words.Count -eq 2) {
                Write-Output '--all-models'
                Get-ProfileList -CodexHome (Get-CodexHome)
            } elseif ($Words.Count -eq 3) {
                Write-Output '--all-models'
            }
            return
        }
        'vscode' {
            if ($Words.Count -eq 2) {
                Write-Output 'official'
                Get-ProfileList -CodexHome (Get-CodexHome)
            } elseif ($Words.Count -eq 3) {
                Write-Output '--isolated'
            }
            return
        }
        'delete' { Get-CompletionDeleteCandidates -Words $Words; return }
        'remove' { Get-CompletionDeleteCandidates -Words $Words; return }
        'rm' { Get-CompletionDeleteCandidates -Words $Words; return }
        'sessions' {
            if ($Words.Count -eq 2) {
                Write-Output @('remove', 'rm', 'rename', 'copy', 'move', '--profile')
            } elseif ($Words.Count -eq 3) {
                $sub = $Words[1].ToLowerInvariant()
                if ($sub -in @('remove', 'rm', 'rename', 'copy', 'move')) {
                    Get-SessionCompletions
                } elseif ($sub -in @('--profile', '-p')) {
                    Write-Output 'official'
                    Get-ProfileList -CodexHome (Get-CodexHome)
                }
            } elseif ($Words.Count -eq 4 -and $Words[1].ToLowerInvariant() -in @('copy', 'move')) {
                Write-Output 'official'
                Get-ProfileList -CodexHome (Get-CodexHome)
            }
            return
        }
        'completion' { if ($Words.Count -eq 2) { Write-Output @('bash', 'zsh', 'fish', 'powershell') }; return }
        default { return }
    }
}

function Get-CompletionDeleteCandidates {
    param([string[]]$Words)

    if ($Words.Count -eq 2) {
        Write-Output @('--yes', '--purge')
        Get-ProfileList -CodexHome (Get-CodexHome)
    } elseif ($Words.Count -in @(3, 4)) {
        Write-Output @('--yes', '--purge')
    }
}

function Print-CompletionScript {
    param([string]$Shell)

    $name = switch ($Shell) {
        'bash' { 'codex-switcher.bash' }
        'zsh' { '_codex-switcher.zsh' }
        'fish' { 'codex-switcher.fish' }
        'powershell' { 'codex-switcher-completion.ps1' }
    }
    $candidates = @(
        (Join-Path $script:SwitcherScriptDir '..\completions' $name),
        (Join-Path $script:SwitcherScriptDir '..\..\unix\completions' $name),
        (Join-Path $env:LOCALAPPDATA 'codex-switcher\completions' $name)
    )
    foreach ($cand in $candidates) {
        if (Test-Path -LiteralPath $cand -PathType Leaf) {
            Get-Content -LiteralPath $cand -Raw -Encoding UTF8
            return
        }
    }
    throw "找不到 $name；请从源码目录运行，或重新执行 install.ps1 安装补全文件。"
}

function Invoke-Doctor {
    param([string]$Only)

    $problems = 0
    Write-Output '== codex-switcher doctor =='
    try {
        $codexBin = Find-Codex
        Write-Output "[OK] Codex CLI：$codexBin"
    } catch {
        Write-Output '[警告] 未找到 Codex CLI；可设置 CODEX_SWITCHER_CODEX_BIN'
        $problems++
    }
    $codexHome = Get-CodexHome
    Write-Output "Codex 主目录：$codexHome"
    if (-not [string]::IsNullOrWhiteSpace($Only)) {
        Test-ValidName -Name $Only
        Test-ReservedName -Name $Only
        $profiles = @($Only)
    } else {
        $profiles = @(Get-ProfileList -CodexHome $codexHome)
    }
    if ($profiles.Count -eq 0) {
        Write-Output '[警告] 没有任何 profile；先运行 codex-switcher create <名称>'
        $problems++
    }
    foreach ($name in $profiles) {
        Write-Output "---- profile：$name ----"
        $profilePath = Join-Path $codexHome "$name.config.toml"
        if (-not (Test-Path -LiteralPath $profilePath -PathType Leaf)) {
            Write-Output "[警告] 配置文件不存在：$profilePath"
            $problems++
            continue
        }
        $baseUrl = Get-TomlValue -Path $profilePath -Key 'base_url'
        $key = Get-TomlValue -Path $profilePath -Key 'experimental_bearer_token'
        $catalog = Get-TomlValue -Path $profilePath -Key 'model_catalog_json'
        if ([string]::IsNullOrWhiteSpace($catalog)) {
            $catalog = "$name-models.json"
        }
        $catalogPath = Join-Path $codexHome $catalog
        if ([string]::IsNullOrWhiteSpace($baseUrl)) {
            Write-Output "[警告] 未配置 base_url；用 codex-switcher edit $name 填写中转站地址"
            $problems++
        } else {
            Write-Output "[OK] base_url：$baseUrl"
        }
        if ([string]::IsNullOrWhiteSpace($key) -or (Test-PlaceholderKey -Key $key)) {
            Write-Output "[警告] experimental_bearer_token 为空或仍是占位符；用 codex-switcher edit $name 填写 Key"
            $problems++
        } else {
            Write-Output '[OK] 已配置 API Key'
        }
        if (Test-Path -LiteralPath $catalogPath -PathType Leaf) {
            $models = @()
            try {
                $models = @(Get-ProfileModels -Name $name)
            } catch {
                $models = @()
            }
            if ($models.Count -gt 0) {
                Write-Output "[OK] 模型目录：$catalogPath（$($models.Count) 个模型）"
            } else {
                Write-Output "[警告] 模型目录为空或无法解析：$catalogPath；可执行 sync-models $name"
                $problems++
            }
        } else {
            Write-Output "[警告] 模型目录不存在：$catalogPath；可执行 sync-models $name"
            $problems++
        }
    }
    if ($problems -eq 0) {
        Write-Output '全部检查通过。'
        return 0
    }
    Write-Output "共发现 $problems 个问题。"
    return 1
}

function Clear-ProviderEnvironment {
    Remove-Item Env:ANTHROPIC_BASE_URL -ErrorAction SilentlyContinue
    Remove-Item Env:ANTHROPIC_AUTH_TOKEN -ErrorAction SilentlyContinue
    Remove-Item Env:OPENAI_BASE_URL -ErrorAction SilentlyContinue
    Remove-Item Env:OPENAI_API_KEY -ErrorAction SilentlyContinue
}

function Invoke-Official {
    param([string[]]$RemainingArgs)

    $codexHome = Get-CodexHome
    $codexBin = Find-Codex
    Clear-ProviderEnvironment
    Remove-Item Env:CODEX_SWITCHER_HOME -ErrorAction SilentlyContinue
    Remove-Item Env:CODEX_SWITCHER_CODEX_BIN -ErrorAction SilentlyContinue
    Remove-Item Env:CODEX_SWITCHER_VSCODE_BIN -ErrorAction SilentlyContinue
    Remove-Item Env:CODEX_SWITCHER_EDITOR -ErrorAction SilentlyContinue
    Remove-Item Env:ELECTRON_RUN_AS_NODE -ErrorAction SilentlyContinue
    $env:CODEX_HOME = $codexHome
    Write-Output '已清理第三方 Provider 环境，正在使用官方 OpenAI Codex。'
    & $codexBin -c 'model_provider="openai"' @RemainingArgs
    $global:SwitcherExitCode = $LASTEXITCODE
}

function Invoke-VsCode {
    param([string[]]$CommandArgs)

    if ($CommandArgs.Count -lt 2) {
        throw '请指定供应商，例如：codex-switcher vscode provider-a'
    }

    $codexHome = Get-CodexHome
    $name = $CommandArgs[1]
    Test-ValidName -Name $name
    $builtIn = $name -in @('official', 'default', 'reset', 'restore')

    if ($builtIn) {
        Clear-ProviderEnvironment
        $vscodeHome = $codexHome
    } else {
        Test-ReservedName -Name $name
        $vscodeHome = Initialize-ProfileHome -CodexHome $codexHome -Name $name
    }

    $vscodeBin = Find-VsCode
    if ($CommandArgs.Count -gt 2) {
        $remaining = @($CommandArgs[2..($CommandArgs.Count - 1)])
    } else {
        $remaining = @()
    }
    $isolated = $false
    if ($remaining.Count -gt 0 -and $remaining[0] -eq '--isolated') {
        $isolated = $true
        if ($remaining.Count -gt 1) {
            $remaining = @($remaining[1..($remaining.Count - 1)])
        } else {
            $remaining = @()
        }
    }

    Write-Output "正在启动 VS Code Codex，供应商：$name"
    Write-Output "CODEX_HOME=$vscodeHome"
    Remove-Item Env:ELECTRON_RUN_AS_NODE -ErrorAction SilentlyContinue
    $env:CODEX_HOME = $vscodeHome
    if ($isolated) {
        $dataHome = Join-Path $codexHome "codex-switcher-vscode-data\$name"
        New-Item -ItemType Directory -Force -Path $dataHome | Out-Null
        Write-Output "使用独立 VS Code 用户数据目录：$dataHome"
        & $vscodeBin --new-window --user-data-dir $dataHome @remaining
    } else {
        & $vscodeBin --new-window @remaining
    }
    $global:SwitcherExitCode = $LASTEXITCODE
}

function Start-Profile {
    param(
        [string]$Name,
        [string[]]$RemainingArgs
    )

    $codexHome = Get-CodexHome
    $codexBin = Find-Codex
    $target = Join-Path $codexHome "$Name.config.toml"
    if (-not (Test-Path -LiteralPath $target -PathType Leaf)) {
        throw "不存在 profile：$Name"
    }

    $sharedMode = ($env:CODEX_SWITCHER_SHARED_HOME -eq '1')
    if ($RemainingArgs.Count -gt 0 -and $RemainingArgs[0] -eq '--shared') {
        $sharedMode = $true
        if ($RemainingArgs.Count -gt 1) {
            $RemainingArgs = @($RemainingArgs[1..($RemainingArgs.Count - 1)])
        } else {
            $RemainingArgs = @()
        }
    }

    if ($env:CODEX_SWITCHER_NO_AUTO_SYNC -ne '1') {
        $catalogPath = Join-Path $codexHome "$Name-models.json"
        if (-not (Test-Path -LiteralPath $catalogPath -PathType Leaf)) {
            try {
                Sync-Models -Name $Name
                Write-Output "已自动生成模型目录：$catalogPath"
            } catch {
                Write-Output "警告：模型同步失败，/model 可能不可用；可执行 codex-switcher sync-models $Name 重试。$($_.Exception.Message)"
            }
        }
    }

    Clear-ProviderEnvironment
    Remove-Item Env:ELECTRON_RUN_AS_NODE -ErrorAction SilentlyContinue
    if ($sharedMode) {
        $env:CODEX_HOME = $codexHome
        & $codexBin --profile $Name @RemainingArgs
    } else {
        $profileHome = Initialize-ProfileHome -CodexHome $codexHome -Name $Name
        $env:CODEX_HOME = $profileHome
        & $codexBin @RemainingArgs
    }
    $global:SwitcherExitCode = $LASTEXITCODE
}

function Invoke-InteractiveSelect {
    $codexHome = Get-CodexHome
    $profiles = @(Get-ProfileList -CodexHome $codexHome)
    if ($profiles.Count -eq 0) {
        throw '还没有 profile。先运行：codex-switcher create <名称>'
    }
    Write-Output '选择 Codex profile：'
    for ($i = 0; $i -lt $profiles.Count; $i++) {
        Write-Output ("  {0}) {1}" -f ($i + 1), $profiles[$i])
    }
    $choiceText = Read-Host '编号：'
    $choice = 0
    if (-not [int]::TryParse($choiceText, [ref]$choice) -or $choice -lt 1 -or $choice -gt $profiles.Count) {
        throw '无效选择。'
    }
    Start-Profile -Name $profiles[$choice - 1] -RemainingArgs @()
}

function Show-Usage {
    Write-Output @'
用法：
  codex-switcher                                   交互选择 profile 并启动 Codex
  codex-switcher official                          使用默认/官方配置启动 Codex
  codex-switcher <名称> [--shared] [Codex参数...]   在独立会话空间启动指定 profile
  codex-switcher vscode <名称> [--isolated]        带指定供应商独立环境启动 VS Code Codex
  codex-switcher list [--json]                     列出已有 profile（--json 输出机器可读格式）
  codex-switcher sessions [--profile <名称>]       列出全部（或指定 profile 的）会话
  codex-switcher sessions copy <ID> <目标profile>  复制会话到另一个 profile（保留原会话）
  codex-switcher sessions move <ID> <目标profile>  移动会话到另一个 profile
  codex-switcher sessions remove <ID>              删除指定会话（rm 亦可，删除前确认）
  codex-switcher sessions rename <ID> [主题]       重命名会话（主题留空则清除自定义名）
  codex-switcher stats                             统计全部会话（按 Profile 与 Provider 分组）
  codex-switcher test [名称] [--all-models]        实测中转站 /models 与 /responses 连通性
  codex-switcher create <名称>                     创建新的 profile（干净模板，不会复制主配置）
  codex-switcher edit <名称>                       用编辑器打开对应 TOML，退出后自动同步模型
  codex-switcher sync-models <名称|--all>          查询 <base_url>/models 并同步模型目录
  codex-switcher model <名称> [模型名]             查看/切换 profile 的默认模型
  codex-switcher doctor [名称]                     诊断 Codex 与 profile 环境
  codex-switcher delete <名称> [--yes] [--purge]   删除 profile（--purge 同时清理独立会话目录）
  codex-switcher completion <shell>                输出 bash/zsh/fish/powershell 补全脚本

会话隔离说明：
  每个第三方 profile 默认使用独立 CODEX_HOME（%USERPROFILE%\.codex\profiles\<名称>），
  CLI 与 VS Code 共用同一 profile 会话，避免不同供应商的会话混在左侧栏。
  如需临时回到共享目录，启动时加 --shared 或设置 CODEX_SWITCHER_SHARED_HOME=1。
  跨供应商续聊可用：codex-switcher sessions copy <会话ID> <目标profile>
'@
}

function Invoke-CodexSwitcher {
    param([string[]]$CommandArgs)

    $global:SwitcherExitCode = 0
    try {
        if ($CommandArgs.Count -eq 0) {
            Invoke-InteractiveSelect
            return
        }

        $command = $CommandArgs[0]
        switch ($command.ToLowerInvariant()) {
            '-h' { Show-Usage; return }
            '--help' { Show-Usage; return }
            'help' { Show-Usage; return }
            '-v' { Write-Output 'codex-switcher 3.5.0-windows'; return }
            '--version' { Write-Output 'codex-switcher 3.5.0-windows'; return }
            'version' { Write-Output 'codex-switcher 3.5.0-windows'; return }
            'list' {
                if ($CommandArgs.Count -gt 1 -and $CommandArgs[1] -eq '--json') {
                    Get-ProfileListJson
                    return
                }
                if ($CommandArgs.Count -gt 1) {
                    throw 'list 命令只支持 --json 参数。'
                }
                Get-ProfileList -CodexHome (Get-CodexHome)
                return
            }
            'model' {
                if ($CommandArgs.Count -lt 2) {
                    throw '请指定 profile，例如：codex-switcher model provider-a'
                }
                $name = $CommandArgs[1]
                Test-ValidName -Name $name
                Test-ReservedName -Name $name
                $profilePath = Join-Path (Get-CodexHome) "$name.config.toml"
                if (-not (Test-Path -LiteralPath $profilePath -PathType Leaf)) {
                    throw "不存在 profile：$name"
                }
                if ($CommandArgs.Count -ge 3) {
                    $newModel = $CommandArgs[2]
                    Test-ValidName -Name $newModel
                    $catalogModels = @()
                    try { $catalogModels = @(Get-ProfileModels -Name $name) } catch { }
                    if ($catalogModels -notcontains $newModel) {
                        Write-Output "警告：$newModel 不在 $name 的模型目录中；可执行 codex-switcher sync-models $name 刷新。"
                    }
                    Set-ProfileModel -Name $name -NewModel $newModel
                    Write-Output "已将 $name 的 model 切换为：$newModel"
                    return
                }
                $current = Get-TomlValue -Path $profilePath -Key 'model'
                if ([string]::IsNullOrWhiteSpace($current)) {
                    Write-Output '当前 model：（未设置）'
                } else {
                    Write-Output "当前 model：$current"
                }
                $models = @(Get-ProfileModels -Name $name)
                if ($models.Count -eq 0) {
                    throw "模型目录为空：$name-models.json"
                }
                $i = 1
                foreach ($m in $models) {
                    Write-Output "  $i) $m"
                    $i++
                }
                $choice = Read-Host '选择编号切换（回车取消）'
                if ([string]::IsNullOrWhiteSpace($choice)) {
                    Write-Output '已取消。'
                    return
                }
                if ($choice -notmatch '^\d+$' -or [int]$choice -lt 1 -or [int]$choice -gt $models.Count) {
                    throw '无效选择。'
                }
                $newModel = $models[[int]$choice - 1]
                Set-ProfileModel -Name $name -NewModel $newModel
                Write-Output "已将 $name 的 model 切换为：$newModel"
                return
            }
            'stats' {
                Invoke-Stats
                return
            }
            'test' {
                $tArgs = if ($CommandArgs.Count -gt 1) { @($CommandArgs[1..($CommandArgs.Count - 1)]) } else { @() }
                Invoke-TestProfiles -TestArgs $tArgs
                return
            }
            'doctor' {
                $only = if ($CommandArgs.Count -gt 1) { $CommandArgs[1] } else { '' }
                $global:SwitcherExitCode = Invoke-Doctor -Only $only
                return
            }
            '__complete' {
                $words = if ($CommandArgs.Count -gt 1) { @($CommandArgs[1..($CommandArgs.Count - 1)]) } else { @() }
                Get-CompletionCandidates -Words $words
                return
            }
            'completion' {
                if ($CommandArgs.Count -lt 2) {
                    throw '请指定 shell：bash、zsh、fish 或 powershell。'
                }
                $shell = $CommandArgs[1].ToLowerInvariant()
                if ($shell -notin @('bash', 'zsh', 'fish', 'powershell')) {
                    throw '请指定 shell：bash、zsh、fish 或 powershell。'
                }
                Print-CompletionScript -Shell $shell
                return
            }
            'sessions' {
                if ($CommandArgs.Count -gt 1) {
                    $sub = $CommandArgs[1].ToLowerInvariant()
                    if ($sub -eq 'remove' -or $sub -eq 'rm') {
                        if ($CommandArgs.Count -lt 3) {
                            throw '请指定要删除的会话 ID，例如：codex-switcher sessions remove <会话ID>'
                        }
                        Remove-Session -SessionId $CommandArgs[2]
                        return
                    }
                    if ($sub -eq 'rename') {
                        if ($CommandArgs.Count -lt 3) {
                            throw '请指定会话 ID，例如：codex-switcher sessions rename <会话ID> 新主题'
                        }
                        $topic = if ($CommandArgs.Count -gt 3) { $CommandArgs[3] } else { '' }
                        Rename-Session -SessionId $CommandArgs[2] -Topic $topic
                        return
                    }
                    if ($sub -eq 'copy' -or $sub -eq 'move') {
                        if ($CommandArgs.Count -lt 4) {
                            throw "用法：codex-switcher sessions $sub <会话ID> <目标profile>"
                        }
                        Transfer-Session -Mode $sub -SessionId $CommandArgs[2] -TargetProfile $CommandArgs[3]
                        return
                    }
                    if ($sub -eq '--profile' -or $sub -eq '-p') {
                        if ($CommandArgs.Count -lt 3) {
                            throw '请指定 profile 名称，例如：codex-switcher sessions --profile deepseek'
                        }
                        Invoke-Sessions -ProfileFilter $CommandArgs[2]
                        return
                    }
                    throw "sessions 不支持参数 '$($CommandArgs[1])'。用法：codex-switcher sessions [--profile <名称>|copy|move|remove|rename ...]"
                }
                Invoke-Sessions
                return
            }
            'create' {
                if ($CommandArgs.Count -lt 2) {
                    throw '请指定 profile 名称，例如：codex-switcher create provider-a'
                }
                $name = $CommandArgs[1]
                Test-ValidName -Name $name
                Test-ReservedName -Name $name
                New-ProfileTemplate -Name $name -CodexHome (Get-CodexHome)
                Write-Output "已创建干净模板：$(Join-Path (Get-CodexHome) "$name.config.toml")"
                Write-Output "下一步：codex-switcher edit $name  填写 base_url 与 Key；退出编辑后会自动同步模型目录。"
                return
            }
            'sync-models' {
                if ($CommandArgs.Count -lt 2) {
                    throw '请指定 profile 名称或 --all，例如：codex-switcher sync-models provider-a'
                }
                $name = $CommandArgs[1]
                if ($name -eq '--all' -or $name -eq '-a') {
                    Sync-AllModels
                    return
                }
                Test-ValidName -Name $name
                Sync-Models -Name $name
                return
            }
            'edit' {
                if ($CommandArgs.Count -lt 2) {
                    throw '请指定 profile 名称，例如：codex-switcher edit provider-a'
                }
                $name = $CommandArgs[1]
                Test-ValidName -Name $name
                Edit-Profile -Name $name
                return
            }
            'delete' {
                $name = ''
                $yes = $false
                $purge = $false
                for ($idx = 1; $idx -lt $CommandArgs.Count; $idx++) {
                    $arg = $CommandArgs[$idx]
                    if ($arg -eq '--yes' -or $arg -eq '-y') { $yes = $true }
                    elseif ($arg -eq '--purge') { $purge = $true }
                    elseif ($arg.StartsWith('-')) { throw "delete 不支持参数：$arg" }
                    elseif ([string]::IsNullOrWhiteSpace($name)) { $name = $arg }
                    else { throw 'delete 只能指定一个 profile 名称。' }
                }
                if ([string]::IsNullOrWhiteSpace($name)) {
                    throw '请指定要删除的 profile，例如：codex-switcher delete provider-a'
                }
                Test-ValidName -Name $name
                Remove-Profile -Name $name -Yes:$yes -Purge:$purge
                return
            }
            'official' {
                if ($CommandArgs.Count -gt 1) {
                    Invoke-Official -RemainingArgs @($CommandArgs[1..($CommandArgs.Count - 1)])
                } else {
                    Invoke-Official -RemainingArgs @()
                }
                return
            }
            'default' {
                if ($CommandArgs.Count -gt 1) {
                    Invoke-Official -RemainingArgs @($CommandArgs[1..($CommandArgs.Count - 1)])
                } else {
                    Invoke-Official -RemainingArgs @()
                }
                return
            }
            'reset' {
                if ($CommandArgs.Count -gt 1) {
                    Invoke-Official -RemainingArgs @($CommandArgs[1..($CommandArgs.Count - 1)])
                } else {
                    Invoke-Official -RemainingArgs @()
                }
                return
            }
            'restore' {
                if ($CommandArgs.Count -gt 1) {
                    Invoke-Official -RemainingArgs @($CommandArgs[1..($CommandArgs.Count - 1)])
                } else {
                    Invoke-Official -RemainingArgs @()
                }
                return
            }
            'vscode' {
                Invoke-VsCode -CommandArgs $CommandArgs
                return
            }
            default {
                if ($command.StartsWith('-')) {
                    throw '请先指定 profile 名称；使用 codex-switcher --help 查看用法。'
                }
                $name = $command
                Test-ValidName -Name $name
                Test-ReservedName -Name $name
                if ($CommandArgs.Count -gt 1) {
                    Start-Profile -Name $name -RemainingArgs @($CommandArgs[1..($CommandArgs.Count - 1)])
                } else {
                    Start-Profile -Name $name -RemainingArgs @()
                }
                return
            }
        }
    } catch {
        Write-Output "错误：$($_.Exception.Message)"
        $global:SwitcherExitCode = 1
    }
}

if ($MyInvocation.InvocationName -ne '.') {
    Invoke-CodexSwitcher -CommandArgs $args
    exit $global:SwitcherExitCode
}
