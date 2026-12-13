# AI training advisor

SolarPV includes an API-first AI advisor for training setup. The advisor reads the selected dataset YAML and paired labels locally, sends aggregate class/image/label counts to an OpenAI-compatible chat-completions endpoint, and stores the validated recommendation in the SolarPV SQLite database. It does not upload imagery or raw labels.

The recommendation is advisory. To start training, a user must explicitly submit the saved recommendation with `confirmed: true`. SolarPV rechecks that the dataset has not changed, starts the normal training worker with the saved allowlisted parameters, and links the job to the recommendation. This feature does not promote or deploy model artifacts.

## Configure an optional provider

AI credentials are optional. Ordinary training and inference do not require them. In PowerShell, configure the variables before launching SolarPV:

```powershell
$env:SOLARPV_AI_API_KEY = "<provider API key>"
$env:SOLARPV_AI_MODEL = "<structured-output-capable model name>"
$env:SOLARPV_AI_BASE_URL = "https://api.openai.com/v1" # optional; loopback HTTP is allowed for a local provider
```

Only HTTPS provider URLs are accepted, except HTTP loopback endpoints. Do not put the key in project settings, source control, or request bodies. The key is read from the process environment and is never stored in the database.

## Request and review flow

1. `GET /api/v1/projects` to get the default training project ID.
2. `POST /api/v1/train/ai/recommendations` with `project_id`, `data_yaml`, and optional current parameter values. The response includes a `recommendation_id`, aggregate dataset summary, rationale, and quality warnings.
3. Review the dataset summary and proposed `epochs`, `batch`, `imgsz_h`, and `imgsz_w`.
4. To start, call `POST /api/v1/train/ai/start` with the recommendation ID and `confirmed: true`. The endpoint rejects stale, reused, or unconfirmed recommendations and starts the existing training job pipeline.

Example request body for step 2:

```json
{
  "project_id": "<default-project-id>",
  "data_yaml": "D:/SolarPV/datasets/site-a/data.yaml",
  "current_config": {"epochs": 100, "batch": 8, "imgsz_h": 512, "imgsz_w": 640}
}
```

Example request body for step 4:

```json
{"recommendation_id": "<returned-id>", "confirmed": true}
```

The AI Co-Pilot workspace supports allowlisted tool-assisted chat alongside the training recommendation panel. Read-only tools may inspect live SolarPV state; every state-changing proposal is persisted and requires explicit operator approval before execution. MCP hosts use the same API chat/action contracts and collect approval through MCP elicitation. Provider base URLs are validated, non-loopback HTTP is rejected, and HTTP redirects are not followed so provider credentials cannot be forwarded to a redirect target. AI services are optional and need a valid provider key/model to return recommendations.


### Conversation-bound action approvals

State-changing Co-Pilot proposals are tied to the browser-local conversation UUID that created them. Approve and decline actions must submit that same conversation ID; a cross-thread request is rejected without consuming the real pending token. This prevents accidental cross-conversation token use but is not an authentication or RBAC mechanism. The MCP host uses the same conversation ID across turns; MCP action tokens never appear in the final tool response. Each proposed mutation receives its own host-side approval request. AI-recommended training starts also use a persistent SQLite single-use claim so concurrent confirmation calls cannot queue duplicate runs.
