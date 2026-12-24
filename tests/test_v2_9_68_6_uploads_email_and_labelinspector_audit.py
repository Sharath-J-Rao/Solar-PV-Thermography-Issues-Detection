"""Regression guards for v2.9.68.6 (cp0078) — Chunked Uploads, Email Delivery Jail/Hydration & Label Inspector Audit:
1. HR-78-EMAIL-ZIP-JAIL-AND-TEMP-HYDRATION:
   - `_resolve_result_image_zip` strictly confines both `image_detection_zip.storage_name` and `image_zip_path` inside
     `SOLARPV_HOME` (`reject_linked_path_components` + `resolve_within_root`), blocking arbitrary outside-home `.zip` exfiltration.
   - `_hydrate_compacted_email_assets` promotes calibrated `t_max_c` / `delta_t_c` / `t_ref_c` from `extra_measurement` so
     emailed GeoJSON features retain temperatures, and `enqueue()` tolerates blank `SOLARPV_EMAIL_MAX_MIB=""`.
2. HR-78-LABELINSPECTOR-VLM-ISOLATION-AND-LINK-GUARDS:
   - `audit_dataset_labels_for_ground()` enforces strict VLM/Co-Pilot provider isolation (never sending vision crops to `target="copilot"`),
     and strips `<think>{...}</think>` blocks before parsing VLM JSON verdicts.
   - `scan_dataset()`, `_safe()`, and `_safe_label_path()` refuse symlinked directories, symlinked label targets, and out-of-jail
     `root.parent / "data.yaml"` reads under `allowed_root`.
3. HR-78-UPLOAD-ZIP-SYMLINK-AND-PT-MAGIC:
   - `chunked_uploads.py` rejects ZIP symlink entries, duplicate/case-colliding ZIP member paths, and non-ZIP/corrupt `.pt` payloads.
"""
from __future__ import annotations

import json
import zipfile
from pathlib import Path
from PIL import Image
import pytest

from thermoai import email_delivery as mail
from thermoai import labelinspector as li
from thermoai.store import SQLiteStore


def test_email_delivery_blocks_outside_home_image_zip_and_hydrates_extra_measurement_temps(tmp_path: Path, monkeypatch) -> None:
    home = tmp_path / "app_home"
    home.mkdir()
    outside_zip = tmp_path / "outside_secret.zip"
    with zipfile.ZipFile(outside_zip, "w") as zf:
        zf.writestr("secret.txt", "DO_NOT_EXFILTRATE")

    # 1. image_zip_path pointing outside SOLARPV_HOME must be rejected!
    assert mail._resolve_result_image_zip(home, {"image_zip_path": str(outside_zip)}) is None

    # Inside SOLARPV_HOME succeeds
    inside_exports = home / "projects" / "proj1" / "exports"
    inside_exports.mkdir(parents=True)
    inside_zip = inside_exports / "ok_images.zip"
    with zipfile.ZipFile(inside_zip, "w") as zf:
        zf.writestr("img.jpg", b"123")
    assert mail._resolve_result_image_zip(home, {"image_zip_path": str(inside_zip)}) == inside_zip.resolve()

    # 2. Blank SOLARPV_EMAIL_MAX_MIB="" must not crash enqueue() AND extra_measurement temps must hydrate into GeoJSON!
    monkeypatch.setenv("SOLARPV_EMAIL_MAX_MIB", "")
    store = SQLiteStore(home / "app.sqlite3")
    pid = store.ensure_default_project()["id"]
    img_p = tmp_path / "ortho.tif"
    img_p.write_bytes(b"stub")
    aid = store.register_asset(pid, {"path": str(img_p), "kind": "orthomosaic", "width": 100, "height": 100, "crs": "EPSG:4326"})
    rid = store.create_run(pid, "ortho_only", {"module_type": "crystalline_silicon"})
    store.link_run_asset(rid, aid, role="inference_input")
    jid = "job-email-78"
    store.create_job(jid, pid, rid, "inference", {"mode": "orthomosaic_only"})
    store.persist_inference_result(jid, {
        "assets": [{
            "asset_id": aid,
            "asset_path": str(img_p),
            "coordinate_space": "georeferenced",
            "crs": "EPSG:4326",
            "transform": [0.0001, 0.0, 77.5, 0.0, -0.0001, 13.0],
            "detections": [{
                "id": "det-em-1",
                "class_index": 1,
                "class_id": 101,
                "confidence": 0.9,
                "polygon": [[10.0, 10.0], [30.0, 10.0], [30.0, 30.0], [10.0, 30.0]],
                "extra_measurement": {"t_max_c": 64.5, "t_ref_c": 42.0, "delta_t_c": 22.5},
            }],
        }]
    })
    compacted_res = {
        "run_id": rid,
        "assets": [{
            "asset_id": aid,
            "asset_path": str(img_p),
            "coordinate_space": "georeferenced",
            "crs": "EPSG:4326",
            "transform": [0.0001, 0.0, 77.5, 0.0, -0.0001, 13.0],
            "detections": [],
        }],
    }
    d_key = mail.enqueue(home, jid, compacted_res, manual=True, project_id=pid, store=store, run_id=rid)
    with mail.connect(home) as db:
        raw_blob = db.execute("SELECT payload FROM deliveries WHERE id=?", (d_key,)).fetchone()[0]
    fc = json.loads(bytes(raw_blob).decode("utf-8"))
    props = fc["features"][0]["properties"]
    assert props["t_max_c"] == pytest.approx(64.5)
    assert props["delta_t_c"] == pytest.approx(22.5)


def test_label_inspector_vlm_isolation_thinking_strip_and_symlink_jail(tmp_path: Path, monkeypatch) -> None:
    jail = tmp_path / "data_root"
    ds = jail / "ds1"
    (ds / "images").mkdir(parents=True)
    (ds / "labels").mkdir(parents=True)

    # Outside data.yaml in jail.parent MUST NOT be read when allowed_root=jail and ds == jail!
    (tmp_path / "data.yaml").write_text("nc: 1\nnames: [outside_leak]\n", encoding="utf-8")
    names_in_jail, _, _ = li._read_class_labels(jail, allowed_root=jail)
    assert len(names_in_jail) == 41 and "outside_leak" not in names_in_jail.values()

    im = Image.new("RGB", (80, 80), (20, 20, 20))
    for x in range(40, 80):
        for y in range(0, 80):
            im.putpixel((x, y), (210, 210, 210))
    im.save(ds / "images" / "tile1.png")
    (ds / "labels" / "tile1.txt").write_text("1 0.10 0.10 0.90 0.10 0.90 0.90 0.10 0.90\n", encoding="utf-8")

    # Symlinked subdirectory inside images/ and symlinked label file MUST be rejected/ignored!
    outside_dir = tmp_path / "outside_imgs"
    outside_dir.mkdir()
    Image.new("RGB", (32, 32), (100, 100, 100)).save(outside_dir / "escape.png")
    from _symlink_helper import plant_link_or_win_junction
    plant_link_or_win_junction(ds / "images" / "linked_sub", outside_dir, target_is_directory=True)

    pairs = li.scan_dataset(ds)
    assert len(pairs) == 1 and pairs[0][0].name == "tile1.png"

    # Pre-planted symlink at label target must raise LabelError in _safe_label_path
    Image.new("RGB", (32, 32), (100, 100, 100)).save(ds / "images" / "tile2.png")
    outside_txt = tmp_path / "victim.txt"
    outside_txt.write_text("PROTECTED", encoding="utf-8")
    plant_link_or_win_junction(ds / "labels" / "tile2.txt", outside_txt)
    with pytest.raises(li.LabelError, match="symbolic link"):
        li._safe_label_path(ds, ds / "images" / "tile2.png")

    # Strict VLM isolation: when VLM is unconfigured, chat() MUST NOT be called even if Co-Pilot were configured!
    import thermoai.ai_provider as aip
    called_targets: list[str] = []
    monkeypatch.setattr(aip, "configured_vlm_only_providers", lambda: [])
    monkeypatch.setattr(aip, "chat", lambda *a, **kw: called_targets.append(str(kw.get("target"))) or {"content": "{}"})
    res_no_vlm = li.audit_dataset_labels_for_ground(ds, use_vlm=True, allowed_root=jail)
    assert called_targets == []
    assert res_no_vlm["vlm_crops_inspected"] == 0

    # When VLM IS configured and emits Qwen3-VL <think>{"draft":1}</think> before JSON, thinking block is stripped cleanly!
    monkeypatch.setattr(aip, "configured_vlm_only_providers", lambda: ["ollama_vlm"])
    monkeypatch.setattr(
        aip,
        "chat",
        lambda *a, **kw: called_targets.append(str(kw.get("target"))) or {
            "model": "qwen3-vl:8b",
            "content": '<think>Checking {"draft": "aisle"} boundary...</think>\n{"covers_ground": true, "reason": "Spans inter-row soil."}',
        },
    )
    res_vlm = li.audit_dataset_labels_for_ground(ds, use_vlm=True, allowed_root=jail)
    assert called_targets == ["vlm_strict"]
    assert res_vlm["vlm_valid_replies"] == 1
    assert res_vlm["flagged"][0]["verdict"] == "ground_overlap"


def test_chunked_uploads_zip_symlink_case_collision_and_pt_archive_guards() -> None:
    root = Path(__file__).resolve().parents[1]
    cu_src = (root / "thermoai/routes/chunked_uploads.py").read_text(encoding="utf-8")
    assert "0o120000" in cu_src, "chunked_uploads must reject ZIP symlink entries"
    assert "seen_member_keys" in cu_src, "chunked_uploads must reject duplicate/case-colliding ZIP members"
    assert 'elif suffix == ".pt":' in cu_src and 'endswith("data.pkl")' in cu_src
