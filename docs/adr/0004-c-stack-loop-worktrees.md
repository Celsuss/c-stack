# ADR-0004: Optional Git worktrees for `c-stack loop`

- Date: 2026-12-26
- Status: Proposed

## Context and decision drivers

`c-stack loop` ([ADR-0003](0003-c-stack-cli-and-prompt-loops.md)) runs
unattended agent iterations that edit and commit in the current checkout. That
blocks other work in the same checkout and mixes loop commits into whatever
branch is checked out.

Drivers:

- Isolate a loop's edits and commits on their own branch without a separate
  clone, while keeping the current behavior as the default.
- Keep worktrees in a predictable, per-repository location the user can find
  and clean up, without tracked changes in target repositories.
- Let an interrupted loop resume in the same worktree.
- Keep Beads working: `bd` discovers the main checkout's database through the
  Git common directory, so a plain `git worktree add` is sufficient.

## Decision

- Add opt-in `-w`/`--worktree` to `c-stack loop`, plus `--worktree-name NAME`
  and `--worktree-base REF` (default `HEAD`), each implying `--worktree`.
- Place worktrees at `<main checkout>/.c-stack/worktrees/<name>` on branch
  `c-stack/<name>`, resolving the main checkout from the first entry of
  `git worktree list --porcelain` so worktrees never nest in linked worktrees.
  Bare repositories are rejected.
- Default `<name>` to the kebab-cased template name plus variable values
  (sorted by key), or `loop-<timestamp>` for ad-hoc prompts, so reruns with the
  same arguments reuse the same worktree.
- Reuse a worktree registered at the path on the expected branch; check out an
  existing `c-stack/<name>` branch; otherwise create the branch from the base.
  Refuse unregistered directories and branch mismatches; never use `--force`.
- Ignore `/.c-stack/` through the repository's local `info/exclude` unless an
  ignore rule already covers it.
- Run every iteration and `--until-cmd` with the worktree as working
  directory. Never remove worktrees or branches automatically. (Changed by
  [ADR-0007](0007-landing-loop-worktree-branches.md): branches that land are
  removed with their worktrees.)

## Alternatives considered

- **Reuse `.agent-shell/worktrees/` from the `create-git-worktree` skill.**
  Shares one location with interactive agents, but the loop's worktrees and
  branches are owned and named by c-stack; a dedicated `.c-stack/` directory
  keeps them distinguishable and leaves room for other c-stack state.
- **Visible `c-stack/` directory.** Easier to notice, but more likely to be
  picked up by editors, linters, and globs in target repositories.
- **Delegate to Worktrunk (`wt`) or `bd worktree create`.** Both are available
  in this stack, but they choose their own locations and would add a runtime
  dependency to a stdlib-only CLI that otherwise needs only `git`.
- **Automatic cleanup after the loop.** Would discard the branch before review
  or merge; cleanup remains a manual, reviewed step.

## Consequences

- Loop commits land on `c-stack/<name>` branches that must be merged and
  cleaned up manually (`git worktree remove`, `git branch -d`).
- Editing `.git/info/exclude` is a local, untracked change to the target
  repository's Git directory.
- A new worktree contains only tracked files; ignored local files such as
  `.env` or virtual environments are not copied and may need recreating.
- A branch already checked out elsewhere cannot be added again; Git's error is
  reported and the loop does not start.

## Related records

- [ADR-0003](0003-c-stack-cli-and-prompt-loops.md)
- [ADR-0007](0007-landing-loop-worktree-branches.md) automates merging, pushing,
  and cleanup
- Implementation: [`cli/c_stack/worktree.py`](../../cli/c_stack/worktree.py),
  [`cli/c_stack/main.py`](../../cli/c_stack/main.py)
