"""Regression tests for v2.9.34 Cycle 7 audit fixes: 16-bit/float32 thermal preview scaling, hosted ONNX export path-jail, chunked upload .json/.gpkg/.bmp/.webp support, VLM settings alias & Docker env forwarding, CI ZIP deduplication, and PyInstaller crypto/JWT hidden imports."""
from __future__ import annotations

from pathlib import Path
import numpy as np
from PIL import Image


def test_16bit_thermal_image_preview_scales_contrast_instead_of_clipping_white(tmp_path: Path) -> None:
    from thermoai.vlm_review import _scale_channel

    arr16 = np.linspace(29800, 33500, 64 * 64, dtype=np.uint16).reshape(64, 64)
    tiff_16 = tmp_path / "raw_radiometric_16bit.tiff"
    Image.fromarray(arr16).save(tiff_16)

    with Image.open(tiff_16) as source:
        assert source.mode in {"I", "F"} or source.mode.startswith("I;16")
        scaled = _scale_channel(np.asarray(source, dtype=np.float32))
        preview = Image.fromarray(scaled, mode="L").convert("RGB")

    rgb_arr = np.asarray(preview)
    assert int(rgb_arr.min()) < 20
    assert int(rgb_arr.max()) > 235
    rp_text = (Path(__file__).resolve().parents[1] / "thermoai" / "routes" / "raster_preview.py").read_text(encoding="utf-8")
    assert 'source.mode in {"I", "F"} or source.mode.startswith("I;16")' in rp_text
    assert "_scale_channel(np.asarray(source, dtype=np.float32))" in rp_text


def test_onnx_export_hosted_path_jail_blocks_outside_weights_and_output_dir(tmp_path: Path) -> None:
    from thermoai.routes.onnx_export import HTTPException, _validate_onnx_export_paths

    app_home = tmp_path / "app_home"
    data_root = tmp_path / "data_root"
    models_dir = app_home / "models"
    out_inside = data_root / "exports"
    models_dir.mkdir(parents=True)
    out_inside.mkdir(parents=True)

    valid_pt = models_dir / "best.pt"
    valid_pt.write_bytes(b"pt-weights")

    outside_dir = tmp_path / "outside_dir"
    outside_dir.mkdir(parents=True)
    outside_pt = outside_dir / "secret.pt"
    outside_pt.write_bytes(b"secret")

    src_res, out_res = _validate_onnx_export_paths(
        str(valid_pt), str(out_inside), app_home=app_home, hosted_data_root=data_root
    )
    assert src_res == valid_pt.resolve()
    assert out_res == out_inside.resolve()

    for bad_out in (str(outside_dir), "../outside_dir"):
        blocked = False
        try:
            _validate_onnx_export_paths(
                str(valid_pt), bad_out, app_home=app_home, hosted_data_root=data_root
            )
        except HTTPException as exc:
            blocked = exc.status_code == 403
        assert blocked, f"Expected 403 for outside ONNX output_dir: {bad_out}"

    blocked_src = False
    try:
        _validate_onnx_export_paths(
            str(outside_pt), str(out_inside), app_home=app_home, hosted_data_root=data_root
        )
    except HTTPException as exc:
        blocked_src = exc.status_code == 403
    assert blocked_src


def test_copilot_resolves_vlm_settings_section_and_docker_forwards_ai_vlm_vars() -> None:
    from thermoai.ai_copilot import resolve_setting_key, resolve_setting_section

    assert resolve_setting_section("VLM") == "VLM"
    assert resolve_setting_section("vlm") == "VLM"
    assert resolve_setting_section("vision") == "VLM"
    assert resolve_setting_key("VLM", "provider") == "Provider"
    assert resolve_setting_key("VLM", "model") == "Model"

    root = Path(__file__).resolve().parents[1]
    for compose_name in ("docker-compose.yml", "docker-compose.multi.yml"):
        txt = (root / compose_name).read_text(encoding="utf-8")
        assert "SOLARPV_AI_PROVIDER:" in txt
        assert "SOLARPV_VLM_PROVIDER:" in txt
        assert "SOLARPV_VLM_API_KEY:" in txt
        assert "SOLARPV_VLM_MODEL:" in txt


def test_chunked_uploads_ci_and_pyinstaller_spec_contracts() -> None:
    root = Path(__file__).resolve().parents[1]
    cu_txt = (root / "thermoai" / "routes" / "chunked_uploads.py").read_text(encoding="utf-8")
    for ext in ('".json"', '".gpkg"', '".bmp"', '".webp"'):
        assert ext in cu_txt
    assert 'encoding="utf-8-sig"' in cu_txt

    ci_txt = (root / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert 'path.name.startswith("BUILD_INFO_v")' in ci_txt
    assert '"dist", "build"' in ci_txt

    spec_txt = (root / "SolarPV.spec").read_text(encoding="utf-8")
    assert '"cryptography.fernet"' in spec_txt
    assert '"jwt"' in spec_txt
