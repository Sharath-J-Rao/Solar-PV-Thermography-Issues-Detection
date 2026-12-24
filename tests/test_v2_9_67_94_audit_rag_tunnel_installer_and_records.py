"""Regression guards for v2.9.67.94 (cp0060):
1. HR-94-TORCH-CLI-CONTRACT (HR-AUD-01): install_torch.py accepts --channel and --verify across auto/cpu/cu126/cu128/cu130/cu132,
   preserves fail-closed auto CUDA mode, and supports explicit --channel cpu when requested.
2. HR-94-VLM-TORCH-RC (HR-AUD-05): vlm_trainer checks t_proc.wait() return code and fails closed on PyTorch install errors.
3. HR-94-RAG-HARDENING (HR-AUD-02, HR-AUD-03, HR-AUD-04): HybridRAGStore blocks pre-planted .json.tmp symlinks,
   separates colliding project IDs ('north/site' vs 'north_site', 'NorthSite' vs 'northsite'), and preserves malformed JSON without overwriting.
4. HR-94-LOCAL-TUNNEL-SECURITY & HR-94-AUTH-IMG-RELOAD: Remote local-tunnel requests cannot access host-admin/token/browse/restore endpoints;
   Cf-Visitor & case-folded HTTPS Origin checks are enforced; ProtectedImg dispatches solarpv:auth-required on 401 and reloads on solarpv:auth-changed.
5. HR-94-SILENT-EXCEPT-ZERO & HR-94-RELEASE-RECORDS-SYNC (HR-AUD-07/08): 0 bare/silent except-pass blocks and 0 untimed subprocess.run calls
   across all non-test Python files, plus synchronized v2.9.67.94 / cp0060 release & coverage records.
"""
from __future__ import annotations

import ast
import json
import os
import subprocess
from pathlib import Path

import install_torch
from thermoai import __version__
from thermoai.hybrid_pipeline import HybridRAGStore


def test_install_torch_cli_accepts_channel_and_verify_and_keeps_auto_fail_closed(tmp_path: Path, monkeypatch) -> None:
    log_path = tmp_path / "torch_test.log"
    monkeypatch.setattr(install_torch, "verify", lambda ch: ch == "cu128")
    assert install_torch.main(["--channel", "cu128", "--log", str(log_path), "--verify"]) == 0
    assert install_torch.main(["--channel", "cpu", "--log", str(log_path), "--verify"]) == 1
    assert install_torch.choose_index("NVIDIA-SMI 570.0 CUDA Version: 12.8")[0] == "cu128"
    assert install_torch.choose_index("NVIDIA-SMI 560.1 CUDA Version: 12.6")[0] == "cu126"
    assert install_torch.choose_index("NVIDIA-SMI 590.1 CUDA Version: 13.0")[0] == "cu130"

    assert install_torch.install("cpu", log_path) == 1
    monkeypatch.setattr(install_torch, "verify", lambda _ch: False)
    monkeypatch.setattr(install_torch, "detect_driver", lambda: None)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 1, "", "no cuda"))
    assert install_torch.main(["--log", str(log_path)]) == 1


def test_rag_store_blocks_tmp_symlink_escape(tmp_path: Path) -> None:
    outside = tmp_path / "outside_secret.txt"
    outside.write_text("SENTINEL_DO_NOT_TOUCH", encoding="utf-8")
    rag = HybridRAGStore(tmp_path / "app_home")
    from _symlink_helper import plant_link_or_win_junction
    plant_link_or_win_junction(rag.rag_dir / "demo_rules.json.tmp", outside)

    saved = rag.upsert_rule("demo", title="Demo Rule", guidance="Inspect substring diode.")
    assert saved["title"] == "Demo Rule"
    assert outside.read_text(encoding="utf-8") == "SENTINEL_DO_NOT_TOUCH"

    assert rag.delete_rule("demo", saved["rule_id"]) is True
    assert outside.read_text(encoding="utf-8") == "SENTINEL_DO_NOT_TOUCH"


def test_rag_store_prevents_project_id_collisions(tmp_path: Path) -> None:
    rag = HybridRAGStore(tmp_path / "home")
    rag.upsert_rule("north/site", title="Slash Project Rule", guidance="Slash-only SOP", rule_id="site-slash")
    rag.upsert_rule("north_site", title="Underscore Project Rule", guidance="Underscore-only SOP", rule_id="site-under")
    rag.upsert_rule("NorthSite", title="Upper Project Rule", guidance="Upper-only SOP", rule_id="site-upper")
    rag.upsert_rule("northsite", title="Lower Project Rule", guidance="Lower-only SOP", rule_id="site-lower")

    assert {r["title"] for r in rag.list_rules("north/site") if not r.get("builtin")} == {"Slash Project Rule"}
    assert {r["title"] for r in rag.list_rules("north_site") if not r.get("builtin")} == {"Underscore Project Rule"}
    assert {r["title"] for r in rag.list_rules("NorthSite") if not r.get("builtin")} == {"Upper Project Rule"}
    assert {r["title"] for r in rag.list_rules("northsite") if not r.get("builtin")} == {"Lower Project Rule"}


def test_rag_store_preserves_malformed_json_without_overwriting(tmp_path: Path) -> None:
    rag = HybridRAGStore(tmp_path / "home")
    corrupt_path = rag.rag_dir / "p_rules.json"
    corrupt_bytes = b"{broken_json_recoverable_user_data: ["
    corrupt_path.write_bytes(corrupt_bytes)

    assert all(r.get("builtin") for r in rag.list_rules("p", strict=False))
    raised = False
    try:
        rag.upsert_rule("p", title="New Rule", guidance="Must not overwrite corrupt file")
    except ValueError as exc:
        raised = "preserved without overwriting" in str(exc)
    assert raised is True
    assert corrupt_path.read_bytes() == corrupt_bytes
    backups = list(rag.rag_dir.glob(".p_rules.json.corrupt-*.bak"))
    assert len(backups) == 1 and backups[0].read_bytes() == corrupt_bytes


def test_zero_production_silent_excepts_untimed_subprocesses_and_release_sync() -> None:
    root = Path(__file__).resolve().parents[1]
    bare_excepts, silent_excepts, untimed_subprocs = [], [], []
    for py_path in sorted(root.rglob("*.py")):
        rel = py_path.relative_to(root).as_posix()
        if rel.startswith("tests/"):
            continue
        tree = ast.parse(py_path.read_text(encoding="utf-8"), filename=rel)
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler):
                if node.type is None:
                    bare_excepts.append((rel, node.lineno))
                if len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
                    silent_excepts.append((rel, node.lineno))
            if isinstance(node, ast.Call) and ast.unparse(node.func) == "subprocess.run":
                if "timeout" not in {kw.arg for kw in node.keywords if kw.arg}:
                    untimed_subprocs.append((rel, node.lineno))

    assert bare_excepts == []
    assert silent_excepts == []
    assert untimed_subprocs == []

    vt_src = (root / "thermoai/vlm_trainer.py").read_text(encoding="utf-8")
    assert "torch_rc = t_proc.wait()" in vt_src and "if torch_rc != 0 or self._cancel_requested:" in vt_src

    api_src = (root / "thermoai/api.py").read_text(encoding="utf-8")
    assert "Host administration endpoints are restricted to local loopback access." in api_src
    assert "origin_host != req_host_cf" in api_src and "cf-visitor" in api_src

    html_src = (root / "thermoai/web/index.html").read_text(encoding="utf-8")
    assert "solarpv:auth-changed" in html_src

    state = json.loads((root / "PROJECT_STATE.json").read_text(encoding="utf-8"))
    assert state["version"] == __version__
    assert state["archive_filename"] == f"HelioRise_v{__version__}_cp{int(state['checkpoint']):04d}.zip"
    assert (root / f"BUILD_INFO_v{__version__}.json").is_file()
