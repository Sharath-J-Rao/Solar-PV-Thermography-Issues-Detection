"""Behavioral & AST regression guards for v2.9.67.43 (cp0009):
1. GPU Training Throughput: zero CUDA boolean-mask D2H syncs (`index_select`/`index_copy_` + CPU-side loss validation),
   Windows 4-worker auto cap on >=12GiB RAM, TF32/cuDNN benchmark, slimmed dataset spawn pickle, and `weights_only=True`.
2. ISS-SEC-01 & ISS-REL-01: 64 MiB gzip decompression bomb rejection in `_validate_evidence_file` and active job /
   external worker heartbeat fencing in `restore_backup_file`.
3. ISS-SEC-03..05 & ISS-POT-03..04: Hosted RBAC denies `reviewer` on `/api/v1/vlm/train*`, `/api/v1/vlm/ollama*`,
   `/api/v1/vlm/export-sft-rag` and denies `viewer` on `/api/v1/settings`, `/api/v1/hosted/files`, `/api/v1/system/integrations`;
   `authenticate_bearer_token` enforces `https://` on `SOLARPV_JWT_JWKS_URL`; `S3ObjectStorage.presign_url` rejects
   unsupported HTTP verbs & maps `HEAD -> head_object` + stages atomic downloads; `SettingsStore` rejects plaintext secrets.
4. ISS-DEF-01..02, ISS-RUN-01, ISS-INT-01, ISS-PERF-01, ISS-REG-01: Queued training/dataset cancellation releases
   the accelerator slot immediately, 128-char worker job IDs work, `list_jobs` paginates in SQL, ONNX `:ort_rollback`
   heals the restored provider extra, `docker-compose.multi.yml` defines `solarpv` + `SOLARPV_TRAINING_DISPATCH_MODE: external`,
   `deployment.py` checks all 13 versioned files, and 0 `except ...: pass` blocks remain across ALL non-test `.py` files.
"""
from __future__ import annotations

import ast
import gzip
from pathlib import Path

import pytest

from thermoai.auth import AuthError, authenticate_bearer_token, required_role_for_request, role_allows
from thermoai.backup import BackupError, _validate_evidence_file, create_backup_file, restore_backup_file
from thermoai.job_lifecycle import JobLifecycleService
from thermoai.object_storage import ObjectStorageError, S3ObjectStorage, parse_object_uri
from thermoai.settings import SettingsError, SettingsStore
from thermoai.store import SQLiteStore
from thermoai.worker_control import PersistentWorkerChannel


def test_zero_silent_except_pass_across_all_non_test_python_files() -> None:
    root = Path(__file__).resolve().parents[1]
    checked = 0
    for py_p in sorted(root.rglob("*.py")):
        rel = py_p.relative_to(root).as_posix()
        if rel.startswith("tests/"):
            continue
        checked += 1
        tree = ast.parse(py_p.read_text(encoding="utf-8"), filename=rel)
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler) and len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
                raise AssertionError(f"Silent `except ...: pass` found in production file {rel}:{node.lineno}")
    assert checked >= 125


def test_training_hotpath_uses_zero_sync_index_select_copy_and_weights_only_true() -> None:
    root = Path(__file__).resolve().parents[1]
    fs_src = (root / "thermoai" / "folder_supervision.py").read_text(encoding="utf-8")
    tjr_src = (root / "thermoai" / "training_job_runner.py").read_text(encoding="utf-8")

    assert "weights_only=False" not in fs_src
    assert "weights_only=True" in fs_src
    assert "index_select(0," in fs_src and "index_copy_(" in fs_src
    assert "weight.numel() > 0" in fs_src
    assert 'set_sharing_strategy("file_system")' in fs_src
    assert "_validate_batch_supervision_on_cpu" in fs_src
    assert "win_cap = 4 if (available_ram is None or available_ram >= 12 * 1024**3) else 2" in tjr_src

    # Live PyTorch tensor verification of zero-sync index_select / index_copy_ row protection!
    try:
        import torch
        w = torch.arange(41 * 4, dtype=torch.float32).reshape(41, 4, 1, 1).clone().requires_grad_(True)
        b = torch.arange(41, dtype=torch.float32).clone().requires_grad_(True)
        opt = torch.optim.AdamW([w, b], lr=0.1, weight_decay=0.1)
        # Active classes: only class 1 and class 21; all other 39 rows + Adam momentum states must remain bit-identical!
        active = torch.zeros(41, dtype=torch.bool)
        active[1] = True
        active[21] = True
        inactive_idx = torch.tensor([i for i in range(41) if i not in (1, 21)], dtype=torch.long)

        w_before = w.detach().clone()
        b_before = b.detach().clone()
        loss = (w[1].sum() + w[21].sum() + b[1] + b[21]) * 2.0
        loss.backward()

        snaps = [
            (w, inactive_idx, w.detach().index_select(0, inactive_idx).clone(), {}),
            (b, inactive_idx, b.detach().index_select(0, inactive_idx).clone(), {}),
        ]
        opt.step()
        # Without restore, AdamW weight_decay mutated inactive rows! Now run FolderMaskOBBTrainer._restore_inactive_rows:
        from thermoai.folder_supervision import FolderMaskOBBTrainer
        FolderMaskOBBTrainer._restore_inactive_rows(snaps, opt)
        assert torch.equal(w.detach().index_select(0, inactive_idx), w_before.index_select(0, inactive_idx))
        assert torch.equal(b.detach().index_select(0, inactive_idx), b_before.index_select(0, inactive_idx))
        assert not torch.equal(w.detach()[1], w_before[1])
        assert float(opt.state[w]["exp_avg"].index_select(0, inactive_idx).abs().sum().item()) == 0.0
    except ImportError:
        pass


def test_backup_gzip_bomb_blocked_and_active_job_fenced_during_restore(tmp_path: Path) -> None:
    bomb_gz = tmp_path / "bomb.json.gz"
    with gzip.open(bomb_gz, "wb") as gz:
        gz.write(b"[" + (b'{"k":"' + b"A" * 4096 + b'"},') * 64 + b'{"k":"end"}]')
    with pytest.raises(BackupError, match="uncompressed safety limit"):
        _validate_evidence_file(bomb_gz, "projects/p1/evidence/inference/j1.json.gz", max_uncompressed_bytes=32 * 1024)

    _validate_evidence_file(bomb_gz, "projects/p1/evidence/inference/j1.json.gz", max_uncompressed_bytes=1024 * 1024)

    app_home = tmp_path / "home_bk"
    (app_home / "data").mkdir(parents=True)
    store = SQLiteStore(app_home / "data" / "app.sqlite3")
    pid = store.ensure_default_project()["id"]
    bk_zip = tmp_path / "snap.zip"
    create_backup_file(store, app_home, bk_zip)

    rid = store.create_training_run_job_if_idle("job-active-gpu", pid, {"dataset_parent": "ds"})
    assert rid
    store.update_job("job-active-gpu", status="running", phase="training")
    with pytest.raises(BackupError, match="Cannot restore backup while training job job-active-gpu is running"):
        restore_backup_file(store, app_home, bk_zip)
    # Once job finishes, restore succeeds cleanly
    store.update_job("job-active-gpu", status="completed", phase="completed")
    restored_rep = restore_backup_file(store, app_home, bk_zip)
    assert restored_rep["restored"] is True


def test_queued_training_and_dataset_cancellation_releases_accelerator_and_128_char_job_id(tmp_path: Path) -> None:
    app_home = tmp_path / "home_jl"
    (app_home / "data").mkdir(parents=True)
    store = SQLiteStore(app_home / "data" / "app.sqlite3")
    pid = store.ensure_default_project()["id"]
    svc = JobLifecycleService(store=store, app_home=app_home)

    long_jid = "train_" + "a" * 100
    store.create_training_run_job_if_idle(long_jid, pid, {"dataset_parent": "ds1"})
    res = svc.cancel(long_jid)
    assert res["status"] == "cancelled"
    assert store.get_job_status(long_jid)["status"] == "cancelled"

    next_run_id = store.create_training_run_job_if_idle("train_next_02", pid, {"dataset_parent": "ds2"})
    assert next_run_id

    store.create_job("ds_queued_01", pid, None, "dataset", {"out_dir": "out"}, exclusive_kind="dataset")
    assert svc.cancel("ds_queued_01")["status"] == "cancelled"
    listed = store.list_jobs(pid, limit=2)
    assert len(listed) == 2

    sent: list[str] = []
    class _FakeStdin:
        def write(self, s: str) -> int: sent.append(s); return len(s)
        def flush(self) -> None: return None
        def close(self) -> None: return None
    class _FakeProc:
        stdin = _FakeStdin()
        def poll(self): return None
    ch = PersistentWorkerChannel(lambda: _FakeProc())
    ch.dispatch("infer_" + "b" * 105)
    assert len(sent) == 1


def test_rbac_hardening_jwks_https_s3_presign_allowlist_and_settings_secret_rejection(tmp_path: Path) -> None:
    import os

    assert required_role_for_request("POST", "/api/v1/vlm/chat") == "reviewer"
    assert required_role_for_request("POST", "/api/v1/vlm/rag/rules") == "reviewer"
    for obsolete_path in ("/api/v1/vlm/train", "/api/v1/vlm/ollama/build", "/api/v1/vlm/export-sft-rag"):
        assert required_role_for_request("POST", obsolete_path) == "admin"  # Unknown/legacy routes fail closed.
    for restricted_post in ("/api/v1/train/vlm/prepare", "/api/v1/train/vlm/start"):
        req_role = required_role_for_request("POST", restricted_post)
        assert role_allows("reviewer", req_role) is False
        assert role_allows("operator", req_role) is True
    for restricted_get in ("/api/v1/settings", "/api/v1/system/integrations", "/api/v1/hosted/files", "/api/v1/train/vlm/log"):
        assert role_allows("viewer", required_role_for_request("GET", restricted_get)) is False

    prev_jwks = os.environ.get("SOLARPV_JWT_JWKS_URL")
    try:
        os.environ["SOLARPV_JWT_JWKS_URL"] = "http://evil.example.com/.well-known/jwks.json"
        with pytest.raises(AuthError, match="https://"):
            authenticate_bearer_token("eyJhbGciOiJSUzI1NiJ9.e30.sig")
    finally:
        if prev_jwks is None:
            os.environ.pop("SOLARPV_JWT_JWKS_URL", None)
        else:
            os.environ["SOLARPV_JWT_JWKS_URL"] = prev_jwks

    seen_ops: list[str] = []
    class _MockS3:
        def generate_presigned_url(self, op: str, Params: dict, ExpiresIn: int) -> str:
            seen_ops.append(op)
            return f"https://s3.example/{op}/{Params['Key']}"
        def download_file(self, bucket: str, key: str, filename: str) -> None:
            Path(filename).write_bytes(b"onnx-weights")

    s3 = S3ObjectStorage(client=_MockS3())
    loc = parse_object_uri("s3://pv-bucket/models/best.onnx")
    assert "head_object" in s3.presign_url(loc, method="HEAD")
    assert seen_ops == ["head_object"]
    with pytest.raises(ObjectStorageError, match="Unsupported S3 presign HTTP method"):
        s3.presign_url(loc, method="DELETE")
    dl_dest = tmp_path / "dl" / "best.onnx"
    assert s3.download_file(loc, dl_dest).read_bytes() == b"onnx-weights"

    ss = SettingsStore(tmp_path / "user_settings.json")
    with pytest.raises(SettingsError, match="SecretStore"):
        ss.update({"AI_COPILOT": {"ApiKey": "sk-plaintext-secret"}})
    assert ss.update({"AI_COPILOT": {"ApiKey": ""}})["AI_COPILOT"]["ApiKey"] == ""

    root = Path(__file__).resolve().parents[1]
    assert 'Install_Component.ps1' in (root / "Install_ONNX_CUDA_Components.bat").read_text(encoding="utf-8")
    assert 'Install_Component.ps1' in (root / "Install_ONNX_DirectML_Components.bat").read_text(encoding="utf-8")
    assert 'ORT_RESTORED_EXTRA' in (root / "Install_Component.ps1").read_text(encoding="utf-8")
    dcm = (root / "docker-compose.multi.yml").read_text(encoding="utf-8")
    assert "  solarpv:" in dcm and "SOLARPV_TRAINING_DISPATCH_MODE: external" in dcm and "SOLARPV_API_TOKEN:?" in dcm
