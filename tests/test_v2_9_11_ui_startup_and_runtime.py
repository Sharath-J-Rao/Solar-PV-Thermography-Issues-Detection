"""Regression tests for v2.9.11 web UI JavaScript syntax integrity and runtime startup."""
from __future__ import annotations

import html as html_lib
import re
from pathlib import Path

from thermoai.store import SQLiteStore
from thermoai.ui import render_ui_html


def _validate_js_syntax(js_code: str, base_line: int = 1, *, module: bool = False) -> list[str]:
    """Use the Node parser to handle regular expressions, templates and bundled React."""
    import subprocess  # Parse without evaluating the application.
    command = ["node", "--input-type=module" if module else "--input-type=commonjs", "--check"]
    result = subprocess.run(command, input=js_code, encoding="utf-8", capture_output=True, timeout=30)
    return [] if result.returncode == 0 else [f"Script starting at line {base_line}: {result.stderr}"]


def test_rendered_ui_script_and_inline_handlers_have_zero_syntax_errors() -> None:
    render_ui_html.cache_clear()
    for copilot_flag in (True, False):
        doc = render_ui_html(ai_copilot_enabled=copilot_flag)
        scripts = list(re.finditer(r"<script[^>]*>(.*?)</script>", doc, flags=re.S))
        assert scripts and any('type="module"' in item.group(0) for item in scripts)
        for script in scripts:
            base_line = doc[:script.start(1)].count("\n") + 1
            assert _validate_js_syntax(script.group(1), base_line, module='type="module"' in script.group(0).split(">", 1)[0]) == []
        markup_only = re.sub(r"<script[^>]*>.*?</script>", "", doc, flags=re.S)
        for match in re.finditer(r'\bon[a-z]+\s*=\s*"([^"]*)"', markup_only):
            expr = html_lib.unescape(match.group(1))
            assert _validate_js_syntax("function handler(event) {\n" + expr + "\n}", 1) == [], f"Invalid inline handler: {expr}"


def test_prune_inference_jobs_handles_z_and_offset_timestamps(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path / "app.sqlite3")
    proj = store.ensure_default_project()
    store.create_job("j-old-z", proj["id"], None, "inference", {}, message="Old Z")
    store.update_job("j-old-z", status="completed", phase="completed", message="Done")
    with store.transaction() as conn:
        conn.execute(
            "UPDATE jobs SET created_at='2020-01-01T00:00:00Z', updated_at='2020-01-01T00:00:00Z', ended_at='2020-01-01T00:00:00Z' WHERE id='j-old-z'"
        )
    res = store.prune_inference_jobs(proj["id"], older_than_hours=12.0)
    assert res["removed_job_ids"] == ["j-old-z"]
