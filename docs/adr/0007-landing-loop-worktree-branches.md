# ADR-0007: Landing loop worktree branches with `c-stack land`

- Date: 2026-12-30
- Status: Proposed

## Context and decision drivers

With `c-stack loop --worktree` ([ADR-0004](0004-c-stack-loop-worktrees.md)),
several loops can work on different Beads epics in parallel, each on its own
`c-stack/<name>` branch. Merging those branches into the default branch,
pushing, and removing the worktrees is still manual, so loops cannot run
unattended from start to finish.

Drivers:

- The user wants finished epics to reach the remote default branch without a
  review step; the project's check command (e.g. `just test`) is the only gate.
- Parallel loops can finish at the same time and touch the same files, so
  landings must not interfere with each other, and each epic must be checked
  against code that already includes the epics landed before it.
- The user's root checkout may have uncommitted work or another branch checked
  out; landing must never overwrite it.
- Most merges are clean. Agents are slow, costly, and nondeterministic, so they
  should run only when judgment is needed.
- A failed landing must leave the loop's committed work intact and retryable.

## Decision

- Add `c-stack land NAME` and `c-stack loop --land` (alias `--merge`). `--land`
  implies `--worktree` and runs only when the loop ends with exit 0; a loop that
  hits `--max-iterations`, fails, or is interrupted is not landed.
- Hold an exclusive `flock` on `<git common dir>/c-stack-land.lock` for the
  whole landing, so landings in one repository run one at a time.
- Work only inside the loop's worktree: fetch the target from the remote, check
  out its tip detached, and create one `--no-ff` merge commit of the loop
  branch (first parent: the target). History keeps the loop's commits unchanged
  and one revertable merge commit per epic.
- If the merge conflicts, run an agent with the `land-resolve` prompt to
  conclude the same merge. Then run the check command; if it fails, run an
  agent with the `land-fix` prompt to commit a fix on top, up to
  `fix_attempts` times. c-stack verifies every agent result itself (merge
  concluded, no uncommitted changes, both sides still contained) instead of
  trusting the agent's stop token.
- Push the result to the remote target without force. If the push is rejected
  because the remote moved, discard the attempt and start again from a fresh
  fetch, up to three times.
- Update the local target branch only after the push succeeds, and only by
  fast-forward: `merge --ff-only` in whichever worktree has it checked out,
  `update-ref` with the expected old value when none does. If the local branch
  has unpushed commits or the fast-forward would overwrite local changes,
  leave it unchanged and warn.
- After landing, remove the worktree with `git worktree remove` (no `--force`)
  and delete the branch once c-stack has verified it is contained in the
  landed commit. This changes ADR-0004's rule that worktrees and branches are
  never removed automatically, only for branches that have landed.
- On any failure, abort the merge, switch the worktree back to its branch, and
  exit with code 4. The branch, the remote, and the local target are unchanged.
- Choose the check command per repository, from the merged tree: `--check` or
  `--no-check`; else `[land] check_cmd` in a tracked `.c-stack.toml` at the
  repository root (empty disables it); else `just test` when the root's own
  justfile has a `test` recipe; else no check, with a warning. Justfile
  detection looks only at the root because worktrees are nested inside the main
  checkout and `just` would otherwise find the main checkout's justfile. A
  check that cannot start (exit 127) fails the landing instead of starting an
  agent.
- Configure user defaults in a `[land]` table of the user config (`remote`,
  `branch`, `push`, `cleanup`, `fix_attempts`), overridable per run with
  flags. The target defaults to the remote's HEAD branch, else `main`.

## Alternatives considered

- **Always start a merge agent after the loop.** Simplest to describe, but
  spends an agent run on every clean merge and puts a nondeterministic step in
  the only path that writes to the default branch.
- **One global check command in the user config.** Simple, but repositories
  differ: a global `just test` fails in a repository without a justfile, and
  the fix agent would then try to "fix" the code or invent a justfile.
- **Per-repository check in local Git config (`git config c-stack.check`).**
  Adds nothing to the repository, but the setting is per clone and invisible;
  the check is a property of the project, so it belongs in a tracked file.
- **Detect more build tools (`make test`, `npm test`, `cargo test`, ...).**
  Heuristics get unreliable across tools; the user's projects use justfiles,
  and `.c-stack.toml` covers everything else explicitly.
- **Rebase onto the target and fast-forward.** Gives linear history, but
  rewrites the agent's commits and makes the agent re-resolve the same conflict
  for each replayed commit. The user also normally merges by hand.
- **Merge the target into the branch, then merge the branch into the target.**
  Familiar, but creates two merge commits per epic.
- **Push the branch and open a pull request.** Adds a review step and CI, which
  the user explicitly does not want for this workflow.
- **`git pull` in the root checkout after landing.** Unnecessary: worktrees
  share refs and objects, so the root checkout is updated directly by
  fast-forward; fetching *before* merging is what matters.
- **Rebuild the merge after a push rejection by merging the new remote tip into
  the candidate.** Keeps agent work from the attempt, but adds a second merge
  commit; push rejections are rare with the local lock, so restarting is simpler.

## Consequences

- Finished epics reach the remote default branch without supervision. Only the
  check command stands between an agent's work and the remote, so its coverage
  determines how much landing can be trusted. Without a check from
  `.c-stack.toml` or a justfile `test` recipe, c-stack lands anyway and warns.
- Repositories that want a check other than `just test` opt in with a tracked
  `.c-stack.toml`; this is the first c-stack file committed to target
  repositories, and it is optional.
- A new worktree has no build output, so the check usually starts with a full
  build.
- Agent fixes made during a failed or retried attempt are discarded; they stay
  reachable through `git reflog` for a while.
- Landing pushes with the user's Git credentials, without asking each time.
- The lock is per repository on one machine; landings from other machines are
  handled only by push rejection and retry.
- Untracked, non-ignored files in a landed worktree keep it from being removed;
  c-stack warns and leaves it for manual cleanup.

## Related records

- Changes the cleanup rule of [ADR-0004](0004-c-stack-loop-worktrees.md)
- Builds on [ADR-0003](0003-c-stack-cli-and-prompt-loops.md)
- Implementation: [`cli/c_stack/land.py`](../../cli/c_stack/land.py),
  [`cli/c_stack/main.py`](../../cli/c_stack/main.py),
  [`prompts/land-resolve.md`](../../prompts/land-resolve.md),
  [`prompts/land-fix.md`](../../prompts/land-fix.md),
  [`cli/tests/test_land.py`](../../cli/tests/test_land.py)
