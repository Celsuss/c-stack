# ADR-0008: Project settings in the repository `.c-stack.toml`

- Date: 2026-12-30
- Status: Proposed

## Context and decision drivers

[ADR-0007](0007-landing-loop-worktree-branches.md) introduced an optional,
committed `.c-stack.toml` at a repository's root holding only
`[land] check_cmd`. Two further settings are properties of a project rather
than of the person running c-stack:

- **Which agent suits the project.** Some repositories work best with a
  particular harness and model, for example one that relies on MCP servers only
  configured for that harness. Today this must be passed with `--harness` on
  every run or set globally in the user config.
- **How to prepare a new worktree.** A loop worktree is a fresh checkout with
  no dependencies or build output (noted in ADR-0007's consequences), so agents
  and the landing check start by installing or building from scratch, or fail.

Drivers:

- A committed file applies to everyone who clones the repository, so it must
  not be able to change what an agent is allowed to do. The CLI promises never
  to pass a harness's unsafe "yolo" flag (ADR-0003).
- Explicit per-run choices (`--harness`, `C_STACK_HARNESS`, `--model`) must
  keep working unchanged.
- A model name is specific to one harness; passing one harness's model to
  another fails or picks something unintended.
- Worktree setup should run unattended in loops started with `--land`.

## Decision

- Extend the repository `.c-stack.toml` with top-level `harness` and `model`,
  and `[worktree] setup_cmd`, alongside `[land] check_cmd`. The agent choice is
  top-level because it applies to every command that runs an agent (loops and
  landing agents today, others later); tables group settings for one feature.
  The repository file therefore has no `[loop]` table.
  Parse and validate the whole file in one module (`repo_config.py`); unknown
  keys are errors.
- **Allow-list, not deny-list.** Only those four keys are accepted.
  `auto`, `sign_commits`, `harness_args`, custom `[harnesses]` tables, and
  the whole `[loop]` table (personal loop defaults) are refused with an error pointing to the user config. A repository can only
  pick a harness that is built in or defined in the user's own config.
- **Harness precedence:** `--harness` > `C_STACK_HARNESS` > repository >
  user config > built-in default (`agy`). The more specific project setting
  beats the user's global default, while explicit per-run choices still win.
- **Model follows its harness:** `model` requires `harness` in the same
  file. `--model` always wins; otherwise the repository model applies only when
  the repository's harness is the one that runs. When the repository chooses a
  harness different from the user config's, the user config's model is not
  passed to it.
- `harness` and `model` are read from the repository containing the current
  directory (the checkout `c-stack` runs in). `setup_cmd` and `check_cmd` are
  read from the worktree's own files, so only committed values apply to a new
  worktree.
- **Worktree setup:** after `git worktree add` (not on reuse), run
  `setup_cmd` with the shell in the new worktree, streaming its output. This
  happens both for `c-stack loop` worktrees and when `c-stack land` recreates a
  missing worktree. If setup fails or is interrupted, remove the new worktree,
  and delete its branch when that call created it, so a rerun starts clean
  instead of reusing a half-prepared worktree.
- `c-stack init` writes all four settings, taking `--harness`, `--model`,
  `--setup`, and `--check`, and leaves unset ones commented out with examples.
  `c-stack config show` reports which file chose the harness.

## Alternatives considered

- **Keep harness and model in the user config only.** No new trust surface,
  but per-project choices need a flag on every run or constant edits to a
  global file.
- **Let the user config override the repository.** Matches "user is in
  charge", but then any global default would silently mask every repository's
  choice; `C_STACK_HARNESS` already gives the user a global override.
- **Accept any user-config key in the repository file.** Simpler to explain,
  but `harness_args` and `[harnesses]` let a cloned repository add flags such as
  `--dangerously-skip-permissions` or run arbitrary programs as "the agent".
- **`model` under `[loop]`, mirroring the user config.** Copyable between
  files, but splits one choice across the top level and a table, and ties the
  model to loops although landing agents (and future commands) use it too.
- **An `[agent]` table holding `harness` and `model`.** Groups them
  explicitly, but differs from the user config's top-level `harness` for no
  practical gain while the agent choice is only two keys.
- **Per-harness model table (`[models] claude = "opus"`).** Handles more
  cases, but adds structure for a need not yet seen; a single `harness` plus
  `model` pair covers choosing one agent per project.
- **Detect setup commands (`uv.lock` → `uv sync`, `package-lock.json` →
  `npm ci`).** Rejected for the same reason ADR-0007 rejected detecting check
  commands: heuristics get unreliable, and one explicit line is cheap.
- **Keep a worktree whose setup failed.** Lets the user inspect it, but the
  next run would reuse it and skip setup, so loops would run in a broken
  environment.

## Consequences

- Repositories can pin an agent and prepare worktrees with one committed file;
  `c-stack init` scaffolds it.
- `setup_cmd`, like `check_cmd`, is a shell command from the repository run
  without asking. Running c-stack in a repository already means trusting its
  committed commands (the agents run its build and tests anyway), but this is
  now executed by c-stack itself on worktree creation.
- A repository naming a harness the user has not defined fails with an error
  that names the file; the user can override with `--harness` or
  `C_STACK_HARNESS`.
- An uncommitted `.c-stack.toml` affects the harness and model immediately but
  not worktree setup or landing checks, which see only committed files.
- Users relying on `config.toml`'s `model` while a repository picks another
  harness no longer have that model passed; previously no repository could pick
  a harness, so existing setups are unaffected.

## Related records

- Extends [ADR-0007](0007-landing-loop-worktree-branches.md) (repository
  `.c-stack.toml` and `check_cmd`)
- Builds on [ADR-0004](0004-c-stack-loop-worktrees.md) and
  [ADR-0003](0003-c-stack-cli-and-prompt-loops.md)
