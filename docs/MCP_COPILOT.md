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

Read tools expose API health, project/dataset/job summaries, job progress, and compact inference summaries. Lists are capped at 100 entries; MCP request payloads are capped at 1 MiB and API responses at 2 MiB. The HTTP client disables environment proxies and never follows redirects, so a configured bearer token is never forwarded to a redirected origin. Returned summaries omit local file paths, raw detections, and unrecognized fields.

The only mutating tools currently exposed are training start, inference start, and job cancellation. Each uses MCP elicitation to request an explicit user approval from the host. The tool schema has no model-controlled `confirmed` switch. If the MCP client lacks elicitation support, the request fails closed; do not enable mutations in clients that cannot display and collect the approval. No review mutation is exposed because the current API has no sufficiently established review write contract for this bridge.

The bridge forwards requested input paths to the configured SolarPV API, which remains responsible for its existing validation and data-root checks. Use only a trusted local API or a properly secured hosted endpoint.

## Audit and limits

Sanitized action history is appended to `logs/mcp_audit.jsonl` under `SOLARPV_HOME` (or the platform app-data default). The audit target must be a regular non-linked file; the append path uses no-follow and non-blocking flags where the platform provides them and verifies the opened file identity before writing. It records timestamps, tool/event names, safe resource IDs, status, and outcome; request payloads, filesystem paths, tokens, and response bodies are excluded. This is a single-API bridge and does not add user identity, tenant isolation, or hosted authorization beyond the API's existing controls.

### Training pause and resume

The Co-Pilot and MCP server can request a cooperative pause or resume for an active training job. The trainer acknowledges pause at the next batch-start boundary and waits without suspending the Python process or interrupting a running GPU operation. A cancellation request takes precedence and interrupts the wait. Pause/resume is training-only; inference jobs continue to support safe cancellation but not pause/resume. Both Co-Pilot and MCP actions require explicit operator approval.
