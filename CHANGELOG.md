# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/).

## Unreleased

### Changed

- `just setup` now selects all repository tools as global mise defaults so they
  work outside this checkout; setup requires Python 3.11+.

### Added

- Standalone read-only org-roam MCP with note listing, literal search, and
  paginated reading by path or ID; locked dependencies and client setup examples.
- MCP setup, install, uninstall, list, status, and test recipes for Claude Code,
  Codex, OpenCode, and Antigravity, preserving unrelated harness configuration.
- Pin Worktrunk in mise for trying worktree management, with setup documentation
  and a version check in `just doctor`.
