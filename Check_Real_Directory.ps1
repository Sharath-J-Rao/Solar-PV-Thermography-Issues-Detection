param(
    [Parameter(Mandatory = $true)]
    [ValidateNotNullOrEmpty()]
    [string]$Path
)

try {
    if (-not (Test-Path -LiteralPath $Path)) {
        # A first install may not have created the selected directory yet.
        exit 0
    }
    if (-not (Test-Path -LiteralPath $Path -PathType Container)) {
        Write-Error "Application path exists but is not a directory: $Path"
        exit 2
    }

    $item = Get-Item -LiteralPath $Path -Force -ErrorAction Stop
    if (($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) {
        # FILE_ATTRIBUTE_REPARSE_POINT is also used by OneDrive cloud placeholders.
        # Inspect the tag and reject only path-redirection tags (symlink/junction).
        if (-not ('SolarPV.ReparseTagReader' -as [type])) {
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
        $linkTags = @([uint32]0xA0000003, [uint32]0xA000000C, [uint32]0xA000001D)
        if ($linkTags -contains [uint32]$tag) {
            Write-Error "Application directory cannot be a symbolic link or junction: $Path"
            exit 3
        }
    }

    exit 0
}
catch {
    Write-Error "Could not safely inspect application directory '$Path': $($_.Exception.Message)"
    exit 4
}
