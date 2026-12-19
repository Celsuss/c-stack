set shell := ["sh", "-eu", "-c"]

import 'skills.just'
import 'mcp.just'
import 'cli.just'

# List available commands.
default:
    @just --list

# Install locked tools and select them as global defaults.
setup:
    mise install --locked
    python3 scripts/global_tools.py

# Check configuration and tools without initializing the database.
doctor: _main
    mise lock --check
    just --version
    mise exec --locked -- bd --version
    mise exec --locked -- wt --version
    mise exec --locked -- uv --version
    git remote get-url origin
    @if [ -f .beads/metadata.json ]; then mise exec --locked -- bd --readonly --sandbox dolt remote list; else echo 'Beads database not initialized; run beads-init to initialize task storage.'; fi

# Initialize task storage and create its initial Dolt commits.
beads-init: _main
    mise exec --locked -- bd --sandbox init --non-interactive --role maintainer --prefix c-stack --skip-hooks --skip-agents --init-if-missing --remote git+ssh://git@github.com/Celsuss/c-stack.git

# Restore task history after cloning.
beads-bootstrap: _main
    mise exec --locked -- bd --sandbox bootstrap --non-interactive

# Show ready tasks in read-only mode.
ready:
    mise exec --locked -- bd --readonly --sandbox ready

# Pull task history; merging can create Dolt commits.
beads-pull: _main
    mise exec --locked -- bd --sandbox dolt pull

# Publish committed task history.
beads-push: _main
    mise exec --locked -- bd --sandbox dolt push

# Fast-forward main without creating merge commits or rebasing.
git-pull: _main
    git -c pull.rebase=false pull --ff-only origin main

# Publish Git commits from main.
git-push: _main
    git push origin HEAD:refs/heads/main

# Pull source, then tasks; stop on the first failure.
pull: _main
    just git-pull
    just beads-pull

# Publish source commits, then task commits.
push: _main
    just git-push
    just beads-push

[private]
_main:
    @test "$(git symbolic-ref --quiet --short HEAD)" = main || { echo 'This command requires the main branch.' >&2; exit 1; }
