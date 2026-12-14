param(
    [Parameter(Mandatory = $true)][string]$SourceRoot,
    [Parameter(Mandatory = $true)][string]$AppHome,
    [Parameter(Mandatory = $true)][string]$AppVersion,
    [Parameter(Mandatory = $true)][string]$OutputFile
)
$ErrorActionPreference = 'Stop'
function Test-SafeSourceEntry([string]$Path) {
    $item = Get-Item -LiteralPath $Path -Force -ErrorAction Stop
    if (($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -eq 0) { return $true }
        # FILE_ATTRIBUTE_REPARSE_POINT is also used by OneDrive cloud placeholders.
        # Inspect the tag and reject only path-redirection tags (symlink/junction).
        if (-not ('SolarPVReparseTagReader' -as [type])) {
            Add-Type -TypeDefinition @"
using System;
using System.ComponentModel;
using System.Runtime.InteropServices;
using Microsoft.Win32.SafeHandles;
public static class SolarPVReparseTagReader {
    [StructLayout(LayoutKind.Sequential)]
    private struct FILE_ATTRIBUTE_TAG_INFO { public uint FileAttributes; public uint ReparseTag; }
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern SafeFileHandle CreateFileW(string name, uint access, uint share, IntPtr security,
        uint creation, uint flags, IntPtr template);
    [DllImport("kernel32.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool GetFileInformationByHandleEx(SafeFileHandle handle, int infoClass,
        out FILE_ATTRIBUTE_TAG_INFO info, uint size);
    public static uint GetTag(string path) {
        const uint OPEN_EXISTING = 3, FILE_FLAG_BACKUP_SEMANTICS = 0x02000000,
                   FILE_FLAG_OPEN_REPARSE_POINT = 0x00200000;
        using (SafeFileHandle handle = CreateFileW(path, 0, 7, IntPtr.Zero, OPEN_EXISTING,
                FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT, IntPtr.Zero)) {
            if (handle.IsInvalid) throw new Win32Exception(Marshal.GetLastWin32Error());
            FILE_ATTRIBUTE_TAG_INFO info;
            if (!GetFileInformationByHandleEx(handle, 9, out info, (uint)Marshal.SizeOf(typeof(FILE_ATTRIBUTE_TAG_INFO))))
                throw new Win32Exception(Marshal.GetLastWin32Error());
            return info.ReparseTag;
        }
    }
}
"@ -ErrorAction Stop
        }
        $tag = [SolarPVReparseTagReader]::GetTag($Path)
    # Allow only documented Cloud Files tags (CLOUD and CLOUD_1 through CLOUD_F).
    return (($tag -band [uint32]4294905855) -eq [uint32]2415919130)
}
function Get-CanonicalPath([string]$Path) {
    if ([string]::IsNullOrWhiteSpace($Path)) { throw 'A required path is blank.' }
    return [System.IO.Path]::GetFullPath($Path.Trim().Trim('"'))
}
function Assert-RealDirectory([string]$Path, [string]$Label) {
    $item = Get-Item -LiteralPath $Path -Force -ErrorAction Stop
    if (-not $item.PSIsContainer) { throw "$Label is not a directory: $Path" }
    if (-not (Test-SafeSourceEntry $item.FullName)) {
        throw "$Label must not be a link, junction or reparse point: $Path"
    }
}
function Copy-SourceTree([string]$From, [string]$To) {
    New-Item -ItemType Directory -Path $To -Force | Out-Null
    foreach ($item in Get-ChildItem -LiteralPath $From -Force) {
        $name = $item.Name
        if ($item.PSIsContainer -and $excludedDirectories -contains $name.ToLowerInvariant()) { continue }
        if (-not $item.PSIsContainer -and ($name -match '\.(pyc|pyo|log|tmp)$')) { continue }
        if (-not (Test-SafeSourceEntry $item.FullName)) {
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
if ($AppVersion -notmatch '^[0-9]+(?:\.[0-9]+){3,4}$') { throw "Invalid application version: $AppVersion" }
$appParent = Join-Path $appHomePath 'app'
if (-not (Test-Path -LiteralPath $appParent)) { New-Item -ItemType Directory -Path $appParent -Force | Out-Null }
Assert-RealDirectory $appParent 'Permanent application source parent'
$destination = Join-Path $appParent $AppVersion
if (Test-Path -LiteralPath $destination) {
    Assert-RealDirectory $destination 'Existing versioned application source'
}
# Refresh the source on every invocation: audit fixes can retain the same version.
# Only the versioned source directory is replaced; persistent app data stays outside it.
# Serialize source publication across launcher and component installers.
$lockPath = Join-Path $appParent '.source-install.lock'
$installLock = $null
$deadline = [DateTime]::UtcNow.AddMinutes(5)
while ($null -eq $installLock) {
    if (Test-Path -LiteralPath $lockPath) {
        if (-not (Test-SafeSourceEntry $lockPath)) { throw 'Source installation lock is a linked entry.' }
    }
    try {
        $installLock = [System.IO.File]::Open($lockPath, [System.IO.FileMode]::OpenOrCreate,
            [System.IO.FileAccess]::ReadWrite, [System.IO.FileShare]::None)
    } catch [System.IO.IOException] {
        if ([DateTime]::UtcNow -ge $deadline) { throw 'Timed out waiting for another source installation.' }
        Start-Sleep -Milliseconds 250
    }
}
try {
    # Recover the previous published source if a process died between renames.
    $previous = @(Get-ChildItem -LiteralPath $appParent -Directory -Force |
        Where-Object { $_.Name -match ('^\.old-' + [regex]::Escape($AppVersion) + '-[0-9a-f]{32}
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
} finally {
    $installLock.Dispose()
}

$outputParent = Split-Path -Parent $OutputFile
if ($outputParent -and -not (Test-Path -LiteralPath $outputParent -PathType Container)) {
    New-Item -ItemType Directory -Path $outputParent -Force | Out-Null
}
[System.IO.File]::WriteAllText($OutputFile, $resolved + [Environment]::NewLine, [System.Text.UTF8Encoding]::new($false))
Write-Host "Permanent application source: $resolved"
) })
    if (-not (Test-Path -LiteralPath $destination) -and $previous.Count -gt 0) {
        if ($previous.Count -ne 1) { throw 'Multiple source backups found; manual recovery is required.' }
        Assert-RealDirectory $previous[0].FullName 'Interrupted source installation backup'
        Move-Item -LiteralPath $previous[0].FullName -Destination $destination
    }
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
} finally {
    $installLock.Dispose()
}

$outputParent = Split-Path -Parent $OutputFile
if ($outputParent -and -not (Test-Path -LiteralPath $outputParent -PathType Container)) {
    New-Item -ItemType Directory -Path $outputParent -Force | Out-Null
}
[System.IO.File]::WriteAllText($OutputFile, $resolved + [Environment]::NewLine, [System.Text.UTF8Encoding]::new($false))
Write-Host "Permanent application source: $resolved"
