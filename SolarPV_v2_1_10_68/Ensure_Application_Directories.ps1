param([Parameter(Mandatory = $true)][string]$Root)
$ErrorActionPreference = 'Stop'
$checkScript = Join-Path $PSScriptRoot 'Check_Real_Directory.ps1'
function Assert-RealDirectory([string]$Path) {
    $powershell = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
    $checkArgs = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', ('"{0}"' -f $checkScript), '-Path', ('"{0}"' -f $Path))
    $process = Start-Process -FilePath $powershell -ArgumentList $checkArgs -Wait -PassThru -WindowStyle Hidden
    if ($process.ExitCode -ne 0) { throw "Unsafe or inaccessible application directory: $Path" }
}
if (-not (Test-Path -LiteralPath $Root)) { New-Item -ItemType Directory -Path $Root -Force | Out-Null }
Assert-RealDirectory $Root
foreach ($name in @('data', 'runs', 'models', 'logs', 'cache')) {
    $path = Join-Path $Root $name
    if (-not (Test-Path -LiteralPath $path)) { New-Item -ItemType Directory -Path $path -Force | Out-Null }
    Assert-RealDirectory $path
}
$pipCache = Join-Path $Root 'cache\pip'
if (-not (Test-Path -LiteralPath $pipCache)) { New-Item -ItemType Directory -Path $pipCache -Force | Out-Null }
Assert-RealDirectory $pipCache
exit 0
