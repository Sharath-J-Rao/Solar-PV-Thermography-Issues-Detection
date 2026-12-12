param(
    [Parameter(Mandatory = $true)][string]$StateDir,
    [Parameter(Mandatory = $true)][string]$VersionStateFile,
    [Parameter(Mandatory = $true)][string]$LegacyStateFile,
    [Parameter(Mandatory = $true)][string]$DefaultPath,
    [Parameter(Mandatory = $false)][string]$AdjacentPath,
    [Parameter(Mandatory = $true)][string]$OutputFile
)

$ErrorActionPreference = 'Stop'

function ConvertTo-AbsoluteWindowsPath([string]$Value) {
    if ([string]::IsNullOrWhiteSpace($Value)) { return $null }
    $candidate = $Value.Trim().Trim('"').Trim()
    if ([string]::IsNullOrWhiteSpace($candidate)) { return $null }

    # Accept only drive-qualified paths (D:\...) or complete UNC paths (\\server\share\...).
    # This deliberately rejects relative CMD output such as "ECHO is off".
    if ($candidate -notmatch '^(?:[A-Za-z]:\\|\\\\[^\\]+\\[^\\]+(?:\\|$))') { return $null }

    try { return [System.IO.Path]::GetFullPath($candidate) }
    catch { return $null }
}

$logPath = Join-Path $StateDir 'path_resolution.log'
$selectedPath = $null
$selectedFrom = 'user-configured fallback'

$candidates = @(
    @{ File = (Join-Path $StateDir 'last_installation_path.txt'); Name = 'Global Settings shared path' },
    @{ File = $VersionStateFile; Name = 'current version path' },
    @{ File = $LegacyStateFile; Name = 'legacy shared path' }
)

foreach ($candidate in $candidates) {
    if (-not (Test-Path -LiteralPath $candidate.File -PathType Leaf)) { continue }
    try {
        $raw = [System.IO.File]::ReadAllText($candidate.File, [System.Text.Encoding]::UTF8)
        $resolved = ConvertTo-AbsoluteWindowsPath $raw
        if ($resolved -and (Test-Path -LiteralPath $resolved -PathType Container)) {
            $item = Get-Item -LiteralPath $resolved -Force -ErrorAction Stop
            if (($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) {
                Add-Content -LiteralPath $logPath -Encoding UTF8 -Value ("{0:u} Rejected linked saved folder in {1}: {2}" -f (Get-Date), $candidate.Name, $resolved)
                continue
            }
            $selectedPath = $resolved
            $selectedFrom = $candidate.Name
            break
        }
        Add-Content -LiteralPath $logPath -Encoding UTF8 -Value ("{0:u} Rejected invalid or missing saved folder in {1}: [{2}]" -f (Get-Date), $candidate.Name, $raw.Trim())
    }
    catch {
        Add-Content -LiteralPath $logPath -Encoding UTF8 -Value ("{0:u} Could not read {1}: {2}" -f (Get-Date), $candidate.Name, $_.Exception.Message)
    }
}

if (-not $selectedPath) {
    $preferred = ConvertTo-AbsoluteWindowsPath $DefaultPath
    if ($preferred -and (Test-Path -LiteralPath $preferred -PathType Container)) {
        $preferredItem = Get-Item -LiteralPath $preferred -Force -ErrorAction Stop
        if (($preferredItem.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -eq 0) {
            $selectedPath = $preferred
            $selectedFrom = 'preferred application folder'
        }
    }
    if (-not $selectedPath) {
        $selectedPath = ConvertTo-AbsoluteWindowsPath $AdjacentPath
        if (-not $selectedPath) { throw 'The preferred folder is unavailable and the ZIP-adjacent fallback is not an absolute Windows path.' }
        if (Test-Path -LiteralPath $selectedPath) {
            if (-not (Test-Path -LiteralPath $selectedPath -PathType Container)) { throw "ZIP-adjacent fallback exists but is not a folder: $selectedPath" }
            $fallbackItem = Get-Item -LiteralPath $selectedPath -Force -ErrorAction Stop
            if (($fallbackItem.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) { throw "ZIP-adjacent fallback cannot be a link or junction: $selectedPath" }
        }
        $selectedFrom = 'ZIP-adjacent fallback'
    }
}

# Write UTF-8 without a BOM so CMD SET /P reads the path exactly, including spaces and parentheses.
$outputParent = Split-Path -Parent $OutputFile
if ($outputParent -and -not (Test-Path -LiteralPath $outputParent -PathType Container)) {
    New-Item -ItemType Directory -Path $outputParent -Force | Out-Null
}
[System.IO.File]::WriteAllText($OutputFile, $selectedPath + [Environment]::NewLine, [System.Text.UTF8Encoding]::new($false))
Add-Content -LiteralPath $logPath -Encoding UTF8 -Value ("{0:u} Selected application folder from {1}: {2}" -f (Get-Date), $selectedFrom, $selectedPath)
