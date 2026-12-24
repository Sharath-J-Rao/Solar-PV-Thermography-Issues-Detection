param(
    [Parameter(Mandatory=$true)][string]$Installer
)
$ErrorActionPreference = 'Stop'
# Separate per-user Windows mutexes for runtime vs component installers.
$identity = [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$installerLeaf = [System.IO.Path]::GetFileName($Installer)
$isRuntime = $installerLeaf -like 'Launch_*'
$mutexNamespace = if ([string]::IsNullOrWhiteSpace($env:SOLARPV_MUTEX_NAMESPACE)) { 'Global\SolarPV' } else { $env:SOLARPV_MUTEX_NAMESPACE.Trim() }
$primaryName = if ($isRuntime) { "$mutexNamespace.Runtime.$identity" } else { "$mutexNamespace.Install.$identity" }
$peerName = if ($isRuntime) { "$mutexNamespace.Install.$identity" } else { "$mutexNamespace.Runtime.$identity" }
$mutex = [System.Threading.Mutex]::new($false, $primaryName)
$peerMutex = [System.Threading.Mutex]::new($false, $peerName)
$owned = $false
$peerOwned = $false
try {
    try { $owned = $mutex.WaitOne(0) }
    catch [System.Threading.AbandonedMutexException] { $owned = $true }
    if (-not $owned) {
        if ($isRuntime) {
            Write-Host 'SolarPV application is already running for this user.'
        } else {
            Write-Host 'Another SolarPV component installer is already in progress.'
        }
        exit 1
    }
    try { $peerOwned = $peerMutex.WaitOne(0) }
    catch [System.Threading.AbandonedMutexException] { $peerOwned = $true }
    if (-not $peerOwned) {
        if ($isRuntime) {
            Write-Host 'A SolarPV component installer is currently modifying the environment. Wait for it to finish.'
        } else {
            Write-Host 'SolarPV is currently running. Close the SolarPV application before running a component installer.'
        }
        exit 1
    }
    $peerMutex.ReleaseMutex()
    $peerOwned = $false
    $peerMutex.Dispose()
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
    if ($peerOwned) { $peerMutex.ReleaseMutex() }
    if ($peerMutex) { $peerMutex.Dispose() }
    if ($owned) { $mutex.ReleaseMutex() }
    $mutex.Dispose()
}
