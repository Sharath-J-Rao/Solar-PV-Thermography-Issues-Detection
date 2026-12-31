from hashlib import sha256
from shapely.geometry import box
from thermoai.model_selection import choose_best_yolo_model, choose_best_vlm_candidate
from thermoai.vlm_corpus_collector import balanced_quick_subset, build_site_level_vlm_splits
from thermoai.detection_metrics import score_issue_detections

def test_best_model_uses_validated_broad_coverage_and_verified_file(tmp_path):
    jobs, models = {}, []
    for i, (score, classes) in enumerate([(0.98,1),(0.8,3),(0.95,3)]):
        p = tmp_path / f"m{i}.pt"; p.write_bytes(bytes([i+1]))
        model = {"id": str(i), "name": p.name, "weights_path": str(p), "framework": "ultralytics-yolo26-obb",
                 "metadata": {"training_job_id": str(i)}, "sha256": sha256(p.read_bytes()).hexdigest(), "class_map_sha256":"abc"}
        models.append(model)
        jobs[str(i)] = {"status":"completed","project_id":"p","request":{"technology_filter":"crystalline_silicon"},
                         "result":{"model_id":str(i),"metrics":{"classwise":{"classes":[{"class_name":f"cls{k}","instances":10,"map50":score,"recall":score,"precision":score} for k in range(classes)]}}}}
    models[2]["sha256"]="bad"
    class Store:
        def list_project_records(self,*args): return models
        def get_job(self,job): return jobs[job]
    selected=choose_best_yolo_model(Store(),"p",module_type="crystalline_silicon",class_hash="abc")
    assert selected["model_id"]=="1"
    assert choose_best_yolo_model(Store(),"p",module_type="thin_film",class_hash="abc") is None

def test_best_vlm_only_passing_gate():
    assert choose_best_vlm_candidate({"candidates":[
        {"workspace_dir":"bad","evaluation_passed":False,"is_fine_tuned_weights":True,"overall_classification_accuracy":0.99},
        {"workspace_dir":"good","evaluation_passed":True,"is_fine_tuned_weights":True,"overall_classification_accuracy":0.81}
    ]})["workspace_dir"]=="good"

def test_quick_sampling_preserves_rare_classes_and_site_holdout():
    records=[{"sample_id":str(i),"site_id":str(i%10),"class_index":0 if i<95 else 1} for i in range(100)]
    split=build_site_level_vlm_splits(records,val_fraction=0.2)
    train=balanced_quick_subset(split["train_samples"],20); val=balanced_quick_subset(split["val_samples"],8)
    assert len(train)==20 and len(val)==8
    assert {r["class_index"] for r in train}=={0,1}
    assert not ({r["site_id"] for r in train}&{r["site_id"] for r in val})

def test_stage_reference_matching_never_counts_duplicate_boxes():
    refs=[(box(0,0,1,1),1),(box(3,3,4,4),1)]
    before=score_issue_detections(refs,[(box(0,0,1,1),1,.9)],return_reference_matches=True)
    after=score_issue_detections(refs,[(box(0,0,1,1),1,.9),(box(0,0,1,1),1,.8),(box(3,3,4,4),1,.8)],return_reference_matches=True)
    assert after["tp"]==2 and after["fp"]==1
    assert set(after["matched_reference_indices"])-set(before["matched_reference_indices"])=={1}
