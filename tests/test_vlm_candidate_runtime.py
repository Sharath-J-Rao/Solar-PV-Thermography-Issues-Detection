"""Managed VLM candidate controls must never require remote shell or production settings edits."""
import hashlib
import json
import threading
import time
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from thermoai import vlm_candidate_runtime as runtime
from thermoai.vlm_trainer import VLMTrainerError


def candidate(tmp_path):
    ws = tmp_path / 'models' / 'vlm_lora' / 'test_candidate'
    adapter = ws / 'adapter_output'
    adapter.mkdir(parents=True)
    weight = adapter / 'adapter_model.safetensors'
    weight.write_bytes(b'fake-adapter')
    (adapter / 'adapter_config.json').write_text(json.dumps({'base_model_name_or_path': 'Qwen/Qwen2.5-VL-7B-Instruct'}))
    (ws / 'training_artifact_manifest.json').write_text(json.dumps({'job_id': 'original-job', 'template': 'qwen2_vl', 'is_fine_tuned_weights': True, 'adapter_sha256': {weight.name: hashlib.sha256(weight.read_bytes()).hexdigest()}}))
    (ws / 'heldout_site_eval.jsonl').write_text('{}\n{}\n')
    return ws


def manager(tmp_path):
    store = Mock()
    store.get_job_status.return_value = {'project_id': 'project'}
    return SimpleNamespace(app_home=tmp_path, hosted_mode=False, store=store, _lock=threading.Lock(), _state={'status': 'idle'}, _proc=None, _logs=[], _cancel_requested=False, _accelerator_guard=nullcontext, _persist_state=Mock(), _publish_vlm_training_child=Mock(), evaluate_heldout_workspace=Mock())


def test_rejects_path_and_modified_weights(tmp_path):
    ws = candidate(tmp_path)
    m = manager(tmp_path)
    with pytest.raises(VLMTrainerError, match='workspace name'):
        runtime.start_candidate_evaluation(m, '../outside')
    (ws / 'adapter_output' / 'adapter_model.safetensors').write_bytes(b'changed')
    with pytest.raises(VLMTrainerError, match='manifest'):
        runtime.start_candidate_evaluation(m, ws.name)
    m.store.reserve_vlm_accelerator.assert_not_called()


def test_background_candidate_uses_private_runtime_and_cleans_up(tmp_path, monkeypatch):
    ws = candidate(tmp_path)
    m = manager(tmp_path)
    proc = Mock(pid=123)
    proc.poll.return_value = None
    launched = {}

    def popen(cmd, **kw):
        launched.update(cmd=cmd, env=kw['env'])
        return proc

    def request(base, token, path, payload=None, timeout=10):
        assert base.startswith('http://127.0.0.1:')
        assert token == launched['env']['API_KEY']
        if path == '/models':
            return {'data': [{'id': launched['env']['API_MODEL_NAME']}]}
        assert payload['model'] == launched['env']['API_MODEL_NAME']
        return {'model': payload['model'], 'choices': [{'message': {'content': '{"class_name":"hotspot"}'}}]}

    def evaluate(cfg, *, _candidate_chat, _on_progress):
        assert cfg['workspace_name'] == ws.name
        assert cfg['min_accuracy'] == .75
        assert _candidate_chat([])['reported_model'] == cfg['model_name']
        _on_progress(2, 2)
        return {'evaluated_count': 2, 'overall_classification_accuracy': 1.0}

    m.evaluate_heldout_workspace.side_effect = evaluate
    monkeypatch.setattr('thermoai.vlm_trainer.resolve_lora_trainer_command', lambda *a, **kw: {'available': True, 'cmd_prefix': ['fake-cli']})
    monkeypatch.setattr(runtime.subprocess, 'Popen', popen)
    monkeypatch.setattr(runtime, '_request', request)
    stop = Mock(side_effect=lambda *args, **kw: setattr(proc.poll, 'return_value', 0))
    monkeypatch.setattr('thermoai.process_tree.terminate_process_tree', stop)
    started = runtime.start_candidate_evaluation(m, ws.name)
    assert started['status'] == 'running'
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and m._state['status'] == 'running':
        time.sleep(.01)
    assert m._state['status'] == 'completed'
    assert m._state['evaluation_progress'] == {'completed': 2, 'total': 2}
    assert launched['env']['API_HOST'] == '127.0.0.1'
    assert '--quantization_bit' not in launched['cmd']
    assert '--trust_remote_code' in launched['cmd']
    stop.assert_called_once()
    m.store.reserve_vlm_accelerator.assert_called_once_with(started['job_id'], 'project', queue_if_busy=False)
    m.store.update_job.assert_called_once()
    assert m.store.update_job.call_args.kwargs['status'] == 'completed'


def test_busy_reservation_and_hosted_mode_rejected(tmp_path):
    ws = candidate(tmp_path)
    m = manager(tmp_path)
    m.hosted_mode = True
    with pytest.raises(VLMTrainerError, match='desktop host'):
        runtime.start_candidate_evaluation(m, ws.name)
    m.store.reserve_vlm_accelerator.assert_not_called()
