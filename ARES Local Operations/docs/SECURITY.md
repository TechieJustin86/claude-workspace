# ARES security profile

- HTTP bind is hard-coded to `127.0.0.1`.
- Remote/LAN bind mode is not provided.
- Non-local Host headers are rejected.
- CORS is not enabled.
- State-changing ARES API calls require the in-memory local session token.
- There is no arbitrary shell HTTP endpoint.
- Custom local actions are loaded from `config/actions.json`, default disabled, and execute with `shell=False`.
- Static HTTP serving blocks `config/`, `data/`, `backups/`, and all files in `scripts/` except `scripts/app.js`.

ARES has no outbound network calls of any kind. Nothing about this machine is ever sent anywhere.
