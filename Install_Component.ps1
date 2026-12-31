<#
.SYNOPSIS
Unified parameterized Windows component installer for HelioRise v2.13.0.40.

.DESCRIPTION
Single-source PowerShell installer supporting all 7 optional HelioRise component
profiles while preserving permanent versioned source sync, private venv/pip-cache
isolation, rollback-safe ONNX wheel switching, isolated VLM LoRA venv creation,
pretrained YOLO26m-OBB backbone pre-caching, and `deployment_preflight.py --pip-check-only --heal` verification.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet(
        'Training',
        'MCP',
        'AdvancedLocalization',
        'ModuleVector',
        'OnnxCuda',
        'OnnxDirectML',
        'VlmLora'
    )]
    [string]$Component,

    [string]$SourceRoot = $PSScriptRoot,
    [string]$AppVersion = '2.13.0.40',
    [string]$InstallDir = '',
    [switch]$SkipLock
)

$ErrorActionPreference = 'Stop'

function Invoke-Checked {
    param(
        [Parameter(Mandatory = $true)][string]$FilePath,
        [Parameter(Mandatory = $true)][string[]]$ArgumentList,
        [string]$FailureMessage = 'Command failed.'
    )
    & $FilePath @ArgumentList
    if ($LASTEXITCODE -ne 0) {
        throw "$FailureMessage (exit code $LASTEXITCODE)"
    }
}

$appRoot = (Resolve-Path -LiteralPath $SourceRoot).Path

$instMutex = $null
$runtimeMutex = $null
$instOwned = $false
if (-not $SkipLock -and $env:SOLARPV_INSTALL_LOCK_HELD -ne '1') {
    $identity = [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    $mutexNs = if ([string]::IsNullOrWhiteSpace($env:SOLARPV_MUTEX_NAMESPACE)) { 'Global\SolarPV' } else { $env:SOLARPV_MUTEX_NAMESPACE.Trim() }
    $instMutex = [System.Threading.Mutex]::new($false, "$mutexNs.Install.$identity")
    $runtimeMutex = [System.Threading.Mutex]::new($false, "$mutexNs.Runtime.$identity")
    try { $instOwned = $instMutex.WaitOne(0) } catch [System.Threading.AbandonedMutexException] { $instOwned = $true }
    if (-not $instOwned) {
        $runtimeMutex.Dispose(); $instMutex.Dispose()
        throw 'Another SolarPV component installer is already in progress.'
    }
    $rtOwned = $false
    try { $rtOwned = $runtimeMutex.WaitOne(0) } catch [System.Threading.AbandonedMutexException] { $rtOwned = $true }
    if (-not $rtOwned) {
        $instMutex.ReleaseMutex(); $instMutex.Dispose(); $runtimeMutex.Dispose()
        throw 'SolarPV is currently running. Close the SolarPV application before running a component installer.'
    }
    $runtimeMutex.ReleaseMutex()
    $runtimeMutex.Dispose()
    $runtimeMutex = $null
    $env:SOLARPV_INSTALL_LOCK_HELD = '1'
}

try {
    $stateDir = Join-Path $env:LOCALAPPDATA 'SolarPV_Thermography_AI'
    $versionStateDir = Join-Path $stateDir ("versions\" + $AppVersion)
    $stateFile = Join-Path $versionStateDir 'installation_path.txt'
    $legacyStateFile = Join-Path $stateDir 'installation_path.txt'
    New-Item -ItemType Directory -Force -Path $versionStateDir | Out-Null

    if ([string]::IsNullOrWhiteSpace($InstallDir)) {
        $resolvedPathFile = Join-Path $env:TEMP ("heliorise_comp_path_" + [guid]::NewGuid().ToString('N') + '.txt')
        try {
            Invoke-Checked -FilePath 'powershell' -ArgumentList @(
                '-NoProfile', '-ExecutionPolicy', 'Bypass',
                '-File', (Join-Path $appRoot 'Resolve_Application_Folder.ps1'),
                '-StateDir', $stateDir,
                '-VersionStateFile', $stateFile,
                '-LegacyStateFile', $legacyStateFile,
                '-DefaultPath', $stateDir,
                '-AdjacentPath', (Join-Path (Split-Path -Parent $appRoot) 'SolarPV_Thermography_AI'),
                '-OutputFile', $resolvedPathFile
            ) -FailureMessage 'Could not resolve permanent HelioRise installation folder.'
            $InstallDir = (Get-Content -LiteralPath $resolvedPathFile -Raw -Encoding UTF8).Trim()
        } finally {
            Remove-Item -LiteralPath $resolvedPathFile -Force -ErrorAction SilentlyContinue
        }
    }

    if ([string]::IsNullOrWhiteSpace($InstallDir)) {
        throw 'Resolved permanent HelioRise installation folder is empty.'
    }

    Invoke-Checked -FilePath 'powershell' -ArgumentList @(
        '-NoProfile', '-ExecutionPolicy', 'Bypass',
        '-File', (Join-Path $appRoot 'Check_Real_Directory.ps1'),
        '-Path', $InstallDir
    ) -FailureMessage 'Permanent application folder failed real-directory validation.'

    Invoke-Checked -FilePath 'powershell' -ArgumentList @(
        '-NoProfile', '-ExecutionPolicy', 'Bypass',
        '-File', (Join-Path $appRoot 'Ensure_Application_Directories.ps1'),
        '-Root', $InstallDir
    ) -FailureMessage 'Could not initialize HelioRise application directories.'

    Set-Content -LiteralPath $stateFile -Value $InstallDir -Encoding UTF8
    Set-Content -LiteralPath (Join-Path $stateDir 'last_installation_path.txt') -Value $InstallDir -Encoding UTF8

    $appSourceOut = Join-Path $env:TEMP ("heliorise_source_" + [guid]::NewGuid().ToString('N') + '.txt')
    try {
        Invoke-Checked -FilePath 'powershell' -ArgumentList @(
            '-NoProfile', '-ExecutionPolicy', 'Bypass',
            '-File', (Join-Path $appRoot 'Install_Application_Source.ps1'),
            '-SourceRoot', $appRoot,
            '-AppHome', $InstallDir,
            '-AppVersion', $AppVersion,
            '-OutputFile', $appSourceOut
        ) -FailureMessage 'Could not synchronize versioned HelioRise application source.'
        $appDir = (Get-Content -LiteralPath $appSourceOut -Raw -Encoding UTF8).Trim()
    } finally {
        Remove-Item -LiteralPath $appSourceOut -Force -ErrorAction SilentlyContinue
    }

    if ([string]::IsNullOrWhiteSpace($appDir) -or -not (Test-Path -LiteralPath (Join-Path $appDir 'pyproject.toml'))) {
        throw "Synchronized application source tree is invalid: $appDir"
    }

    $pythonExe = Join-Path $InstallDir 'venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $pythonExe)) {
        throw 'Run Launch_Solar_PV_Thermography_Detection_App.bat first to create the permanent private venv.'
    }

    $pipCacheDir = Join-Path $InstallDir 'cache\pip'
    $logsDir = Join-Path $InstallDir 'logs'
    New-Item -ItemType Directory -Force -Path $pipCacheDir, $logsDir | Out-Null
    $env:PYTHONPATH = $appDir
    $env:PIP_CACHE_DIR = $pipCacheDir

    $specs = @{
        Training = @{
            Extra = 'training'
            CheckExtras = 'raster,image,training'
            LogName = 'training_dependencies_install.log'
            InstallTorch = $true
            PreCacheYoloBackbone = $true
            VerifyCode = "import torch, torchvision; assert torch.cuda.is_available(); assert torchvision.ops.nms(torch.tensor([[0.,0.,2.,2.]],device='cuda'),torch.tensor([0.9],device='cuda'),0.5).tolist()==[0]; import onnx, ultralytics; from packaging.version import Version; raise SystemExit(0 if Version('8.4.231') <= Version(ultralytics.__version__) < Version('8.5.0') else 1)"
        }
        MCP = @{
            Extra = 'mcp'
            CheckExtras = 'raster,image,mcp'
            LogName = 'mcp_dependencies_install.log'
            ForceRepairImport = 'from mcp.server.fastmcp import FastMCP'
            VerifyCode = "import mcp; from importlib.metadata import version; from packaging.version import Version; v = version('mcp'); assert Version('1.30.0') <= Version(v) < Version('2.0.0'); print('MCP SDK verified:', v)"
        }
        AdvancedLocalization = @{
            Extra = 'localization'
            CheckExtras = 'raster,image,localization'
            LogName = 'localization_dependencies_install.log'
            InstallLightGlue = $true
            VerifyCode = "import torch, torchvision, cv2, pycolmap; assert (not torch.cuda.is_available()) or torchvision.ops.nms(torch.tensor([[0.,0.,2.,2.]],device='cuda'),torch.tensor([0.9],device='cuda'),0.5).tolist()==[0]; print('Localization OK:', cv2.__version__)"
        }
        ModuleVector = @{
            Extra = 'vector'
            CheckExtras = 'raster,image,vector'
            LogName = 'module_vector_dependencies_install.log'
            VerifyCode = "import fiona; print('Fiona', fiona.__version__, 'GDAL', fiona.__gdal_version__)"
        }
        OnnxCuda = @{
            Extra = 'cuda'
            CheckExtras = 'raster,image,cuda'
            LogName = 'cuda_install.log'
            OnnxSwapPackage = 'onnxruntime-gpu>=1.17'
            PostNote = 'CUDAExecutionProvider ready. TensorRT is NOT installed.'
            VerifyCode = "import onnxruntime as ort; p = ort.get_available_providers(); print('Available ONNX providers:', p); raise SystemExit(0 if 'CUDAExecutionProvider' in p else 1)"
        }
        OnnxDirectML = @{
            Extra = 'directml'
            CheckExtras = 'raster,image,directml'
            LogName = 'directml_install.log'
            OnnxSwapPackage = 'onnxruntime-directml>=1.17'
            VerifyCode = "import onnxruntime as ort; p = ort.get_available_providers(); print('Available ONNX providers:', p); raise SystemExit(0 if 'DmlExecutionProvider' in p else 1)"
        }
        VlmLora = @{
            IsolatedVenv = $true
            LogName = 'vlm_lora_dependencies_install.log'
            VerifyCode = "import qwen_vl_utils, peft, accelerate, llamafactory; print('Qwen3-VL LoRA isolated environment verified.')"
        }
    }

    $spec = $specs[$Component]
    $logPath = Join-Path $logsDir $spec.LogName

    if ($spec.IsolatedVenv) {
        $vlmVenv = Join-Path $InstallDir 'venv_vlm_lora'
        $vlmPython = Join-Path $vlmVenv 'Scripts\python.exe'
        if (-not (Test-Path -LiteralPath $vlmPython)) {
            Invoke-Checked -FilePath $pythonExe -ArgumentList @('-m', 'venv', $vlmVenv) -FailureMessage 'Failed to create isolated VLM LoRA venv.'
        }
        Invoke-Checked -FilePath $vlmPython -ArgumentList @((Join-Path $appDir 'install_torch.py'), '--log', $logPath) -FailureMessage 'PyTorch install failed in VLM LoRA venv.'
        Invoke-Checked -FilePath $vlmPython -ArgumentList @('-m', 'pip', 'install', '--upgrade', '--cache-dir', $pipCacheDir, 'qwen-vl-utils>=0.0.14', 'peft', 'accelerate', 'llamafactory', '--log', $logPath) -FailureMessage 'VLM LoRA dependency installation failed.'
        & $vlmPython -m pip install --upgrade --cache-dir $pipCacheDir bitsandbytes --log $logPath *> $null
        Invoke-Checked -FilePath $vlmPython -ArgumentList @('-c', $spec.VerifyCode) -FailureMessage 'VLM LoRA verification failed.'
        Write-Host "HelioRise component '$Component' installed successfully. Log: $logPath"
        exit 0
    }

    if ($spec.InstallTorch) {
        Invoke-Checked -FilePath $pythonExe -ArgumentList @((Join-Path $appDir 'install_torch.py'), '--log', $logPath) -FailureMessage 'PyTorch installation failed.'
    }

    if ($spec.OnnxSwapPackage) {
        $ORT_ROLLBACK_DIR = Join-Path $env:TEMP ("heliorise_ort_rollback_" + [guid]::NewGuid().ToString('N'))
        New-Item -ItemType Directory -Force -Path $ORT_ROLLBACK_DIR | Out-Null
        $prevOrtSpec = (& $pythonExe -c "import importlib.metadata as m
for p in ('onnxruntime-gpu','onnxruntime-directml','onnxruntime'):
    try:
        print(f'{p}=={m.version(p)}'); break
    except m.PackageNotFoundError:
        pass" 2>$null | Out-String).Trim()
        if ([string]::IsNullOrWhiteSpace($prevOrtSpec)) { $prevOrtSpec = 'onnxruntime' }
        $rollbackCached = $false
        try {
            & $pythonExe -m pip download --only-binary=:all: --dest $ORT_ROLLBACK_DIR --cache-dir $pipCacheDir $prevOrtSpec *> $null
            if ($LASTEXITCODE -eq 0) { $rollbackCached = $true }
            Invoke-Checked -FilePath $pythonExe -ArgumentList @('-m', 'pip', 'download', '--only-binary=:all:', '--dest', $ORT_ROLLBACK_DIR, '--cache-dir', $pipCacheDir, $spec.OnnxSwapPackage) -FailureMessage 'Could not pre-download target ONNX Runtime wheel.'
            & $pythonExe -m pip uninstall -y onnxruntime onnxruntime-gpu onnxruntime-directml *> $null
            try {
                Invoke-Checked -FilePath $pythonExe -ArgumentList @('-m', 'pip', 'install', ($appDir + '[' + $spec.Extra + ']'), '--disable-pip-version-check', '--no-input', '--cache-dir', $pipCacheDir, '--log', $logPath) -FailureMessage "Failed installing $Component."
            } catch {
                Write-Warning "ONNX install failed ($($_.Exception.Message)); rolling back to $prevOrtSpec..."
                & $pythonExe -m pip uninstall -y onnxruntime onnxruntime-gpu onnxruntime-directml *> $null
                $ORT_RESTORED_EXTRA = if ($prevOrtSpec -like 'onnxruntime-gpu*') { 'cuda' } elseif ($prevOrtSpec -like 'onnxruntime-directml*') { 'directml' } else { 'inference' }
                if ($rollbackCached) {
                    & $pythonExe -m pip install --no-index --find-links $ORT_ROLLBACK_DIR $prevOrtSpec *> $null
                } else {
                    & $pythonExe -m pip install --cache-dir $pipCacheDir $prevOrtSpec *> $null
                }
                & $pythonExe (Join-Path $appDir 'deployment_preflight.py') --app-root $appDir --pip-check-only --extras ("raster,image," + $ORT_RESTORED_EXTRA) --heal *> $null
                throw
            }
        } finally {
            Remove-Item -LiteralPath $ORT_ROLLBACK_DIR -Recurse -Force -ErrorAction SilentlyContinue
        }
    } else {
        Invoke-Checked -FilePath $pythonExe -ArgumentList @('-m', 'pip', 'install', '--upgrade', ($appDir + '[' + $spec.Extra + ']'), '--disable-pip-version-check', '--no-input', '--cache-dir', $pipCacheDir, '--log', $logPath) -FailureMessage "Failed installing $Component."
        if ($spec.ForceRepairImport) {
            & $pythonExe -c $spec.ForceRepairImport *> $null
            if ($LASTEXITCODE -ne 0) {
                Invoke-Checked -FilePath $pythonExe -ArgumentList @('-m', 'pip', 'install', '--upgrade', '--force-reinstall', ($appDir + '[' + $spec.Extra + ']'), '--disable-pip-version-check', '--no-input', '--cache-dir', $pipCacheDir, '--log', $logPath) -FailureMessage "Repair install failed for $Component."
            }
        }
        if ($spec.InstallLightGlue) {
            & $pythonExe -c "from lightglue import ALIKED, LightGlue" *> $null
            if ($LASTEXITCODE -ne 0 -and (Get-Command git -ErrorAction SilentlyContinue)) {
                Invoke-Checked -FilePath $pythonExe -ArgumentList @('-m', 'pip', 'install', 'git+https://github.com/cvg/LightGlue.git@5a650c444718caffc2669dc0094cde908f42dd73', '--disable-pip-version-check', '--no-input', '--cache-dir', $pipCacheDir, '--log', $logPath) -FailureMessage 'LightGlue installation failed.'
            }
        }
    }

    Invoke-Checked -FilePath $pythonExe -ArgumentList @((Join-Path $appDir 'deployment_preflight.py'), '--app-root', $appDir, '--pip-check-only', '--extras', $spec.CheckExtras, '--heal') -FailureMessage "Dependency consistency check failed for $Component."
    Invoke-Checked -FilePath $pythonExe -ArgumentList @('-c', $spec.VerifyCode) -FailureMessage "Import verification failed for $Component."

    if ($spec.PreCacheYoloBackbone) {
        Write-Host 'Pre-caching official YOLO26m-OBB pretrained backbone weights...'
        & $pythonExe -c "from pathlib import Path; import sys; from ultralytics.utils.downloads import attempt_download_asset; d=Path(sys.argv[1])/'cache'/'pretrained'; d.mkdir(parents=True,exist_ok=True); t=d/'yolo26m-obb.pt'; p=Path(attempt_download_asset(str(t))) if not t.is_file() else t; print('Pretrained OBB backbone ready:', p) if p.is_file() else None" $InstallDir 2>$null
    }

    if ($spec.PostNote) { Write-Host $spec.PostNote }
    Write-Host "HelioRise component '$Component' installed successfully. Log: $logPath"
    exit 0
} finally {
    if ($instOwned -and $instMutex) {
        try { $instMutex.ReleaseMutex() } catch {}
        $instMutex.Dispose()
    }
}
