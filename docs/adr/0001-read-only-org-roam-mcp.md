# ADR-0001: Read org-roam through a standalone local MCP

- Date: 2026-12-03
- Status: Proposed

## Context and decision drivers

The user keeps a second brain in `~/workspace/second-brain/org-roam/` and wants
agents outside agent-shell to read it without writing to it. This repository
manages shared agent tooling and previously had no MCP implementation. Access
must work without a running Emacs and expose useful org-roam metadata.

## Decision

Provide a Python MCP server using the official MCP SDK, launched by clients over
stdio. Read saved UTF-8 `.org` files directly; expose only listing, literal search,
and paginated reads by relative path or file-level ID. Return Org syntax unchanged.
Never evaluate Babel, resolve includes, or follow links. Do not query or update
the org-roam database. Unsaved Emacs buffers are outside this interface.

Anchor access to an open root directory descriptor. Traverse with read-only
descriptor-relative opens and `O_NOFOLLOW`; reject symlinks, hardlinks, hidden
paths, traversal, nonregular files, and files over 2 MiB. Apply response limits.
The root is a trusted launch argument, not a tool argument. No persistent index,
note cache, note writes, shell tool, or HTTP listener is provided.

Pin uv in mise, Python in `.python-version`, and the SDK in `pyproject.toml`;
check in `uv.lock` and run with `--locked`. The initial target is Linux/macOS,
where descriptor-relative opens and the required flags are available.

Declare available local Python servers in `mcps/servers.json`. The `mcp.just`
recipes install their locked environments and merge launch commands into the
same four harnesses supported by skill installation. The configuration manager
uses native JSON/JSONC or TOML formats, preserves unrelated settings and config
symlinks, and recognizes ownership by the interpreter and script paths in this
checkout. Conflicting or customized registrations are preserved and reported;
uninstall removes only entries still pointing to the repository's server.
Harness registration does not change the read-only server boundary or override
client trust and tool approval settings. OpenCode V1 is the default for the
observed installed version 1.19.6; V2 is an explicit format option.

## Alternatives considered

- An Emacs bridge can expose unsaved buffers and richer org-roam queries but
  depends on a running editor and introduces a broader command boundary.
- A generic filesystem MCP provides file access but lacks org-roam ID lookup
  and metadata; its tool surface and confinement would need separate review.
- A remote HTTP MCP would serve remote-only clients but requires authentication,
  transport security, and service operation. Local stdio fits this first scope.

## Consequences

The same server can be launched by local MCP clients independently of agent-shell.
It reads current saved files on every request and requires no indexing lifecycle.
Listing, searching, and ID lookup scan the directory, so latency grows with the
collection. Only file-level IDs are resolved; heading nodes can be found with
text search but are not independently addressable. Unreadable, oversized, and
non-UTF-8 files are skipped in scans and reported as a count.

Read-only tools constrain this server, not other tools an agent might have.
OS permissions or a read-only mount are needed for a process-wide sandbox.
Dependency installation writes only to the project environment and tool caches.
Notes are untrusted data and may contain instructions that clients must not obey.
Enabling this MCP makes returned note content available to the chosen client.

The implementation and tests are local and await user review; this ADR remains
Proposed until accepted.
