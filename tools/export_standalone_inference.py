"""Dormant standalone inference packaging manifest builder (zero mutation of live webapp)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

STANDALONE_CORE_MODULES: tuple[str, ...] = (
    "thermoai/__init__.py",
    "thermoai/config.py",
    "thermoai/module_types.py",
    "thermoai/filesystem.py",
    "thermoai/geo.py",
    "thermoai/gsd.py",
    "thermoai/obb.py",
    "thermoai/geo_nms.py",
    "thermoai/tiling.py",
    "thermoai/defect_stitching.py",
    "thermoai/radiometry.py",
    "thermoai/flir_radiometry.py",
    "thermoai/palette.py",
    "thermoai/thermal_contrast.py",
    "thermoai/inference.py",
    "thermoai/inference_job_runner.py",
    "thermoai/yoloe_pass2.py",
    "thermoai/export.py",
    "thermoai/standalone_runner.py",
    "thermoai/connectors/__init__.py",
    "thermoai/connectors/contracts.py",
    "thermoai/connectors/registry.py",
    "config/classes.json",
    "reference/yoloe_thermal_prompts/manifest.json",
)


def build_standalone_manifest(repo_root: str | Path) -> dict[str, Any]:
    """Verify and enumerate all ASGI-free modules required for an optional standalone inference bundle."""
    base = Path(repo_root).expanduser().resolve()
    present: list[str] = []
    missing: list[str] = []
    for rel in STANDALONE_CORE_MODULES:
        if (base / rel).is_file():
            present.append(rel)
        else:
            missing.append(rel)
    return {
        "schema_version": "1.0.0",
        "asgi_free": True,
        "present_count": len(present),
        "missing": missing,
        "files": present,
    }


if __name__ == "__main__":
    print(json.dumps(build_standalone_manifest(Path(__file__).resolve().parents[1]), indent=2))
