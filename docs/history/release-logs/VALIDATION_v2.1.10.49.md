# Validation record — v2.1.10.49

- No test suite or browser automation was run for this increment.
- The AI chat requires `SOLARPV_AI_API_KEY` and `SOLARPV_AI_MODEL` in the app process environment; typed messages are sent to the configured OpenAI-compatible provider. No credentials are stored by the UI.
- The MCP area shows setup information and a client configuration snippet. External MCP client connection and tool execution are not observable from the SolarPV browser app and were not tested.
- The existing recommendation-start endpoint still requires explicit confirmation.
- The previous .48 source baseline was 312 passed, 6 skipped; it does not validate this increment.
