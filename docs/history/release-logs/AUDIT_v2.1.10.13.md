# Engineering audit — v2.1.10.13

## Scope and method

Source-level review of the current v2.1.10.13 tree, concentrating on schema v5, persistent detections, reviewer-history retention, job-event history, lineage API and carried-forward backup/recovery code. **No automated tests were run or modified.** This is not a production certification or full independent security audit.

## Implemented in source

| Area | Current implementation | Remaining acceptance |
|---|---|---|
| 41-class database compatibility | Schema migrates detection indices to the 0–40 contract; new persistence validates model index and geometry. | Run migrations against representative real v2.1.10.2+ databases and confirm record counts/foreign keys before production rollout. |
| Detection persistence | Upsert by stable detection ID, scoped to originating run; geometry and source/localization provenance persisted. | Define explicit stale-detection reconciliation for intentionally changed inference outputs without deleting reviewed records. |
| Review persistence | Existing review status and non-empty notes are retained during result upserts; separate review events remain linked to detections. | Confirm every GUI decision path uses the same store service and validate restart/reopen flows on target installation. |
| Job management | Durable job state plus bounded append-only lifecycle/progress event records; migration snapshots for legacy jobs. | Operational crash/restart exercises on Windows and large job-history retention benchmark. |
| Training lineage | Explicit run-to-dataset links and migration backfill from model registry; run-lineage API returns datasets, model, jobs and exports. | Verify all GUI training paths attach every dataset/config/checkpoint consistently; historical records may lack data not previously stored. |
| Exports | Export records and run lineage are exposed by the existing store/API. | Verify each export path, checksum and originating run on production workflows. |
| Backup/restore | Guarded restore, archive member/checksum validation, safety snapshot, staging and rollback are carried forward. | Disaster-recovery acceptance with representative production DB sizes and Windows file-lock behaviour. |

## Architecture observations

- The application remains a single packaged FastAPI/browser application using a shared SQLite persistence layer; no parallel persistence subsystem was introduced.
- Job event writes share the transaction that updates the job record, avoiding state/event split-brain within a committed transaction.
- Detection upserts avoid destructive replacement and reject an existing identifier owned by a different run.
- The current schema uses foreign keys to preserve project/run/dataset/job relationships.
- The 41-class taxonomy remains authoritative; severity remains excluded.

## Outstanding production gates

1. No automated tests were run for this increment, by instruction.
2. Migration acceptance on copies of actual prior-version databases remains required.
3. Windows clean-machine deployment and OS process lifecycle behavior remain unverified here.
4. YOLO26/CUDA runtime and `.pt`/ONNX parity require the pinned target runtime and GPU.
5. DJI/FLIR/Sentera decoding and radiometric accuracy require vendor reference samples and known reference temperatures.
6. Geospatial localization and model accuracy require representative flights, control points and independently labelled site data.
7. External production-platform adapter remains deferred until the platform API/authentication contract is available.

## Non-claims

This audit does not claim zero bugs, complete runtime-error freedom, radiometric accuracy, survey-grade geolocation or production readiness.
