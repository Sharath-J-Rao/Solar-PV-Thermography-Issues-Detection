from pathlib import Path

from thermoai.deployment import run_preflight


def test_deployment_preflight_reports_required_environment_and_optional_accelerators(tmp_path):
    root = Path(__file__).resolve().parents[1]
    report = run_preflight(root, tmp_path / "app-home")
    statuses = {item["name"]: item["status"] for item in report["checks"]}
    assert statuses["python_version"] == "passed"
    assert statuses["application_tree"] == "passed"
    assert statuses["writable_logs"] == "passed"
    assert statuses["sqlite_runtime"] == "passed"
    assert statuses["class_taxonomy"] == "passed"
    assert "onnx_directml_provider" in statuses
    assert statuses["available_disk_space"] in {"passed", "warning"}
    assert statuses["version_consistency"] == "passed"
    assert statuses["import_defusedxml.ElementTree"] in {"passed", "failed"}
    if statuses["import_defusedxml.ElementTree"] == "failed":
        assert report["status"] == "failed"  # Missing XML protection must block deployment.
    # The report's overall status reflects required packages installed in this
    # execution environment; ONNX Runtime is an explicit launcher dependency.
    assert report["status"] in {"passed", "failed"}
