# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/).

## Unreleased

### Changed

- `just setup` now selects all repository tools as global mise defaults so they
  work outside this checkout; setup requires Python 3.11+.
- The org-roam MCP now tells agents the notes are the user's knowledge base and
  when to search them, so they consult notes without being asked explicitly.

### Added

- The repository `.c-stack.toml` can set the agent `harness` and its
  `model` as top-level keys (precedence: `--harness`, `C_STACK_HARNESS`, repository,
  user config) and a `[worktree] setup_cmd` run once in each new loop worktree;
  a failed setup removes the new worktree. `c-stack init` gains `--harness`,
  `--model`, and `--setup`, and `c-stack config show` reports which file chose
  the harness. Permission settings (`auto`, `sign_commits`, `harness_args`,
  `[harnesses]`, `[loop]`) are refused in repository files.
- `c-stack init` writes a starter `.c-stack.toml` at the repository root, with
  `[land] check_cmd` from `--check`, else `just test` when the root justfile
  has a `test` recipe, else commented out; `--force` overwrites an existing
  file.
- `c-stack land` and `c-stack loop --land` (alias `--merge`) merge a finished
  worktree branch into the target branch as one `--no-ff` merge commit, run a
  check command such as `just test`, push, fast-forward the local branch, and
  remove the worktree and branch. Landings in a repository run one at a time,
  and agents run only to resolve conflicts (`prompts/land-resolve.md`) or fix a
  failing check (`prompts/land-fix.md`). The check comes from `--check`, a
  committed `.c-stack.toml` (`[land] check_cmd`), or a justfile `test` recipe;
  `--no-check` skips it. User defaults live in a new `[land]` config table; a
  failed landing exits with code `4` and leaves the branch intact.
- Remote Streamable HTTP MCP server support in `mcps/servers.json` and
  `scripts/mcp/manage.py` across Claude Code, Codex, OpenCode (V1/V2), and
  Antigravity, plus the `modelibr` registration (`https://modelibr.homelab.local/mcp`)
  and a dedicated `mcps/README.md` consolidating per-harness MCP token setup and
  hardening instructions.
- ComfyUI MCP server (`mcps/comfyui/`, `comfyui-setup`, `comfyui-test`,
  `comfyui`, registered in `mcps/servers.json`) for generating FLUX.2 [Klein]
  4B assets (including `ReferenceLatent` multi-reference guidance, stacked
  `LoraLoaderModelOnly` LoRAs, and native `RemoveBackground` RGBA cutouts),
  standalone `remove_background`, running arbitrary API workflows, uploading
  images, inspecting models/nodes, wake-safe `llama-swap` status checks, and
  explicit GPU unload without WebSockets or idle polling.
- `c-stack loop --worktree` (with `--worktree-name` and `--worktree-base`) runs
  the loop in a Git worktree under `<main checkout>/.c-stack/worktrees/<name>`
  on branch `c-stack/<name>`, reusing it on reruns; off by default.
- `c-stack` stdlib Python CLI (`cli/`, `cli.just`) with `loop`, `prompts`, and
  `config` subcommands, TOML user configuration (`~/.config/c-stack/config.toml`),
  reusable prompt templates under `prompts/` (including `prompts/beads-epic.md`),
  live terminal streaming of tool calls and assistant text deltas, safe `--auto`
  defaults across `agy`, `claude`, `codex`, and `opencode` without `--yolo`
  flags, and subprocess-only unsigned Git commits during loops.
- `conventional-commits` skill to format Git commit messages using Conventional
  Commits 1.0.0 across supported harnesses.
- `release` skill to guide version selection, promoting `Unreleased` changelog
  entries with comparison links, version manifest syncing, annotated Git
  tagging, and optional forge release publication.
- `in-your-own-words` skill from cursor/plugins (MIT): on `/in-your-own-words`,
  the agent restates the user's goals and problem before acting.
- Standalone read-only org-roam MCP with note listing, literal search, and
  paginated reading by path or ID; locked dependencies and client setup examples.
- MCP setup, install, uninstall, list, status, and test recipes for Claude Code,
  Codex, OpenCode, and Antigravity, preserving unrelated harness configuration.
- Pin Worktrunk in mise for trying worktree management, with setup documentation
  and a version check in `just doctor`.

### Fixed

- `c-stack loop` runs each harness in its own session without a controlling
  terminal, so Claude Code can no longer switch the terminal to raw mode and
  turn streamed output into a staircase of lines without carriage returns.
  Timeouts and interrupts now stop the harness's whole process group.
