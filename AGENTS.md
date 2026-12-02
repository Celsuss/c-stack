# Repository instructions

- Work directly on `main`. Do not create branches or worktrees.
- Keep `README.md` current as human-facing setup, usage, and maintenance documentation. Keep agent instructions and approval rules in `AGENTS.md`, not in the README or task storage.
- Present local changes and validation results for review before asking for commit approval.
- Obtain explicit approval before any Git or Dolt commit, including Beads initialization and pulls that create Dolt merge commits.
- Obtain approval before `beads-bootstrap` because restoring task storage can write database history.
- Commit approval also authorizes pushing the same reviewed changes; do not ask for separate push approval. Later changes require fresh approval before committing.
- `just push`, `just git-push`, and `just beads-push` publish data. Use them to publish approved commits; their presence does not authorize creating commits.
- Use Beads for task tracking, not standing instructions or shared memory. Until initialization is approved, report outstanding work in conversation.
- Use the [record-architecture-decisions skill](skills/record-architecture-decisions/SKILL.md) when making or changing significant architectural decisions. Before reporting completion, identify the relevant ADR or explain why none was needed.
- Use the tools pinned in `mise.toml` and `mise.lock`, through `mise exec --locked -- …`.
- Keep automatic Dolt commits and pushes disabled. Task writes remain in the working set until an approved explicit `bd dolt commit`.
- Do not install Beads Git hooks or generate replacement agent instructions.
- Validate bootstrap changes with `mise lock --check`, Justfile syntax checks, and `mise exec --locked -- just doctor`. Do not push or initialize a database as a validation shortcut.
