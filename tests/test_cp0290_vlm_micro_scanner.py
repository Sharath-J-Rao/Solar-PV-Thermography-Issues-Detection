from pathlib import Path
import json
import pytest
from PIL import Image
import numpy as np
from thermoai.store import SQLiteStore
from thermoai.vlm_review import VLMReviewLedger, VLMReviewError
from thermoai.vlm_service import consume_vlm_pending_action, execute_vlm_approved_action
from thermoai.vlm_micro_scan import scan_job_for_micro_anomalies, resolve_allowed_micro_classes
from thermoai.auth import required_role_for_request
from thermoai.connectors.registry import build_default_connector_registry
from thermoai.export import build_inference_geojson
from thermoai.config import load_class_map

@pytest.fixture
def setup(tmp_path):
    store=SQLiteStore(tmp_path/"app.sqlite3")
    ledger=VLMReviewLedger(tmp_path/"ledger.sqlite3")
    pid=store.ensure_default_project()["id"]
    path=tmp_path/"site.png"
    Image.fromarray(np.random.default_rng(5).integers(20,240,(512,640,3),dtype=np.uint8)).save(path)
    aid=store.register_asset(pid,{"path":str(path),"kind":"image","width":640,"height":512,"crs":"EPSG:32643"})
    rid=store.create_run(pid,"ortho_only",{"module_type":"crystalline_silicon"})
    store.link_run_asset(rid,aid,role="inference_input")
    jid="micro-job"
    store.create_job(jid,pid,rid,"inference",{"mode":"orthomosaic_only","module_type":"crystalline_silicon"})
    doc={"asset_id":aid,"asset_path":str(path),"coordinate_space":"georeferenced","crs":"EPSG:32643",
         "transform":[.1,0,500000,0,-.1,1500000],"width":640,"height":512,"detections":[]}
    store.persist_inference_result(jid,{"module_type":"crystalline_silicon","assets":[doc]})
    store.update_job(jid,status="completed",phase="completed",result={"module_type":"crystalline_silicon","assets":[doc]})
    return store,ledger,pid,rid,jid,aid,path

def fake(*args,**kwargs):
    return {"model":"mock","content":json.dumps({"detections":[
        {"class_name":"hotspot","confidence":.91,"bbox_2d":[100,100,200,200]},
        {"class_name":"hotspot","confidence":.92,"bbox_2d":[103,103,203,203]},
        {"class_name":"string_failure","confidence":.99,"bbox_2d":[300,300,400,400]},
        {"class_name":"diode_failure","confidence":.1,"bbox_2d":[300,300,400,400]},
        {"class_name":"diode_failure","confidence":"nan","bbox_2d":[400,400,500,500]}]})}

def scan(setup, caller=fake, **kw):
    store,ledger,pid,rid,jid,aid,path=setup
    return scan_job_for_micro_anomalies(store=store,vlm_review_ledger=ledger,conversation_id="11111111-1111-4111-8111-111111111199",job_id=jid,vlm_caller=caller,**kw)

def test_end_to_end(setup,tmp_path):
    store,ledger,pid,rid,jid,aid,path=setup
    report=scan(setup)
    assert report["proposal_count"]==1
    assert report["coverage_pct"]==100
    assert store.list_detections(rid)==[]
    action=report["pending_actions"][0]
    name,args=consume_vlm_pending_action(ledger.path,token=action["token"],conversation_id="11111111-1111-4111-8111-111111111199")
    assert name=="add_vlm_micro_detections"
    result=execute_vlm_approved_action(name=name,arguments=args,conversation_id="11111111-1111-4111-8111-111111111199",store=store,app_home=tmp_path,vlm_review_ledger=ledger)
    assert result["inserted_count"]==1
    row=store.list_detections(rid)[0]
    assert row["model_index"]==1
    assert row["review_status"]=="needs_review"
    fresh=store.get_job(jid)
    doc=fresh["result"]["assets"][0]["detections"][0]
    assert doc["detection_source"]=="vlm_micro_scanner"
    assert scan(setup)["proposal_count"]==0
    geo=build_inference_geojson(fresh["result"]["assets"],class_map=load_class_map())
    assert len(geo["features"])==1
    assert geo["metadata"]["quality_engine"]["passed_structural_validation"]

def test_role_and_registry(tmp_path):
    assert required_role_for_request("POST","/api/v1/vlm/scan-micro")=="reviewer"
    assert build_default_connector_registry(app_home=tmp_path).is_enabled("vlm_micro_scanner")
    assert "hotspot" not in resolve_allowed_micro_classes(module_type="thin_film")

def test_foreign_asset(setup,tmp_path):
    f=tmp_path/"other.png"
    Image.new("RGB",(640,512)).save(f)
    with pytest.raises(VLMReviewError):
        scan(setup,asset_path=str(f))

def test_cancelled(setup):
    from threading import Event
    stop=Event();stop.set()
    result=scan(setup,cancel_event=stop)
    assert not result["pending_actions"] and result["partial"]


def test_stale_duplicate_approval_and_layout_not_suppress(setup,tmp_path):
    store,ledger,pid,rid,jid,aid,path=setup
    base=dict(id="layout",model_index=12,class_id=112,class_name="modules",class_display_name="Modules",
              polygon=[[64,51.2],[128,51.2],[128,102.4],[64,102.4]],confidence=.99)
    store.record_vlm_macro_detections(job_id=jid,asset_id=aid,detections=[base])
    r1,r2=scan(setup),scan(setup)
    assert r1["proposal_count"]==r2["proposal_count"]==1
    for expected,r in [(1,r1),(0,r2)]:
        name,args=consume_vlm_pending_action(ledger.path,token=r["pending_actions"][0]["token"],conversation_id="11111111-1111-4111-8111-111111111199")
        out=execute_vlm_approved_action(name=name,arguments=args,conversation_id="11111111-1111-4111-8111-111111111199",store=store,app_home=tmp_path,vlm_review_ledger=ledger)
        assert out["inserted_count"]==expected
    assert len(store.list_detections(rid))==2

def test_training_guard(setup,monkeypatch):
    store,*_=setup
    monkeypatch.setattr(store,"get_latest_active_job_status",lambda k: {"status":"running"} if k=="vlm_training" else None)
    with pytest.raises(VLMReviewError,match="Training is active"):
        scan(setup)

def test_native_geotiff_window_and_index(tmp_path):
    import rasterio
    from thermoai.vlm_micro_scan import _raster_crop,DefectIndex
    p=tmp_path/"temp.tif"
    data=np.arange(1500*1300,dtype=np.float32).reshape(1300,1500)
    with rasterio.open(p,"w",driver="GTiff",width=1500,height=1300,count=1,dtype="float32",nodata=-9999) as ds:
        ds.write(data,1)
    with rasterio.open(p) as ds:
        img=_raster_crop(ds,(1000,1000,1500,1300))
        assert img.size==(500,300)
    idx=DefectIndex()
    for y in range(0,5000,50):
        for x in range(0,5000,50):
            idx.add([[x,y],[x+10,y],[x+10,y+10],[x,y+10]])
    assert idx.overlaps([[100,100],[110,100],[110,110],[100,110]])
    assert not idx.overlaps([[15,15],[25,15],[25,25],[15,25]])

def test_http_route_registration_scan_and_disable(setup,tmp_path,monkeypatch):
    from fastapi.testclient import TestClient
    from thermoai import ai_provider
    from thermoai.api import create_app
    store,ledger,pid,rid,jid,aid,path=setup
    monkeypatch.setattr(ai_provider,"chat",fake)
    app=create_app(tmp_path/"app.sqlite3",recover_jobs=False)
    # Verify the actual production FastAPI route and connector sandbox with mocked provider.
    assert any(getattr(r,"path","")=="/api/v1/vlm/scan-micro" for r in app.routes)
    with TestClient(app) as client:
        body={"job_id":jid,"conversation_id":"11111111-1111-4111-8111-111111111199"}
        rsp=client.post("/api/v1/vlm/scan-micro",json=body)
        assert rsp.status_code==200,rsp.text
        assert rsp.json()["proposal_count"]==1
        action=rsp.json()["pending_actions"][0]
        resp=client.post("/api/v1/vlm/actions/execute",json={"action_token":action["token"],"conversation_id":body["conversation_id"],"confirmed":True})
        assert resp.status_code==200,resp.text
        assert len(store.list_detections(rid))==1
        original = SQLiteStore.get_latest_active_job_status
        monkeypatch.setattr(SQLiteStore,"get_latest_active_job_status",lambda self,kind: {"status":"running"} if kind=="vlm_training" else None)
        assert client.post("/api/v1/vlm/scan-micro",json=body).status_code==409
        monkeypatch.setattr(SQLiteStore,"get_latest_active_job_status",original)
        from thermoai import auth
        original_auth=auth.enforce_hosted_tenant_object_access
        monkeypatch.setattr(auth,"enforce_hosted_tenant_object_access",lambda **kw:(False,"denied"))
        assert client.post("/api/v1/vlm/scan-micro",json=body).status_code==403
        monkeypatch.setattr(auth,"enforce_hosted_tenant_object_access",original_auth)
        app.state.connector_registry.set_enabled("vlm_micro_scanner",False)
        assert client.post("/api/v1/vlm/scan-micro",json=body).status_code==403

