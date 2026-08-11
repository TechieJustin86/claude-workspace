# ARES LOCAL OPERATIONS OS
## Master Project Handoff for Claude

> **AMENDMENT (v6.3):** The Claude Desktop MCP integration described throughout this
> document (sections 26-33, and referenced elsewhere as "Claude Link") has been
> **removed entirely** at the user's request. There is no MCP bridge, no installer
> scripts, no Claude Link UI, and no `claude_mcp`/`/api/claude` backend surface
> anymore. ARES makes zero outbound network calls of any kind. The rest of this
> document is preserved as historical/architectural context and remains accurate
> for everything unrelated to Claude — treat any Claude/MCP-specific section below
> as superseded by this note.

You are taking over development of a project called **ARES Local Operations OS**.

Please read this entire handoff before making changes. After receiving the actual project files, inspect the existing implementation before rewriting, replacing, or reorganizing anything.

The current release is:

**ARES Local Operations OS v6.1.0 // Clean Layout**

Primary target platform:

**Windows**

Primary use case:

**A cinematic, local-only workstation operations dashboard that is useful enough to remain open on a second monitor every day.**

---

# 1. PROJECT ORIGIN

ARES began as an experiment inspired by the visual language of futuristic cinematic interfaces such as the displays seen in Iron Man films.

The original goal was essentially:

> Build an absurdly good-looking futuristic HUD in HTML/CSS/JavaScript.

It evolved through several iterations:

1. Basic animated sci-fi HUD
2. ARES / OMEGA cinematic command deck
3. Real local system telemetry
4. Local Operations OS
5. Safe workstation actions and project monitoring
6. Claude Desktop integration through MCP
7. Current clean Windows-focused v6.1 architecture

ARES should no longer be treated as merely a visual demo.

The project philosophy is now:

> **Make the cinematic interface real.**

The visual presentation should feel like a fictional advanced operating system, but the information underneath it should increasingly represent actual useful workstation state.

ARES should eventually answer three questions extremely well:

1. **What is happening on my computer?**
2. **What needs my attention?**
3. **What can I safely do about it?**

The long-term goal is for ARES to become a genuine **local workstation command center**.

---

# 2. DESIGN PHILOSOPHY

ARES should feel:

- cinematic
- futuristic
- highly polished
- technologically sophisticated
- dense without becoming confusing
- animated without becoming distracting
- functional rather than decorative
- powerful without becoming dangerous

Think:

**space-agency command room + fictional advanced suit computer + workstation operations console**

The user originally described the desired quality level jokingly as:

> Emmy-winning, God-tier, GOAT.

Take that seriously from a design-quality standpoint.

Animations, transitions, hierarchy, typography, telemetry presentation, sound design, and interaction details should feel intentional.

However:

**Function now matters more than adding random HUD decoration.**

Every major visual component should increasingly have an actual meaning.

---

# 3. CURRENT PROJECT STRUCTURE

The current clean package is organized approximately as follows:

```text
ARES-Local-Operations-OS-v6.1-Clean/
│
├── START_ARES.bat
├── index.html
├── styles.css
├── VERSION.txt
├── README.md
│
├── scripts/
│   ├── app.js
│   ├── server.py
│   ├── mcp_bridge.py
│   ├── install_claude_mcp.py
│   ├── check_claude_mcp.py
│   ├── uninstall_claude_mcp.py
│   ├── requirements-mcp.txt
│   ├── INSTALL_CLAUDE_MCP.bat
│   ├── CHECK_CLAUDE_MCP.bat
│   └── UNINSTALL_CLAUDE_MCP.bat
│
├── config/
│   └── actions.json
│
├── data/
│   ├── state.json
│   └── events.jsonl
│
├── backups/
│
└── docs/
    ├── SECURITY.md
    ├── CLAUDE_SETUP.md
    └── RELEASE_NOTES.md
```

This organization was intentional.

The root directory should remain clean.

`START_ARES.bat` is the primary launcher.

Supporting scripts belong inside:

```text
scripts/
```

Do not create multiple implementations of the same launcher in several languages unless there is an actual requirement.

For this Windows-focused package, redundant `.sh` and `.command` launchers were intentionally removed.

---

# 4. STARTUP MODEL

The normal user experience should be extremely simple:

```text
Double-click START_ARES.bat
```

The launcher searches for:

```text
py
```

and then:

```text
python
```

and starts:

```text
scripts/server.py --open
```

The Python server automatically opens the dashboard in the default browser.

Normal address:

```text
http://localhost:8000
```

If port 8000 is unavailable, ARES searches nearby ports automatically.

No Node.js/npm development environment is required.

The backend intentionally uses Python wherever possible to keep deployment simple.

---

# 5. LOCAL-ONLY REQUIREMENT

This is one of the most important project constraints.

ARES must **always remain local-only**.

The user explicitly does not want the application to create network-security concerns on the backend.

The HTTP server is therefore intentionally bound to:

```text
127.0.0.1
```

This is not merely the default.

It is a design requirement.

Do not introduce:

```text
0.0.0.0
LAN binding
remote dashboards
remote administration
port forwarding
UPnP
public APIs
remote control servers
```

ARES should not become reachable from another device.

The local-only security story should remain pleasantly boring.

---

# 6. CURRENT HTTP SECURITY MODEL

The backend currently implements several defensive measures.

## Loopback binding

ARES binds to:

```text
127.0.0.1
```

There is no supported remote bind option.

## Host header validation

Requests are accepted only for local hostnames such as:

```text
localhost
127.0.0.1
```

Non-local Host headers are rejected.

## CORS

ARES intentionally does not enable general cross-origin access.

## Security headers

Current HTTP responses include protections such as:

```text
X-Content-Type-Options: nosniff
Referrer-Policy: no-referrer
Cross-Origin-Resource-Policy: same-origin
Cross-Origin-Opener-Policy: same-origin
X-Frame-Options: DENY
Content-Security-Policy
```

## State-changing API authentication

ARES generates an in-memory session token.

The frontend retrieves it from:

```text
GET /api/session
```

Write operations require:

```text
X-ARES-Token
```

This is intended to prevent unrelated local browser content from casually invoking ARES write actions.

## Static file protection

The web server intentionally refuses browser access to:

```text
/config/
/data/
/backups/
```

It also blocks backend files under:

```text
/scripts/
```

with the exception of:

```text
/scripts/app.js
```

This allows the browser application to load its JavaScript without exposing backend Python source/configuration through the HTTP server.

Continue preserving this boundary.

---

# 7. NO ARBITRARY SHELL API

This is another non-negotiable architectural rule.

ARES must **not** expose an HTTP endpoint such as:

```text
/run?command=...
```

or anything equivalent.

There must be no generic browser-to-shell bridge.

ARES actions should instead use a controlled allowlist.

That distinction is extremely important.

---

# 8. CURRENT FRONTEND MODULES

ARES currently contains eight main views.

Keyboard shortcuts `1` through `8` correspond to them.

---

## 8.1 OVERVIEW

Purpose:

Give the operator an immediate understanding of workstation condition.

Current content includes:

- workstation core visualization
- host identity
- live telemetry
- readiness/health visualization
- attention queue
- local services
- quick operations
- recent downloads

This page should eventually become the best possible answer to:

> What needs my attention right now?

The Overview page should stay concise compared with the deeper modules.

---

# 9. SYSTEM COMMAND

The Systems page represents actual workstation telemetry.

Current functionality includes:

### CPU

Real CPU utilization.

### Memory

Physical memory usage.

### Disk

Disk usage for the drive containing ARES.

### Network

Local machine network throughput.

### Uptime

Operating-system uptime.

### Process count

Number of running processes where available.

### Temperature

Temperature when the operating system exposes usable thermal data.

Do not fabricate temperature readings when unavailable.

Display unavailable state honestly.

---

# 10. PROCESS TELEMETRY

ARES currently provides a list of high-memory processes.

On Windows it uses:

```text
tasklist
```

Processes include information such as:

```text
name
PID
memory usage
```

Windows CPU-per-process telemetry is currently not implemented in the same way as Unix systems.

A useful future improvement would be more detailed Windows process telemetry without introducing a heavyweight or risky dependency.

Potential additions:

- CPU usage per process
- process executable path
- process start time
- parent process
- thread count
- signed/unsigned executable indication
- optional process search/filtering

Be conservative about privileged information and operations.

The default process view should remain read-only.

---

# 11. LOCAL CONNECTION TABLE

ARES includes an **Active Local Connections** display.

On Windows this currently uses:

```text
netstat -ano -p tcp
```

It displays existing operating-system TCP connections including approximately:

```text
protocol
local endpoint
remote endpoint
state
PID
```

Important distinction:

**This is not network scanning.**

ARES is reading the local connection table already known by Windows.

Do not turn this feature into:

- subnet scanning
- LAN discovery
- ARP sweeps
- port scanning
- device probing
- remote service discovery

The user specifically wants to avoid network-security concerns.

Passive/local connection inspection is acceptable.

Active network reconnaissance is not part of ARES.

---

# 12. STORAGE ANALYSIS

ARES currently reports primary drive statistics including:

```text
total
used
free
percentage used
```

It also performs bounded estimates for important user folders:

```text
Desktop
Documents
Downloads
```

On Windows, ARES reads Windows Known Folder/User Shell Folder locations instead of assuming everything lives directly under:

```text
C:\Users\<user>\
```

This is important because the user's machine uses corporate OneDrive redirection.

ARES must continue supporting redirected paths such as OneDrive Desktop/Documents locations.

Folder scanning is intentionally bounded to avoid enormous recursive operations.

Do not turn startup into a full-drive indexing operation.

Future storage improvements could include:

- largest folders
- largest files
- duplicate-file candidates
- old download detection
- temporary-file analysis
- low-space predictions
- disk growth trends

Potentially destructive cleanup operations should always be explicit and conservative.

---

# 13. DOWNLOADS

ARES displays recently modified files from the user's Downloads folder.

Current information includes:

```text
filename
size
modified time
extension
```

This is local filesystem inspection only.

Potential future improvements:

- grouping by file type
- age indicators
- "large recent downloads"
- stale download warnings
- open containing folder
- safe archive suggestions

Do not automatically delete downloads.

---

# 14. OPERATIONS

ARES includes an **Operations** module.

The philosophy here is:

> Useful buttons. No chaos cannon.

Current built-in actions include approximately:

```text
Open Downloads
Open Documents
Open Desktop
Open ARES Folder
System Monitor
ARES Terminal
Backup ARES Data
Clear ARES Archive
```

These are explicit actions implemented by the backend.

---

# 15. CUSTOM AUTOMATIONS

Custom actions are defined in:

```text
config/actions.json
```

The default example is disabled.

Example concept:

```json
{
  "id": "example_work_mode",
  "label": "Example Work Mode",
  "enabled": false,
  "executable": "notepad.exe",
  "args": [],
  "cwd": "%USERPROFILE%"
}
```

Custom actions:

- must be explicitly enabled
- should use executable + argument arrays
- run with `shell=False`
- should never accept arbitrary browser-supplied command strings

Prefer absolute executable paths where practical.

Potential future automation examples:

```text
Work Mode
Development Mode
Launch Project Stack
Backup Workspace
Open Daily Applications
Start Local Development Services
```

But these should continue using the allowlist model.

---

# 16. BACKUP

ARES can create a local ZIP backup of:

```text
data/
config/
```

Backups are stored under:

```text
backups/
```

This backs up ARES state/configuration, not the entire workstation.

Future improvements might include:

- backup history display
- restore workflow
- backup metadata
- automatic retention policy

Any restore process should include confirmation and ideally create a pre-restore backup first.

---

# 17. PROJECT COMMAND

Projects are one of the most important areas for future expansion.

ARES lets the user register arbitrary existing local directories.

Project information is stored in:

```text
data/state.json
```

Default state resembles:

```json
{
  "projects": [],
  "profile": {
    "callsign": "OPERATOR"
  }
}
```

A project contains approximately:

```text
ID
name
path
added timestamp
```

ARES verifies that the supplied project path exists and is a directory.

Duplicate project registration is prevented.

ARES can:

```text
register project
remove project registration
open project folder
```

Removing a project from ARES should not delete the actual project folder.

---

# 18. GIT PROJECT TELEMETRY

If Git is installed and available on PATH, ARES detects whether registered projects are Git repositories.

Current local Git information includes:

```text
repository status
current branch
dirty/modified file count
ahead count
behind count
recent commits
```

Git activity must remain **local-only** unless explicitly redesigned later.

ARES currently does not perform:

```text
git fetch
git pull
git push
remote API calls
GitHub API calls
```

Ahead/behind information comes from locally known repository state.

This is intentional.

Potential future project improvements:

- staged vs unstaged changes
- untracked files
- repository age
- last commit age
- branch visualization
- commit timeline
- project health indicators
- detected technology stack
- package manifests
- local development scripts
- build/test status
- project notes
- favorites/pinning
- project grouping

A particularly useful future feature would be:

> Project command cards that tell the user what requires attention without requiring them to open every repository.

---

# 19. IMPORTANT PROJECT MODAL BUG THAT WAS FIXED

A previous version had a bug in the **Register your first project** dialog.

The project path field was required.

The Cancel and close controls existed inside the form and behaved like implicit submit buttons.

Browser form validation therefore prevented the modal from closing when the required project path was empty.

This created the appearance of a trapped popup.

The v6.1 fix includes both HTML and JavaScript defenses.

The dialog now supports:

```text
X / close button
Cancel
Escape
clicking the dialog backdrop
```

The cancel buttons explicitly use:

```html
type="button"
```

JavaScript also explicitly intercepts modal cancellation.

Do not regress this behavior.

Whenever working with dialogs containing required form fields, confirm that non-submit controls cannot accidentally trigger validation.

---

# 20. BRIEFING

ARES contains a **Local Briefing** module.

The purpose is:

> What needs attention right now?

The backend briefing combines:

- current system telemetry
- storage information
- service state
- recent downloads
- attention signals
- registered projects
- recent ARES events

Current attention examples include:

### CPU pressure

Triggered around high CPU utilization.

### Memory pressure

Triggered around high memory utilization.

### Storage pressure

Triggered when disk usage is very high.

### Claude Link not configured

Informational status.

### Git unavailable

Informational status.

If no issues are detected:

```text
All quiet
```

The briefing system should become more intelligent over time while avoiding constant noisy alerts.

Prioritize meaningful signals.

---

# 21. TIMERS

ARES includes browser-local timers.

Timers are stored using browser:

```text
localStorage
```

Current timer capabilities include:

- label
- duration
- countdown
- completion notification
- optional interface sound
- removal

Timers do not require backend state.

Potential improvements:

- presets
- focus sessions
- recurring timers
- visual progress rings
- session history
- Pomodoro-style workflows

Avoid turning ARES into a complicated task manager unless it genuinely improves the command-center concept.

---

# 22. CALENDAR IMPORT

ARES supports local `.ics` calendar import.

Important privacy behavior:

**The ICS file is parsed inside the browser.**

It is not uploaded to the ARES Python backend.

Parsed calendar events are stored in browser localStorage.

The briefing page displays upcoming imported events.

Potential future improvements:

- drag/drop ICS import
- calendar expiration awareness
- color-coded categories
- day timeline
- "next event" indicator
- local calendar refresh workflows

Do not silently sync cloud calendars.

ARES should remain explicit about what leaves the machine.

---

# 23. ARCHIVE

ARES maintains a local event archive:

```text
data/events.jsonl
```

Events can include things such as:

```text
startup
operations
project registration
project opening
errors
maintenance actions
```

ARES has an Archive view that displays recent events.

The archive can be cleared through an explicit action.

Potential improvements:

- filtering
- event categories
- severity
- search
- export
- timeline visualization
- daily summaries

Avoid storing sensitive information unnecessarily.

---

# 24. SETTINGS

ARES currently stores interface preferences in browser localStorage.

Settings include:

```text
callsign
theme
reduced motion
sound
```

Current visual spectrum/theme concepts include colors such as:

```text
cyan
amber
violet
crimson
```

There is also:

- cinema mode
- fullscreen
- boot animation
- optional synthesized interface audio

Accessibility should remain important.

Reduced-motion mode should actually reduce animation intensity rather than merely change a setting label.

---

# 25. VISUALIZER

The center workstation-core visualization is implemented using browser Canvas and procedural animation.

It reacts in part to actual system state.

Continue evolving this idea.

A major visual goal should be:

> The prettier the interface gets, the more its animation should correspond to real information.

Examples:

CPU pressure could influence:

- core rotation
- pulse rate
- particle activity

Network activity could affect:

- orbital arcs
- data pulses

Memory pressure could affect:

- ring occupancy

Critical alerts could influence:

- accent lighting
- outer reticle behavior

Do not turn every metric into frantic animation.

Keep it elegant.

---

# 26. CLAUDE DESKTOP INTEGRATION

The project originally considered Ollama for a local AI model.

That direction was abandoned because the user already uses **Claude Desktop**.

The current design uses a separate MCP bridge.

This distinction matters.

ARES itself remains local-only.

Claude Desktop launches:

```text
scripts/mcp_bridge.py
```

as a child process through:

```text
STDIO
```

The MCP bridge does not open another HTTP or TCP listener.

The configured MCP server name is:

```text
ares-local-ops
```

---

# 27. MCP ENVIRONMENT

The Claude MCP integration uses a project-local Python virtual environment:

```text
scripts/.venv-mcp/
```

The dependency file is:

```text
scripts/requirements-mcp.txt
```

Current pinned package:

```text
mcp==2.0.0
```

The installer creates the virtual environment if necessary.

Installing the MCP package can require internet access once.

That package-install step is separate from normal ARES operation.

---

# 28. CLAUDE INSTALLER

The Claude installer is:

```text
scripts/install_claude_mcp.py
```

with Windows convenience launcher:

```text
scripts/INSTALL_CLAUDE_MCP.bat
```

The installer:

1. Locates Claude Desktop configuration.
2. Creates the local MCP virtual environment.
3. Installs the MCP SDK.
4. Preserves existing Claude MCP configuration.
5. Creates a timestamped backup of the Claude config.
6. Adds only the ARES MCP server entry.
7. Points Claude Desktop at the local virtual-environment Python executable.
8. Passes `mcp_bridge.py` as the MCP child process.

Claude Desktop must generally be completely restarted after configuration changes.

There are also:

```text
CHECK_CLAUDE_MCP.bat
UNINSTALL_CLAUDE_MCP.bat
```

The uninstall process should remove only the ARES MCP entry and should not destroy unrelated Claude MCP configuration.

---

# 29. CLAUDE MCP SECURITY MODEL

The MCP bridge is deliberately:

**READ ONLY**

Claude currently receives no generic workstation control capability.

There is intentionally no MCP tool for:

```text
shell execution
PowerShell execution
arbitrary file writing
ARES action execution
process killing
remote device control
network scanning
Git push
Git pull
Git fetch
```

This boundary should remain unless the user deliberately approves a future expansion.

---

# 30. CURRENT MCP TOOLS

ARES currently exposes nine read-only tools to Claude.

## system_status

Returns current workstation telemetry such as:

```text
CPU
memory
disk
network
uptime
platform
process count
temperature where available
```

---

## top_processes

Returns high-impact/high-memory processes.

The result is bounded.

---

## storage_status

Returns drive utilization and bounded important-folder storage estimates.

---

## local_connections

Returns the workstation's existing TCP connection table.

This tool explicitly does not scan the network.

---

## registered_projects

Returns ARES-registered projects and locally available Git information.

No Git remote operations occur.

---

## recent_downloads

Returns recent local Downloads entries.

---

## workstation_briefing

Returns the combined ARES workstation briefing.

---

## recent_ares_events

Returns recent entries from the local ARES event archive.

---

## security_profile

Explains the security boundaries to Claude, including:

```text
ARES HTTP bind = 127.0.0.1
remote bind unsupported
MCP transport = STDIO
MCP network listener = false
tools read only
arbitrary shell = false
action execution = false
LAN scanning = false
remote device control = false
ARES cloud logging = false
```

---

# 31. IMPORTANT CLAUDE PRIVACY DISTINCTION

Claude Desktop is not a local language model.

The MCP **transport** is local.

However, when an ARES MCP tool is invoked, the returned information may be supplied by Claude Desktop to Claude's cloud service so the model can reason about it.

ARES should never claim:

> Nothing leaves the computer.

That would be misleading once Claude tools are used.

The correct distinction is:

> ARES does not expose a remote backend. Claude receives only data intentionally returned through approved MCP tools when they are used.

The UI should continue making this understandable.

---

# 32. CLAUDE LINK UI

ARES contains a dedicated **Claude Link** page rather than an embedded fake AI chat box.

The page communicates:

- MCP configuration status
- bridge presence
- environment status
- transport type
- security model
- exposed tools
- setup instructions
- useful prompt starters

Prompt starters can be copied and pasted into Claude Desktop.

Examples of useful Claude requests:

```text
Check ARES and give me a workstation health briefing.

What processes are consuming the most memory?

Look at my registered projects and tell me which ones need attention.

Check my storage and tell me what stands out.

Review recent ARES events for anything unusual.

Explain the ARES security profile.
```

This is preferable to pretending Claude is running inside the browser.

---

# 33. SERVICES

ARES currently checks local service/tool availability including things such as:

```text
ARES
Git
Claude MCP
Docker
```

Docker currently functions primarily as a local availability/running-state signal rather than a full Docker management console.

A future Docker module could be valuable, but be conservative.

Potential read-only Docker telemetry:

- running containers
- stopped containers
- image
- uptime
- port mappings
- CPU
- memory
- health status

Avoid giving the browser unrestricted Docker command execution.

---

# 34. THINGS EXPLICITLY OUT OF SCOPE

Do not introduce the following without discussing them first.

## Home automation dashboard

The user specifically rejected the Home Assistant/home-dashboard direction.

Do not spend effort there.

## Network scanning

No LAN discovery or probing.

## Remote access

ARES remains local-only.

## Arbitrary shell execution

Do not add it.

## Cloud telemetry

ARES should not upload analytics or machine telemetry.

## Hidden internet dependencies

Normal ARES functionality should not silently require external APIs.

## Ollama

The AI architecture moved away from Ollama.

Claude Desktop MCP is now the selected approach.

---

# 35. INTERNET-BASED FEATURES

Earlier ideas included:

```text
weather
RSS/news
cloud calendar feeds
external APIs
```

These were deliberately excluded from the strict-local build because the user wanted to minimize backend network-security concerns.

If adding anything that contacts the internet:

1. Make it explicit.
2. Make it opt-in.
3. Clearly identify the destination.
4. Keep it independent from the core local backend when possible.
5. Never silently transmit workstation telemetry.

Assume **offline/local-first** unless the user says otherwise.

---

# 36. DATA STORAGE PHILOSOPHY

Use the simplest appropriate storage mechanism.

Current division:

## Browser localStorage

Good for:

```text
UI settings
callsign
themes
timers
parsed ICS events
```

## data/state.json

Good for:

```text
registered project definitions
persistent ARES backend state
```

## data/events.jsonl

Good for:

```text
event history
audit-style local logs
```

## config/actions.json

Good for:

```text
user-defined allowlisted actions
```

Avoid introducing a database unless the project truly needs one.

The simplicity is currently an advantage.

---

# 37. PERFORMANCE EXPECTATIONS

ARES is intended to remain open for long periods.

Avoid:

- high-frequency expensive filesystem scans
- constant Git subprocess calls
- aggressive process enumeration
- unbounded logs
- huge DOM redraws
- unnecessary animation work
- blocking Python API calls
- excessive telemetry polling

Prefer:

- bounded scans
- reasonable polling intervals
- caching
- incremental updates
- lazy loading when entering deeper modules

The interface should still feel realtime without hammering the workstation.

---

# 38. ERROR HANDLING

A previous issue caused repeated Windows errors such as:

```text
ConnectionAbortedError: [WinError 10053]
```

This occurred when the browser aborted telemetry HTTP requests before Python finished writing the response.

ARES now uses a quiet `ThreadingHTTPServer` error handler and catches:

```text
BrokenPipeError
ConnectionResetError
ConnectionAbortedError
```

These normal client-disconnect events should not produce giant terminal tracebacks.

Do not remove that handling.

Real backend errors should still remain visible/loggable.

---

# 39. CURRENT API SURFACE

Current GET routes include approximately:

```text
GET /api/session
GET /api/system
GET /api/processes
GET /api/connections
GET /api/storage
GET /api/downloads
GET /api/projects
GET /api/actions
GET /api/events
GET /api/services
GET /api/claude
GET /api/briefing
GET /api/health
```

Current authenticated POST routes include approximately:

```text
POST /api/action
POST /api/project/add
POST /api/project/remove
POST /api/project/open
```

Write calls require the ARES local session token.

When extending APIs:

- keep GET operations read-only
- require the token for state changes
- keep payload sizes bounded
- validate paths carefully
- never expose arbitrary command strings

---

# 40. PRODUCT DIRECTION

ARES should progressively become a **local workstation operating layer** rather than a replacement operating system.

Good future domains include:

### System intelligence

Better understanding of machine condition.

### Project intelligence

Understanding what local development/work projects need attention.

### Workflow automation

Safe, explicitly allowlisted operations.

### Local information management

Timers, local calendar data, downloads, recent work, notes.

### Claude reasoning

Let Claude reason over selected ARES telemetry through read-only MCP tools.

### Visual intelligence

Turn actual workstation state into meaningful cinematic visualization.

---

# 41. HIGH-VALUE NEXT FEATURES

Unless a more urgent bug appears, these are strong directions.

## Priority 1: Project Command v2

Make Projects genuinely useful.

Possible improvements:

- project search
- favorites
- project categories
- detected technology stack
- Git change details
- staged/untracked counts
- last commit age
- recent commit timeline
- local TODO detection
- README preview
- launch shortcuts
- project notes
- "needs attention" score

---

## Priority 2: Systems v2

Improve workstation diagnostics.

Potential additions:

- better Windows CPU-per-process metrics
- memory pressure trends
- historical telemetry graphs
- drive growth
- network rate graphs
- process filtering
- local port ownership mapping
- uptime history
- startup applications
- service health

Avoid administrative operations by default.

---

## Priority 3: Briefing v2

Turn Briefing into the daily landing experience.

The briefing could rank:

```text
Critical
Needs attention
Worth knowing
All good
```

Possible signals:

- unusually high resource usage
- disk nearing capacity
- stale downloads
- Git projects with uncommitted changes
- old unpushed local commits if locally detectable
- timer status
- next imported calendar event
- failed ARES actions
- backup age
- Claude MCP state

The key is signal quality.

Do not create alert spam.

---

## Priority 4: Historical telemetry

ARES currently focuses heavily on current state.

Add lightweight local history.

Potential approach:

```text
data/telemetry.jsonl
```

Store coarse samples rather than every poll.

For example:

```text
one sample every 30–60 seconds
```

Then provide:

- 15-minute graph
- 1-hour graph
- session graph
- peak CPU
- peak memory
- network activity
- disk change

Use retention limits.

---

## Priority 5: Safe Automation Profiles

Expand allowlisted actions into named profiles.

Examples:

```text
WORK MODE
DEV MODE
FOCUS MODE
END OF DAY
BACKUP WORKSPACE
```

Each profile could execute a known sequence of trusted actions.

Never accept free-form shell text from the browser.

---

## Priority 6: Claude reasoning workflows

Claude should increasingly become the analytical layer.

Examples:

```text
Ask Claude why ARES is showing a warning.

Ask Claude to summarize project state.

Ask Claude to identify unusual process/resource behavior.

Ask Claude to create a workstation briefing.

Ask Claude to explain what changed since the last session.
```

Keep the MCP bridge read-only unless explicitly approved otherwise.

---

# 42. POSSIBLE FUTURE MCP TOOLS

Safe read-only additions could include:

```text
project_details(project_id)
telemetry_history(window)
process_details(pid)
startup_programs()
system_services()
ares_backup_status()
calendar_summary()
timer_status()
local_file_summary(path constrained to registered project)
git_changes(project_id)
```

Each tool should expose the minimum information required for its purpose.

Avoid broad:

```text
read_any_file(path)
```

style capabilities.

Prefer scoped tools.

---

# 43. POSSIBLE FUTURE WRITE CAPABILITY FOR CLAUDE

Do not implement this automatically.

If Claude is ever allowed to trigger actions, create a separate permission tier.

Example concept:

```text
READ TOOLS
✓ automatic when user invokes them

ACTION TOOLS
⚠ explicit user approval required
⚠ allowlisted actions only
⚠ no arbitrary shell
```

Potential future safe Claude actions might include:

```text
open_project
start_timer
open_downloads
run_named_automation
create_ares_backup
```

But this should be treated as a future architectural decision, not assumed.

---

# 44. TESTING EXPECTATIONS

Before delivering modified builds, test at minimum:

## Startup

```text
START_ARES.bat
```

opens ARES successfully.

## HTTP

Verify:

```text
/api/health
/api/system
/api/services
```

return valid responses.

## Local binding

Confirm server binds only to:

```text
127.0.0.1
```

## Host rejection

Confirm inappropriate Host headers are rejected.

## Static protection

Confirm browser requests cannot retrieve:

```text
/scripts/server.py
/config/actions.json
/data/state.json
/data/events.jsonl
```

## Projects

Verify:

- project dialog opens
- X closes it
- Cancel closes it
- Escape closes it
- backdrop closes it
- empty required field does not trap modal
- valid local project registers
- duplicate project is rejected
- removing registration does not delete project

## Operations

Confirm built-in actions work.

## Claude

Confirm:

```text
scripts\CHECK_CLAUDE_MCP.bat
```

reports expected status.

## JavaScript

Check browser console for errors.

## Responsive layout

Check normal desktop resolutions and narrower windows.

---

# 45. CODING GUIDELINES

When modifying ARES:

1. Read existing code first.
2. Avoid rewriting working systems unnecessarily.
3. Prefer simple standard-library Python.
4. Avoid dependencies unless they provide substantial value.
5. Keep JavaScript framework-free unless there is an overwhelming reason to change.
6. Preserve the local-only architecture.
7. Keep actions allowlisted.
8. Validate all filesystem paths.
9. Bound expensive operations.
10. Fail gracefully when optional tools such as Git or Docker are unavailable.
11. Never display fake telemetry as real.
12. Maintain the cinematic visual identity.
13. Keep the root folder clean.
14. Keep supporting scripts under `scripts/`.
15. Update README/release/security documentation when architecture changes.

---

# 46. USER EXPERIENCE PRINCIPLES

ARES should feel powerful without requiring technical knowledge to operate.

Normal use should not require:

```text
opening PowerShell
editing Python
running pip manually
understanding MCP JSON
```

Those things may exist underneath, but the interface and installers should hide unnecessary complexity.

If a dependency is missing, explain it clearly in ARES.

Example:

```text
GIT TELEMETRY OFFLINE
Git was not found on PATH.
Install Git to enable repository status.
```

Better than throwing exceptions.

---

# 47. VISUAL QUALITY BAR

Do not let feature development slowly turn ARES into a generic Bootstrap-style admin dashboard.

Preserve:

- translucent layered panels
- glowing edge details
- cinematic typography
- subtle scanline texture
- technical labeling
- command-center hierarchy
- animated visualizer
- elegant data transitions
- restrained color accents
- dark environment
- contextual status illumination

But avoid illegibility.

The visual experience should increasingly communicate information rather than merely look futuristic.

---

# 48. WHAT SUCCESS LOOKS LIKE

The ideal end state is this:

The user starts their workstation.

They launch:

```text
START_ARES.bat
```

ARES opens on a second monitor.

Within seconds they can see:

```text
SYSTEM HEALTH
PROJECT STATUS
DOWNLOADS
UPCOMING EVENTS
TIMERS
LOCAL SERVICES
WORKSTATION WARNINGS
RECENT OPERATIONS
```

They can safely launch common workflows.

They can open Claude Desktop and ask:

```text
Check ARES. What needs my attention today?
```

Claude uses the read-only ARES MCP tools and responds based on actual workstation state.

ARES remains:

```text
LOCAL
FAST
PRIVATE BY DESIGN
VISUALLY SPECTACULAR
ACTUALLY USEFUL
```

That is the product.

---

# 49. IMMEDIATE INSTRUCTION TO CLAUDE

When you receive the ARES project folder:

**Do not immediately rewrite it.**

First:

1. Inspect the entire directory tree.
2. Read `README.md`.
3. Read `docs/SECURITY.md`.
4. Read `docs/CLAUDE_SETUP.md`.
5. Read `docs/RELEASE_NOTES.md`.
6. Inspect `scripts/server.py`.
7. Inspect `scripts/app.js`.
8. Inspect `scripts/mcp_bridge.py`.
9. Inspect the MCP installer/check/uninstall scripts.
10. Inspect `config/actions.json`.
11. Inspect `index.html` and `styles.css`.
12. Run syntax/static checks.
13. Start ARES locally if execution is available.
14. Identify current bugs, architectural inconsistencies, and highest-value improvements.

Then provide:

### A. Current Architecture Assessment

Explain what works and what needs improvement.

### B. Security Review

Confirm the local-only guarantees remain intact.

### C. UX Review

Identify confusing, broken, or weak interactions.

### D. Performance Review

Identify expensive polling/scanning or long-running operations.

### E. Development Roadmap

Prioritize improvements by value.

### F. First Proposed Build

Recommend the next coherent release rather than making unrelated changes.

---

# 50. FINAL NON-NEGOTIABLES

Unless the user explicitly changes direction:

**ARES remains local-only.**

**ARES does not expose itself to the LAN.**

**ARES does not perform network scanning.**

**ARES does not provide arbitrary browser-to-shell execution.**

**Claude MCP remains read-only.**

**Claude's cloud nature must be disclosed honestly.**

**Home automation is out of scope.**

**Ollama is no longer the selected AI architecture.**

**Keep the root clean and supporting scripts organized.**

**Do not reintroduce duplicate launcher implementations.**

**Preserve the project-dialog close/cancel fix.**

**Do not sacrifice actual usefulness for decorative HUD clutter.**

**Do not sacrifice the cinematic identity for a generic admin dashboard.**

The target is:

> **A workstation operations console that looks fictional but increasingly behaves like a real one.**