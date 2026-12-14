param(
    [Parameter(Mandatory = $true)]
    [string]$SavedPathFile,
    [switch]$BrowseIfMissing
)

# Search for an already-installed Python 3.10+ interpreter without installing Python.
$ErrorActionPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$env:PYTHONIOENCODING = 'utf-8'
$minimumVersion = [version]'3.10'
$candidates = New-Object System.Collections.Generic.List[string]

# Add a candidate path only when it is a non-empty string and has not been added already.
function Add-PythonCandidate {
    param([string]$Path)
    if ([string]::IsNullOrWhiteSpace($Path)) { return }
    $cleanPath = $Path.Trim().Trim([char]34)
    if ($cleanPath -and -not $candidates.Contains($cleanPath)) {
        [void]$candidates.Add($cleanPath)
    }
}

# Run the candidate directly and accept it only when its interpreter is Python 3.10 or newer.
function Test-PythonCandidate {
    param([string]$Path)
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { return $null }

    try {
        $startInfo = New-Object System.Diagnostics.ProcessStartInfo
        $startInfo.FileName = $Path
        $startInfo.Arguments = '-c "import sys; print(sys.executable); raise SystemExit(0 if sys.version_info >= (3,10) else 1)"'
        $startInfo.UseShellExecute = $false
        $startInfo.RedirectStandardOutput = $true
        $startInfo.StandardOutputEncoding = [System.Text.Encoding]::UTF8
        $startInfo.RedirectStandardError = $true
        $startInfo.CreateNoWindow = $true

        $process = New-Object System.Diagnostics.Process
        $process.StartInfo = $startInfo
        if (-not $process.Start()) { return $null }

        # Read both redirected streams so the child process cannot block on a full pipe.
        $stdoutTask = $process.StandardOutput.ReadToEndAsync()
        $stderrTask = $process.StandardError.ReadToEndAsync()
        if (-not $process.WaitForExit(12000)) {
            try { $process.Kill() } catch {}
            return $null
        }
        $stdout = $stdoutTask.Result
        $null = $stderrTask.Result
        if ($process.ExitCode -ne 0) { return $null }

        $reportedPath = ($stdout -split "`r?`n" | Where-Object { -not [string]::IsNullOrWhiteSpace($_) } | Select-Object -Last 1)
        if ([string]::IsNullOrWhiteSpace($reportedPath)) { return $null }
        return $reportedPath.Trim()
    }
    catch {
        return $null
    }
}

# Prefer the exact interpreter saved by an earlier version of this application.
if (Test-Path -LiteralPath $SavedPathFile -PathType Leaf) {
    Add-PythonCandidate -Path ([System.IO.File]::ReadAllText($SavedPathFile, [System.Text.Encoding]::UTF8)).Trim()
}

# Try the Python Launcher, even when it is not exposed through the current PATH.
$launcherPaths = @()
$launcherCommand = Get-Command 'py.exe' -ErrorAction SilentlyContinue
if ($launcherCommand -and $launcherCommand.Source) { $launcherPaths += $launcherCommand.Source }
$launcherPaths += (Join-Path $env:WINDIR 'py.exe')
$launcherPaths += (Join-Path $env:LOCALAPPDATA 'Programs\Python\Launcher\py.exe')
foreach ($launcherPath in ($launcherPaths | Select-Object -Unique)) {
    if (Test-Path -LiteralPath $launcherPath -PathType Leaf) {
        try {
            $pythonFromLauncher = & $launcherPath -3.11 -c 'import sys; print(sys.executable)' 2>$null | Select-Object -Last 1
            if (-not $pythonFromLauncher) {
                $pythonFromLauncher = & $launcherPath -3.10 -c 'import sys; print(sys.executable)' 2>$null | Select-Object -Last 1
            }
            if (-not $pythonFromLauncher) {
                $pythonFromLauncher = & $launcherPath -3 -c 'import sys; print(sys.executable)' 2>$null | Select-Object -Last 1
            }
            Add-PythonCandidate -Path $pythonFromLauncher
        } catch {}
    }
}

# Check python.exe commands exposed through PATH and Windows command discovery.
foreach ($commandName in @('python.exe', 'python3.exe', 'python3.11.exe', 'python3.10.exe')) {
    $command = Get-Command $commandName -ErrorAction SilentlyContinue
    if ($command -and $command.Source) { Add-PythonCandidate -Path $command.Source }
}
try {
    $wherePaths = & (Join-Path $env:WINDIR 'System32\where.exe') python.exe 2>$null
    foreach ($wherePath in $wherePaths) { Add-PythonCandidate -Path $wherePath }
} catch {}

# Read the official PythonCore registry keys for per-user and machine-wide installs.
$registryRoots = @(
    'HKCU:\Software\Python\PythonCore',
    'HKLM:\Software\Python\PythonCore',
    'HKLM:\Software\WOW6432Node\Python\PythonCore'
)
foreach ($root in $registryRoots) {
    if (Test-Path -LiteralPath $root) {
        Get-ChildItem -LiteralPath $root | ForEach-Object {
            $installKey = Join-Path $_.PSPath 'InstallPath'
            if (Test-Path -LiteralPath $installKey) {
                $key = Get-Item -LiteralPath $installKey
                $installDirectory = $key.GetValue('')
                $executablePath = $key.GetValue('ExecutablePath')
                if ($executablePath) { Add-PythonCandidate -Path $executablePath }
                if ($installDirectory) { Add-PythonCandidate -Path (Join-Path $installDirectory 'python.exe') }
            }
        }
    }
}

# Check common per-user and machine installation locations as an additional fallback.
$commonPaths = @(
    (Join-Path $env:LOCALAPPDATA 'Programs\Python\Python310\python.exe'),
    (Join-Path $env:LOCALAPPDATA 'Programs\Python\Python311\python.exe'),
    (Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\python.exe'),
    (Join-Path $env:LOCALAPPDATA 'Programs\Python\Python313\python.exe'),
    (Join-Path $env:ProgramFiles 'Python310\python.exe'),
    (Join-Path $env:ProgramFiles 'Python311\python.exe'),
    (Join-Path $env:ProgramFiles 'Python312\python.exe'),
    (Join-Path $env:ProgramFiles 'Python313\python.exe'),
    'C:\Python310\python.exe',
    'C:\Python311\python.exe',
    'D:\Python311\python.exe'
)
foreach ($commonPath in $commonPaths) { Add-PythonCandidate -Path $commonPath }

# Validate candidates in priority order and keep the first supported interpreter.
$selectedPython = $null
foreach ($candidate in $candidates) {
    $validPath = Test-PythonCandidate -Path $candidate
    if ($validPath) {
        $selectedPython = $validPath
        break
    }
}

# If automatic discovery failed, let the user point directly to their existing python.exe.
if (-not $selectedPython -and $BrowseIfMissing) {
    try {
        Add-Type -AssemblyName System.Windows.Forms
        $dialog = New-Object System.Windows.Forms.OpenFileDialog
        $dialog.Title = 'Select your existing Python 3.10 or newer python.exe'
        $dialog.Filter = 'Python executable (python.exe)|python.exe|Executable files (*.exe)|*.exe'
        $dialog.CheckFileExists = $true
        $dialog.Multiselect = $false
        $dialog.RestoreDirectory = $true
        if ($dialog.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) {
            $selectedPython = Test-PythonCandidate -Path $dialog.FileName
            if (-not $selectedPython) {
                [void][System.Windows.Forms.MessageBox]::Show(
                    'The selected file is not a working Python 3.10+ interpreter. Select the python.exe from your existing Python installation.',
                    'Unsupported Python version',
                    [System.Windows.Forms.MessageBoxButtons]::OK,
                    [System.Windows.Forms.MessageBoxIcon]::Warning
                )
            }
        }
    } catch {}
}

# Save the exact interpreter path so later application versions can reuse it.
if ($selectedPython) {
    try {
        $parentDirectory = Split-Path -Parent $SavedPathFile
        if (-not (Test-Path -LiteralPath $parentDirectory)) {
            New-Item -ItemType Directory -Path $parentDirectory -Force | Out-Null
        }
        [System.IO.File]::WriteAllText($SavedPathFile, $selectedPython + [Environment]::NewLine, [System.Text.UTF8Encoding]::new($false))
    } catch {}
    [Console]::Out.WriteLine($selectedPython)
    exit 0
}

[Console]::Error.WriteLine('No working Python 3.10+ installation was found automatically or selected manually.')
exit 1
