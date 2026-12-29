"""End-to-end verification for v2.9.68.10 (cp0120) — HR-120 Dynamic Sequential Run Addition & ChatGPT Streamable-HTTP MCP Support."""
from __future__ import annotations

from pathlib import Path
import re
import threading
import time

from thermoai.ai_provider import _DEFAULTS
from thermoai.mcp_server import (
    DEFAULT_SCOPED_AUTO_APPROVE_TOOLS,
    MCPConfigurationError,
    resolve_mcp_transport_config,
)
from thermoai.store import SQLiteStore
from thermoai.training_scheduler import TrainingSchedulerService


def test_hr120_dynamic_add_run_executes_while_sequence_is_running_and_chains_best_pt(tmp_path: Path) -> None:
    app_home = tmp_path / "home"
    app_home.mkdir()
    ds_dir = tmp_path / "datasets"
    ds_dir.mkdir()
    store = SQLiteStore(app_home / "app.sqlite3")
    pid = store.ensure_default_project()["id"]

    pt_r1 = tmp_path / "run1_best.pt"
    pt_r1.write_bytes(b"PT_RUN1")
    pt_r2 = tmp_path / "run2_best.pt"
    pt_r2.write_bytes(b"PT_RUN2")

    run1_started = threading.Event()
    allow_run1_finish = threading.Event()
    launched_reqs = []

    def _fake_start(req):
        launched_reqs.append(req)
        idx_n = len(launched_reqs)
        jid = f"job-dyn-{idx_n}"
        rid = store.create_run(pid, "training", {})
        store.create_job(jid, pid, rid, "training", {})
        if idx_n == 1:
            store.update_job(jid, status="running", phase="running", message="Run 1 in progress")
            run1_started.set()

            def _complete_r1():
                allow_run1_finish.wait(timeout=5.0)
                store.update_job(
                    jid,
                    status="completed",
                    phase="completed",
                    result={"model_path": str(pt_r1.resolve()), "run_name": "run_dyn_1"},
                )

            threading.Thread(target=_complete_r1, daemon=True).start()
        else:
            store.update_job(
                jid,
                status="completed",
                phase="completed",
                result={"model_path": str(pt_r2.resolve()), "run_name": f"run_dyn_{idx_n}"},
            )
        return {"job_id": jid, "run_name": f"run_dyn_{idx_n}"}

    sched = TrainingSchedulerService(
        app_home=app_home,
        store=store,
        settings=None,
        start_training_fn=_fake_start,
        cancel_job_fn=lambda _j: {"status": "cancelled"},
        poll_interval_seconds=0.05,
    )
    try:
        sched.start({
            "dataset_parent": str(ds_dir),
            "items": [{"label": "Initial Poly Run", "technology_filter": "crystalline_silicon", "epochs": 5}],
        })
        assert run1_started.wait(timeout=5.0), "Run 1 did not start in time"

        # Dynamically append a 2nd run WHILE Run 1 is actively executing!
        added = sched.add_run(
            {"label": "Model-Added Thin-Film Run", "technology_filter": "thin_film", "epochs": 8, "use_latest_best_pt": True, "allow_cross_tech_chain": True},
            append_to_active=True,
            save_to_list=True,
        )
        assert added["appended_to_active"] is True
        assert len(added["active"]["items"]) == 2
        allow_run1_finish.set()

        deadline = time.monotonic() + 8.0
        while time.monotonic() < deadline:
            st = sched.get_status()
            if st["active"]["status"] != "running":
                break
            time.sleep(0.05)

        final_s = sched.get_status()
        assert final_s["active"]["status"] == "completed"
        assert len(launched_reqs) == 2
        assert Path((launched_reqs[1].params or {}).get("BaseModel", "")).resolve() == pt_r1.resolve()
        assert final_s["active"]["items"][1]["label"] == "Model-Added Thin-Film Run"
        assert final_s["active"]["items"][1]["status"] == "completed"
    finally:
        allow_run1_finish.set()
        sched.shutdown()


def test_hr120_chatgpt_streamable_http_transport_openai_provider_and_mcp_scheduler_tools() -> None:
    # 1. OpenAI / ChatGPT native provider wired in ai_provider.py
    assert _DEFAULTS.get("openai") == "https://api.openai.com/v1"

    # 2. MCP transport resolver supports stdio, ChatGPT Streamable HTTP (/mcp + stateless), SSE, and blocks unsafe remote bind
    cfg_stdio = resolve_mcp_transport_config([])
    assert cfg_stdio["transport"] == "stdio"

    cfg_http = resolve_mcp_transport_config(["--transport", "streamable-http", "--port", "8766", "--stateless-http"])
    assert cfg_http["transport"] == "streamable-http"
    assert cfg_http["host"] == "127.0.0.1"
    assert cfg_http["port"] == 8766
    assert cfg_http["streamable_http_path"] == "/mcp"
    assert cfg_http["stateless_http"] is True

    cfg_sse = resolve_mcp_transport_config(["--transport", "sse", "--host", "localhost", "--port", "8767"])
    assert cfg_sse["transport"] == "sse"

    try:
        resolve_mcp_transport_config(["--transport", "streamable-http", "--host", "0.0.0.0"])
        raise AssertionError("Non-loopback bind without --allow-remote must be rejected")
    except MCPConfigurationError:
        pass

    cfg_remote = resolve_mcp_transport_config(["--transport", "streamable-http", "--host", "0.0.0.0", "--allow-remote"])
    assert cfg_remote["host"] == "0.0.0.0" and cfg_remote["allow_remote"] is True

    # 3. Verify all 4 new sequential scheduler MCP tools are registered & auto-approve allowlisted
    repo = Path(__file__).resolve().parents[1]
    mcp_src = (repo / "thermoai" / "mcp_server.py").read_text(encoding="utf-8")
    exposed = set(re.findall(r"def (solarpv_[a-z0-9_]+)\(", mcp_src))
    for req_tool in (
        "solarpv_add_scheduler_run",
        "solarpv_start_training_scheduler",
        "solarpv_stop_training_scheduler",
        "solarpv_skip_scheduler_run",
    ):
        assert req_tool in exposed, f"Missing MCP tool: {req_tool}"
    assert "add_scheduler_run" in DEFAULT_SCOPED_AUTO_APPROVE_TOOLS
    assert "register_model" in DEFAULT_SCOPED_AUTO_APPROVE_TOOLS
    assert len(exposed) >= 68
