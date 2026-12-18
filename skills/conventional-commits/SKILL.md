---
name: conventional-commits
description: "TRIGGER when: writing, proposing, amending, or executing any Git commit message (including `git commit`, squash commits, revert commits, or draft commit messages presented for approval). SKIP when: doing read-only work, editing code without committing, or working in a repository with explicit instructions mandating a different commit format. Format every commit message using Conventional Commits (`<type>[optional (<scope>)][optional !]: <description>`)."
---

## When this applies

Use this skill whenever drafting, proposing for review, creating, or amending
any Git commit message (including squash and revert commits). Defer to explicit
repository commit rules (for example in `AGENTS.md`, `CONTRIBUTING.md`, or
commitlint configuration) if they restrict types, scopes, or mandate a different
convention. Formatting a commit message does not authorize committing or
pushing; always follow the repository's approval rules.

## Format

```text
<type>[optional (<scope>)][optional !]: <description>

[optional body]

[optional footer(s)]
```

## Rules

- **Header syntax:** Start with a lowercase `<type>`, an optional lowercase
  `(<scope>)`, an optional `!` for breaking changes, a colon, a single space,
  and a concise `<description>`. Never wrap the header line; aim for 72
  characters or fewer.
- **Description style:** Write `<description>` immediately after `: ` in
  lowercase imperative mood describing what the commit does, with no trailing
  period (for example, `add retry backoff`, not `Added retry backoff.`).
- **Types:** Use `feat` for a new user-facing feature (correlates with SemVer
  MINOR) and `fix` for a bug fix (correlates with SemVer PATCH). For other
  changes, use the standard types:
  - `docs` — documentation-only changes
  - `style` — formatting or whitespace changes with no behavioral effect
  - `refactor` — code restructuring that neither fixes a bug nor adds a feature
  - `perf` — performance improvements
  - `test` — adding or updating tests
  - `build` — build system or external dependency changes
  - `ci` — CI/CD configuration and workflow changes
  - `chore` — maintenance, tooling, or release commits (e.g., `chore(release): v1.0.0`)
  - `revert` — reverting a prior commit (identify the reverted commit header and SHA in the body)
  Match any existing repository type or scope vocabulary visible in `git log`.
- **Scopes:** Keep `<scope>` optional, lowercase, and short—a noun naming the
  affected area, module, or package (e.g., `skills`, `auth`, `cli`). Omit the
  scope when a change is repository-wide or no single component fits.
- **Breaking changes (SemVer MAJOR):** Indicate breaking API or behavioral
  changes with `!` immediately before `:` (for example,
  `feat(api)!: require explicit timeout`), a `BREAKING CHANGE: <description>`
  footer (synonymous with `BREAKING-CHANGE: <description>`), or both.
  - Prefer including both `!` in the header (for scannability) and a
    `BREAKING CHANGE:` footer explaining what broke and how to migrate.
  - If `!` is used without a `BREAKING CHANGE:` footer, the header description
    itself must clearly describe the breaking change.
  - `BREAKING CHANGE` and `BREAKING-CHANGE` must always be uppercase.
- **Body:** Begin the body one blank line after the header. It is free-form and
  may contain multiple newline-separated paragraphs. Wrap lines at ~72
  characters. Explain *why* the change is needed and any non-obvious context or
  tradeoffs rather than listing every edited file. Omit the body when the
  header is self-explanatory.
- **Footers:** Begin footers one blank line after the body (or one blank line
  after the header when there is no body). Each footer must follow git trailer
  format: `<Token>: <value>` or `<Token> #<value>`.
  - Use `-` instead of spaces in footer tokens (for example, `Reviewed-by: ...`,
    `Co-Authored-By: ...`), with `BREAKING CHANGE` as the sole space-separated
    exception.
  - A footer value may span spaces and multiple lines; it ends at the next
    valid footer token/separator pair or the end of the message.
  - Only include verified issue keys or trailers; never invent ticket numbers.
- **Focused commits:** Keep each commit to one logical change so a single
  `<type>` accurately describes it. Split unrelated staged changes into
  separate commits when appropriate.

## Examples

**DO:**

```text
feat(skills): add conventional-commits skill
```

```text
fix(auth): refresh expired tokens before retrying requests

Previously, retried requests reused the stale bearer token and failed
with 401 until the caller re-authenticated manually.

Refs: #142
```

```text
feat(client)!: require explicit request timeout

BREAKING CHANGE: `Client.connect()` no longer defaults to an infinite
timeout. Pass `timeout_seconds` in the client configuration.
```

```text
revert: feat(cache): enable write-through mode

This reverts commit a1b2c3d4e5f6 due to stale reads under concurrent
writes.
```

**DON'T:**

```text
# Missing type prefix
Add retry backoff
```

```text
# Past tense, capitalized description, trailing period
feat: Added retry backoff.
```

```text
# Missing space after colon and vague description
fix(auth):misc stuff
```

```text
# Lowercase breaking-change footer token
feat(api)!: drop v1 endpoints

breaking change: use v2 endpoints instead.
```
