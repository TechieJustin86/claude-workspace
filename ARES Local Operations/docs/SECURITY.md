# ARES security profile

- HTTP bind is hard-coded to `127.0.0.1`.
- Remote/LAN bind mode is not provided.
- Non-local Host headers are rejected.
- CORS is not enabled.
- State-changing ARES API calls require the in-memory local session token.
- There is no arbitrary shell HTTP endpoint.
- Custom local actions are loaded from `config/actions.json`, default disabled, and execute with `shell=False`.
- Static HTTP serving blocks `config/`, `data/`, `backups/`, and all files in `scripts/` except `scripts/app.js`.

## Outbound network calls

ARES has exactly two outbound-internet features, both opt-in and both off by default:

- **Weather** — only activates once you set a location in Settings. Fetches current conditions from Open-Meteo (no API key, no account, no tracking), cached for ~30 minutes.
- **News feeds** — only fetches URLs you explicitly add in Settings, up to 8, cached for ~20 minutes.

Neither feature transmits anything about your workstation, files, or activity — only the location you typed (for weather lookup) or the feed URL itself (for RSS). Disabling weather or removing all feeds returns ARES to making zero outbound calls of any kind. Every other part of ARES remains 100% local, always.
