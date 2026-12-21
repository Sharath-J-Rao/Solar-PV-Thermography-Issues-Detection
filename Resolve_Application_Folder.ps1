param(
    [Parameter(Mandatory = $true)][string]$StateDir,
    [Parameter(Mandatory = $true)][string]$VersionStateFile,
    [Parameter(Mandatory = $true)][string]$LegacyStateFile,
    [Parameter(Mandatory = $true)][string]$DefaultPath,
    [Parameter(Mandatory = $false)][string]$AdjacentPath,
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

if ($StateDir -and -not (Test-Path -LiteralPath $StateDir -PathType Container)) { New-Item -ItemType Directory -Path $StateDir -Force | Out-Null }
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
            if (-not (Test-SafeSourceEntry $item.FullName)) {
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
        if (Test-SafeSourceEntry $preferredItem.FullName) {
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
            if (-not (Test-SafeSourceEntry $fallbackItem.FullName)) { throw "ZIP-adjacent fallback cannot be a link or junction: $selectedPath" }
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
