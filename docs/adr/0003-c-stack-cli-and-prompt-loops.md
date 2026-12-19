# ADR-0003: Extensible `c-stack` CLI and fresh-context prompt loops

- Date: 2026-12-19
- Status: Proposed

## Context and decision drivers

Working through a multi-task Beads epic currently requires a manual loop:
pasting a task prompt into an agent session, asking the agent to commit,
entering a passphrase to sign the commit, clearing context (`/clear`), and
repeating until no ready tasks remain. This workflow is used across multiple
repositories, mostly with Antigravity (`agy`) and occasionally with Claude Code,
Codex, or OpenCode, and from both standalone terminals and Emacs.

Drivers:

- Avoid copying a per-project `Justfile` or script into target repositories.
- Work identically from terminals and Emacs (for example via `compile` or
  terminal buffers) without maintaining two separate implementations.
- Guarantee a fresh agent context on every iteration and support multiple
  harnesses plus future custom harnesses.
- Support both reusable prompt templates stored in `c-stack` (default) and
  one-off ad-hoc prompts.
- Disable Git commit signing only inside unattended loop runs without editing
  global or repository Git configuration.
- Keep autonomous execution within each harness's safe auto mode; never expose
  or default to `--yolo` / permission-bypass flags.
- Provide an extensible `c-stack` CLI command surface so future scripts can be
  added as subcommands under one installed binary.

## Decision

- Add a Python 3.11+ stdlib-only CLI package under `cli/c_stack/` with an
  executable entrypoint at `cli/c-stack`, installed into `~/.local/bin/c-stack`
  via symlink using `cli.just` (`cli-install`, `cli-uninstall`, `cli-list`,
  `cli-status`, `cli-test`), following the same non-clobbering ownership model
  as `skills.just`.
- Resolve the repository root from the symlink target (`Path(__file__).resolve()`)
  so the CLI works from any working directory with no virtual environment or
  per-project files.
- Store reusable prompt templates in `prompts/<name>.md` (skipping `_`-prefixed
  scaffolds), with optional `---` frontmatter (`description`, `stop_token`,
  `max_iterations`) and `{{var}}` placeholders rendered in a single pass.
- Implement `c-stack loop` with templates as the default mode (`c-stack loop
  <template> -v key=val`) and explicit flags (`--prompt`, `--prompt-file`,
  `--prompt-stdin`) for ad-hoc prompts.
- Run each iteration as a fresh non-interactive harness subprocess, rendering
  live progress to the terminal (using NDJSON `stream-json` for `agy` and
  `claude` so tool calls, command previews, and assistant text deltas appear as
  they happen, with `--no-stream` to fall back to plain text) while capturing
  the final response to match the stop token strictly against the final
  non-empty line (ignoring optional surrounding backticks). Enforce a default
  cap of `10` iterations and stop on non-zero exit or timeout.
- Enable each harness's safe auto mode by default (`agy --mode auto`,
  `claude --permission-mode auto`, `codex exec --full-auto`, `opencode run`)
  with `--no-auto` to opt out and `-- <args>` for harness passthrough. Never
  define or expose `--yolo` or bypass-permissions flags.
- Leave committing to prompts and suppress Git commit/tag signing in loop
  subprocesses by injecting `commit.gpgsign=false`, `tag.gpgsign=false`, and
  `GIT_TERMINAL_PROMPT=0` via Git's `GIT_CONFIG_COUNT`/`KEY`/`VALUE`
  environment variables (with `--sign-commits` to opt back in).
- Read user defaults (including the default harness, falling back to `agy`)
  from TOML configuration at `$C_STACK_CONFIG` or
  `${XDG_CONFIG_HOME:-~/.config}/c-stack/config.toml`, with `c-stack config`
  and `c-stack prompts` subcommands for inspection.

## Alternatives considered

- **Per-project copied `Justfile`.** Simple initially, but pollutes target
  repositories, drifts when updated, and handles multiline prompts, sentinel
  matching, and `GIT_CONFIG_COUNT` merging awkwardly in POSIX `sh`.
- **Global `just --justfile` recipe only.** Avoids per-project copies, but
  still suffers from shell-quoting and streaming/capture complexity and offers
  a weaker base for future multi-subcommand CLI tooling.
- **Emacs-only Elisp loop driving `agent-shell`.** Integrates with interactive
  Emacs buffers, but does not work from standalone terminals/SSH, depends on
  fragile `/clear` timing per backend, and duplicates logic if terminal usage
  is also desired. Running `c-stack loop` from Emacs (`compile` or a thin
  wrapper) shares one implementation.
- **uv-managed CLI project with external dependencies.** Unnecessary when
  Python 3.11+ is already a repository prerequisite and provides `tomllib`,
  `argparse`, `subprocess`, and `unittest` in the standard library with instant
  startup.

## Consequences

- Running `just cli-install` exposes `c-stack` globally when `~/.local/bin` is
  on `PATH`; edits to `cli/` and `prompts/` in this checkout take effect
  immediately through the symlink.
- Future repository scripts can be added as new subcommands under `cli/c_stack/`
  without adding more binaries to `~/.local/bin`.
- Matching only the final non-empty line avoids false positives from short stop
  tokens such as `0` appearing mid-output, but prompts must instruct the agent
  to place the stop token on its own final line.
- Non-yolo auto modes depend on each harness's own sandbox and permission
  support (for example, `agy --mode auto` requires a supported sandbox and
  `claude --permission-mode auto` depends on the installed Claude Code version
  and account support); users can customize per-harness flags in `config.toml`
  or pass extra flags after `--`.
- Commits produced during an unattended loop are unsigned by default; if signed
  history is required before pushing, commits can be re-signed afterward (for
  example with `git rebase --exec 'git commit --amend --no-edit -S' <base>`).

## Related records

- Implementation: [`cli/c-stack`](../../cli/c-stack),
  [`cli/c_stack/`](../../cli/c_stack/),
  [`prompts/beads-epic.md`](../../prompts/beads-epic.md),
  [`cli.just`](../../cli.just)
