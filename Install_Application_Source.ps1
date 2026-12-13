param(
    [Parameter(Mandatory = $true)][string]$SourceRoot,
    [Parameter(Mandatory = $true)][string]$AppHome,
    [Parameter(Mandatory = $true)][string]$AppVersion,
    [Parameter(Mandatory = $true)][string]$OutputFile
)
$ErrorActionPreference = 'Stop'
function Get-CanonicalPath([string]$Path) {
    if ([string]::IsNullOrWhiteSpace($Path)) { throw 'A required path is blank.' }
    return [System.IO.Path]::GetFullPath($Path.Trim().Trim('"'))
}
function Assert-RealDirectory([string]$Path, [string]$Label) {
    $item = Get-Item -LiteralPath $Path -Force -ErrorAction Stop
    if (-not $item.PSIsContainer) { throw "$Label is not a directory: $Path" }
    if (($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) {
        throw "$Label must not be a link, junction or reparse point: $Path"
    }
}
function Copy-SourceTree([string]$From, [string]$To) {
    New-Item -ItemType Directory -Path $To -Force | Out-Null
    foreach ($item in Get-ChildItem -LiteralPath $From -Force) {
        $name = $item.Name
        if ($item.PSIsContainer -and $excludedDirectories -contains $name.ToLowerInvariant()) { continue }
        if (-not $item.PSIsContainer -and ($name -match '\.(pyc|pyo|log|tmp)$')) { continue }
        if (($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) {
            throw "Refusing to copy a linked/reparse source entry: $($item.FullName)"
        }
        $target = Join-Path $To $name
        if ($item.PSIsContainer) { Copy-SourceTree -From $item.FullName -To $target }
        else { Copy-Item -LiteralPath $item.FullName -Destination $target -Force }
    }
}
$source = Get-CanonicalPath $SourceRoot
$appHomePath = Get-CanonicalPath $AppHome
if (-not (Test-Path -LiteralPath $source -PathType Container)) { throw "Source root does not exist: $source" }
if (-not (Test-Path -LiteralPath $appHomePath -PathType Container)) { throw "Permanent application folder does not exist: $appHomePath" }
Assert-RealDirectory $source 'ZIP source folder'
Assert-RealDirectory $appHomePath 'Permanent application folder'
if ($AppVersion -notmatch '^[0-9]+(?:\.[0-9]+){3,4} { throw "Invalid application version: $AppVersion" }
$appParent = Join-Path $appHomePath 'app'
if (-not (Test-Path -LiteralPath $appParent)) { New-Item -ItemType Directory -Path $appParent -Force | Out-Null }
Assert-RealDirectory $appParent 'Permanent application source parent'
$destination = Join-Path $appParent $AppVersion
if (Test-Path -LiteralPath $destination) {
    Assert-RealDirectory $destination 'Existing versioned application source'
}
$marker = Join-Path $destination 'SOURCE_INSTALL_VERSION.txt'
if ((Test-Path -LiteralPath $marker -PathType Leaf) -and
    ((Get-Item -LiteralPath $marker -Force).Attributes -band [System.IO.FileAttributes]::ReparsePoint) -eq 0 -and
    ([System.IO.File]::ReadAllText($marker).Trim() -eq $AppVersion) -and
    (Test-Path -LiteralPath (Join-Path $destination 'pyproject.toml') -PathType Leaf) -and
    (Test-Path -LiteralPath (Join-Path $destination 'run_api.py') -PathType Leaf)) {
    $resolved = $destination
} else {
    $token = [Guid]::NewGuid().ToString('N')
    $staging = Join-Path $appParent (".stage-" + $AppVersion + "-" + $token)
    $backup = Join-Path $appParent (".old-" + $AppVersion + "-" + $token)
    $excludedDirectories = @(
        '.git', '.venv', 'venv', '__pycache__', '.pytest_cache', '.mypy_cache',
        '.ruff_cache', 'node_modules', 'app', 'data', 'datasets', 'models', 'runs',
        'logs', 'cache', 'temp', 'tmp', 'output', 'outputs', 'test-results'
    )
    try {
        Copy-SourceTree -From $source -To $staging
        foreach ($required in @('pyproject.toml', 'run_api.py', 'deployment_preflight.py', 'thermoai')) {
            if (-not (Test-Path -LiteralPath (Join-Path $staging $required))) {
                throw "The staged application source is incomplete; missing $required."
            }
        }
        [System.IO.File]::WriteAllText((Join-Path $staging 'SOURCE_INSTALL_VERSION.txt'),
            $AppVersion + [Environment]::NewLine, [System.Text.UTF8Encoding]::new($false))
        if (Test-Path -LiteralPath $destination) {
            Assert-RealDirectory $destination 'Existing versioned application source'
            Move-Item -LiteralPath $destination -Destination $backup
        }
        try { Move-Item -LiteralPath $staging -Destination $destination }
        catch {
            if (Test-Path -LiteralPath $backup) { Move-Item -LiteralPath $backup -Destination $destination }
            throw
        }
        if (Test-Path -LiteralPath $backup) { Remove-Item -LiteralPath $backup -Recurse -Force }
        $resolved = $destination
    } catch {
        if (Test-Path -LiteralPath $staging) { Remove-Item -LiteralPath $staging -Recurse -Force -ErrorAction SilentlyContinue }
        throw
    }
}
$outputParent = Split-Path -Parent $OutputFile
if ($outputParent -and -not (Test-Path -LiteralPath $outputParent -PathType Container)) {
    New-Item -ItemType Directory -Path $outputParent -Force | Out-Null
}
[System.IO.File]::WriteAllText($OutputFile, $resolved + [Environment]::NewLine, [System.Text.UTF8Encoding]::new($false))
Write-Host "Permanent application source: $resolved"
) { throw "Invalid application version: $AppVersion" }
$appParent = Join-Path $appHomePath 'app'
if (-not (Test-Path -LiteralPath $appParent)) { New-Item -ItemType Directory -Path $appParent -Force | Out-Null }
Assert-RealDirectory $appParent 'Permanent application source parent'
$destination = Join-Path $appParent $AppVersion
if (Test-Path -LiteralPath $destination) {
    Assert-RealDirectory $destination 'Existing versioned application source'
}
$marker = Join-Path $destination 'SOURCE_INSTALL_VERSION.txt'
if ((Test-Path -LiteralPath $marker -PathType Leaf) -and
    ((Get-Item -LiteralPath $marker -Force).Attributes -band [System.IO.FileAttributes]::ReparsePoint) -eq 0 -and
    ([System.IO.File]::ReadAllText($marker).Trim() -eq $AppVersion) -and
    (Test-Path -LiteralPath (Join-Path $destination 'pyproject.toml') -PathType Leaf) -and
    (Test-Path -LiteralPath (Join-Path $destination 'run_api.py') -PathType Leaf)) {
    $resolved = $destination
} else {
    $token = [Guid]::NewGuid().ToString('N')
    $staging = Join-Path $appParent (".stage-" + $AppVersion + "-" + $token)
    $backup = Join-Path $appParent (".old-" + $AppVersion + "-" + $token)
    $excludedDirectories = @(
        '.git', '.venv', 'venv', '__pycache__', '.pytest_cache', '.mypy_cache',
        '.ruff_cache', 'node_modules', 'app', 'data', 'datasets', 'models', 'runs',
        'logs', 'cache', 'temp', 'tmp', 'output', 'outputs', 'test-results'
    )
    try {
        Copy-SourceTree -From $source -To $staging
        foreach ($required in @('pyproject.toml', 'run_api.py', 'deployment_preflight.py', 'thermoai')) {
            if (-not (Test-Path -LiteralPath (Join-Path $staging $required))) {
                throw "The staged application source is incomplete; missing $required."
            }
        }
        [System.IO.File]::WriteAllText((Join-Path $staging 'SOURCE_INSTALL_VERSION.txt'),
            $AppVersion + [Environment]::NewLine, [System.Text.UTF8Encoding]::new($false))
        if (Test-Path -LiteralPath $destination) {
            Assert-RealDirectory $destination 'Existing versioned application source'
            Move-Item -LiteralPath $destination -Destination $backup
        }
        try { Move-Item -LiteralPath $staging -Destination $destination }
        catch {
            if (Test-Path -LiteralPath $backup) { Move-Item -LiteralPath $backup -Destination $destination }
            throw
        }
        if (Test-Path -LiteralPath $backup) { Remove-Item -LiteralPath $backup -Recurse -Force }
        $resolved = $destination
    } catch {
        if (Test-Path -LiteralPath $staging) { Remove-Item -LiteralPath $staging -Recurse -Force -ErrorAction SilentlyContinue }
        throw
    }
}
$outputParent = Split-Path -Parent $OutputFile
if ($outputParent -and -not (Test-Path -LiteralPath $outputParent -PathType Container)) {
    New-Item -ItemType Directory -Path $outputParent -Force | Out-Null
}
[System.IO.File]::WriteAllText($OutputFile, $resolved + [Environment]::NewLine, [System.Text.UTF8Encoding]::new($false))
Write-Host "Permanent application source: $resolved"
