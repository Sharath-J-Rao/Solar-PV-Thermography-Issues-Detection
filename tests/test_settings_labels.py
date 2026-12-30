from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from thermoai.api import create_app
from thermoai.labelinspector import parse_label_text
from thermoai.settings import FIELDS, PRESETS, SettingsError, coerce, defaults, training_overrides

GOOD = "0 0.1 0.1 0.5 0.1 0.5 0.4 0.1 0.4"


@pytest.fixture()
def client(tmp_path: Path):
    with TestClient(create_app(tmp_path / "t.sqlite", recover_jobs=False)) as test_client:
        yield test_client


def test_settings_roundtrip_and_validation(client: TestClient) -> None:
    assert client.get("/api/v1/settings").json()["TRAINING"]["Epochs"] == 100
    ok = client.put("/api/v1/settings", json={"values": {"TRAINING": {"Epochs": "25", "AMP": True}}})
    assert ok.status_code == 200 and ok.json()["TRAINING"]["Epochs"] == 25
    assert client.get("/api/v1/settings").json()["TRAINING"]["AMP"] is True  # persisted
    for bad in ({"TRAINING": {"Epochs": 99999}}, {"TRAINING": {"Epochs": "abc"}}, {"TRAINING": {"Nope": 1}},
                {"NOPE": {"x": 1}}, {"UI": {"AccentColor": "red"}}, {"DETECTION": {"Conf": 5}}):
        assert client.put("/api/v1/settings", json={"values": bad}).status_code == 422
    assert client.get("/api/v1/settings").json()["TRAINING"]["Epochs"] == 25  # bad writes changed nothing


def test_preset_and_reset(client: TestClient) -> None:
    r = client.post("/api/v1/settings/preset/ir_gpu").json()["TRAINING"]
    assert (r["Epochs"], r["Batch"], r["LR0"], r["Mosaic"]) == (150, 8, 0.005, 0.5)
    assert client.post("/api/v1/settings/preset/zzz").status_code == 422
    assert client.post("/api/v1/settings/reset", json={"sections": ["TRAINING"]}).json()["TRAINING"]["Epochs"] == 100


def test_schema_matches_defaults_and_presets_are_valid() -> None:
    for sid, fs in FIELDS.items():
        for k, f in fs.items():
            assert coerce(f, f["default"]) == f["default"], (sid, k)
    for name, vals in PRESETS.items():
        for k, v in vals.items():
            coerce(FIELDS["TRAINING"][k], v)


def test_training_overrides_mapping() -> None:
    d = defaults()["TRAINING"]
    o = training_overrides(d)
    assert o["epochs"] == 100 and o["batch"] == 8 and o["rect"] is False and o["amp"] is True
    assert "dfl" not in o and "auto_augment" not in o and "time" not in o  # untouched legacy/none values omitted
    d.update(DFL=2.0, AutoAugment="randaugment", TimeLimit=1.5, Seed=0, Cache="ram", TrainDevice="cpu")
    o = training_overrides(d)
    assert o["dfl"] == 2.0 and o["auto_augment"] == "randaugment" and o["time"] == 1.5
    assert o["cache"] == "ram" and o["device"] == "cpu" and o["seed"] > 0


def test_unwired_legacy_settings_are_no_longer_exposed() -> None:
    # Retain the effective general tile overlap, not the unused detection duplicate.
    assert "TileOverlapPct" in FIELDS["GENERAL"]
    assert "TileOverlap" not in FIELDS["DETECTION"]
    # These optional UI placeholders had no execution consumers.
    assert "UseCache" not in FIELDS["DETECTION"]
    assert "SaveDetectionInput" not in FIELDS["DETECTION"]
    assert "ReviewExportFolder" not in FIELDS["PATHS"]
    # Training's device override is active and must remain available.
    assert "TrainDevice" in FIELDS["TRAINING"]


def test_corrupt_settings_file_falls_back(tmp_path: Path) -> None:
    (tmp_path / "user_settings.json").write_text('{"TRAINING": {"Epochs": "zzz"}, "x": 1}', encoding="utf-8")
    with TestClient(create_app(tmp_path / "t.sqlite", recover_jobs=False)) as c:
        assert c.get("/api/v1/settings").json()["TRAINING"]["Epochs"] == 100


def test_parse_label_text() -> None:
    boxes, errs = parse_label_text(GOOD + "\n\n", nc=2)
    assert len(boxes) == 1 and not errs
    _, errs = parse_label_text("0 0.1 0.1 0.5 0.1\n5 0.1 0.1 0.5 0.1 0.5 0.4 0.1 0.4\n0 0.1 0.1 1.5 0.1 0.5 0.4 0.1 0.4\n"
                               "0 0.1 0.1 0.1 0.1 0.1 0.1 0.1 0.1", nc=2)
    assert len(errs) == 4


def _dataset(tmp_path: Path) -> Path:
    root = tmp_path / "ds"
    (root / "images").mkdir(parents=True)
    (root / "labels").mkdir()
    Image.new("RGB", (64, 48), (10, 20, 30)).save(root / "images" / "a.png")
    Image.new("RGB", (64, 48), (30, 20, 10)).save(root / "images" / "b.png")
    (root / "labels" / "a.txt").write_text(GOOD + "\n", encoding="utf-8")
    (root / "data.yaml").write_text("names:\n  0: hot\n  1: str\n", encoding="utf-8")
    return root


def test_label_inspector_open_get_save_backup(client: TestClient, tmp_path: Path) -> None:
    root = _dataset(tmp_path)
    o = client.post("/api/v1/labels/open", json={"root": str(root)}).json()
    assert o["count"] == 2 and o["names"] == {"0": "hot", "1": "str"}
    assert [i["boxes"] for i in o["items"]] == [1, 0]
    assert client.get("/api/v1/labels/image", params={"root": str(root), "rel": "images/a.png"}).headers["content-type"] == "image/png"
    g = client.get("/api/v1/labels/label", params={"root": str(root), "rel": "images/a.png"}).json()
    assert g["exists"] and len(g["boxes"]) == 1
    new = GOOD + "\n1 0.6 0.6 0.9 0.6 0.9 0.9 0.6 0.9\n"
    s = client.put("/api/v1/labels/label", json={"root": str(root), "image": "images/a.png", "text": new}).json()
    assert s["boxes"] == 2 and s["backup"] and (root / s["backup"]).read_text(encoding="utf-8").strip() == GOOD
    s2 = client.put("/api/v1/labels/label", json={"root": str(root), "image": "images/a.png", "text": GOOD}).json()
    assert s2["backup"] is None  # only the first save per session is backed up
    # a label file for an image that had none is created
    assert client.put("/api/v1/labels/label", json={"root": str(root), "image": "images/b.png", "text": GOOD}).status_code == 200
    assert (root / "labels" / "b.txt").is_file()


def test_label_inspector_rejects_bad_input(client: TestClient, tmp_path: Path) -> None:
    root = _dataset(tmp_path)
    before = (root / "labels" / "a.txt").read_text(encoding="utf-8")
    r = client.put("/api/v1/labels/label", json={"root": str(root), "image": "images/a.png", "text": "9 0.1 0.1 0.5 0.1 0.5 0.4 0.1 0.4"})
    assert r.status_code == 422 and (root / "labels" / "a.txt").read_text(encoding="utf-8") == before
    assert client.get("/api/v1/labels/image", params={"root": str(root), "rel": "../../etc/passwd"}).status_code == 422
    assert client.put("/api/v1/labels/label", json={"root": str(root), "image": "../x.png", "text": ""}).status_code == 422
    assert client.post("/api/v1/labels/open", json={"root": str(tmp_path / "missing")}).status_code == 422


def test_label_routes_reject_symlinked_label_directory_outside_dataset(tmp_path: Path) -> None:
    import os
    from fastapi.testclient import TestClient
    from thermoai.api import create_app

    root = tmp_path / "dataset"
    (root / "images").mkdir(parents=True)
    external = tmp_path / "external_labels"
    external.mkdir()
    image = root / "images" / "sample.png"
    from PIL import Image
    Image.new("RGB", (32, 32), (0, 0, 0)).save(image)
    (external / "sample.txt").write_text("0 0.1 0.1 0.2 0.1 0.2 0.2 0.1 0.2\n", encoding="utf-8")
    try:
        os.symlink(external, root / "labels", target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Symlink creation is unavailable on this platform")

    with TestClient(create_app(tmp_path / "app.sqlite3")) as client:
        response = client.get("/api/v1/labels/label", params={"root": str(root), "rel": "images/sample.png"})

    assert response.status_code == 422
    assert "outside the dataset root" in response.json()["detail"]


def test_label_cleanup_rejects_symlinked_backup_folder(tmp_path: Path) -> None:
    import os
    from thermoai.label_cleanup import clean_out_of_bounds_pairs

    root = tmp_path / "dataset"
    images = root / "images"
    labels = root / "labels"
    images.mkdir(parents=True)
    labels.mkdir()
    image = images / "sample.png"
    from PIL import Image
    Image.new("RGB", (32, 32)).save(image)
    label = labels / "sample.txt"
    label.write_text("0 -0.1 0.1 0.2 0.1 0.2 0.2 0.1 0.2\n", encoding="utf-8")
    external = tmp_path / "outside_backups"
    external.mkdir()
    try:
        os.symlink(external, root / "_label_backups", target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Symlink creation is unavailable on this platform")

    with pytest.raises(ValueError, match="outside the selected dataset root"):
        clean_out_of_bounds_pairs([(image, label)], root)
    assert label.read_text(encoding="utf-8").startswith("0 -0.1")
    assert not list(external.iterdir())


def test_label_backup_registry_is_thread_safe(tmp_path: Path) -> None:
    from concurrent.futures import ThreadPoolExecutor
    from thermoai.labelinspector import _backed_up, _BACKUP_LOCK

    root = _dataset(tmp_path)
    label = root / "labels" / "a.txt"
    original = label.read_text(encoding="utf-8")
    with _BACKUP_LOCK:
        _backed_up.clear()
    app = create_app(tmp_path / "threadsafe.sqlite3")
    with TestClient(app) as client:
        payloads = [
            {"root": str(root), "image": "images/a.png", "text": GOOD + f"\n1 0.6 0.6 {0.8 + i * 0.001:.3f} 0.6 0.9 0.9 0.6 0.9"}
            for i in range(2)
        ]
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(lambda payload: client.put("/api/v1/labels/label", json=payload), payloads))
    assert all(response.status_code == 200 for response in responses)
    backups = list((root / "_label_backups").rglob("a.txt"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == original
