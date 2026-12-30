# c-stack

A declarative, version-pinned home for my agentic development stack, including
Beads task tracking, Worktrunk worktree management, shared agent skills, custom
MCP servers, and the `c-stack` CLI. Mise manages installations and Justfile
provides the workflow.

Run the commands below from the repository root with `just` on PATH.

## Setup

Prerequisites: Git, a POSIX shell, Python 3.11+, `just` on PATH, and
[mise](https://mise.jdx.dev/getting-started.html). Skill installation also
requires Bash, and skill validation requires Python 3.10+. MCP servers use the
pinned uv, which downloads its own Python.

```sh
mise trust mise.toml
just setup
just doctor
```

`setup` installs the locked tools and selects every tool in `mise.toml` as a
global mise default, making `wt`, `bd`, `just`, and `uv` available from any
directory through mise activation or shims. It updates those tools' entries in
your global mise configuration, preserving unrelated settings. Project mise
configurations can still select their own versions. Rerun `just setup` after
adding or upgrading tools; no per-tool global commands are needed.

To select global defaults for tools you have already installed, without running
the installation step:

```sh
python3 scripts/global_tools.py --dry-run
python3 scripts/global_tools.py
```

`setup` is safe to repeat. `doctor` checks the
lockfile, installed versions, branch, and remote configuration. Task storage
and skill installation are separate steps described below.

The minimum mise version is **2026.11.12**. Beads **1.3.4**, just **1.46.0**,
and [Worktrunk](https://worktrunk.dev/) **0.83.0**, plus uv **0.13.12**,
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

## Read-only org-roam MCP

`mcps/org-roam/` provides a standalone local stdio MCP server for saved notes in
`~/workspace/second-brain/org-roam/`. It works independently of Emacs and
agent-shell with clients that can launch local MCP processes. A remote-only MCP
client cannot connect to this stdio server.

Install the tools and locked Python dependencies:

```sh
just setup
just org-roam-setup
just org-roam-test
```

uv uses Python **3.14.7**, recorded in `mcps/org-roam/.python-version`, and
downloads it if unavailable. `uv.lock` pins the official MCP SDK and transitive
dependencies. The Python environment lives in `mcps/org-roam/.venv/`, outside
your notes. No Emacs packages or org-roam database changes are needed.

To register all repository MCPs in Claude Code, Codex, OpenCode, and Antigravity,
use the [MCP installation recipes](#mcp-installation) below. For another client,
add this entry to its local MCP server configuration, adapting the
outer structure to the client. Replace the absolute paths for another checkout;
`~` and shell variables are not expanded in most MCP argument arrays.

```json
{
  "mcpServers": {
    "org-roam": {
      "command": "/home/jens/workspace/c-stack/mcps/org-roam/.venv/bin/python",
      "args": [
        "/home/jens/workspace/c-stack/mcps/org-roam/server.py",
        "--root",
        "/home/jens/workspace/second-brain/org-roam"
      ]
    }
  }
}
```

This command works from any directory and needs no shell activation. Run setup
again after dependency updates; recreate the environment if you move the checkout.
For clients with a TOML server configuration, use the same command and arguments
in the client's MCP server table. Restart or reload the client after configuring it.

The server exposes only these tools, all annotated read-only:

| Tool | Use |
| --- | --- |
| `list_notes(limit=50, offset=0)` | List relative paths, titles, file-level IDs, and file tags |
| `search_notes(query, limit=20, offset=0)` | Case-insensitive literal search of paths and raw Org text, with line numbers and snippets |
| `read_note(path=..., start_line=1, max_lines=200)` | Read raw Org text in pages; alternatively supply `note_id` instead of `path` |

For example, search for `Kubernetes`, read a returned relative path, then follow
`next_line` to continue. Supply an org-roam file UUID as `note_id` to follow an
`id:` link. Search for `id:UUID` to find references. Heading IDs are searchable
but ID lookup resolves only file-level nodes. Lists and searches return
`next_offset` for pagination and a `skipped` count for unreadable notes.

Reads are restricted to UTF-8 regular `.org` files under the configured root.
Traversal, hidden paths, symlinks, hardlinks, and special files are rejected.
Each file is limited to 2 MiB; reads return at most 400 lines and 64,000
characters per page, and list/search pages contain at most 100 results.
For an oversized read page, request fewer lines. A single line over 64,000
characters cannot be returned by `read_note`.
Saved changes appear on the next call; unsaved buffers are unavailable. Search
and ID lookup scan the files each time, so larger collections take longer.

The server opens notes read-only and has no write, delete, shell, or Emacs
evaluation tools. Org links, includes, and Babel blocks remain inert text.
It creates no index or cache in the second brain. This boundary applies to this
MCP server; agents with separate shell or file tools still have those permissions.
Only enable it in clients you trust with the returned note content.

For a manual launch, `just org-roam` starts the server and waits for MCP messages
on stdin; a quiet terminal is expected. Logs go to stderr. Change the root with
`server.py --root /absolute/path/to/notes` in the client's argument array.

Implementation references: [official MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk/tree/v1.x)
and [uv project locking](https://docs.astral.sh/uv/guides/projects/).
The access boundary is documented in
[ADR-0001](docs/adr/0001-read-only-org-roam-mcp.md), proposed for review.

## MCP installation

`mcp.just` provides the same install, uninstall, list, and status workflow as
`skills.just`, plus dependency setup and installer tests:

```sh
just mcp-install
just mcp-list
just mcp-status
just mcp-uninstall
```

`mcp-install` first installs the locked dependencies for every server declared in
`mcps/servers.json` (currently `comfyui`, `forgejo`, and `org-roam`), then merges registrations into the
four harnesses' user configuration files. No harness CLI needs to be installed
to register its MCPs. Commands and arguments use absolute paths into this checkout
and its Python environments, so clients can start them from any directory.

| Harness | Default configuration | Server location |
| --- | --- | --- |
| Claude Code | `~/.claude.json` | `mcpServers` (user scope) |
| Codex | `~/.codex/config.toml` | `mcp_servers` |
| OpenCode V1 | `~/.config/opencode/opencode.json(c)` | `mcp` |
| Antigravity | `~/.gemini/config/mcp_config.json` | `mcpServers` |

OpenCode defaults to V1 to match the installed 1.19.6. For V2, use
`just mcp_opencode_format=v2 mcp-install` and the same override for list, status,
and uninstall; V2 registrations live in `mcp.servers`. Existing `.json` or
`.jsonc` files are reused; if both exist, consolidate them before installation.
For new OpenCode configurations the installer creates `opencode.json`.

The installer preserves unrelated settings and MCPs, JSONC comments, TOML comments,
file permissions, and configuration symlinks. It writes through a symlink to its
destination, including a dotfiles checkout. Existing or modified registrations
with the same server name are reported and skipped rather than overwritten;
installation returns an error if any were skipped. Remove or rename a conflicting
entry yourself before retrying. Uninstall removes only registrations whose Python
command and server script still point into this checkout, including customized
entries. It leaves server dependencies and unrelated settings in place.

`mcp-list` reports configuration state without contacting servers. `mcp-status`
fails for missing, external, modified, disabled, or unavailable registrations.
Neither command writes harness configuration or starts an MCP. Config files are
validated before writing; writes replace each file atomically and reject detected
concurrent changes. Stop harness config editing while installing or uninstalling.
Reload or restart the harnesses after registration changes; their own trust and
approval settings still apply, and project settings may override user settings.

To select harnesses or stage configuration in another directory:

```sh
just mcp_targets="claude codex" mcp-install
just mcp_home=/tmp/c-stack-mcp-preview mcp-install
just mcp_home=/tmp/c-stack-mcp-preview mcp-status
```

`mcp_home` defaults to your home directory. It selects the root for the paths in
the table; custom harness configuration environment variables are not consulted.
This changes where registrations are written, not the org-roam notes root.
Customize the notes root with `--root` in a harness entry; the manager reports
such an entry as modified and preserves it on subsequent installs.

To add another local Python MCP, add its project directory and script to
`mcps/servers.json`, with a `pyproject.toml`, `.python-version`, and `uv.lock`
alongside the script, then rerun `mcp-install`. Repository registrations launch
the script with its project's `.venv/bin/python`.

```sh
just mcp-setup  # Dependencies only; no harness configuration changes.
just mcp-test  # Installer tests use temporary configs, never real harness settings.
```

The manager has its own locked Python environment under `scripts/mcp/.venv/`.
Harness formats follow the official documentation for
[Claude Code](https://code.claude.com/docs/en/mcp),
[Codex](https://learn.chatgpt.com/docs/extend/mcp?surface=cli),
[OpenCode V1](https://opencode.ai/v1/docs/mcp-servers/),
[OpenCode V2](https://opencode.ai/docs/mcp-servers/), and
[Antigravity](https://antigravity.google/docs/mcp).

## Agent skills

`skills/` contains the canonical skills imported from `agent-lording-skills`,
including its `_template/` scaffold, alongside repository-authored skills such
as `conventional-commits` (for formatting Git commit messages with Conventional
Commits 1.0.0) and `release` (for promoting `Unreleased` changelog entries,
syncing versions, and tagging releases). The imported skills and supporting
scripts are covered by the original [Apache 2.0 license](skills/LICENSE).
`in-your-own-words` is copied unchanged from
[cursor/plugins](https://github.com/cursor/plugins/tree/dbf49813a39c1a5389c5e28cb8e4c1c2379e2454/pstack/skills/in-your-own-words)
(pstack, commit `dbf4981`) under its own [MIT license](skills/in-your-own-words/LICENSE).
It runs only when you call `/in-your-own-words`, and the agent then restates your
goals before doing any work. Its `disable-model-invocation` flag is a Claude Code
field; other harnesses may ignore it.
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

## MCP servers

`mcps/` contains custom [MCP](https://modelcontextprotocol.io) servers. Each
server is a standalone Python project in `mcps/<name>/` with its own
`pyproject.toml` and `uv.lock`. uv is pinned in `mise.toml` and provides the
Python interpreter and virtual environments. Architecture decisions for these
servers are recorded in [ADR-0002](docs/adr/0002-custom-mcp-servers-as-uv-python-projects.md).

```sh
just comfyui-setup  # install the ComfyUI server's locked dependencies
just comfyui-test   # run the ComfyUI server's tests
just forgejo-setup  # install the Forgejo server's locked dependencies
just forgejo-test   # run the Forgejo server's tests
```

To add a server, create `mcps/<name>/` with a `pyproject.toml`, a `tests/`
directory, and a lockfile from `mise exec --locked -- uv lock`.

### ComfyUI

`mcps/comfyui` connects coding harnesses to the homelab ComfyUI instance hosted
behind `llama-swap`'s `/comfyui` scale-to-zero proxy (`comfyui_auto`). Its
design constraints are documented in
[ADR-0005](docs/adr/0005-comfyui-mcp-scale-to-zero-and-flux2-workflow.md).

| Tool | Behavior |
| --- | --- |
| `generate_image` | Text-to-image and reference-guided asset generation using FLUX.2 [Klein] 4B (`distilled` 4-step default or `base` 20-step with negative prompts); supports optional `reference_images` (`ReferenceLatent`), stacked `loras` (`LoraLoaderModelOnly`), and `remove_background` alpha cutout; saves PNGs locally and optionally returns MCP image blocks |
| `remove_background` | Remove the background from an existing local image via `LoadImage` → `RemoveBackground` → `InvertMask` → `JoinImageWithAlpha` → `SaveImage` (no diffusion model loaded) and save/return a transparent RGBA PNG |
| `run_workflow` | Run an arbitrary ComfyUI API-format workflow dict or local JSON file, poll via HTTP, download outputs, and report node execution errors cleanly |
| `upload_image` | Upload a local image to ComfyUI's input directory for img2img, reference, or upscale workflows |
| `list_models` | List ComfyUI model categories (`/models`) or model files in a category (`/models/{category}`, e.g. `loras`, `background_removal`, `diffusion_models`) |
| `get_node_info` | Fetch a node's exact input/output schema (`/object_info/{node_class}`) or search nodes by substring |
| `get_status` | Wake-safe status check via `GET {LLAMA_SWAP_URL}/running`; queries `/queue` and `/system_stats` only when `comfyui_auto` is already running |
| `unload_comfyui` | Immediately unload `comfyui_auto` in `llama-swap` to scale ComfyUI down to 0 and free GPU VRAM |

Scale-to-zero behavior:
- Uses HTTP polling (`GET /history/{prompt_id}`) only while a job is running;
  never opens `/ws` and runs zero background heartbeats when idle so ComfyUI can
  hit its idle TTL and scale to 0.
- The first waking request after idle triggers a ~20–60s cold start; the
  default 300s timeout covers pod startup and generation.
- `generate_image` defaults to `return_image=false` so game assets are saved
  directly to disk without filling model context with base64 images.

Configuration comes from environment variables:

| Variable | Default | Purpose |
| --- | --- | --- |
| `COMFYUI_BASE_URL` | `https://llama-swap.homelab.local/comfyui` | ComfyUI proxy base URL (LAN, Tailscale `https://llama-swap.tail5517c5.ts.net/comfyui`, or in-cluster) |
| `LLAMA_SWAP_URL` | derived from `COMFYUI_BASE_URL` without `/comfyui` | Root `llama-swap` URL for wake-safe `/running` checks and explicit unload |
| `COMFYUI_TIMEOUT_SECONDS` | `300` | Cold-start + generation timeout in seconds |
| `COMFYUI_DEFAULT_OUTPUT_DIR` | unset | Fallback local directory for saving generated images when `output_path`/`output_dir` is omitted |
| `COMFYUI_BG_REMOVAL_MODEL` | first installed model in `models/background_removal/` | Default background-removal checkpoint (e.g. `birefnet.safetensors`) when `remove_background` is requested without an explicit model |
| `COMFYUI_CA_BUNDLE` | system trust store + `SSL_CERT_FILE` / `NODE_EXTRA_CA_CERTS` | Explicit CA certificate bundle or directory for private TLS CAs |
| `COMFYUI_TLS_VERIFY` | `true` | Set to `false` to disable TLS certificate verification |

Register the server in Claude Code, Codex, OpenCode, and Antigravity with:

```sh
just mcp-install
```

For harnesses outside `just mcp-install` (such as Pi or custom MCP clients),
launch the locked environment directly over stdio (adjust paths for your
checkout and add optional `env` overrides such as `COMFYUI_BASE_URL` for
Tailscale):

```json
{
  "mcpServers": {
    "comfyui": {
      "command": "/home/celsuss/workspace/c-stack/mcps/comfyui/.venv/bin/python",
      "args": [
        "/home/celsuss/workspace/c-stack/mcps/comfyui/src/comfyui_mcp/server.py"
      ],
      "env": {
        "COMFYUI_BASE_URL": "https://llama-swap.homelab.local/comfyui"
      }
    }
  }
}
```

### Forgejo

`mcps/forgejo` connects agents to issues ("tickets") on a Forgejo instance.

| Tool | Behavior |
| --- | --- |
| `list_issues` | List issues by state, labels, or keyword (paginated, without bodies) |
| `get_issue` | Get one issue with its body and, optionally, comments |
| `list_labels` | List repository and organization labels |
| `create_issue` | Create an issue with a title, body, and labels |
| `update_issue` | Change an issue's title or body |
| `add_issue_labels` | Add labels to an issue |
| `remove_issue_labels` | Remove labels from an issue |
| `set_issue_labels` | Replace all labels on an issue |

Labels are referenced by name and must already exist. The server cannot close,
delete, or comment on issues.

Configuration comes from the environment:

| Variable | Default | Purpose |
| --- | --- | --- |
| `FORGEJO_TOKEN` | required | Access token |
| `FORGEJO_URL` | `https://forgejo.homelab.local` | Instance base URL |
| `FORGEJO_CA_BUNDLE` | system trust store | CA bundle for a private TLS certificate |

Create a token in Forgejo under *Settings → Applications* with the
`write:issue` scope (`read:issue` for read-only use). Add `read:organization`
to use organization labels. Write tools act as the token's owner.

Register the server in all harnesses with `just mcp-install` (see
[MCP installation](#mcp-installation)). Do not also register it with
`claude mcp add forgejo`: the installer skips a `forgejo` entry it did not
create and reports an error, and `-e` flags can expose the token in shell
history.

#### Adding `FORGEJO_TOKEN` without agents reading it

`just mcp-install` writes registrations with no token. To give the Forgejo MCP
server `FORGEJO_TOKEN` (and any `FORGEJO_URL` or `FORGEJO_CA_BUNDLE` overrides)
without exposing the token to agents:

- **Configure manually outside any agent session.** Never paste `FORGEJO_TOKEN`
  into an agent chat or ask an agent to edit harness configs for you.
- **Do not export `FORGEJO_TOKEN` in your shell profile (`~/.bashrc`,
  `~/.zshrc`, etc.).** Harnesses whose shell tools inherit your environment
  (Claude Code, OpenCode, Antigravity) would let an agent read it via `env` or
  `printenv`. Instead, scope it to the `forgejo` MCP server entry so only the
  `forgejo` subprocess receives it.
- **Lock down file permissions and agent file access.** Ensure any config or
  secret file holding a token is `chmod 600`, and apply the per-harness
  read-deny and sandbox settings below.
- **Restart or reload each harness** after editing its configuration.

Adding `env`, `env_vars`, or `environment` to an installed `forgejo` entry keeps
its `just mcp-status` state as `ok` and is preserved by subsequent
`just mcp-install` runs. `just mcp-status` does not start servers, so it reports
`ok` even when the token is missing or invalid (without a token, the server
exits at startup). `just mcp-uninstall` removes the entire `forgejo` entry
together with its environment block.

> **Security boundary:** Built-in read-deny rules protect each harness's file
> tools, and OS sandboxes protect sandboxed shell commands. Any agent granted
> **unsandboxed shell execution** (for example approving sandbox bypass, running
> with unrestricted/YOLO permissions, or using a harness whose bash tool has no
> OS read-denial sandbox) can read files owned by your user. Keep the token
> least-privileged (`read:issue` or `write:issue` only) and rotate it if an
> agent ever gains access.

**Claude Code** (`~/.claude.json` and `~/.claude/settings.json`)

1. Edit `~/.claude.json` (`chmod 600 ~/.claude.json`) and add `"env"` to the
   existing `mcpServers.forgejo` entry (keep the `command` and `args` written by
   `just mcp-install`). Only the `forgejo` MCP subprocess receives
   `FORGEJO_TOKEN`, not Claude's Bash tool. Avoid `"${FORGEJO_TOKEN}"` with a
   shell-exported variable, since Claude's Bash tool inherits your shell
   environment.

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

2. In `~/.claude/settings.json`, block **both** built-in file tools
   (`permissions.deny`) and sandboxed Bash commands
   (`sandbox.filesystem.denyRead`) from reading `~/.claude.json` (keep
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

**Codex** (`~/.codex/config.toml`)

Codex strips most ambient variables when launching MCP servers unless forwarded
via `env_vars` or set in `[mcp_servers.forgejo.env]`, and its `workspace-write`
sandbox restricts writes outside the workspace rather than reads across `$HOME`.

- **Strongest isolation (no token in `config.toml`):** enable Codex's default
  secret-name exclusions (`ignore_default_excludes = false`, which strips
  `*KEY*`, `*SECRET*`, and `*TOKEN*` variables from agent shell commands) and
  forward `FORGEJO_TOKEN` only to the `forgejo` MCP server with `env_vars`:

  ```toml
  [shell_environment_policy]
  ignore_default_excludes = false

  [mcp_servers.forgejo]
  command = "/path/to/c-stack/mcps/forgejo/.venv/bin/python"
  args = ["/path/to/c-stack/mcps/forgejo/src/forgejo_mcp/server.py"]
  env_vars = ["FORGEJO_TOKEN"]
  ```

  Inject `FORGEJO_TOKEN` only into the `codex` process at launch (for example
  via a secret manager such as `op run` or a wrapper script—not in `~/.bashrc`
  or `~/.zprofile`, which login shells can re-source). This keeps the token both
  off disk in `config.toml` and out of the agent's shell environment.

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

  This keeps `FORGEJO_TOKEN` out of the agent's shell environment, though under
  Codex's default `workspace-write` sandbox a shell command can still read
  `~/.codex/config.toml`.

**OpenCode** (`~/.config/opencode/opencode.json` or `opencode.jsonc`)

1. Store the raw token in a dedicated `0600` file outside your dotfiles (so it
   stays out of `opencode.json(c)` itself):

   ```sh
   install -d -m 700 ~/.config/forgejo
   (umask 077 && cat > ~/.config/forgejo/token)
   # paste the token, press Enter, then Ctrl-D
   ```

2. Reference that file in the `forgejo` entry's `"environment"` using
   OpenCode's `{file:...}` substitution (avoid `{env:FORGEJO_TOKEN}` from a
   shell profile, because OpenCode's bash tool inherits your shell environment),
   and deny reading both the token file and OpenCode's config.

   For **OpenCode V1** (the `c-stack` default, under `mcp.forgejo`):

   ```jsonc
   {
     "mcp": {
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
     },
     "permission": {
       "external_directory": "ask",
       "read": {
         "*": "allow",
         "~/.config/forgejo/**": "deny",
         "~/.config/opencode/opencode.json*": "deny"
       }
     }
   }
   ```

   For **OpenCode V2** (`just mcp_opencode_format=v2 mcp-install`), put the same
   `forgejo` entry under `mcp.servers.forgejo` and use the ordered `permissions`
   array (last matching rule wins):

   ```jsonc
   {
     "permissions": [
       { "action": "external_directory", "resource": "*", "effect": "ask" },
       { "action": "read", "resource": "*", "effect": "allow" },
       { "action": "read", "resource": "~/.config/forgejo/**", "effect": "deny" },
       { "action": "read", "resource": "~/.config/opencode/opencode.json*", "effect": "deny" }
     ]
   }
   ```

   Note that OpenCode's `read` permission rules do not OS-sandbox its bash tool;
   keep bash commands reviewed (`"bash": "ask"`) or run OpenCode inside an
   external OS sandbox if you need kernel-level read isolation.

**Antigravity** (`~/.gemini/config/mcp_config.json` and `~/.gemini/antigravity-cli/settings.json`)

1. Antigravity does not expand `${VAR}` in `mcp_config.json`. Edit
   `~/.gemini/config/mcp_config.json` (`chmod 600 ~/.gemini/config/mcp_config.json`)
   and add `"env"` to the existing `mcpServers.forgejo` entry (never leave
   `"FORGEJO_TOKEN": ""` as an empty string, which clears any inherited value).
   Only the `forgejo` MCP subprocess receives `FORGEJO_TOKEN`.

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

2. Block agents from reading `~/.gemini/config/mcp_config.json`:
   - **Terminal commands:** Antigravity's terminal sandbox blocks reading files
     outside the workspace (including `~/.gemini/config/mcp_config.json`) by
     default unless you explicitly approve a sandbox bypass.
   - **Antigravity CLI (`agy`) `read_file` tool:** add a `permissions.deny` rule
     in `~/.gemini/antigravity-cli/settings.json` targeting only
     `mcp_config.json` (do **not** deny `~/.gemini/**`, which would also block
     reading installed skills under `~/.gemini/config/skills/`). `Deny` takes
     precedence over `Allow` and also blocks writes to that path:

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

## c-stack CLI and prompt loops

`cli/` provides the `c-stack` Python 3.11+ standard-library CLI for running
reusable workflows from any project directory, both from terminals and from
Emacs (for example via `M-x compile` or a terminal buffer). Architectural
decisions are recorded in
[ADR-0003](docs/adr/0003-c-stack-cli-and-prompt-loops.md), proposed for review.

Install the CLI symlink into `~/.local/bin/c-stack` (ensure `~/.local/bin` is
on `PATH`):

```sh
just cli-install
just cli-status
just cli-test
```

Use `just cli_bin_dir=/tmp/c-stack-bin cli-install` to stage installation in
another directory, `just cli-list` to inspect the link, and `just cli-uninstall`
to remove a link pointing into this repository. Installation never clobbers an
existing non-symlink file. Edits to `cli/` and `prompts/` take effect
immediately through the symlink.

### Configuration

`c-stack` reads optional TOML settings from `$C_STACK_CONFIG` or
`${XDG_CONFIG_HOME:-~/.config}/c-stack/config.toml`. Built-in defaults apply
when no file exists (`harness = "agy"`, `max_iterations = 10`,
`stop_token = "LOOP_DONE"`, `auto = true`, `sign_commits = false`).

```sh
c-stack config init   # create a commented starter config.toml
c-stack config show   # show config path and effective settings
c-stack config path   # print the resolved config path
```

Example `~/.config/c-stack/config.toml`:

```toml
harness = "agy"

[loop]
max_iterations = 10
stop_token = "LOOP_DONE"
auto = true
sign_commits = false

# Optional custom harness or per-harness override:
# [harnesses.my-agent]
# command = ["my-agent", "run"]
# auto_args = ["--auto"]
# model_flag = "--model"
# prompt_mode = "arg"
```

Precedence for the harness is `--harness` > `C_STACK_HARNESS` > `config.toml` >
`agy`.

### Prompt templates and `c-stack loop`

Reusable prompt templates live in `prompts/<name>.md` (`_`-prefixed files are
skipped as scaffolds). Templates support optional `---` frontmatter
(`description`, `stop_token`, `max_iterations`) and `{{var}}` placeholders:

```sh
c-stack prompts
c-stack prompts show beads-epic -v epic=Skycarve-82m
```

`c-stack loop` runs a prompt in a fresh non-interactive harness process on each
iteration until the agent outputs the stop token on its own final non-empty
line, `--until-cmd` exits `0`, or `--max-iterations` is reached. Templates are
the default mode; ad-hoc prompts use `--prompt`, `--prompt-file`, or
`--prompt-stdin`:

```sh
# Run the Beads epic template in any repository
c-stack loop beads-epic -v epic=Skycarve-82m

# Preview resolved command, environment overrides, and rendered prompt
c-stack loop beads-epic -v epic=Skycarve-82m --dry-run

# Override harness or pass extra harness flags after `--`
c-stack loop beads-epic -v epic=Skycarve-82m --harness codex
c-stack loop beads-epic -v epic=Skycarve-82m -- --effort high

# Run an ad-hoc prompt with a custom stop token
c-stack loop --prompt "Finish one task. Output 0 on the final line when none remain." --stop-token 0
c-stack loop --prompt-file ./prompt.md --max-iterations 5 --log-dir /tmp/loop-logs
```

### Running a loop in a Git worktree

By default `c-stack loop` runs in the current directory. Pass `-w`/`--worktree`
to run every iteration in a dedicated Git worktree instead:

```sh
c-stack loop beads-epic -v epic=Lunagrove-c2u --max-iterations 4 --worktree
```

Worktrees live under the repository's main checkout (resolved even when you
start from a linked worktree):

```text
<main checkout>/.c-stack/worktrees/<name>/   on branch c-stack/<name>
```

`<name>` defaults to the template name plus its variable values in kebab case
(`beads-epic-lunagrove-c2u` above), or `loop-<timestamp>` for ad-hoc prompts.
`--worktree-name NAME` sets it explicitly and `--worktree-base REF` picks the
commit a new branch starts from (default `HEAD`); either flag implies
`--worktree`. Rerunning with the same name reuses the registered worktree or
checks out the existing `c-stack/<name>` branch, so an interrupted loop can
resume. A directory at that path that is not a registered worktree, or a
worktree on a different branch, is an error; nothing is overwritten.

On first use, `/.c-stack/` is appended to the repository's local
`.git/info/exclude` (unless already ignored), so target repositories need no
tracked changes. `--until-cmd` also runs inside the worktree; a relative
`--log-dir` stays relative to where you started. `--dry-run` shows the planned
worktree without creating it. Beads shares the main checkout's database with
worktrees automatically. c-stack does not remove worktrees; merge the branch,
then clean up with `git worktree remove .c-stack/worktrees/<name>` and
`git branch -d c-stack/<name>`. See
[ADR-0004](docs/adr/0004-c-stack-loop-worktrees.md).

Built-in harnesses run in their safe auto mode by default (`--auto` is on,
`--no-auto` disables it, and `--yolo` / permission-bypass flags are never used).
Where supported (`agy` and `claude`), `c-stack loop` enables NDJSON streaming by
default (`--no-stream` disables it) and renders live tool calls, command output
previews, and assistant text deltas in the terminal while matching the stop
token against the final response:

| Harness | Command with `--auto` and `--stream` (default) |
| --- | --- |
| `agy` | `agy --mode auto --output-format stream-json --print <prompt>` |
| `claude` | `claude --permission-mode auto --output-format stream-json --verbose --include-partial-messages -p <prompt>` |
| `codex` | `codex exec --full-auto <prompt>` |
| `opencode` | `opencode run <prompt>` |

Committing is left to prompts. Inside `c-stack loop`, Git commit and tag signing
are disabled for the subprocess via `GIT_CONFIG_COUNT` (`commit.gpgsign=false`,
`tag.gpgsign=false`) and `GIT_TERMINAL_PROMPT=0` without modifying your Git
config; pass `--sign-commits` to keep signing enabled. Exit codes are `0`
(stopped cleanly), `1` (harness error or timeout), `2` (usage/config/template/
worktree error), `3` (reached `--max-iterations`), and `130` (interrupted).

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
| `just setup` | Install locked tools and select them as global defaults |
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
| `just comfyui-setup` | Install the ComfyUI MCP server's locked dependencies |
| `just comfyui-test` | Run the ComfyUI MCP server's tests |
| `just comfyui` | Run the ComfyUI MCP server on stdio |
| `just forgejo-setup` | Install the Forgejo MCP server's locked dependencies |
| `just forgejo-test` | Run the Forgejo MCP server's tests |
| `just forgejo` | Run the Forgejo MCP server on stdio |
| `just cli-install` | Symlink the `c-stack` CLI into `~/.local/bin` |
| `just cli-status` | Check the `c-stack` CLI symlink installation |
| `just cli-test` | Run unit tests for the `c-stack` CLI |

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
