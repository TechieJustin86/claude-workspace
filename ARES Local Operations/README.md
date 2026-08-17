# ARES Local Operations OS v6.6

Windows-focused clean package. ARES stays bound to `127.0.0.1` — the backend never accepts remote connections. Weather and news feeds are the only optional, opt-in outbound calls; see `docs/SECURITY.md`.

## Start
Double-click `START_ARES.bat` in the root folder.

## Folder layout
- `START_ARES.bat` - the only main launcher
- `index.html`, `styles.css` - interface
- `scripts/` - every supporting script
- `config/` - local allowlisted action configuration
- `data/` - ARES local state/event data
- `docs/` - setup, security, and release notes

Duplicate macOS `.command` and Unix `.sh` launchers were intentionally removed from this Windows build.

## Project modal fix
The project registration dialog can now be dismissed with the X button, Cancel, Escape, or backdrop click without required-field validation trapping the dialog.
