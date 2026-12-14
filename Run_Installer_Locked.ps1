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
        Write-Host 'Another SolarPV installer or launcher is active. Close it before retrying.'
        exit 1
    }
    $env:SOLARPV_INSTALL_LOCK_HELD = '1'
    # The child CMD inherits the guard and runs the existing entrypoint once.
    & $env:ComSpec /d /c ('""' + $Installer + '""')
    exit $LASTEXITCODE
} catch {
    Write-Host ('SolarPV launcher error: ' + $_.Exception.Message) -ForegroundColor Red
    exit 1
} finally {
    if ($owned) { $mutex.ReleaseMutex() }
    $mutex.Dispose()
}
