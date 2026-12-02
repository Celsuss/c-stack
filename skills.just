skills_repo := justfile_directory()
skills_src := skills_repo / "skills"
skills_link := skills_repo / "scripts/link.sh"

# OpenCode also reads these locations; Antigravity uses ~/.agents/skills.

skill_targets := "~/.claude/skills ~/.agents/skills"

# Link skills into each harness directory; skip scaffold directories.
skills-install:
    bash "{{ skills_link }}" install "{{ skills_repo }}" "{{ skills_src }}" dir {{ skill_targets }}

# Install for Claude Code, Codex, OpenCode, and Antigravity via shared directories.
skills-install-all: skills-install

# Install using just and Bash already on PATH; no mise setup required.
skills-install-no-mise: skills-install

# Remove only skill symlinks pointing into this repository.
skills-uninstall:
    bash "{{ skills_link }}" uninstall "{{ skills_repo }}" "{{ skills_src }}" dir {{ skill_targets }}

# Show skill installation state for each target.
skills-list:
    bash "{{ skills_link }}" list "{{ skills_repo }}" "{{ skills_src }}" dir {{ skill_targets }}

# Fail if any skill is missing or points elsewhere.
skills-status:
    bash "{{ skills_link }}" status "{{ skills_repo }}" "{{ skills_src }}" dir {{ skill_targets }}

# Validate skill frontmatter (requires Python 3.10+).
skills-lint:
    python3 "{{ skills_repo }}/scripts/lint_skills.py" "{{ skills_repo }}"

# Scaffold a skill with a lowercase kebab-case name.
[positional-arguments]
skills-new NAME:
    #!/usr/bin/env bash
    set -euo pipefail
    name="$1"
    if [[ ! "$name" =~ ^[a-z0-9]+(-[a-z0-9]+)*$ ]]; then
        echo 'error: skill name must be lowercase kebab-case' >&2
        exit 1
    fi
    target="{{ skills_src }}/$name"
    if [[ -e "$target" || -L "$target" ]]; then
        echo "error: $target already exists" >&2
        exit 1
    fi
    cp -R "{{ skills_src }}/_template" "$target"
    sed -i "s/^name: _template$/name: $name/" "$target/SKILL.md"
    echo "created $target/SKILL.md (edit description and body, then run skills-lint)"
