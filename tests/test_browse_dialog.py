"""The browse endpoint must not touch Tk from a FastAPI worker thread (v1.2.1 fix)."""
import threading

from fastapi.testclient import TestClient

from thermoai.api import DialogUnavailable, create_app, run_native_dialog


def _fake_tk(tmp_path):
    pkg = tmp_path / "tkinter"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("class Tk:\n    def withdraw(self): pass\n    def attributes(self,*a): pass\n    def update(self): pass\n    def destroy(self): pass\n", encoding="utf-8")
    (pkg / "filedialog.py").write_text("def askopenfilename(**k): return '/data/Ünï file.tif'\ndef askdirectory(**k): return ''\n", encoding="utf-8")


def test_dialog_runs_in_child_process_from_worker_thread(tmp_path, monkeypatch):
    _fake_tk(tmp_path)
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    out = {}
    t = threading.Thread(target=lambda: out.update(file=run_native_dialog("file", "Pick", ""), dir=run_native_dialog("dir", "Pick", "")))
    t.start(); t.join()
    assert out == {"file": "/data/Ünï file.tif", "dir": ""}


def test_missing_tk_gives_clear_error(tmp_path, monkeypatch):
    (tmp_path / "tkinter.py").write_text("raise ImportError('no display')\n")
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    try:
        run_native_dialog("file", "Pick", "")
    except DialogUnavailable as exc:
        assert "no display" in str(exc)
    else:
        raise AssertionError("expected DialogUnavailable")
    client = TestClient(create_app(tmp_path / "a.sqlite3"))
    r = client.post("/api/v1/browse", json={"kind": "file", "title": "x"})
    assert r.status_code == 500 and "Browse dialog failed" in r.json()["detail"]


def test_detection_classes_endpoint_returns_full_qc_taxonomy(tmp_path):
    from thermoai.annotation import load_annotation_classes

    r = TestClient(create_app(tmp_path / "a.sqlite3")).get("/api/v1/detection/classes").json()
    taxonomy = load_annotation_classes()
    expected = sorted(taxonomy["classes"], key=lambda item: item["model_index"])

    assert len(r["classes"]) == len(expected) == 41
    assert [item["index"] for item in r["classes"]] == list(range(41))
    assert [item["class_id"] for item in r["classes"]] == [item["class_id"] for item in expected]
    assert [item["name"] for item in r["classes"]] == [item["name"] for item in expected]
