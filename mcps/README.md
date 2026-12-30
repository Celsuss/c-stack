# MCP Token Setup

This guide covers configuring authentication tokens for the MCP servers declared
in [`mcps/servers.json`](servers.json) across Claude Code, Codex, OpenCode (V1
and V2), and Antigravity.

For general MCP installation, server capabilities, and non-secret environment
variables, see the [repository README](../README.md#mcp-installation).

## Servers overview

| Server | Transport | Auth required | Credential / header |
| --- | --- | --- | --- |
| `comfyui` | Local stdio | No | — |
| `forgejo` | Local stdio | Yes | `FORGEJO_TOKEN` environment variable |
| `modelibr` | Remote Streamable HTTP | Yes | `Authorization: Bearer <token>` (fallback: `X-Modelibr-Mcp-Token`) |
| `org-roam` | Local stdio | No | — |

## Shared rules and security model

`just mcp-install` writes harness registrations **with no tokens**. To supply
tokens without exposing them to agents:

- **Register first:** Run `just mcp-install` before adding tokens to harness
  configs.
- **Configure manually outside any agent session:** Never paste a token into an
  agent chat or ask an agent to edit harness config files for you.
- **Do not export MCP tokens in your shell profile (`~/.bashrc`, `~/.zshrc`,
  etc.):** Harnesses whose shell tools inherit your environment (Claude Code,
  OpenCode, Antigravity) would let an agent read them via `env` or `printenv`.
  Scope each token to its MCP server entry (or launch-time secret injection for
  Codex).
- **Lock down file permissions and agent file access:** Keep every config or
  token file `chmod 600` and apply the [one-time harness hardening](#one-time-harness-hardening)
  rules below.
- **Reload or restart each harness** after editing its configuration.

Adding `env`, `env_vars`, `environment`, `headers`, `http_headers`,
`env_http_headers`, or `bearer_token_env_var` to an installed entry keeps its
`just mcp-status` state as `ok` and is preserved by subsequent `just mcp-install`
runs. Because `just mcp-status` does not start or contact servers, it reports
`ok` even when a token is missing or expired. `just mcp-uninstall` removes an
owned entry together with its auth block.

> **Security boundary:** Built-in read-deny rules protect each harness's file
> tools, and OS sandboxes protect sandboxed shell commands. Any agent granted
> **unsandboxed shell execution** (for example approving sandbox bypass, running
> with unrestricted/YOLO permissions, or using a harness whose bash tool has no
> OS read-denial sandbox) can read files owned by your user. Keep tokens
> least-privileged and rotate any token an agent may have accessed.

## One-time harness hardening

Apply these rules once per harness to keep agents from reading your MCP config
and token files.

### Claude Code (`~/.claude/settings.json`)

Block **both** built-in file tools (`permissions.deny`) and sandboxed Bash
commands (`sandbox.filesystem.denyRead`) from reading `~/.claude.json` (keep
`sandbox.enabled` true, because `permissions.deny` alone does not block
unsandboxed Bash):

```json
{
  "permissions": {
    "deny": [
      "Read(~/.claude.json)",
      "Edit(~/.claude.json)"
    ]
  },
  "sandbox": {
    "enabled": true,
    "filesystem": {
      "denyRead": [
        "~/.claude.json"
      ]
    }
  }
}
```

### Codex (`~/.codex/config.toml`)

Codex strips most ambient variables when launching MCP servers unless forwarded
via `env_vars` or `bearer_token_env_var`, and its `workspace-write` sandbox
restricts writes outside the workspace rather than reads across `$HOME`.

To prevent agent shell commands from seeing launch-injected `*KEY*`, `*SECRET*`,
and `*TOKEN*` environment variables, keep Codex's default secret exclusions
enabled:

```toml
[shell_environment_policy]
ignore_default_excludes = false
```

### OpenCode (`~/.config/opencode/opencode.json` or `opencode.jsonc`)

Store each token in its own `0600` file under `~/.config/<service>/token`
(outside your dotfiles) and reference it with `{file:...}` rather than
`{env:...}` from a shell profile. Deny reading both the token directories and
OpenCode's config file.

For **OpenCode V1** (the `c-stack` default):

```jsonc
{
  "permission": {
    "external_directory": "ask",
    "read": {
      "*": "allow",
      "~/.config/forgejo/**": "deny",
      "~/.config/modelibr/**": "deny",
      "~/.config/opencode/opencode.json*": "deny"
    }
  }
}
```

For **OpenCode V2** (`just mcp_opencode_format=v2 mcp-install`), use the ordered
`permissions` array (last matching rule wins):

```jsonc
{
  "permissions": [
    { "action": "external_directory", "resource": "*", "effect": "ask" },
    { "action": "read", "resource": "*", "effect": "allow" },
    { "action": "read", "resource": "~/.config/forgejo/**", "effect": "deny" },
    { "action": "read", "resource": "~/.config/modelibr/**", "effect": "deny" },
    { "action": "read", "resource": "~/.config/opencode/opencode.json*", "effect": "deny" }
  ]
}
```

Note that OpenCode's `read` permission rules do not OS-sandbox its bash tool;
keep bash commands reviewed (`"bash": "ask"`) or run OpenCode inside an
external OS sandbox if you need kernel-level read isolation.

### Antigravity (`~/.gemini/antigravity-cli/settings.json` and App / IDE)

- **Terminal commands:** Antigravity's terminal sandbox blocks reading files
  outside the workspace (including `~/.gemini/config/mcp_config.json`) by
  default unless you explicitly approve a sandbox bypass.
- **Antigravity CLI (`agy`) `read_file` tool:** add a `permissions.deny` rule in
  `~/.gemini/antigravity-cli/settings.json` targeting only `mcp_config.json` (do
  **not** deny `~/.gemini/**`, which would also block reading installed skills
  under `~/.gemini/config/skills/`). `Deny` takes precedence over `Allow` and
  also blocks writes to that path:

  ```json
  {
    "permissions": {
      "deny": [
        "read_file(~/.gemini/config/mcp_config.json)"
      ]
    }
  }
  ```

- **Antigravity App / IDE:** configure the same `read_file` deny rule under
  **Settings → Permissions** (App permission rules are stored separately from
  `~/.gemini/antigravity-cli/settings.json`).

---

## Forgejo

Create a token in Forgejo under *Settings → Applications* with the `write:issue`
scope (`read:issue` for read-only use). Add `read:organization` to use
organization labels. Write tools act as the token's owner.

Do not register `forgejo` with `claude mcp add forgejo`: the installer skips an
entry it did not create and reports an error, and `-e` flags can expose the
token in shell history.

### Claude Code (`~/.claude.json`)

Edit `~/.claude.json` (`chmod 600 ~/.claude.json`) and add `"env"` to the
existing `mcpServers.forgejo` entry (keep `command` and `args` written by
`just mcp-install`). Only the `forgejo` MCP subprocess receives `FORGEJO_TOKEN`,
not Claude's Bash tool. Avoid `"${FORGEJO_TOKEN}"` with a shell-exported
variable.

```json
"forgejo": {
  "type": "stdio",
  "command": "/path/to/c-stack/mcps/forgejo/.venv/bin/python",
  "args": [
    "/path/to/c-stack/mcps/forgejo/src/forgejo_mcp/server.py"
  ],
  "env": {
    "FORGEJO_TOKEN": "<your-token>"
  }
}
```

### Codex (`~/.codex/config.toml`)

- **Strongest isolation (no token in `config.toml`):** forward `FORGEJO_TOKEN`
  to the `forgejo` MCP server with `env_vars` and inject it only into the
  `codex` process at launch (for example via `op run` or a wrapper script, not
  in `~/.bashrc` or `~/.zprofile`):

  ```toml
  [mcp_servers.forgejo]
  command = "/path/to/c-stack/mcps/forgejo/.venv/bin/python"
  args = ["/path/to/c-stack/mcps/forgejo/src/forgejo_mcp/server.py"]
  env_vars = ["FORGEJO_TOKEN"]
  ```

- **Simpler setup (no launch wrapper, including `c-stack loop --harness codex`):**
  add `[mcp_servers.forgejo.env]` directly in `~/.codex/config.toml`
  (`chmod 600 ~/.codex/config.toml`):

  ```toml
  [mcp_servers.forgejo]
  command = "/path/to/c-stack/mcps/forgejo/.venv/bin/python"
  args = ["/path/to/c-stack/mcps/forgejo/src/forgejo_mcp/server.py"]

  [mcp_servers.forgejo.env]
  FORGEJO_TOKEN = "<your-token>"
  ```

### OpenCode (`~/.config/opencode/opencode.json` or `opencode.jsonc`)

1. Store the raw token in a dedicated `0600` file:

   ```sh
   install -d -m 700 ~/.config/forgejo
   (umask 077 && cat > ~/.config/forgejo/token)
   # paste the token, press Enter, then Ctrl-D
   ```

2. Add `"environment"` to the installed `forgejo` entry (under `mcp.forgejo` in
   V1 or `mcp.servers.forgejo` in V2):

   ```jsonc
   "forgejo": {
     "type": "local",
     "command": [
       "/path/to/c-stack/mcps/forgejo/.venv/bin/python",
       "/path/to/c-stack/mcps/forgejo/src/forgejo_mcp/server.py"
     ],
     "environment": {
       "FORGEJO_TOKEN": "{file:~/.config/forgejo/token}"
     }
   }
   ```

### Antigravity (`~/.gemini/config/mcp_config.json`)

Antigravity does not expand `${VAR}` in `mcp_config.json`. Edit
`~/.gemini/config/mcp_config.json` (`chmod 600 ~/.gemini/config/mcp_config.json`)
and add `"env"` to the existing `mcpServers.forgejo` entry (never leave
`"FORGEJO_TOKEN": ""` as an empty string, which clears any inherited value):

```json
"forgejo": {
  "command": "/path/to/c-stack/mcps/forgejo/.venv/bin/python",
  "args": [
    "/path/to/c-stack/mcps/forgejo/src/forgejo_mcp/server.py"
  ],
  "env": {
    "FORGEJO_TOKEN": "<your-token>"
  }
}
```

---

## Modelibr

Modelibr (`https://modelibr.homelab.local/mcp`, Streamable HTTP) authenticates
requests with `Authorization: Bearer <your-token>`. If a client cannot send an
`Authorization` header, use the fallback header
`X-Modelibr-Mcp-Token: <your-token>` instead.

TLS uses the workstation's system trust store (`homelab-ca.pem` in
`/etc/ssl/certs/`, with `SSL_CERT_FILE` and `NODE_EXTRA_CA_CERTS` pointing at
`/etc/ssl/certs/ca-certificates.crt`), so no per-server TLS config is needed.

### Claude Code (`~/.claude.json`)

Edit `~/.claude.json` (`chmod 600 ~/.claude.json`) and add `"headers"` to the
existing `mcpServers.modelibr` entry (keep `"type": "http"` and `"url"` written
by `just mcp-install`):

```json
"modelibr": {
  "type": "http",
  "url": "https://modelibr.homelab.local/mcp",
  "headers": {
    "Authorization": "Bearer <your-token>"
  }
}
```

### Codex (`~/.codex/config.toml`)

- **Strongest isolation (no token in `config.toml`):** set
  `bearer_token_env_var` on `[mcp_servers.modelibr]` and inject
  `MODELIBR_MCP_TOKEN` only into the `codex` process at launch (for example via
  `op run` or a wrapper script, not in `~/.bashrc` or `~/.zprofile`):

  ```toml
  [mcp_servers.modelibr]
  url = "https://modelibr.homelab.local/mcp"
  bearer_token_env_var = "MODELIBR_MCP_TOKEN"
  ```

- **Simpler setup (no launch wrapper, including `c-stack loop --harness codex`):**
  add `[mcp_servers.modelibr.http_headers]` directly in `~/.codex/config.toml`
  (`chmod 600 ~/.codex/config.toml`):

  ```toml
  [mcp_servers.modelibr]
  url = "https://modelibr.homelab.local/mcp"

  [mcp_servers.modelibr.http_headers]
  Authorization = "Bearer <your-token>"
  ```

### OpenCode (`~/.config/opencode/opencode.json` or `opencode.jsonc`)

1. Store the raw token in a dedicated `0600` file **without a trailing newline**
   (OpenCode substitutes `{file:...}` verbatim into the HTTP header value, so a
   trailing `\n` produces an invalid `Authorization` header):

   ```sh
   install -d -m 700 ~/.config/modelibr
   (umask 077 && IFS= read -rs token && printf '%s' "$token" > ~/.config/modelibr/token && printf '\n')
   # paste the token, then press Enter
   ```

2. Add `"headers"` to the installed `modelibr` entry (under `mcp.modelibr` in
   V1 or `mcp.servers.modelibr` in V2; keep `"oauth": false` so OpenCode skips
   OAuth discovery):

   ```jsonc
   "modelibr": {
     "type": "remote",
     "url": "https://modelibr.homelab.local/mcp",
     "oauth": false,
     "headers": {
       "Authorization": "Bearer {file:~/.config/modelibr/token}"
     }
   }
   ```

### Antigravity (`~/.gemini/config/mcp_config.json`)

Antigravity does not expand `${VAR}` in `mcp_config.json`. Edit
`~/.gemini/config/mcp_config.json` (`chmod 600 ~/.gemini/config/mcp_config.json`)
and add `"headers"` to the existing `mcpServers.modelibr` entry:

```json
"modelibr": {
  "url": "https://modelibr.homelab.local/mcp",
  "headers": {
    "Authorization": "Bearer <your-token>"
  }
}
```

---

## Tokenless servers (`comfyui`, `org-roam`)

Neither `comfyui` nor `org-roam` requires an authentication token. For optional
non-secret configuration (such as `COMFYUI_BASE_URL` for Tailscale or `--root`
for `org-roam`), see the [repository README](../README.md#mcp-servers).
