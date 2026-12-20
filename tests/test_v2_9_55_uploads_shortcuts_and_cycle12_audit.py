"""Regression tests for SolarPV v2.9.59:
1. Universal Image & Folder Upload UI controls, drag-drop, Ctrl+V paste, and `Ctrl+Tab` / `Ctrl+Shift+Tab`
   + `Alt+[/]` + `Ctrl+PgUp/PgDn` + `Alt+,/.` + `Ctrl+U` keyboard shortcuts across all workspaces & sidebars.
2. Standalone VLM direct multimodal uploaded/pasted image auditing (`image_data_urls` & `attachment_ids`)
   without requiring an open inference job.
3. Cycle 12–13 fixes:
   - `export_detection_geojson` & `build_inference_geojson` preserve `missed_diagnosis` + `raw_image_check`
     and enforce Draft 2020-12 `measurement_state` enum (`mechanical_zero`).
   - QGIS plugin compacted `detection_count`, `detail_only` skip, and PID `Suspected Crack Module` undo alias.
   - PyYAML-optional Label Inspector `data.yaml` reader and support-bundle redacted missed/worker log tails.
"""
from __future__ import annotations

import base64
import io
import json
import uuid
import zipfile
from pathlib import Path

from PIL import Image


def test_universal_image_uploads_and_ctrl_tab_shortcut_wiring() -> None:
    from thermoai import __version__
    from thermoai.routes.chunked_uploads import _ALLOWED_SUFFIXES

    assert __version__ == "2.9.67.22"
    assert {".yaml", ".yml", ".pgw", ".prj", ".tfw"}.issubset(_ALLOWED_SUFFIXES)

    root = Path(__file__).resolve().parents[1]
    html = (root / "thermoai/web/index.html").read_text(encoding="utf-8")

    required_upload_ids = (
        "annotToolbarUploadFile",
        "annotDialogUploadFile",
        "mdRasterUploadFile",
        "mdGeojsonUploadFile",
        "mdFolderUploadInput",
        "trainDatasetFolderUpload",
        "negativeCropUploadFile",
        "negativeBatchUploadFiles",
        "batchDetectUploadFiles",
        "inspFolderUploadInput",
        "sideAiFileInput",
        "vlmImageUploadInput",
    )
    for dom_id in required_upload_ids:
        assert f'id="{dom_id}"' in html, f"Missing upload input #{dom_id}"

    assert "e.ctrlKey && !e.altKey && !e.metaKey && e.key === 'Tab'" in html
    assert "cycleWorkspaceTab(e.shiftKey ? -1 : 1)" in html
    assert "cycleActiveSubtab(" in html
    assert "triggerActiveWorkspaceUpload()" in html
    assert "document.addEventListener('paste'" in html
    assert "attachImagesToVLMReview(" in html


def test_vlm_standalone_accepts_direct_uploaded_and_pasted_images_without_active_run(tmp_path: Path, monkeypatch) -> None:
    import thermoai.ai_provider as ap
    from thermoai.settings import SettingsStore
    from thermoai.store import SQLiteStore
    from thermoai.vlm_review import VLMReviewLedger
    from thermoai.vlm_service import handle_standalone_vlm_chat

    app_home = tmp_path / "app_home"
    (app_home / "cache" / "ai_attachments").mkdir(parents=True)
    store = SQLiteStore(app_home / "data" / "app.sqlite3")
    settings = SettingsStore(app_home / "user_settings.json")
    settings.update({"VLM": {"Provider": "local", "Model": "qwen2.5vl:7b", "BaseUrl": "http://127.0.0.1:11434/v1"}})

    class _NoSecret:
        def get(self) -> str: return ""

    ap.configure_fallback(settings, _NoSecret(), _NoSecret())

    captured_payloads: list[dict] = []

    class _FakeResp:
        def __init__(self, obj: dict): self._raw = json.dumps(obj).encode("utf-8")
        def read(self, _n: int = -1) -> bytes: return self._raw
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def _fake_open(req, *, timeout: float = 90.0):
        captured_payloads.append(json.loads(req.data.decode("utf-8")))
        return _FakeResp({
            "choices": [{
                "message": {
                    "role": "assistant",
                    "content": "The uploaded thermal image shows a single bypassed substring hot band.\n```json\n{\"verdict\":\"reclassify\",\"suggested_class\":\"diode_failure\",\"pattern_summary\":\"1/3 module longitudinal hot band\",\"confidence\":0.92}\n```",
                }
            }]
        })

    monkeypatch.setattr(ap, "_open_provider_request", _fake_open)

    buf = io.BytesIO()
    Image.new("RGB", (180, 120), (240, 160, 60)).save(buf, format="PNG")
    pasted_data_uri = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")

    att_id = "a1b2c3d4e5f60718293a4b5c6d7e8f90"
    att_img = app_home / "cache" / "ai_attachments" / f"{att_id}.png"
    Image.new("RGB", (140, 100), (120, 200, 90)).save(att_img)
    (app_home / "cache" / "ai_attachments" / f"{att_id}.json").write_text(
        json.dumps({"name": "uploaded_frame.png", "suffix": ".png", "size": att_img.stat().st_size}),
        encoding="utf-8",
    )

    ledger = VLMReviewLedger(app_home / "vlm_review_proposals.sqlite3")
    res = handle_standalone_vlm_chat(
        store=store,
        app_home=app_home,
        vlm_review_ledger=ledger,
        conversation_id=str(uuid.uuid4()),
        message="",
        job_id=None,
        focused_detection_id=None,
        image_data_urls=[pasted_data_uri],
        attachment_ids=[att_id],
    )
    assert "substring" in res["reply"].lower()
    assert len(captured_payloads) == 1
    user_parts = captured_payloads[0]["messages"][-1]["content"]
    img_parts = [p for p in user_parts if isinstance(p, dict) and p.get("type") == "image_url"]
    assert len(img_parts) == 2
    assert all(p["image_url"]["url"].startswith("data:image/jpeg;base64,") for p in img_parts)


def test_export_geojson_route_preserves_missed_diagnosis_raw_check_and_mechanical_zero_state(tmp_path: Path) -> None:
    import jsonschema
    from thermoai.routes.detection_actions import save_reviewed_missed_issue
    from thermoai.routes.detection_exports import build_router as build_exports_router
    from thermoai.schemas import GeoJSONExportRequest, ReviewedMissedIssueRequest
    from thermoai.store import SQLiteStore

    root = Path(__file__).resolve().parents[1]
    html = (root / "thermoai/web/index.html").read_text(encoding="utf-8")
    assert "missed_reason_code,missed_reason,raw_present_in_images" in html

    app_home = tmp_path / "app_home"
    app_home.mkdir(parents=True)
    store = SQLiteStore(app_home / "data" / "app.sqlite3")
    pid = store.ensure_default_project()["id"]

    ortho_p = tmp_path / "ortho55.png"
    Image.new("RGB", (300, 300), (110, 110, 110)).save(ortho_p)
    aid = store.register_asset(pid, {"path": str(ortho_p), "kind": "image", "width": 300, "height": 300})
    rid = store.create_run(pid, "ortho_only", {"module_type": "crystalline_silicon"})
    store.link_run_asset(rid, aid, role="inference_input")
    jid = "job-exp-55"
    store.create_job(jid, pid, rid, "inference", {"mode": "orthomosaic_only", "module_type": "crystalline_silicon"})

    asset_doc = {
        "asset_id": aid,
        "asset_path": str(ortho_p),
        "coordinate_space": "georeferenced",
        "crs": "EPSG:32643",
        "transform": [0.1, 0.0, 500000.0, 0.0, -0.1, 1435000.0],
        "width": 300,
        "height": 300,
        "measurement_state": "corrupted_legacy_token",
        "detections": [
            {
                "id": "det-trk-1",
                "class_index": 10,
                "class_id": 110,
                "confidence": 0.91,
                "polygon": [[20.0, 20.0], [80.0, 20.0], [80.0, 60.0], [20.0, 60.0]],
            }
        ],
    }
    store.persist_inference_result(jid, {"module_type": "crystalline_silicon", "assets": [asset_doc]})
    store.update_job(
        jid,
        status="completed",
        phase="completed",
        result={"module_type": "crystalline_silicon", "detections_compacted": True, "assets": [{**asset_doc, "detections": None, "detection_count": 1}]},
    )

    man_id = "man-55-00001"
    save_reviewed_missed_issue(
        store,
        app_home,
        jid,
        ReviewedMissedIssueRequest(
            asset_path=str(ortho_p),
            annotation_id=man_id,
            class_index=1,
            polygon=[[100.0, 100.0], [140.0, 100.0], [140.0, 140.0], [100.0, 140.0]],
            notes="Missed hotspot",
        ),
    )
    store.update_detection_diagnostics(
        jid,
        man_id,
        {
            "missed_diagnosis": {
                "reason_code": "low_orthomosaic_thermal_contrast",
                "reason_label": "Low Orthomosaic Thermal Contrast",
                "summary": "Weak local thermal contrast on orthomosaic.",
            },
            "raw_image_check": {
                "checked_frame_count": 2,
                "present_in_raw_images": True,
                "verdict_summary": "PRESENT in 2/2 covering raw image(s).",
            },
        },
    )

    router = build_exports_router(store=store, app_home=app_home, state=None)
    export_ep = next(r.endpoint for r in router.routes if r.path == "/api/v1/detect/{job_id}/export-geojson")
    fc = export_ep(
        jid,
        GeoJSONExportRequest.model_validate({
            "assets": [{
                "asset_id": aid,
                "detections": [
                    {
                        "id": "det-trk-1",
                        "class_index": 10,
                        "confidence": 0.91,
                        "polygon": [[20.0, 20.0], [80.0, 20.0], [80.0, 60.0], [20.0, 60.0]],
                    },
                    {
                        "id": man_id,
                        "class_index": 1,
                        "confidence": 1.0,
                        "polygon": [[100.0, 100.0], [140.0, 100.0], [140.0, 140.0], [100.0, 140.0]],
                    },
                ],
            }]
        }),
    )

    schema = json.loads((root / "schemas/thermo_feature_collection.schema.json").read_text(encoding="utf-8"))
    jsonschema.validate(instance=fc, schema=schema)

    by_id = {f["id"]: f["properties"] for f in fc["features"]}
    assert by_id["det-trk-1"]["measurement_state"] == "mechanical_zero"
    assert by_id[man_id]["missed_reason_code"] == "low_orthomosaic_thermal_contrast"
    assert by_id[man_id]["missed_reason"] == "Weak local thermal contrast on orthomosaic."
    assert by_id[man_id]["raw_image_check"]["present_in_raw_images"] is True


def test_qgis_plugin_compacted_count_pid_undo_labelinspector_and_support_bundle(tmp_path: Path) -> None:
    from thermoai.diagnostics import build_support_bundle
    from thermoai.labelinspector import _read_class_labels
    from thermoai.routes.qgis_plugin import PluginReviewRequest, build_qgis_plugin_router
    from thermoai.store import SQLiteStore

    app_home = tmp_path / "app_home"
    app_home.mkdir(parents=True)
    store = SQLiteStore(app_home / "data" / "app.sqlite3")
    pid = store.ensure_default_project()["id"]

    ortho_p = tmp_path / "plugin_ortho.png"
    Image.new("RGB", (200, 200), (100, 100, 100)).save(ortho_p)
    aid = store.register_asset(pid, {"path": str(ortho_p), "kind": "image", "width": 200, "height": 200})
    rid = store.create_run(pid, "ortho_only", {"module_type": "crystalline_silicon"})
    store.link_run_asset(rid, aid, role="inference_input")
    jid = "job-plug-55"
    store.create_job(jid, pid, rid, "inference", {"mode": "orthomosaic_only", "module_type": "crystalline_silicon"})

    store.persist_inference_result(jid, {
        "module_type": "crystalline_silicon",
        "assets": [{
            "asset_id": aid,
            "asset_name": "plugin_ortho.png",
            "asset_path": str(ortho_p),
            "coordinate_space": "georeferenced",
            "crs": "EPSG:32643",
            "transform": [0.1, 0.0, 500000.0, 0.0, -0.1, 1435000.0],
            "width": 200,
            "height": 200,
            "detections": [{
                "id": "det-pid-55",
                "class_index": 7,
                "class_id": 107,
                "confidence": 0.88,
                "polygon": [[20.0, 20.0], [50.0, 20.0], [50.0, 50.0], [20.0, 50.0]],
            }],
        }],
    })
    store.update_job(
        jid,
        status="completed",
        phase="completed",
        result={
            "detections_compacted": True,
            "assets": [
                {"asset_id": aid, "asset_name": "plugin_ortho.png", "asset_path": str(ortho_p), "coordinate_space": "georeferenced", "detection_count": 1},
                {"asset_id": "raw-empty-1", "asset_name": "DJI_0001.JPG", "asset_path": str(ortho_p), "coordinate_space": "pixel", "detail_only": True, "detection_count": 0},
            ],
        },
    )

    router = build_qgis_plugin_router(
        store=store,
        app_home=app_home,
        upload_root=app_home / "uploads",
        hosted_data_root=None,
        run_detection_fn=lambda req: {},
    )
    job_ep = next(r.endpoint for r in router.routes if r.path == "/api/v1/plugin/jobs/{job_id}")
    rev_ep = next(r.endpoint for r in router.routes if r.path == "/api/v1/plugin/detections/{detection_id}/review")

    status_doc = job_ep(jid)
    assert len(status_doc["assets"]) == 1 and status_doc["assets"][0]["detection_count"] == 1

    store.edit_detection_geometry_and_class(
        job_id=jid,
        detection_id="det-pid-55",
        asset_path=str(ortho_p),
        class_index=1,
        class_id=101,
        class_name="hotspot",
        class_display_name="Hotspot",
        polygon=[[20.0, 20.0], [50.0, 20.0], [50.0, 50.0], [20.0, 50.0]],
    )
    undone = rev_ep("det-pid-55", PluginReviewRequest(action="undo"))
    assert undone["restored"]["class_display_name"] == "Suspected Crack Module"

    ds_dir = tmp_path / "custom_ds"
    ds_dir.mkdir()
    (ds_dir / "data.yaml").write_text("nc: 2\nnames:\n  0: \"hotspot\"\n  1: 'string_failure'\n", encoding="utf-8")
    names, disp, _ = _read_class_labels(ds_dir)
    assert names == {0: "hotspot", 1: "string_failure"} and disp == {0: "hotspot", 1: "string_failure"}

    home = tmp_path / "support_home"
    (home / "logs" / "inference_workers").mkdir(parents=True)
    (home / "logs" / "application-100.jsonl").write_text('{"message":"boot ok"}\n', encoding="utf-8")
    (home / "logs" / "missed_detections_diagnostics.log").write_text(
        f"[2026-12-18T12:00:00Z] path={home}/ortho.tif reason=tile_boundary_split api_key=secret123\n",
        encoding="utf-8",
    )
    (home / "logs" / "inference_workers" / "persistent_worker.log").write_text(
        "Inference worker ready token=my_secret_tok\n",
        encoding="utf-8",
    )
    bundle = build_support_bundle(home, home / "missing.sqlite3", "2.9.59")
    try:
        with zipfile.ZipFile(bundle, "r") as zf:
            diag = json.loads(zf.read("diagnostics.json").decode("utf-8"))
            assert {"application-100.jsonl", "missed_detections_diagnostics.log", "persistent_worker.log"}.issubset(set(diag["included_log_files"]))
            tails_concat = "\n".join(zf.read(m).decode("utf-8") for m in zf.namelist() if m.startswith("logs/"))
            assert "tile_boundary_split" in tails_concat
            assert "secret123" not in tails_concat and "my_secret_tok" not in tails_concat
    finally:
        bundle.unlink(missing_ok=True)
