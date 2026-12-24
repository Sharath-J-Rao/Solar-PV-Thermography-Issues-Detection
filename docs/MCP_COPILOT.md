# SolarPV MCP AI Advisor

The optional MCP AI Advisor is a separate stdio process connected to an already running SolarPV API. It never creates or initializes the application.

## Install and start

Run `Install_MCP_Components.bat` from the release folder. The installer resolves the same validated permanent application folder as the main launcher, ensures the versioned app source is installed under `<application-folder>\\app\\<version>`, and installs the MCP extra into `<application-folder>\\venv`. It does not install the package in editable mode from the ZIP extraction directory.

The AI AI Advisor workspace shows the client configuration. Use the absolute Python executable from the permanent venv and restart the external MCP host after saving the configuration.

## Read-only and approval-bound tools

Read-only capabilities include health/status, projects, datasets, jobs, detections and inference summaries. The AI Advisor also supports VLM pattern analysis over bounded detections, project pattern listing, and staging a save-pattern proposal.

Mutating actions include batch reclassification, saving a visual pattern, job lifecycle changes, settings changes and training/detection starts. Each staged action requires a separate host-side approval. Approval tokens are short-lived, single-use and bound to the conversation that created the proposal. A declined, missing, stale or cross-conversation approval fails closed.

Batch reclassification proposals include expected source classes. Before execution, SolarPV rechecks the current detection record so a detection changed since review is not silently overwritten.

## VLM integration

The `analyze_detection_patterns` read tool inspects bounded thermal crops from the selected inference run. It can compare across source classes rather than assuming a particular defect class. A review accepts at most 100 detection IDs and sends image crops in batches of 16. The crop includes a 20% buffer on each side when source image geometry is available.

`list_visual_patterns` is scoped to the active SolarPV project. `save_visual_pattern` is a separate approval-bound action. Use a separate project for each site whose visual pattern memory must remain isolated.

## Training experiments

The AI training planner uses aggregate data summaries and records a source fingerprint and validation split. Planned experiments must be explicitly approved before each run starts. The comparison endpoint accepts only eligible completed runs from the same source fingerprint and project with validation evidence. MCP cannot deploy or promote model artifacts.

## Hosted and security boundaries

The MCP bridge inherits the API's authentication and storage boundaries. It does not add user identity, role-based access control or multi-tenant isolation. Use it only with a trusted local API or an appropriately secured hosted deployment. Do not place provider keys or bearer tokens in source control or this document.


### Make Data workflow tools (interim v2.1.10.73)
The MCP server now exposes:
- solarpv_start_make_data: queues a single GeoTIFF/issue GeoJSON into the existing dataset builder. Requires host-user approval.
- solarpv_start_batch_make_data: queues folder-based pairing and independent datasets. Each raster keeps its native CRS. Requires host-user approval.
- solarpv_get_job_status: polls the persisted Make Data job with its returned job_id (existing tool).
- solarpv_cancel_job: requests cooperative stop through the existing lifecycle endpoint (existing tool, approval required).
- solarpv_train_from_make_data_job: starts the existing training service from a **fully completed** Make Data job without disclosing a YAML/path to the MCP model. Requires approval.

The AI Advisor allows the corresponding start_make_data, start_batch_make_data, train_from_make_data_job tools, each staged for explicit approval. The browser uses asynchronous Make Data POST /api/v1/dataset/make-job or /api/v1/dataset/make-folder-job; job status at GET /api/v1/jobs/{job_id}/status; job result at GET /api/v1/jobs/{job_id}; cancellation at POST /api/v1/jobs/{job_id}/cancel; and approved training handoff at POST /api/v1/dataset/jobs/{job_id}/train.

The full autonomous training -> inference -> review workflow is **not yet implemented**. Dataset job workers are currently in-process and not resumable after API process loss. Treat this as an interim source implementation pending real-data and runtime acceptance.

## Connecting ChatGPT (Developer Mode / Codex) & Remote MCP Clients (`cp0120`)

1. **In-App OpenAI / ChatGPT Provider:** HelioRise natively supports OpenAI/ChatGPT (`https://api.openai.com/v1`) under **Settings → AI Co-Pilot** (and separately under **Settings → Vision-Language Model**).
2. **ChatGPT Desktop / Codex (STDIO):** Point Codex / ChatGPT Desktop MCP settings to `python -m thermoai.mcp_server` (uses `stdio` transport by default).
3. **ChatGPT Web Developer Mode (Streamable HTTP over HTTPS):**
   - Start the SolarPV MCP server in Streamable HTTP stateless mode bound to loopback:
     ```bash
     python -m thermoai.mcp_server --transport streamable-http --host 127.0.0.1 --port 8766 --stateless-http
     ```
   - Expose `http://127.0.0.1:8766/mcp` via an authenticated HTTPS tunnel (e.g., Cloudflare Tunnel or Caddy HTTPS reverse proxy) and register `https://<your-tunnel-domain>/mcp` in ChatGPT **Settings → Connectors / Plugins → Add custom MCP server (Streamable HTTP)**.
   - For unattended tool execution from clients without interactive MCP elicitation, enable **Unattended Local MCP Auto-Approve** in **Settings → AI Co-Pilot** (or set `SOLARPV_MCP_AUTO_APPROVE=1` on loopback).
4. **Dynamic Sequential Queue Control (`68` MCP tools):** Models can inspect (`solarpv_get_scheduler_status`), start (`solarpv_start_training_scheduler`), dynamically append runs even while a sequence is actively executing (`solarpv_add_scheduler_run`), skip (`solarpv_skip_scheduler_run`), stop (`solarpv_stop_training_scheduler`), or trigger Human Intervention (`solarpv_intervene_scheduler_copilot`).
