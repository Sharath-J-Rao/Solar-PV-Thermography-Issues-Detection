"""Regression tests for independent recovery and secondary false-positive isolation."""
from thermoai import vlm_micro_scan, vlm_macro_scan
from thermoai.vlm_recovery_stage import scan_independent_candidates, retain_verified_recoveries


def test_independent_scanners_use_image_not_reference(tmp_path, monkeypatch):
    source = tmp_path / "site.tif"
    source.write_bytes(b"test")
    asset = dict(asset_id="a", asset_path=str(source), coordinate_space="georeferenced",
                 width=200, height=200, detections=[{"id": "original", "class_index": 1}])
    calls = []
    def scan(**kwargs):
        calls.append(kwargs)
        assert kwargs["_target"]["asset_path"] == str(source)
        assert kwargs["vlm_review_ledger"] is None
        return {"status": "partial", "windows_scanned": 1, "proposal_count": 1,
                "proposals": [{"id": "duplicate", "class_index": 1, "confidence": .9,
                               "polygon": [[1, 1], [4, 1], [4, 4], [1, 4]]}]}
    monkeypatch.setattr(vlm_micro_scan, "scan_job_for_micro_anomalies", scan)
    monkeypatch.setattr(vlm_macro_scan, "scan_job_for_macro_anomalies", scan)
    monkeypatch.setattr("thermoai.ai_provider.configured_vlm_only_providers", lambda: [])
    summaries = scan_independent_candidates([asset], store=None, job_id="j",
                                           module_type="crystalline_silicon", vlm_caller=lambda *a, **k: {})
    assert len(calls) == 2 and len(summaries) == 2
    assert len({d["id"] for d in asset["detections"]}) == 3
    assert [d["detection_source"] for d in asset["detections"][1:]] == ["vlm_micro_scan", "vlm_macro_scan"]
    # One independently confirmed candidate is promoted, another is withheld; original survives.
    asset["detections"][1].update(vlm_reviewed=True, vlm_model="actual-model",
                                  vlm_action="confirmed", vlm_confidence=.91)
    result = retain_verified_recoveries([asset])
    assert result["accepted"] == 1 and result["withheld"] == 1
    assert asset["detections"][0]["id"] == "original" and asset["detection_count"] == 2


def test_unverified_yoloe_is_not_promoted():
    original = {"id": "yolo", "confidence": .4}
    secondary = {"id": "yoloe", "detection_source": "yoloe_pass2", "confidence": .99}
    asset = {"detections": [original, secondary]}
    assert retain_verified_recoveries([asset])["withheld"] == 1
    assert asset["detections"] == [original]
