from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from thermoai.config import load_class_map
from thermoai.store import SQLiteStore, StoreError
from thermoai.api import create_app
from thermoai.manifest import new_manifest
ROOT = Path(__file__).parents[1]


def test_current_taxonomy_has_41_model_classes_and_no_severity_policy():
    cmap=load_class_map(ROOT/'config'/'classes.json')
    assert len(cmap.model_by_index) == 41
    assert cmap.model_class(0)['class_id'] == 100
    assert not (ROOT/'config'/'severity_policy.json').exists()
    assert not (ROOT/'thermoai'/'postprocess.py').exists()


def test_sqlite_project_run_backup_restore(tmp_path):
    store=SQLiteStore(tmp_path/'test.sqlite3')
    project=store.create_project('PV Site')
    run_id=store.create_run(project['id'],'images_only_batch',{'threshold':0.3})
    assert store.list_projects()[0]['id']==project['id']
    backup=tmp_path/'backup.sqlite3'; store.backup_to(backup)
    import sqlite3
    conn=sqlite3.connect(backup)
    try:
        assert conn.execute('select count(*) from runs where id=?',(run_id,)).fetchone()[0]==1
        assert conn.execute('pragma integrity_check').fetchone()[0]=='ok'
    finally: conn.close()


def test_sqlite_run_requires_existing_project(tmp_path):
    store=SQLiteStore(tmp_path/'test.sqlite3')
    with pytest.raises(StoreError): store.create_run('not-a-project','ortho_only',{})


def test_manifest_does_not_allow_failed_input_to_be_clean():
    with pytest.raises(ValueError, match='cannot be marked clean'):
        new_manifest('b1',[{'source_path':'a.jpg','source_sha256':'0'*64,'status':'clean','decode_status':'error'}])


def test_api_local_project_flow(tmp_path):
    client=TestClient(create_app(tmp_path/'api.sqlite3'))
    assert client.get('/api/v1/health').json()['storage']=='sqlite'
    response=client.post('/api/v1/projects',json={'name':'Project A','settings':{}})
    assert response.status_code==201
    project=response.json()
    run=client.post(f"/api/v1/projects/{project['id']}/runs",json={'mode':'images_only_batch','config':{}})
    assert run.status_code==202 and run.json()['status']=='queued'


def test_compacted_job_rehydrates_map_detections_from_sqlite(tmp_path):
    from thermoai.inference_evidence import compact_inference_result

    store = SQLiteStore(tmp_path / "compact-rehydrate.sqlite3")
    project = store.create_project("Compact Job")
    run_id = store.create_run(project["id"], "ortho_only", {})
    job_id = "compact-job-001"
    store.create_job(job_id, project["id"], run_id, "inference", {"mode": "ortho_only"})
    store.update_job(job_id, status="running", phase="inference", message="Running")
    asset_path = tmp_path / "source.tif"
    asset_path.write_bytes(b"raster-placeholder")
    result = {
        "detection_count": 1,
        "assets": [{
            "asset_path": str(asset_path), "source_type": "orthomosaic", "coordinate_space": "image_pixels",
            "width": 100, "height": 80,
            "detections": [{"id": "compact-det-001", "class_index": 0, "class_id": 100,
                           "confidence": 0.95, "polygon": [[1, 1], [8, 1], [8, 8], [1, 8]],
                           "review_status": "needs_review"}],
        }],
    }
    assert store.persist_inference_result(job_id, result) == 1
    compacted = compact_inference_result(result, tmp_path, project["id"], job_id)
    store.update_job(job_id, status="completed", phase="completed", message="Done", result=compacted)

    stored_summary = store.get_job_summary(job_id)
    assert "detections" not in stored_summary["result"]["assets"][0]
    assert stored_summary["result"]["assets"][0]["detection_count"] == 1
    full_job = store.get_job(job_id)
    restored = full_job["result"]["assets"][0]["detections"]
    assert len(restored) == 1
    assert restored[0]["id"] == "compact-det-001"
    assert restored[0]["polygon"] == [[1.0, 1.0], [8.0, 1.0], [8.0, 8.0], [1.0, 8.0]]
