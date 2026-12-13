# SolarPV MCP Co-Pilot

The optional MCP Co-Pilot is a separate stdio process that connects to an already running SolarPV API. It does not create or initialize the API application.

## Install and start

Install the optional official MCP SDK v1 extra into the same permanent private environment used by SolarPV. On Windows, run:

```powershell
.\Install_MCP_Components.bat
```

The installer resolves the saved application folder, installs into `<application-folder>\venv`, and keeps pip's download/build cache in `<application-folder>\cache\pip`. These paths are reused across app restarts and ZIP updates. Do not install MCP into a separate system Python environment.

The AI Co-Pilot workspace in the SolarPV UI shows the MCP SDK status, an install command, and a copyable client configuration for the running local app. Start SolarPV as usual, paste that configuration into your MCP host, then restart the host. The UI cannot observe whether that external host connected. Example client configuration (replace the Python executable with the absolute path to the SolarPV environment):

```json
{
  "mcpServers": {
    "solarpv": {
      "command": "D:\\SolarPVData\\venv\\Scripts\\python.exe",
      "args": ["-m", "thermoai.mcp_server"],
      "env": {
        "SOLARPV_MCP_API_URL": "http://127.0.0.1:8765",
        "SOLARPV_HOME": "D:\\SolarPVData"
      }
    }
  }
}
```

The default URL is `http://127.0.0.1:8765`. HTTP is restricted to loopback. Remote API origins must use HTTPS and `SOLARPV_API_TOKEN` with at least 32 characters; configure that secret through the MCP host's secret/environment mechanism rather than committing it to this file. This bridge uses SDK v1 because the SolarPV app supports Python 3.10; the SDK v2 line requires a newer Python runtime.

## Tools and confirmation

The server exposes bounded, path-minimized read tools for API health, projects, datasets, jobs, job status and inference summaries. It also exposes the following operator workflows:

- `solarpv_copilot_chat`: continues a Co-Pilot conversation. Pass back the `conversation_id` returned by the previous call to keep the same conversation and its persisted history. Read-only Co-Pilot tools execute against the live API; state-changing proposals are handled one by one through MCP elicitation.
- `solarpv_ai_training_recommendation`: requests a constrained training recommendation. The host first asks the operator to consent to sending aggregate image/class/label statistics to the configured AI provider. The images and raw label files are not uploaded. The dataset YAML path is sent only to the configured SolarPV API so it can inspect the dataset in the API host environment; the provider receives aggregate statistics, not the path, imagery or raw label contents.
- `solarpv_start_ai_recommended_training`: starts a previously saved recommendation after a separate explicit host-user approval. The API revalidates the dataset fingerprint, allowlisted parameters and single-use recommendation claim before dispatching the normal training worker.
- `solarpv_start_training`, `solarpv_start_inference`, `solarpv_cancel_job`, `solarpv_pause_job` and `solarpv_resume_job`: direct, bounded lifecycle tools. Each requires an MCP elicitation approval; a model cannot set a `confirmed` argument.

Co-Pilot chat may also stage `change_setting`, `start_training`, `start_detection`, `cancel_job`, `pause_job`, `resume_job`, `reclassify_detection`, `remove_detection` and `add_detection` actions. Each pending action is separately shown to the operator. The approval prompt describes the target and important parameter changes while omitting absolute local paths. A missing/declined elicitation fails closed; the staged action is declined rather than executed. MCP responses remove action tokens, credential-like strings and local filesystem paths.

The HTTP client disables environment proxies and never follows redirects, so a configured bearer token is not forwarded to a redirected origin. MCP payloads are capped at 1 MiB and API responses at 2 MiB. Returned summaries are allowlisted and bounded.

The official MCP SDK is an optional dependency (`pip install -e ".[mcp]"`). The project CI test installation includes this extra so the official in-memory MCP protocol tests run rather than being skipped. An external desktop host still needs a real connection/elicitation acceptance test on the target Windows installation; that is not inferred from the in-memory protocol test.

The bridge forwards requested input paths to the configured SolarPV API, which remains responsible for its existing validation and data-root checks. Use only a trusted local API or a properly secured hosted endpoint.

## Audit and limits

Sanitized action history is appended to `logs/mcp_audit.jsonl` under `SOLARPV_HOME` (or the platform app-data default). The audit target must be a regular non-linked file; the append path uses no-follow and non-blocking flags where the platform provides them and verifies the opened file identity before writing. It records timestamps, tool/event names, safe resource IDs, status, and outcome; request payloads, filesystem paths, tokens, and response bodies are excluded. This is a single-API bridge and does not add user identity, tenant isolation, or hosted authorization beyond the API's existing controls.

### Training pause and resume

The Co-Pilot and MCP server can request a cooperative pause or resume for an active training job. The trainer acknowledges pause at the next batch-start boundary and waits without suspending the Python process or interrupting a running GPU operation. A cancellation request takes precedence and interrupts the wait. Pause/resume is training-only; inference jobs continue to support safe cancellation but not pause/resume. Both Co-Pilot and MCP actions require explicit operator approval.
