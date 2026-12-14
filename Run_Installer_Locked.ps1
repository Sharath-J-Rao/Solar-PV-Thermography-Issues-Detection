param(
    [Parameter(Mandatory=$true)][string]$Installer
)
$ErrorActionPreference = 'Stop'
# All desktop entrypoints share a per-user mutex, including different releases.
$identity = [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$mutex = [System.Threading.Mutex]::new($false, "Global\SolarPV.Install.$identity")
$owned = $false
try {
    try { $owned = $mutex.WaitOne(0) }
    catch [System.Threading.AbandonedMutexException] { $owned = $true }
    if (-not $owned) {
        Write-Host 'SolarPV is running or another installation is in progress.'
        Write-Host 'Close the SolarPV application and its launcher window, or wait for the other installer to finish.'
        Write-Host 'The shared Python environment cannot safely be modified while in use.'
        exit 1
    }
    $env:SOLARPV_INSTALL_LOCK_HELD = '1'
    # The child CMD inherits the guard and runs the existing entrypoint once.
    # Supply the exact CMD command line, bypassing PowerShell native quoting.
    $env:SOLARPV_LOCKED_ENTRYPOINT = (Get-Item -LiteralPath $Installer -ErrorAction Stop).FullName
    $start = New-Object System.Diagnostics.ProcessStartInfo
    $start.FileName = $env:ComSpec
    $start.Arguments = '/d /s /v:on /c ""!SOLARPV_LOCKED_ENTRYPOINT!""'
    $start.UseShellExecute = $false
    $child = [System.Diagnostics.Process]::Start($start)
    try {
        $child.WaitForExit()
        exit $child.ExitCode
    } finally {
        $child.Dispose()
    }
} catch {
    Write-Host ('SolarPV launcher error: ' + $_.Exception.Message) -ForegroundColor Red
    exit 1
} finally {
    if ($owned) { $mutex.ReleaseMutex() }
    $mutex.Dispose()
}
