# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller specification for SolarPV Thermography Detection App (onedir Windows .exe).

Usage (from the activated SolarPV Python 3.10+ environment):
    pyinstaller --noconfirm --clean SolarPV.spec
Or double-click:
    Build_Windows_EXE.bat
"""
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, collect_submodules

ROOT = Path(SPECPATH).resolve()

datas = [
    (str(ROOT / "config" / "classes.json"), "config"),
    (str(ROOT / "config" / "classes_v1.json"), "config"),
    (str(ROOT / "thermoai" / "web" / "index.html"), "thermoai/web"),
    (str(ROOT / ".env.example"), "."),
]
if (ROOT / "schemas").is_dir():
    datas.append((str(ROOT / "schemas"), "schemas"))
if (ROOT / "thermoai" / "dji_thermal_sdk").is_dir():
    datas.append((str(ROOT / "thermoai" / "dji_thermal_sdk"), "thermoai/dji_thermal_sdk"))

binaries = []
for optional_pkg in ("ultralytics", "pyproj", "rasterio", "fiona", "certifi"):
    try:
        datas += collect_data_files(optional_pkg)
    except Exception:
        pass
for native_pkg in ("onnxruntime", "rasterio", "pyproj", "shapely", "cv2", "cryptography"):
    try:
        binaries += collect_dynamic_libs(native_pkg)
    except Exception:
        pass

hiddenimports = [
    "run_training_worker",
    "onnx_provider_parity",
    "deployment_preflight",
    "install_torch",
    "tifffile",
    "cryptography",
    "cryptography.fernet",
    "jwt",
    "yaml",
    "tkinter",
    "tkinter.filedialog",
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.websockets",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
    *collect_submodules("thermoai"),
]

a = Analysis(
    [str(ROOT / "run_api.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["pytest", "mypy", "ruff"],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="SolarPV_Thermography_App",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="SolarPV_Thermography_App",
)
