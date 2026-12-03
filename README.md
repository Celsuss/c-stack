# c-stack

A declarative, version-pinned home for my agentic development stack, including
Beads task tracking, Worktrunk worktree management, and shared agent skills.
Mise manages installations and Justfile provides the workflow.

Run the commands below from the repository root with `just` on PATH.

## Setup

Prerequisites: Git, a POSIX shell, `just` on PATH, and
[mise](https://mise.jdx.dev/getting-started.html). Skill installation also
requires Bash, and skill validation requires Python 3.10+.

```sh
mise trust mise.toml
just setup
just doctor
```

`setup` installs the locked tools and is safe to repeat. `doctor` checks the
lockfile, installed versions, branch, and remote configuration. Task storage
and skill installation are separate steps described below.

The minimum mise version is **2026.11.12**. Beads **1.3.4**, just **1.46.0**,
and [Worktrunk](https://worktrunk.dev/) **0.83.0**
are pinned in `mise.toml`; `mise.lock` records platform-specific download URLs
and checksums. Beads recipes select the pinned binary through mise.
Beads uses embedded Dolt, so no external database server is needed.

Inspect Worktrunk after setup:

```sh
mise exec --locked -- wt --version
mise exec --locked -- wt list
```

For directory switching in your interactive shell, run
`mise exec --locked -- wt config shell install` once and restart your shell.
See the [Worktrunk shell integration guide](https://worktrunk.dev/shell-integration/).

## Agent skills

`skills/` contains the canonical skills imported from `agent-lording-skills`,
including its `_template/` scaffold. The imported skills and supporting scripts
are covered by the original [Apache 2.0 license](skills/LICENSE).
Skill content is shared across Claude Code, Codex, OpenCode, and Antigravity.

`skills-inactive/` holds skills excluded from installation and linting.
Move a skill back into `skills/` to enable it.

Install the active skills for Claude Code, Codex, OpenCode, and Antigravity:

```sh
just skills-install
```

Installation creates symlinks in `~/.claude/skills/`, `~/.agents/skills/`, and
`~/.gemini/config/skills/`, making the skills available across your projects.
Edits to this repository take effect immediately through those links.

To inspect or remove the installation:

```sh
just skills-list
just skills-status
just skills-uninstall
```

To use a different destination, pass a Just variable override:

```sh
just skill_targets="/tmp/c-stack-skills" skills-install
```

Installation skips `_`-prefixed scaffolds and existing real files/directories.
It replaces existing symlinks with links into this repo, including links from
the old repository. Uninstall only removes links pointing into this repo.
`skills-status` reports missing, broken, occupied, or external links as errors.
Beads setup does not install skills; run `skills-install` separately.

To create and validate a skill:

```sh
just skills-new my-skill
just skills-lint
```

Each skill has a `SKILL.md` with a lowercase kebab-case `name` matching its
directory and a description of at most 1024 characters. Descriptions use
`TRIGGER when:` and `SKIP when:` clauses to explain when the skill applies.
Skills share the same format across the four supported harnesses.

## Task storage

Beads uses embedded Dolt locally and this repository's GitHub SSH remote for
durable shared history:

```text
.beads/ embedded database <-> git+ssh://git@github.com/Celsuss/c-stack.git
                              refs/dolt/data
```

This is GitHub-hosted storage, not GitHub Issues synchronization. Source code
stays on `main`; no additional Git branch is needed. A regular Git clone does
not fetch `refs/dolt/data`. SSH access to the GitHub repository must already
be configured.

Only `.beads/config.yaml` and `.beads/.gitignore` are tracked. Database files,
clone metadata, credentials, locks, logs, and exports are ignored. JSONL
exports are not the storage or synchronization mechanism.

For the first setup of task storage:

```sh
just beads-init
```

Initialization creates the local database and its initial commits and configures
the GitHub remote. It skips Git hooks and generated agent instructions.
Once task history has been published, restore it in a fresh clone instead:

```sh
just beads-bootstrap
```

## Daily commands

| Command | Behavior |
| --- | --- |
| `just` | List recipes |
| `just setup` | Install locked tools |
| `just doctor` | Check lockfile, versions, main branch, and remote; report an uninitialized database |
| `just beads-init` | Initialize task storage and create its initial commits |
| `just beads-bootstrap` | Restore task storage after cloning |
| `just ready` | Show ready tasks in read-only mode |
| `just git-pull` | Fast-forward `main` from `origin/main` |
| `just beads-pull` | Pull task history; merging can create Dolt commits |
| `just pull` | Run `git-pull`, then `beads-pull` |
| `just git-push` | Push Git commits from `main` to `origin/main` |
| `just beads-push` | Publish committed task history |
| `just push` | Run `git-push`, then `beads-push` |

Combined commands run sequentially and stop at the first failure. Git and
Beads publication are separate operations, not an atomic transaction: if the
second operation fails, the first may already have completed. Resolve the
failure and retry the failed recipe. There is no force-push or automatic
conflict resolution. Sync and initialization recipes refuse to run off `main`.

After initialization, manage tasks through the pinned binary:

```sh
mise exec --locked -- bd --sandbox create "Describe the work" --type task --description "Scope and acceptance criteria"
mise exec --locked -- bd --readonly --sandbox ready
mise exec --locked -- bd --sandbox update <id> --status in_progress
mise exec --locked -- bd --sandbox close <id> --reason "Completed"
```

Task edits remain in the database working set until committed. To inspect,
record, and publish them:

```sh
mise exec --locked -- bd --readonly --sandbox dolt status
mise exec --locked -- bd --sandbox dolt commit
just beads-push
```

Automatic Dolt commits and pushes are disabled. Initialization and merges
can still create commits. Pull before editing tasks to reduce merge conflicts.

## Upgrades and validation

Change the exact version in `mise.toml`, regenerate `mise.lock` with
`mise lock --platform linux-x64,linux-arm64,macos-x64,macos-arm64`, and review
the version, artifact URLs, checksums, and upstream release notes. Beads
upgrades can include database migrations; check the migration requirements
before upgrading an existing database.

```sh
mise lock --check
just --unstable --fmt --check
just doctor
just --dry-run pull
just --dry-run push
```

See the upstream [Beads sync guide](https://github.com/gastownhall/beads/blob/v1.3.4/docs/getting-started/sync-setup.md)
and [mise lockfile documentation](https://mise.jdx.dev/dev-tools/mise-lock.html).
