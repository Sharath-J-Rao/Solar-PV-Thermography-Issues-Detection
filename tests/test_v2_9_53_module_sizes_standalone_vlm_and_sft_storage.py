"""Regression tests for SolarPV v2.9.59:
1. Multi-module string / tracker / table classes (5, 6, 10, 20, 14, 33) are unconditionally exempt
   from single-module physical size filtering, while Module Short Circuit (4) stays single-module-sized.
2. VLM SFT + RAG packages are saved persistently on disk under `<SOLARPV_HOME>/vlm_sft_packages/<project_id>/`
   (including on GeoTIFFs without rasterio) and listed in Settings -> Application Data & Storage Folder Map.
3. VLM Review is strictly separated from AI Co-Pilot (`/api/v1/vlm/chat`, `configured_vlm_only_providers`),
   survives local Ollama `qwen2.5vl:7b` HTTP 400 rejections on `/v1/chat/completions` via toolless + native
   `/api/chat` (`images: [base64]`) fallback, supports `/clear`, and handles operator teaching
   (`"this is a tracker malfunction, save it to your memory"`) end-to-end.
"""
from __future__ import annotations

import io
import json
import urllib.error
import uuid
import zipfile
from pathlib import Path

import numpy as np
import tifffile


def test_multi_module_string_tracker_table_exempt_while_module_short_circuit_stays_module_sized() -> None:
    from thermoai.inference import (
        _NON_MODULE_SIZED_CLASS_INDICES,
        _pixel_to_local_metres_matrix,
        filter_detections_by_module_dimensions,
    )
    from thermoai.obb import OBBDetection

    for exempt_idx in (5, 6, 10, 14, 20, 33):
        assert exempt_idx in _NON_MODULE_SIZED_CLASS_INDICES
    assert 4 not in _NON_MODULE_SIZED_CLASS_INDICES

    mat = _pixel_to_local_metres_matrix((0.05, 0.0, 500000.0, 0.0, -0.05, 1435000.0), "EPSG:32643", width=2000, height=2000)
    dims = [{"name": "Standard PV", "width_m": 2.3, "height_m": 1.1}]

    narrow_string_hot = OBBDetection(((10.0, 10.0), (200.0, 10.0), (200.0, 18.0), (10.0, 18.0)), 0.88, 5)
    narrow_string_sc = OBBDetection(((10.0, 30.0), (200.0, 30.0), (200.0, 38.0), (10.0, 38.0)), 0.86, 6)
    tilted_tracker = OBBDetection(((10.0, 50.0), (300.0, 50.0), (300.0, 58.0), (10.0, 58.0)), 0.91, 10)
    tilted_table_dis = OBBDetection(((10.0, 70.0), (300.0, 70.0), (300.0, 78.0), (10.0, 78.0)), 0.89, 20)
    small_combiner = OBBDetection(((10.0, 90.0), (18.0, 90.0), (18.0, 98.0), (10.0, 98.0)), 0.85, 33)

    sliver_mod_sc = OBBDetection(((10.0, 120.0), (18.0, 120.0), (18.0, 166.0), (10.0, 166.0)), 0.84, 4)
    full_mod_sc = OBBDetection(((40.0, 120.0), (62.0, 120.0), (62.0, 166.0), (40.0, 166.0)), 0.92, 4)

    kept = filter_detections_by_module_dimensions(
        [narrow_string_hot, narrow_string_sc, tilted_tracker, tilted_table_dis, small_combiner, sliver_mod_sc, full_mod_sc],
        dims,
        pixel_to_metres_matrix=mat,
        include_multi_module_classes=True,
    )
    assert kept == [narrow_string_hot, narrow_string_sc, tilted_tracker, tilted_table_dis, small_combiner, full_mod_sc]


def test_persistent_vlm_sft_packages_folder_and_folder_map_entry(tmp_path: Path) -> None:
    from thermoai.folder_map import build_application_folder_map
    from thermoai.hybrid_pipeline import export_vlm_sft_and_rag_package
    from thermoai.routes.detection_exports import build_router as build_exports_router
    from thermoai.settings import SettingsStore
    from thermoai.store import SQLiteStore

    app_home = tmp_path / "app_home"
    app_home.mkdir(parents=True)
    store = SQLiteStore(app_home / "data" / "app.sqlite3")
    settings = SettingsStore(app_home / "user_settings.json")
    pid = store.ensure_default_project()["id"]

    tif_path = tmp_path / "site_thermal.tif"
    img_arr = np.full((240, 320, 3), 110, dtype=np.uint8)
    img_arr[60:140, 80:160] = (245, 200, 150)
    tifffile.imwrite(tif_path, img_arr)

    aid = store.register_asset(pid, {"path": str(tif_path), "kind": "raster", "width": 320, "height": 240})
    rid = store.create_run(pid, "ortho_only", {"module_type": "crystalline_silicon"})
    store.link_run_asset(rid, aid, role="inference_input")
    jid = "job-sft-53"
    store.create_job(jid, pid, rid, "inference", {"mode": "orthomosaic_only", "module_type": "crystalline_silicon"})
    res_doc = {
        "module_type": "crystalline_silicon",
        "assets": [{
            "asset_id": aid,
            "asset_path": str(tif_path),
            "coordinate_space": "pixel",
            "width": 320,
            "height": 240,
            "detections": [{
                "id": "det-sft-001",
                "class_index": 10,
                "class_id": 110,
                "class_name": "tracker_malfunction",
                "class_display_name": "Tracker Malfunction",
                "confidence": 0.91,
                "review_status": "confirmed",
                "polygon": [[80.0, 60.0], [160.0, 60.0], [160.0, 140.0], [80.0, 140.0]],
                "delta_t_c": 8.4,
                "t_max_c": 56.2,
            }],
        }],
    }
    store.persist_inference_result(jid, res_doc)
    store.update_job(jid, status="completed", phase="completed", result=res_doc)

    zip_path = export_vlm_sft_and_rag_package(store=store, app_home=app_home, project_id=pid, job_id=jid)
    assert zip_path.is_file()
    assert zip_path.parent == (app_home / "vlm_sft_packages" / pid)
    with zipfile.ZipFile(zip_path, "r") as zf:
        names = set(zf.namelist())
        assert {
            "qwen2_5_vl_sharegpt_sft.jsonl",
            "openai_vision_finetune.jsonl",
            "rag_knowledge_base.json",
            "train_vlm_lora.py",
            "images/sample_00001.jpg",
        }.issubset(names)

    de_src = (Path(__file__).resolve().parents[1] / "thermoai/routes/detection_exports.py").read_text(encoding="utf-8")
    sft_route_block = de_src.split("def download_vlm_sft_and_rag_zip", 1)[1]
    assert "unlink(" not in sft_route_block

    router = build_exports_router(store=store, app_home=app_home, state=None)
    list_ep = next(r.endpoint for r in router.routes if r.path == "/api/v1/vlm/sft-packages")
    listed = list_ep()
    assert listed["count"] == 1
    assert listed["packages"][0]["path"] == str(zip_path.resolve())

    fmap = build_application_folder_map(app_home=app_home, settings=settings, store=store)
    by_key = {it["key"]: it for it in fmap["items"]}
    assert "vlm_sft_packages" in by_key
    assert by_key["vlm_sft_packages"]["path"] == str((app_home / "vlm_sft_packages" / pid).resolve())
    assert by_key["vlm_sft_packages"]["exists"] is True


def test_standalone_vlm_separation_ollama_400_fallback_and_memory_teaching(tmp_path: Path, monkeypatch) -> None:
    import socket
    import thermoai.ai_provider as ap
    from thermoai.auth import required_role_for_request
    from thermoai.hybrid_pipeline import HybridRAGStore
    from thermoai.settings import SettingsStore
    from thermoai.store import SQLiteStore
    from thermoai.vlm_review import VLMReviewLedger
    from thermoai.vlm_service import (
        consume_vlm_pending_action,
        execute_vlm_approved_action,
        get_vlm_conversation_messages,
        handle_standalone_vlm_chat,
    )

    for env_k in (
        "SOLARPV_AI_PROVIDER", "SOLARPV_AI_MODEL", "SOLARPV_AI_API_KEY", "SOLARPV_AI_BASE_URL",
        "SOLARPV_VLM_PROVIDER", "SOLARPV_VLM_MODEL", "SOLARPV_VLM_API_KEY", "SOLARPV_VLM_BASE_URL",
        "SOLARPV_VLM_ALLOW_COPILOT_FALLBACK",
    ):
        monkeypatch.delenv(env_k, raising=False)

    app_home = tmp_path / "app_home"
    app_home.mkdir(parents=True)
    store = SQLiteStore(app_home / "data" / "app.sqlite3")
    settings = SettingsStore(app_home / "user_settings.json")

    class _MemSecret:
        def __init__(self, val: str = ""): self.val = val
        def get(self) -> str: return self.val

    # Give the mocked public provider a public address without depending on external DNS.
    monkeypatch.setattr(socket, "getaddrinfo", lambda host, *args, **kwargs: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("104.18.7.192", 443))] if host == "api.openai.com" else [])
    # 1. Configure ONLY AI Co-Pilot -> VLM Review MUST remain unconfigured (strict separation!)
    settings.update({"AI_COPILOT": {"Provider": "openai", "Model": "gpt-4o-mini"}})
    ap.configure_fallback(settings, _MemSecret("sk-copilot-only"), _MemSecret(""))
    assert len(ap.configured_providers(target="copilot")) == 1
    assert ap.configured_vlm_only_providers() == []

    # 2. Configure dedicated local VLM (`qwen2.5vl:7b` on Ollama `http://127.0.0.1:11434/v1`)
    settings.update({"VLM": {"Provider": "local", "Model": "qwen2.5vl:7b", "BaseUrl": "http://127.0.0.1:11434/v1"}})
    vlm_provs = ap.configured_vlm_only_providers()
    assert len(vlm_provs) == 1
    assert vlm_provs[0].name == "local" and vlm_provs[0].model == "qwen2.5vl:7b"

    assert required_role_for_request("POST", "/api/v1/vlm/chat") == "reviewer"
    assert required_role_for_request("POST", "/api/v1/vlm/actions/execute") == "reviewer"

    # 3. Simulate Ollama rejecting `/v1/chat/completions` with HTTP 400 and accepting native `/api/chat`!
    seen_urls: list[str] = []
    seen_native_payloads: list[dict] = []

    class _FakeResp:
        def __init__(self, obj: dict):
            self._raw = json.dumps(obj).encode("utf-8")
        def read(self, _n: int = -1) -> bytes:
            return self._raw
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def _fake_open_provider_request(req, *, timeout: float = 90.0):
        seen_urls.append(req.full_url)
        if req.full_url.endswith("/v1/chat/completions"):
            err_body = io.BytesIO(b'{"error":{"message":"qwen2.5vl:7b rejected OpenAI multimodal/tools payload"}}')
            raise urllib.error.HTTPError(req.full_url, 400, "Bad Request", hdrs=None, fp=err_body)
        if req.full_url.endswith("/api/chat"):
            body = json.loads(req.data.decode("utf-8"))
            seen_native_payloads.append(body)
            return _FakeResp({
                "message": {
                    "role": "assistant",
                    "content": (
                        "The 20%-padded thermal crop shows an entire tracker row uniformly warmer than adjacent tables, "
                        "matching a Tracker Malfunction rather than a single-cell hotspot.\n"
                        "```json\n"
                        '{"verdict": "reclassify", "suggested_class": "tracker_malfunction", '
                        '"pattern_summary": "Full-row uniform thermal elevation from stuck tracker stow angle", "confidence": 0.94}\n'
                        "```"
                    ),
                }
            })
        raise AssertionError(f"Unexpected URL: {req.full_url}")

    monkeypatch.setattr(ap, "_open_provider_request", _fake_open_provider_request)

    pid = store.ensure_default_project()["id"]
    tif_path = tmp_path / "ortho_vlm.tif"
    arr = np.full((300, 300, 3), 95, dtype=np.uint8)
    arr[80:220, 130:155] = (245, 190, 80)
    tifffile.imwrite(tif_path, arr)

    aid = store.register_asset(pid, {"path": str(tif_path), "kind": "raster", "width": 300, "height": 300})
    rid = store.create_run(pid, "ortho_only", {"module_type": "crystalline_silicon"})
    store.link_run_asset(rid, aid, role="inference_input")
    jid = "job-vlm-53"
    store.create_job(jid, pid, rid, "inference", {"mode": "orthomosaic_only", "module_type": "crystalline_silicon"})
    res_doc = {
        "module_type": "crystalline_silicon",
        "assets": [{
            "asset_id": aid,
            "asset_path": str(tif_path),
            "coordinate_space": "pixel",
            "width": 300,
            "height": 300,
            "detections": [{
                "id": "det-focus-001",
                "class_index": 1,
                "class_id": 101,
                "class_name": "hotspot",
                "class_display_name": "Hotspot",
                "confidence": 0.722,
                "review_status": "needs_review",
                "polygon": [[130.0, 80.0], [155.0, 80.0], [155.0, 220.0], [130.0, 220.0]],
                "delta_t_c": 6.8,
                "t_max_c": 51.4,
                "t_min_c": 44.6,
            }],
        }],
    }
    store.persist_inference_result(jid, res_doc)
    store.update_job(jid, status="completed", phase="completed", result=res_doc)

    ledger = VLMReviewLedger(app_home / "vlm_review_proposals.sqlite3")
    conv_id = str(uuid.uuid4())

    clr_res = handle_standalone_vlm_chat(
        store=store, app_home=app_home, vlm_review_ledger=ledger,
        conversation_id=conv_id, message="/clear", job_id=jid, focused_detection_id="det-focus-001",
    )
    assert clr_res["cleared"] is True
    assert len(seen_urls) == 0

    chat_res = handle_standalone_vlm_chat(
        store=store,
        app_home=app_home,
        vlm_review_ledger=ledger,
        conversation_id=conv_id,
        message="this is a tracker malfunction, save it to your memory",
        job_id=jid,
        focused_detection_id="det-focus-001",
    )
    assert any(u.endswith("/v1/chat/completions") for u in seen_urls)
    assert any(u.endswith("/api/chat") for u in seen_urls)
    assert len(seen_native_payloads) == 1
    user_ollama_msg = seen_native_payloads[0]["messages"][-1]
    assert "images" in user_ollama_msg and len(user_ollama_msg["images"]) == 1 and len(user_ollama_msg["images"][0]) > 100

    assert "Tracker Malfunction" in chat_res["reply"]
    tools_staged = [a["tool"] for a in chat_res["pending_actions"]]
    assert tools_staged == ["reclassify_detection", "save_visual_pattern"]

    assert store.get_ai_chat_messages(conv_id) == []
    assert len(get_vlm_conversation_messages(ledger.path, conv_id)) == 2

    for act in chat_res["pending_actions"]:
        consumed = consume_vlm_pending_action(ledger.path, token=act["token"], conversation_id=conv_id)
        assert consumed is not None
        t_name, t_args = consumed
        execute_vlm_approved_action(
            name=t_name,
            arguments=t_args,
            conversation_id=conv_id,
            store=store,
            app_home=app_home,
            vlm_review_ledger=ledger,
        )

    updated_det = store.list_detections_page(rid, limit=10)["items"][0]
    assert updated_det["class_name"] == "tracker_malfunction"
    assert updated_det["review_status"] == "confirmed"

    saved_patterns = ledger.list_patterns(pid)
    assert len(saved_patterns) == 1
    assert saved_patterns[0]["target_class_name"] == "tracker_malfunction"

    rag_rules = HybridRAGStore(app_home).list_rules(pid)
    assert any(r.get("standard") == "VLM Memory" and "tracker_malfunction" in (r.get("classes") or []) for r in rag_rules)
