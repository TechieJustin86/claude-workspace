# ARES Local Operations OS v6.5

Windows-focused clean package. ARES stays bound to `127.0.0.1` — local-only, no exceptions.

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
