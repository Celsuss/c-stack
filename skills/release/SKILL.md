---
name: release
description: "TRIGGER when: explicitly asked to cut, prepare, tag, or publish a release, or promote Unreleased changelog entries into a versioned release. SKIP when: implementing features or fixes, adding Unreleased changelog entries, or doing read-only investigation. Guide version selection, changelog promotion, verification, tagging, and optional publication."
---

## When this applies

Use this skill only when the user explicitly asks to prepare, cut, tag, or
publish a release, or to promote `Unreleased` changelog entries into a
versioned release. Never initiate a release on your own during normal feature
or bugfix work. Pair this skill with `keep-a-changelog`
([Keep a Changelog 1.0.0](https://keepachangelog.com/en/1.0.0/)) and defer to
any repository-specific release scripts, CI workflows, or approval rules.

## Workflow

1. **Inspect project rules and Git state.** Read repository instructions
   (`AGENTS.md`, `CONTRIBUTING.md`, `README.md`, `Justfile`, release scripts,
   and CI workflows) for existing release processes, branch restrictions, and
   approval gates. Check `git status`, current branch, upstream sync, and
   existing tags (`git tag --sort=-v:refname`). Do not cut a release from an
   unexpected branch or with unrelated uncommitted changes unless explicitly
   directed.
2. **Audit changes since the last release.** Compare `git log <last-tag>..HEAD`
   (or the full relevant history for an initial release) against `CHANGELOG.md`'s
   `Unreleased` section. Catch notable user- or contributor-facing changes that
   are missing, consolidate duplicates, and flag anything incomplete that
   should remain in `Unreleased`. If the repository uses release fragments or
   automated release tooling (such as `changie`, `release-please`, or
   `git-cliff`), follow that workflow instead of editing `CHANGELOG.md` by hand.
3. **Establish and confirm version, date, and scope.** Determine the project's
   versioning scheme and tag prefix (`v` vs. bare version) from existing tags,
   changelog history, and project manifests (`pyproject.toml`, `Cargo.toml`,
   `package.json`, `CMakeLists.txt`, `Chart.yaml`, etc.). If no versioning
   convention exists yet, recommend one that fits the repository—for example,
   `0.x.y` SemVer for pre-1.0 apps or prototypes, SemVer for libraries and
   CLIs, or CalVer (`YYYY.MM.N`) for rolling tooling/config repos. Confirm the
   target version, release date (`YYYY-MM-DD`), tag name, and included entries
   with the user if any of these were not explicitly stated.
4. **Promote `CHANGELOG.md` and sync version metadata.**
   - Move only the entries included in this release from `Unreleased` into a
     new `## [VERSION] - YYYY-MM-DD` section immediately below `Unreleased`,
     leaving an empty `## [Unreleased]` section at the top. Omit empty
     categories under the new release.
   - Update or add bottom reference links using verified remote URLs and tag
     conventions:
     - **First release** (no prior tag): link `[VERSION]` to the forge's tag
       page (e.g., `.../releases/tag/v0.1.0`) and `[Unreleased]` to
       `.../compare/v0.1.0...HEAD`.
     - **Subsequent releases**: link `[VERSION]` to
       `.../compare/<prev-tag>...<new-tag>` and update `[Unreleased]` to
       `.../compare/<new-tag>...HEAD`.
     - If no remote URL can be verified, use plain headings (`## Unreleased`,
       `## VERSION - YYYY-MM-DD`) rather than inventing URLs.
   - Update version fields in authoritative project manifests (and lockfiles if
     required by the project) when the repository tracks its version in code or
     metadata.
5. **Validate and present for review.** Run the project's build, test, and lint
   checks after updating `CHANGELOG.md` and version files. Present the diff,
   validation results, and the exact release actions planned (commit message,
   annotated tag name/message, push target, and optional forge release).
6. **Commit, tag, and publish with approval.** Obtain explicit user approval
   before committing, tagging, pushing, or publishing, following the
   repository's approval rules.
   - Create the release commit using Conventional Commits (default:
     `chore(release): v0.1.0`, matching the repository's tag prefix and any
     explicit repo commit convention).
   - Create an **annotated** Git tag (`git tag -a v0.1.0 -m "Release v0.1.0"`)
     rather than a lightweight tag so tagger metadata and release messages are
     preserved.
   - Push the release commit and tag. Never force-push or move an already
     published tag unless explicitly instructed and the downstream impact is
     understood.
   - When requested and supported (e.g., `gh release create`), create the forge
     release using the promoted changelog section as release notes, marking
     pre-releases appropriately.

## Guardrails

- Never fabricate past releases, release dates, tag conventions, or remote URLs.
- Never silently bump versions, commit, create tags, push, or publish packages
  without approval.
- Do not rewrite or delete published release history; if a release is
  withdrawn, preserve its entry and append `[YANKED]` to its heading.
- Keep `Unreleased` undated and at the top of `CHANGELOG.md`, with released
  versions below in reverse chronological order.

## Examples

### First release (`CHANGELOG.md`)

```markdown
# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/).

## [Unreleased]

## [0.1.0] - 2026-12-18

### Added

- Deterministic `128Hz` fixed-timestep simulation loop with render-frame interpolation.
- First-person camera controller and swept capsule collision solver.

[Unreleased]: https://github.com/owner/repo/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/owner/repo/releases/tag/v0.1.0
```

### Subsequent release (`CHANGELOG.md` links)

```markdown
[Unreleased]: https://github.com/owner/repo/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/owner/repo/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/owner/repo/releases/tag/v0.1.0
```

### Tagging and optional GitHub release (after approval)

```sh
git commit -m "chore(release): v0.1.0"
git tag -a v0.1.0 -m "Release v0.1.0"
git push origin HEAD:refs/heads/main
git push origin refs/tags/v0.1.0
# Optional, when publishing a GitHub Release:
gh release create v0.1.0 --title "v0.1.0" --notes-file - <<'EOF'
### Added

- Deterministic `128Hz` fixed-timestep simulation loop with render-frame interpolation.
- First-person camera controller and swept capsule collision solver.
EOF
```
