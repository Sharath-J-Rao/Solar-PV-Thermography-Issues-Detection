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
