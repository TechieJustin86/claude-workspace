# v6.6.2

- Fixed the Briefing page's first row (Priority Signals/Timers/Calendar) rendering with a large block of empty space below its content. The grid rows now size to their own content instead of being forced into equal thirds of a fixed total height, and the news panel's headline list is now height-bounded with internal scrolling instead of growing unbounded and stretching its row-mate.

# v6.6.1

- News feeds on Briefing now render as separate boxes per feed (with each feed's own headline count) instead of one flattened, interleaved list.

# v6.6.0 Weather + News

- Added ARES's first two outbound-internet features, both opt-in and off by default: local weather (Open-Meteo, no API key, cached ~30 min) and RSS/Atom news feeds (up to 8, cached ~20 min). Nothing is fetched until you set a location or add a feed in Settings.
- New Briefing panels for current conditions + a 4-day outlook, and a headline list linking out to the source; a compact temperature readout appears on Overview once weather is on.
- Updated `docs/SECURITY.md`, `README.md`, and the in-app Security Posture panel to accurately describe the new opt-in outbound calls — every other part of ARES remains fully local.

# v6.5.0 Project Command v2

- Each project card now shows a "needs attention" chip driven by a real heuristic (uncommitted changes, unpushed/behind commits, staleness), replacing the single lump "MODIFIED" count with a proper staged/unstaged/untracked split and a human "last commit Nd ago."
- Added search (name/path/branch) and sort (needs attention / name / last commit) for the Projects view, plus pinning (stored in the browser, pinned projects always sort to the top).
- Added a per-project "Terminal" button that opens a shell rooted at that project's folder, reusing the same safe subprocess pattern as the existing ARES Terminal action.

# v6.4.0 Disk Map

- Added a WinDirStat-style Disk Map view: pick any local folder (quick-picks for Desktop/Documents/Downloads/ARES, or type an absolute path) and see a true squarified treemap of its contents.
- Click any folder tile to drill down into it; breadcrumb and "up one level" navigate back out. Scanning is entirely on-demand — nothing scans until you ask it to.
- Scanning is lazy and bounded per level: each folder's size is computed independently and capped, so pointing it at an entire drive root stays responsive instead of blocking on a full recursive listing.

# v6.3.0 Systems v2

- Added local telemetry history: a background sampler records CPU/memory/disk/network every 30s to `data/telemetry.jsonl` (bounded to ~24h), with a new 15-minute/1-hour/all-time graph on the Systems page.
- Added a storage deep-scan: largest folders and files across Desktop/Documents/Downloads, a stale-downloads callout (30+ days old), duplicate-file candidates (by name+size), and a disk-space forecast derived from the telemetry trend.
- Added real per-process CPU% on Windows via `GetProcessTimes` (previously always showed "--"); gracefully falls back to "--" for protected/inaccessible processes rather than guessing.

# v6.2.1

- Removed the Claude Desktop MCP integration entirely, at the user's request: no more MCP bridge, installer/check/uninstall scripts, `.venv-mcp`, Claude Link UI, or `/api/claude` backend surface. ARES now makes zero outbound calls of any kind, to anything.

# v6.2 Hardening Pass

- Fixed Claude Link reporting "READY" when the registered MCP entry pointed at a different (renamed/moved/deleted) ARES install; the status now cross-checks the registered command/args against this install's actual paths and reports a distinct "stale path" state.
- Cached process-count and network-throughput sampling (both backed by `tasklist`/`netstat` subprocess calls on Windows) so they refresh at most once every 5 seconds instead of on every telemetry poll.
- Cached per-project Git status for 15 seconds so `/api/projects` and `/api/briefing` no longer re-run 4 `git` subprocess calls per project on every fetch.
- Fixed the project registration dialog not submitting on Enter; "Register project" is now the form's real submit control instead of a plain button, so Enter and click both work.
- Closed a race condition where concurrent add/remove project requests could drop each other's changes; the full read-modify-write now holds the state lock throughout.

# v6.1 Clean Layout

- Fixed project registration modal close/cancel behavior.
- Consolidated all supporting scripts under `scripts/`.
- Kept only the Windows root launcher `START_ARES.bat`.
- Removed duplicate `.command` and `.sh` implementations.
- Updated Claude MCP installer/check/uninstall paths.
- Updated backend path resolution for the new folder layout.
- Prevented backend/config/data files from being served as static browser content.
- Preserved loopback-only ARES and read-only Claude STDIO MCP architecture.
