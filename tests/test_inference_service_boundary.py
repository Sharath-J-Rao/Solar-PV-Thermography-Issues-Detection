from __future__ import annotations

from types import SimpleNamespace

import pytest

from thermoai.inference_service import InferenceExecutionService


class _RequestModel:
    @staticmethod
    def model_validate(value):
        return SimpleNamespace(mode=value['mode'], raw_folder_path=value.get('raw_folder_path'))


class _Mode(str):
    pass


class _Store:
    def __init__(self, item):
        self.item = item

    def get_job(self, job_id):
        return self.item if self.item and self.item.get('id') == job_id else self.item


def test_service_dispatches_persisted_request_without_framework_dependencies():
    calls = []
    service = InferenceExecutionService(
        store=_Store({'id': 'job-a', 'kind': 'inference', 'request': {'mode': 'option2', 'raw_folder_path': 'raw'}}),
        request_model=_RequestModel,
        mode_type=_Mode,
        raw_image_paths=lambda folder: [f'{folder}/frame.jpg'],
        run_detection_job=lambda *args: calls.append(args),
    )

    service.execute('job-a')

    assert len(calls) == 1
    assert calls[0][0] == 'job-a'
    assert calls[0][2] == 'option2'
    assert calls[0][3] == ['raw/frame.jpg']


def test_service_uses_empty_raw_path_list_when_no_raw_folder_is_supplied():
    calls = []
    service = InferenceExecutionService(
        store=_Store({'id': 'job-b', 'kind': 'inference', 'request': {'mode': 'orthomosaic'}}),
        request_model=_RequestModel,
        mode_type=_Mode,
        raw_image_paths=lambda _folder: pytest.fail('raw path resolver must not be called'),
        run_detection_job=lambda *args: calls.append(args),
    )

    service.execute('job-b')

    assert calls[0][3] == []


def test_service_refuses_missing_or_non_inference_job():
    service = InferenceExecutionService(
        store=_Store({'id': 'job-c', 'kind': 'training', 'request': {}}),
        request_model=_RequestModel,
        mode_type=_Mode,
        raw_image_paths=lambda _folder: [],
        run_detection_job=lambda *_args: pytest.fail('pipeline must not run'),
    )

    with pytest.raises(RuntimeError, match='was not found'):
        service.execute('job-c')
