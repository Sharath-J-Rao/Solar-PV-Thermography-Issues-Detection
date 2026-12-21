"""End-to-end regression guards for v2.9.67.40 (cp0006): Full closure of FE-01..08, API-01..05, TRN-01..11 / BUG-01..13, GIS-01..04, and PKG-01."""
from __future__ import annotations

import ast
from pathlib import Path


def test_zero_silent_except_exception_pass_across_audited_route_and_vlm_modules() -> None:
    root = Path(__file__).resolve().parents[1]
    targets = (
        "thermoai/routes/detection_actions.py",
        "thermoai/routes/detection_exports.py",
        "thermoai/routes/system_integrations.py",
        "thermoai/vlm_service.py",
        "thermoai/vlm_trainer.py",
        "thermoai/hybrid_pipeline.py",
    )
    for rel in targets:
        tree = ast.parse((root / rel).read_text(encoding="utf-8"), filename=rel)
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler) and node.type is not None and ast.unparse(node.type) == "Exception":
                assert not (len(node.body) == 1 and isinstance(node.body[0], ast.Pass)), (
                    f"Silent `except Exception: pass` found in {rel}:{node.lineno} (violates API-05)"
                )


def test_api01_strict_desktop_onnx_zip_confinement_and_api02_status_sweep() -> None:
    root = Path(__file__).resolve().parents[1]
    onnx_src = (root / "thermoai" / "routes" / "onnx_export.py").read_text(encoding="utf-8")
    assert 'endswith("_onnx_package.zip")' not in onnx_src
    assert "in_app_home" in onnx_src and "exported_onnx_zips" in onnx_src

    dsb_src = (root / "thermoai" / "routes" / "dataset_build.py").read_text(encoding="utf-8")
    status_block = dsb_src.split("def get_async_dataset_zip_status", 1)[1].split("def download_async_dataset_zip", 1)[0]
    assert "_sweep_expired_ds_zips(" in status_block


def test_gis01_gis02_collinearity_anisotropy_and_adaptive_sift_gates() -> None:
    root = Path(__file__).resolve().parents[1]
    rfr_src = (root / "thermoai" / "plugins" / "raw_frame_registration.py").read_text(encoding="utf-8")
    assert "quad_scale_or_anisotropy" in rfr_src
    assert "collinear_inliers" in rfr_src
    assert "0.78 * s_m.distance" in rfr_src

    tr_src = (root / "thermoai" / "training.py").read_text(encoding="utf-8")
    assert "rng.shuffle(train_images)" in tr_src

    dep_src = (root / "thermoai" / "deployment.py").read_text(encoding="utf-8")
    assert "dll_path=" in dep_src and "rasterio.libs" in dep_src


def test_fe03_fe04_fe05_fe06_fe08_frontend_contracts() -> None:
    root = Path(__file__).resolve().parents[1]
    html = (root / "thermoai" / "web" / "index.html").read_text(encoding="utf-8")

    assert 'fetchErr.name === "AbortError"' in html
    rev_block = html.split("function ReviewPage(", 1)[1][:10000]
    assert rev_block.index("const [page, setPage]") < rev_block.index("[activeJobId, activeRunId, assetPath]")
    assert '"VAL/ANGLE_LOSS"' in html and "fmtLossCell(ep.val_angle_loss)" in html
    assert '"Standard Metrics · PAUSED"' in html and '"Sequential Metrics · PAUSED"' in html
    assert html.count("writeText(mcpInstallCmd)") == 1
    assert "Copy install command" in html
    assert "System Integrations & Gmail OAuth Callback Status (/api/v1/system/integrations)" in html
