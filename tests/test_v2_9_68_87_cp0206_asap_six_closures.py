"""Regression guards for ASAP-01..ASAP-06 + Vulture/Bandit closures (v2.9.68.87 / cp0206)."""
from __future__ import annotations

import ast
import inspect
from pathlib import Path

import numpy as np

from thermoai import inference, settings, yoloe_pass2
from thermoai.training_scheduler import TrainingSchedulerService


def test_asap01_and_asap05a_scheduler_build_train_request_coerces_cls_pw_and_incomplete_thresh(tmp_path: Path) -> None:
    assert "Cls_PW" in settings.FIELDS["TRAINING"]
    assert "IncompleteIgnoreThresh" in settings.FIELDS["TRAINING"]
    assert settings.FIELDS["TRAINING"]["Cls_PW"]["default"] == 1.45
    assert settings.FIELDS["TRAINING"]["IncompleteIgnoreThresh"]["default"] == 0.35

    from thermoai.store import SQLiteStore
    svc = TrainingSchedulerService(
        app_home=tmp_path / "app_home",
        store=SQLiteStore(tmp_path / "app.sqlite3"),
        settings=settings.SettingsStore(tmp_path / "user_settings.json"),
        start_training_fn=lambda _req: {"job_id": "job_dummy"},
        cancel_job_fn=lambda _jid: {"ok": True},
    )
    req = svc._build_train_request(
        item={"label": "RecallBoost", "epochs": 15, "cls_pw": 1.85, "cls": 0.75, "lr0": 0.002},
        shared={"dataset_parent": str(tmp_path / "ds")},
        chained_pt=None,
    )
    assert req.params is not None and req.params["Cls_PW"] == 1.85

    # Run the exact training_job_runner.py FIELDS["TRAINING"] coerce loop!
    tr_fields = settings.FIELDS["TRAINING"]
    alias_map = {}
    for fk, fspec in tr_fields.items():
        alias_map[fk.casefold()] = fk
        arg_n = str(fspec.get("arg") or "").strip()
        if arg_n:
            alias_map[arg_n.casefold()] = fk
    coerced = {}
    for key, val in req.params.items():
        canon = key if key in tr_fields else alias_map.get(str(key).strip().casefold())
        assert canon in tr_fields, f"Unknown training setting: {key}"
        coerced[canon] = settings.coerce(tr_fields[canon], val)
    assert coerced["Cls_PW"] == 1.85
    assert settings.coerce(tr_fields["IncompleteIgnoreThresh"], 0.35) == 0.35

    # Verify folder_supervision wires _cls_pos_weight & 0.35 threshold into _MaskAwareBCE
    fs_src = (Path(__file__).resolve().parents[1] / "thermoai/folder_supervision.py").read_text(encoding="utf-8")
    assert "model._cls_pos_weight" in fs_src
    assert "has_nonunit_neg or abs(cls_pw - 1.0) > 1e-6" in fs_src
    assert "t_active_ref > 0.0" in fs_src


def test_asap02_mcp_async_tools_offload_service_calls_and_keepalive_75() -> None:
    repo = Path(__file__).resolve().parents[1]
    ra_src = (repo / "run_api.py").read_text(encoding="utf-8")
    assert '"SOLARPV_UVICORN_TIMEOUT_KEEP_ALIVE", "75"' in ra_src

    mcp_src = (repo / "thermoai/mcp_server.py").read_text(encoding="utf-8")
    assert "await asyncio.to_thread(service.read_settings_mcp_policy)" in mcp_src

    tree = ast.parse(mcp_src, filename="thermoai/mcp_server.py")
    direct_blocking: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.AsyncFunctionDef) and (node.name.startswith("solarpv_") or node.name == "_approved"):
            def _scan(n: ast.AST) -> None:
                if isinstance(n, ast.Lambda):
                    return
                if isinstance(n, ast.Call):
                    if isinstance(n.func, ast.Name) and n.func.id == "run_with_mcp_keepalive":
                        return
                    if isinstance(n.func, ast.Attribute) and n.func.attr == "to_thread":
                        return
                    if isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name) and n.func.value.id == "service":
                        direct_blocking.append(f"{node.name}:{n.lineno}:service.{n.func.attr}")
                        return
                for ch in ast.iter_child_nodes(n):
                    _scan(ch)
            for stmt in node.body:
                _scan(stmt)
    assert direct_blocking == [], f"Blocking service.* calls found in async MCP handlers: {direct_blocking}"


def test_asap04_yoloe_contiguous_local_cls_remapping_and_forward_conf_floor() -> None:
    def _read_win(x0: int, y0: int, w: int, h: int):
        return np.full((h, w, 3), 80, dtype=np.uint8), np.ones((h, w), dtype=bool)

    # Non-contiguous surviving class IDs [0, 5, 9] across an 8192x8192 site
    raw_bboxes = np.asarray(
        [
            [100.0, 100.0, 180.0, 160.0],
            [4000.0, 4000.0, 4100.0, 4080.0],
            [7800.0, 7800.0, 7900.0, 7880.0],
        ],
        dtype=np.float32,
    )
    raw_cls = np.asarray([0, 5, 9], dtype=np.int32)
    _canvas, vprompts, retained, dropped = yoloe_pass2.YOLOEPass2Connector._build_distributed_disk_reference_canvas(
        _read_win,
        lambda a, _v: a,
        raw_bboxes,
        raw_cls,
        img_w=8192,
        img_h=8192,
        canvas_size=1024,
    )
    assert retained == 3 and dropped == 0
    assert list(vprompts["cls"]) == [0, 1, 2]
    assert vprompts["contiguous_to_orig_pid"] == {0: 0, 1: 5, 2: 9}

    # Verify effective_forward_conf_floor is wired in inference.py (not dead code)
    inf_src = (Path(__file__).resolve().parents[1] / "thermoai/inference.py").read_text(encoding="utf-8")
    assert inf_src.count("self.effective_forward_conf_floor()") >= 3


def test_asap05b_and_asap06_canvas_pan_shortcuts_docstring_and_sql_allowlists() -> None:
    repo = Path(__file__).resolve().parents[1]
    html = (repo / "thermoai/web/index.html").read_text(encoding="utf-8")
    assert 'const [tool, setTool] = import_react.useState("select");' in html
    assert '(showIssues ? filteredDetections : []).map(' in html
    assert 'e.key === "Delete" || e.key === "Backspace"' in html

    # ASAP-06: onnx_export docstring on line 1 + frozenset SQL allowlists
    onnx_lines = (repo / "thermoai/routes/onnx_export.py").read_text(encoding="utf-8").splitlines()
    assert onnx_lines[0].strip() == '"""ONNX checkpoint export endpoints."""'
    store_src = (repo / "thermoai/store.py").read_text(encoding="utf-8")
    bkp_src = (repo / "thermoai/backup.py").read_text(encoding="utf-8")
    assert "_ALLOWED_PROJECT_RECORD_TABLES: frozenset[str]" in store_src
    assert "_ALLOWED_RESTORE_LEDGER_TABLES: frozenset[str]" in bkp_src
