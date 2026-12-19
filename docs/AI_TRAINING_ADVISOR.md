# AI training advisor and experiment workflow

SolarPV offers two distinct AI-assisted training functions: a constrained training recommendation and an experiment planner/comparator. Both are advisory. The configured provider sees aggregate dataset metadata only; it does not receive raw images, orthomosaic pixels or label-file contents.

## Provider configuration

AI credentials are optional. Configure these environment variables in the process that runs the SolarPV API:

```powershell
$env:SOLARPV_AI_API_KEY = "<provider API key>"
$env:SOLARPV_AI_MODEL = "<structured-output-capable model name>"
$env:SOLARPV_AI_BASE_URL = "https://api.openai.com/v1"
```

For VLM Review, the configured model must also accept image input. Provider URLs must use HTTPS, except loopback HTTP endpoints.

## Recommendation flow

1. Prepare the dataset in the Train workspace.
2. Request `POST /api/v1/train/ai/recommendations` with the project ID, dataset YAML and current training configuration.
3. Review aggregate class counts, warnings and proposed settings.
4. Start only through `POST /api/v1/train/ai/start` with explicit confirmation. The API rechecks the dataset identity and uses the normal training worker.

## Experiment planning

`POST /api/v1/train/ai/experiments/plan` can build an experiment plan from a source dataset parent folder or a dataset YAML. The planner records the source fingerprint, canonical class distribution, available image/label counts, negative-sample summary, validation split fraction, split strategy and split seed. It can propose bounded candidate configurations; it does not execute a run while planning.

Each planned experiment is separately confirmed by the operator before it is started. Starting re-computes the source dataset fingerprint and refuses a stale source. The normal worker performs training and retains the model and validation results. No model is automatically deployed, promoted or selected as production.

## Validation-based comparison

`POST /api/v1/train/ai/experiments/compare` compares completed, eligible runs that were started from the plan. A comparison requires the same project and source dataset fingerprint, including the split configuration, and usable validation evidence. The service compares validation metrics and verified model artifacts, then reports a recommendation. It does not promote or deploy any model.

A result from a different source fingerprint, missing validation evidence, incomplete run, or unverified model artifact is not considered a valid head-to-head comparison.

## Safety and operational limits

- AI planning is advisory. Every training experiment requires explicit operator confirmation.
- Only aggregate metadata is sent to the provider; local training reads the dataset on the API/worker host.
- Candidate experiments do not change the active model.
- The comparison is meaningful only when the source data and validation split are identical.
- Reviewed missed-issue samples are not automatically merged into this experiment source by the current planner. Add them to the prepared dataset through the supported training workflow before planning if they are required.
- AI features are optional; ordinary manual training and inference work without an AI key.
