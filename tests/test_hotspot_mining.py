import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from PIL import Image

from thermoai.config import canonical_class_entries
from thermoai.negative_samples import NegativeSampleStore, export_class_only_negative_tiles
from thermoai.training import prepare_virtual_dataset, TrainingDataError


def test_online_mining_gradients_and_validation():
    torch = pytest.importorskip("torch")
    from thermoai.folder_supervision import _MaskAwareBCE
    # Six images, including an unknown hotspot channel, a positive,
    # unverified background, a legacy penalty, and a weight already at the cap.
    model = SimpleNamespace(training=True, _hotspot_index=1)
    known = torch.ones((6, 41), dtype=torch.bool)
    known[1, 1] = False
    absent = known.clone()
    absent[2:4, 1] = False
    crit = SimpleNamespace(
        _model_ref=lambda: model, _active_known_classes=known, _active_absent_classes=absent,
        _active_negative_weights=torch.tensor([2., 1., 1., 1., 2., 4.]),
        _has_nonunit_negative_weights=True, _mining_allowed=torch.tensor([1, 1, 1, 1, 0, 1]),
    )
    x = torch.zeros(6, 128, 41)
    x[:, :, 1] = torch.linspace(-5, 5, 128)
    x[1, :, 1] = float("nan")
    x.requires_grad_()
    y = torch.zeros_like(x)
    y[2, 3, 1] = 1
    y[0, -1, 2] = 1
    bce = _MaskAwareBCE(crit)
    mined = bce(x, y)
    mined.sum().backward()
    grad = x.grad.clone()
    x.grad = None
    with torch.no_grad():
        eval_loss = bce(x, y)
    model.training = False
    base = bce(x, y)
    base.sum().backward()
    assert torch.equal(eval_loss, base)
    assert torch.isfinite(grad).all() and grad[1, :, 1].count_nonzero() == 0
    assert model._hotspot_mined == 16
    expected = x.grad.clone()
    expected[0, -17:-1, 1] *= 2
    torch.testing.assert_close(grad, expected)
    model.training = True
    model._hotspot_index = None
    assert torch.equal(bce(x, y), base)


def test_score_floor_and_small_feature_map():
    torch = pytest.importorskip("torch")
    from thermoai.folder_supervision import _MaskAwareBCE
    model = SimpleNamespace(training=True, _hotspot_index=1)
    mask = torch.ones(1, 2, dtype=torch.bool)
    bce = _MaskAwareBCE(SimpleNamespace(_model_ref=lambda: model,
        _active_known_classes=mask, _active_absent_classes=mask))
    x = torch.tensor([[[3., -2.], [1., 0.]]], requires_grad=True)
    bce(x, torch.zeros_like(x)).sum().backward()
    expected = x.detach().sigmoid()
    expected[0, 1, 1] *= 2
    torch.testing.assert_close(x.grad, expected)


def _site(folder, level):
    (folder / "images").mkdir(parents=True)
    (folder / "labels").mkdir()
    names = [c["name"] for c in canonical_class_entries()]
    for i in range(4):
        Image.new("L", (64, 64), level + i).save(folder / "images" / f"{i}.png")
        (folder / "labels" / f"{i}.txt").write_text("1 0.1 0.1 0.4 0.1 0.4 0.4 0.1 0.4\n")
    (folder / "data.yaml").write_text(yaml.safe_dump(dict(
        path=folder.as_posix(), train="images", val="images", names=names, nc=len(names))))


def test_class_export_reaches_training_and_respects_site_holdout(tmp_path):
    source = tmp_path / "pv.png"
    Image.new("RGB", (128, 128), "gray").save(source)
    row = dict(id="fp", model_index=1, polygon=[[4, 4], [24, 4], [24, 32], [4, 32]])
    store = SimpleNamespace(get_job_summary=lambda _: dict(kind="inference", run_id="abc"),
                            list_detections=lambda *args, **kwargs: [row])
    args = dict(store=store, app_home=tmp_path, job_id="job", class_indices=[1],
                asset_path=source, retire_from_review=False)
    export_class_only_negative_tiles(**args)
    row["review_status"] = "confirmed"
    with pytest.raises(ValueError, match="confirmed"):
        export_class_only_negative_tiles(**args)
    registry = NegativeSampleStore(tmp_path / "negative_samples" / "negative_samples.json")
    neg = registry.collect_images()
    assert len(neg) == 1 and neg[0]["negative_class_indices"] == [1]
    parent = tmp_path / "sites"
    _site(parent / "a", 40)
    extra = tmp_path / "extra.png"
    Image.new("L", (64, 64), 172).save(extra)
    neg.append(dict(neg[0], path=str(extra)))
    result = prepare_virtual_dataset(parent, tmp_path / "run", negative_samples=neg)
    assert result["negative_train_images"] == 2 and result["negative_val_images"] == 0
    assert result["hotspot_mining_eligible_images"] == 2
    mf = json.loads(Path(result["supervision_manifest"]).read_text())
    for k in ("group_masks", "group_absent_masks"):
        assert mf[k]["class_only_neg_2x_1"] == [1]
    assert mf["group_negative_weights"]["class_only_neg_2x_1"] == 2
    val = tmp_path / "validation"
    _site(val / "b", 70)
    (val / "b" / "export_manifest.json").write_text(json.dumps({"orthomosaic_path": str(source)}))
    held = prepare_virtual_dataset(parent, tmp_path / "run", negative_samples=neg,
        split_strategy="testing_dataset", validation_dataset_dir=val)
    assert held["held_out_negatives_skipped"] == 2 and held["negative_images"] == 0


@pytest.mark.parametrize("scope", [[], [-1], [1, 41], [False], "1", [1.5]])
def test_malformed_scope_never_means_all_classes(tmp_path, scope):
    folder = tmp_path / "neg"
    folder.mkdir()
    Image.new("L", (32, 32)).save(folder / "n.png")
    registry = NegativeSampleStore(tmp_path / "registry" / "negative_samples.json")
    with pytest.raises(TrainingDataError, match="negative_class_indices"):
        registry.add_folder(str(folder), "other", negative_class_indices=scope)
