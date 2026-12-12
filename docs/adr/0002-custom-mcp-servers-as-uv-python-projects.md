# ADR-0002: Custom MCP servers as uv-managed Python projects under `mcps/`

- Date: 2026-12-02
- Status: Proposed

## Context and decision drivers

The stack needs custom Model Context Protocol (MCP) servers. The first one gives
agents access to issues ("tickets") on a self-hosted Forgejo instance at
`https://forgejo.homelab.local`. It must be able to read issues and create them,
and to edit their text and labels ("tags"). More servers are expected later.

Drivers:

- Reproducible tooling, consistent with the repository's mise-pinned toolchain.
- One layout and workflow that later servers can reuse.
- Usable from the local agent harnesses (Claude Code, Codex, OpenCode,
  Antigravity), which all launch local MCP servers over stdio.
- Credentials must stay outside the repository.

The Forgejo instance reports version `14.0.3+gitea-1.22.0` and serves the
Gitea-compatible `/api/v1` REST API over TLS that the workstation trusts.

## Decision

- Each custom server lives in its own directory, `mcps/<name>/`, as a standalone
  Python project with its own `pyproject.toml`, committed `uv.lock`, and tests.
- Servers use the official MCP Python SDK (`mcp` 2.x, `MCPServer`) with the
  stdio transport, and `httpx` for HTTP APIs.
- uv is pinned in `mise.toml`/`mise.lock` and invoked through
  `mise exec --locked`; uv manages the Python interpreter and virtual
  environments. `mcp.just` provides shared `mcp-sync` and `mcp-test` recipes.
- Configuration and secrets come from environment variables supplied by the
  launching harness (for Forgejo: `FORGEJO_URL`, `FORGEJO_TOKEN`,
  `FORGEJO_CA_BUNDLE`).
- The Forgejo server exposes narrow, task-specific tools (list/get/create/update
  issues and add/remove/set labels) and refers to labels by name, resolving
  them to IDs itself. It does not close, delete, or comment on issues and does
  not create labels.

## Alternatives considered

- **Use an existing community Forgejo MCP server.** Would avoid maintaining
  code, but was not evaluated in this change. Writing our own keeps the tool
  surface limited to the operations requested and establishes the `mcps/`
  layout for servers that have no off-the-shelf equivalent.
- **TypeScript MCP SDK with Node.js.** Equally capable; Python was chosen
  because the repository already uses Python for tooling and uv gives locked,
  reproducible environments with a single pinned binary.
- **One shared Python project for all servers.** Simpler at first, but couples
  dependency upgrades across unrelated servers. Per-server projects can be
  upgraded, tested, and removed independently.
- **Streamable HTTP transport as a long-running service.** Would allow sharing
  one instance across machines, but adds deployment and authentication work.
  stdio is sufficient for local agents and keeps the token on the workstation.

## Consequences

- Adding a server means adding a directory under `mcps/`; the shared recipes pick
  it up automatically.
- The MCP Python SDK 2.x is new and changed APIs from 1.x (`FastMCP` was renamed
  to `MCPServer`); dependency ranges are capped below the next major version and
  upgrades should be checked against the SDK migration guide.
- Each harness must be configured to launch the server and pass the token.
  Tokens stored in harness configuration files are plain text; scope them to
  the minimum (`read:issue`/`write:issue`, plus `read:organization` for
  organization labels).
- Write tools act with the token owner's identity. Agents can modify any issue
  the token can write to; harness permission prompts are the main safeguard.

## Related records

- Implementation: [`mcps/forgejo/`](../../mcps/forgejo/), [`mcp.just`](../../mcp.just)
