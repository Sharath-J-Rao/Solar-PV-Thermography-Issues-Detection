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
        Write-Error "Application directory cannot be a symbolic link, junction, or other reparse point: $Path"
        exit 3
    }

    exit 0
}
catch {
    Write-Error "Could not safely inspect application directory '$Path': $($_.Exception.Message)"
    exit 4
}
