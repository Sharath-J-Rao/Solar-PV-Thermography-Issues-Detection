"""Security and evaluation regressions for the cp0270 remediation."""
from pathlib import Path
from types import SimpleNamespace

from thermoai.auth import AuthenticatedPrincipal, tenant_allows_storage_uri
from thermoai.geojson_quality import redact_geojson_secrets
from thermoai.vlm_trainer import VLMTrainingManager


def test_failed_tenant_lookup_denies_access():
    """A broken ownership lookup must never allow a non-default tenant."""
    class BrokenStore:
        def connect(self):
            raise RuntimeError("database unavailable")

        def get_project(self, _):
            raise RuntimeError("database unavailable")

    principal = AuthenticatedPrincipal(subject="operator", tenant_id="tenant-a")
    loc = SimpleNamespace(key="project-inputs/orthomosaic.tif", is_remote=False)
    allowed, reason = tenant_allows_storage_uri(principal, loc, store=BrokenStore())
    assert not allowed and "verify" in reason


def test_malformed_signed_url_is_redacted():
    """A malformed port should not leak embedded credentials or query tokens."""
    doc, count = redact_geojson_secrets({"url": "https://user:secret@example.test:invalid/a?token=private"})
    assert doc["url"] == "[REDACTED_MALFORMED_URL]" and count > 0


def test_vlm_strict_prediction_does_not_guess_class():
    """Reject loose prose and boolean indices, but recognize explicit clean labels."""
    parse = VLMTrainingManager._parse_predicted_class_name
    assert parse("not a hotspot", strict=True) == "unknown"
    assert parse('{"class_index": true}', strict=True) == "unknown"
    assert parse('{"class_name": "background"}', strict=True) == "background"


def test_application_does_not_invoke_pillow_imagemath():
    """The unpatched Pillow ImageMath advisory must not be reachable via first-party code."""
    import ast
    root = Path(__file__).resolve().parents[1] / "thermoai"
    for p in root.rglob("*.py"):
        for node in ast.walk(ast.parse(p.read_bytes())):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                assert not any("ImageMath" in alias.name for alias in node.names), str(p)
                if isinstance(node, ast.ImportFrom):
                    assert "ImageMath" not in (node.module or ""), str(p)


def test_recovery_metrics_accept_obb_records_and_class_zero():
    """The OBB record has a class index, not a class_name attribute."""
    from thermoai.obb import OBBDetection
    from thermoai.yoloe_pass2 import evaluate_yoloe_recovery_metrics
    points = ((0., 0.), (10., 0.), (10., 10.), (0., 10.))
    result = evaluate_yoloe_recovery_metrics([], [OBBDetection(points, .9, 0)], [{"polygon": points, "class_index": 0}], match_same_class=True)
    assert result["recovery_recall"] == 1.0
    assert result["yoloe_genuine_defects"] == 1
    assert result["per_class"]["table"]["recovered_missed"] == 1
