---
name: keep-a-changelog
description: "TRIGGER when: implementing notable project changes, creating or updating a changelog, or preparing a release. SKIP when: doing read-only investigation or making changes with no notable effect on users or contributors. Maintain a curated changelog using Keep a Changelog 1.0.0."
---

## When this applies

Use this skill during implementation, before reporting the work complete, as
well as for explicit changelog and release preparation requests. Follow
[Keep a Changelog 1.0.0](https://keepachangelog.com/en/1.0.0/).

## Workflow

1. Read project instructions and find the changelog for the affected project
   or package. Preserve its location, language, versioning scheme, and release
   workflow. If the repository uses release fragments, follow that workflow
   rather than creating a competing changelog. Honor explicit project or user
   instructions that exclude changelog changes.
2. Inspect the relevant implementation diff and existing unreleased entries.
   Identify noteworthy effects on users or contributors, including features,
   bug fixes, compatibility changes, deprecations, removals, and security fixes.
   Internal refactors, formatting, and routine test maintenance usually need
   no entry unless they have a notable effect. Do not turn every changed file
   or commit into an entry.
3. Update the matching category under `Unreleased`, creating the section or
   category if needed. Consolidate overlapping entries and avoid duplicates.
   If no changelog exists and a notable change warrants one, create
   `CHANGELOG.md` at the affected project's root using the starter below.
   Record the current change without reconstructing unsupported release history.
4. Check the final changelog diff against the implementation. Preserve
   unrelated entries and release history. In the completion report, identify
   the changelog update, or briefly explain why no entry was needed.

## Writing and structure

- Keep the changelog in a repository file, separate from commit messages.
  Write concise entries explaining what changed and why it matters to people.
  Git history may supply evidence; do not dump commit logs into the changelog.
- Keep `Unreleased` first and released versions in reverse chronological order.
  Give each release a version heading and its actual release date in
  `YYYY-MM-DD` format. Do not date `Unreleased`.
- Group entries under the applicable headings: `Added` for new features,
  `Changed` for existing behavior, `Deprecated` for future removals, `Removed`
  for completed removals, `Fixed` for bug fixes, and `Security` for vulnerability
  fixes. Omit empty categories; an empty `Unreleased` section is useful after
  a release.
- Make breaking changes explicit under the relevant category and include the
  required migration action when known. Distinguish deprecation from removal.
- Make release headings linkable. Preserve or add version and comparison
  links using verified repository URLs and tag conventions. Update the
  `Unreleased` comparison when preparing a release. Do not invent links or
  tags; use plain headings when targets cannot be established.
- State whether the project follows Semantic Versioning when this is known.
  Do not assume that it does or change its versioning policy.
- Correct historical notes when requested or when supported evidence requires
  a correction, without silently rewriting unrelated history. Keep withdrawn
  releases documented and append `[YANKED]` to their release headings.

## Release preparation

Only move unreleased entries into a numbered release when release preparation
is requested. Establish the intended version and release date from the request
or authoritative project metadata; ask if required information is missing.
Move only the entries included in that release, keep an `Unreleased` section,
and update verified version links. Never fabricate missing releases or dates.
Editing a changelog does not authorize a commit, tag, push, publication, or
deployment; follow the project's existing approval requirements.

## Examples

For a project without a changelog, start with the following and include only
the categories relevant to the actual change. Add a versioning-policy statement
only when verified.

```markdown
# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/).

## Unreleased

### Added

- Allow users to export search results as CSV.

### Fixed

- Prevent duplicate notifications when retrying a failed request.
```

When a comparison link can be verified, use `## [Unreleased]` with a matching
link definition instead.

For a breaking change, describe the action users must take:

```markdown
### Changed

- **Breaking:** The client now requires an explicit timeout; set
  `timeout_seconds` in the client configuration before upgrading.
```

For a formatting-only change or a test refactor with no behavioral effect,
leave the changelog unchanged and explain that no notable change occurred.
