param([Parameter(Mandatory = $true)][string]$Root)
$ErrorActionPreference = 'Stop'

$checkScript = Join-Path $PSScriptRoot 'Check_Real_Directory.ps1'
$powershell = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'

function Assert-RealDirectory([string]$Path) {
    # Invoke PowerShell directly with a real argument vector. Start-Process -ArgumentList
    # flattens arguments into a command-line string and is fragile for paths with spaces,
    # parentheses, ampersands and other Windows path characters.
    & $powershell -NoLogo -NoProfile -ExecutionPolicy Bypass -File $checkScript -Path $Path
    if ($LASTEXITCODE -ne 0) {
        throw "Unsafe or inaccessible application directory (exit $LASTEXITCODE): $Path"
    }
}

function Ensure-Directory([string]$Path) {
    if (-not (Test-Path -LiteralPath $Path)) {
        [void][System.IO.Directory]::CreateDirectory($Path)
    }
    Assert-RealDirectory $Path
}

if ([string]::IsNullOrWhiteSpace($Root)) {
    throw 'The permanent application root cannot be blank.'
}

Ensure-Directory $Root
foreach ($name in @('data', 'runs', 'models', 'logs', 'cache')) {
    Ensure-Directory (Join-Path $Root $name)
}
Ensure-Directory (Join-Path $Root 'cache\pip')
exit 0
