# ADR-0006: Remote Streamable HTTP MCP servers in `mcps/servers.json`

- Date: 2026-12-30
- Status: Proposed

## Context and decision drivers

The stack manages MCP registrations across four local coding harnesses (Claude
Code, Codex, OpenCode V1/V2, and Antigravity) via `mcps/servers.json` and
`scripts/mcp/manage.py`. Until now, every server in `mcps/servers.json`
(`comfyui`, `forgejo`, `org-roam`) was a local stdio Python project under
`mcps/<name>/` ([ADR-0002](0002-custom-mcp-servers-as-uv-python-projects.md))
because those services did not expose native MCP endpoints.

The self-hosted Modelibr v0.6.3 game asset library (`ModelContextProtocol.AspNetCore`
2.1.0) already exposes a native Streamable HTTP MCP server at
`https://modelibr.homelab.local/mcp` (LAN-only, TLS signed by `homelab-ca`,
bearer-token authentication via `Authorization: Bearer <token>`, fallback
`X-Modelibr-Mcp-Token: <token>`). Legacy HTTP+SSE (`/mcp/sse`) is not supported.

Drivers:

- Avoid unnecessary local wrapper code or Python environments when a service
  already speaks native Streamable HTTP MCP.
- Register remote servers through the same `just mcp-install` / `just mcp-list`
  / `just mcp-status` / `just mcp-uninstall` workflow as local stdio servers.
- Keep bearer tokens out of version control and out of agent-readable shell
  profiles, matching the per-harness secret isolation model already documented
  for Forgejo.
- Rely on the workstation's existing trust store for `homelab-ca` rather than
  disabling TLS verification or duplicating CA paths in every harness config.

## Decision

- Extend `mcps/servers.json` and `scripts/mcp/manage.py` to support
  `"transport": "http"` entries with a required `http(s)` `"url"` and optional
  boolean `"oauth"` (defaulting omitted `"transport"` to `"stdio"` for existing
  local servers). Reject unsupported transports such as `"sse"`.
- Register `modelibr` in `mcps/servers.json` with
  `"transport": "http"`, `"url": "https://modelibr.homelab.local/mcp"`, and
  `"oauth": false`.
- Map remote Streamable HTTP entries to each harness's native schema:
  - **Claude Code** (`~/.claude.json`, `mcpServers`):
    `{"type": "http", "url": "<url>"}`
  - **Codex** (`~/.codex/config.toml`, `mcp_servers`):
    `url = "<url>"`
  - **OpenCode** (`~/.config/opencode/opencode.json(c)`, `mcp` in V1 or
    `mcp.servers` in V2):
    `{"type": "remote", "url": "<url>", "oauth": false}` (suppresses automatic
    OAuth discovery so static bearer headers are used directly)
  - **Antigravity** (`~/.gemini/config/mcp_config.json`, `mcpServers`):
    `{"url": "<url>"}`
- Treat a harness entry as owned by `c-stack` when it has no `command` field and
  its `url` matches the declared URL. Because status classification checks only
  the expected managed keys (plus `enabled`/`disabled`), user-added auth blocks
  (`headers`, `http_headers`, `env_http_headers`, `bearer_token_env_var`) keep
  `just mcp-status` at `ok` and are preserved across subsequent
  `just mcp-install` runs.
- `just mcp-setup` skips remote HTTP entries (no local venv to sync).
- Leave TLS trust to the workstation's system trust store (`homelab-ca.pem`
  installed in `/etc/ssl/certs/`, with `SSL_CERT_FILE` and
  `NODE_EXTRA_CA_CERTS` pointing to `/etc/ssl/certs/ca-certificates.crt`).
- Document manual per-harness bearer token setup in `mcps/README.md` without
  writing tokens or fake placeholders into `mcps/servers.json` or harness
  configs.

## Alternatives considered

- **Build a local stdio Python proxy under `mcps/modelibr/` (per ADR-0002).**
  Unnecessary maintenance and extra process hop when Modelibr already runs a
  compliant Streamable HTTP MCP server natively.
- **Write placeholder `"headers": {"Authorization": "Bearer <token>"}` during
  `just mcp-install`.** Breaks idempotency and status checks once the user fills
  in a real token, and conflicts with harness-specific auth idioms (Codex
  `bearer_token_env_var` vs `http_headers`, OpenCode `{file:...}` failing if the
  token file does not exist yet, and Antigravity not expanding `${VAR}` in
  `mcp_config.json`).
- **Configure remote MCPs manually per harness outside `c-stack`.** Drifts across
  the four harnesses and loses `just mcp-list` / `just mcp-status` visibility.

## Consequences

- Future native Streamable HTTP MCP services can be added to all four harnesses
  with a three-line entry in `mcps/servers.json` and no custom code.
- Users still configure static bearer tokens manually per harness after
  `just mcp-install` (same operational pattern as `FORGEJO_TOKEN`).
- `just mcp-status` remains offline and reports `ok` based on config shape even
  if a bearer token has not yet been added or has expired.
- `just mcp-uninstall` removes owned remote entries along with any user-added
  auth headers or token references on those entries.

## Related records

- Complements [ADR-0002](0002-custom-mcp-servers-as-uv-python-projects.md)
- Implementation: [`mcps/servers.json`](../../mcps/servers.json),
  [`scripts/mcp/manage.py`](../../scripts/mcp/manage.py),
  [`scripts/mcp/tests/test_manage.py`](../../scripts/mcp/tests/test_manage.py),
  [`mcps/README.md`](../../mcps/README.md),
  [`README.md`](../../README.md)
