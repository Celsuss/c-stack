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

`mcp-install` first installs the locked dependencies for local stdio servers declared in
`mcps/servers.json` (currently `comfyui`, `forgejo`, and `org-roam`), then merges registrations for all
declared servers (including remote Streamable HTTP servers such as `modelibr`) into the
four harnesses' user configuration files. No harness CLI needs to be installed
to register its MCPs. Local stdio commands and arguments use absolute paths into this checkout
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
entry yourself before retrying. Uninstall removes only registrations that still point into this checkout (for
local stdio servers) or match the declared URL (for remote HTTP servers),
including customized entries. It leaves server dependencies and unrelated settings
in place.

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
the script with its project's `.venv/bin/python`. To add a remote Streamable
HTTP MCP, add an entry with `"transport": "http"`, `"url": "https://..."`, and
optional `"oauth": false` (to disable automatic OAuth discovery in OpenCode for
static-token endpoints), then rerun `mcp-install`.

`mcp-install` writes registrations without authentication tokens. For servers
that require a token (`forgejo`, `modelibr`), see
[`mcps/README.md`](mcps/README.md) for safe per-harness token setup and
hardening instructions.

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

`mcps/` contains the MCP server registry ([`mcps/servers.json`](mcps/servers.json)),
custom local [MCP](https://modelcontextprotocol.io) servers, and per-harness
authentication setup instructions in [`mcps/README.md`](mcps/README.md). Each
custom server is a standalone Python project in `mcps/<name>/` with its own
`pyproject.toml` and `uv.lock`. uv is pinned in `mise.toml` and provides the
Python interpreter and virtual environments. Architecture decisions for local
and remote servers are recorded in
[ADR-0002](docs/adr/0002-custom-mcp-servers-as-uv-python-projects.md) and
[ADR-0006](docs/adr/0006-remote-streamable-http-mcp-servers.md).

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
[MCP installation](#mcp-installation)), then configure `FORGEJO_TOKEN` per
harness following [`mcps/README.md`](mcps/README.md#forgejo). Do not also
register it with `claude mcp add forgejo`: the installer skips a `forgejo` entry
it did not create and reports an error, and `-e` flags can expose the token in
shell history.

### Modelibr

`modelibr` connects harnesses directly to the self-hosted Modelibr v0.6.3 game
asset library (`ModelContextProtocol.AspNetCore` 2.1.0) over **Streamable HTTP**
at `https://modelibr.homelab.local/mcp` (legacy `/mcp/sse` is not supported).
Because Modelibr runs a native MCP server, no local wrapper project or Python
environment lives under `mcps/`. The design is documented in
[ADR-0006](docs/adr/0006-remote-streamable-http-mcp-servers.md).

Server capabilities configured in the homelab deployment:

- **Read tools (`MCP_ENABLED=true`):** search and inspect sprites, textures,
  models, sounds, scripts, projects, and packs.
- **Write tools (`MCP_WRITE_ENABLED=true`):** import/upload (including remote
  upload tickets via `request_upload_ticket` / `X-Modelibr-Upload-Ticket`),
  tagging, categorizing, packing, and project organization.
- **Destructive/delete tools (`MCP_DESTRUCTIVE_ENABLED=false`):** disabled.

TLS uses the workstation's system trust store (`homelab-ca.pem` installed under
`/etc/ssl/certs/`, with `SSL_CERT_FILE` and `NODE_EXTRA_CA_CERTS` pointing at
`/etc/ssl/certs/ca-certificates.crt`), so no per-server CA override is needed in
harness configurations.

Register `modelibr` across Claude Code, Codex, OpenCode, and Antigravity with
`just mcp-install`, then add your bearer token per harness following
[`mcps/README.md`](mcps/README.md#modelibr).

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

Precedence for the harness is `--harness` > `C_STACK_HARNESS` >
the repository's `.c-stack.toml` > `config.toml` > `agy`.

### Repository settings (`.c-stack.toml`)

A repository can commit a `.c-stack.toml` at its root for settings that belong
to the project rather than to you. Create it with `c-stack init`, run anywhere
inside the repository; settings you do not pass are written commented out:

```sh
c-stack init                                         # starter file
c-stack init --harness claude --model opus --setup "uv sync" --check "uv run pytest"
c-stack init --force                                 # overwrite an existing file
c-stack config show                                  # shows which file set the harness
```

```toml
harness = "claude"        # agent for this project
model = "opus"            # used only when the harness above runs

[worktree]
setup_cmd = "uv sync"     # run once in each new loop worktree

[land]
check_cmd = "uv run pytest"   # see "Landing a loop branch"
```

- `harness` overrides your `config.toml` default, but `--harness` and
  `C_STACK_HARNESS` still win. It must be a built-in harness or one defined in
  your `config.toml`.
- `model` requires `harness`. A model name only means something to one
  harness, so it applies only when that harness runs; likewise your
  `config.toml` model is not passed to a different harness chosen by the
  repository. `--model` always wins.
- Settings that control what an agent may do (`auto`, `sign_commits`,
  `harness_args`, `[harnesses]`) and the rest of `[loop]` are refused here and
  stay in `config.toml`, so a cloned repository cannot change an agent's
  permissions or command line.
- `harness` and `model` are top-level because they apply to every command that
  runs an agent (loops, and the agents a landing starts), not only to loops.
  Tables group settings for one feature.

`harness` and `model` are read from the checkout you run `c-stack` in;
`setup_cmd` and `check_cmd` are read from the worktree's committed files. See
[ADR-0008](docs/adr/0008-repository-c-stack-toml.md).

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

A new worktree has no dependencies or build output. If the repository's
committed `.c-stack.toml` sets `[worktree] setup_cmd` (for example `uv sync`
or `npm ci`), it runs once in each newly added worktree, before the first
iteration or before a landing recreates the worktree; reused worktrees skip it.
If setup fails, the new worktree (and its branch, if it was just created) is
removed; `c-stack loop` exits with code `2`, and a landing fails with code `4`.

On first use, `/.c-stack/` is appended to the repository's local
`.git/info/exclude` (unless already ignored), so target repositories need no
tracked changes. `--until-cmd` also runs inside the worktree; a relative
`--log-dir` stays relative to where you started. `--dry-run` shows the planned
worktree without creating it. Beads shares the main checkout's database with
worktrees automatically. Worktrees are kept until the branch lands (below);
to clean up by hand, merge the branch, then run
`git worktree remove .c-stack/worktrees/<name>` and
`git branch -d c-stack/<name>`. See
[ADR-0004](docs/adr/0004-c-stack-loop-worktrees.md).

### Landing a loop branch

`--land` (alias `--merge`) merges the worktree branch into the target branch
after the loop finishes, pushes it, and removes the worktree and branch. It
implies `--worktree`, so parallel loops on different epics land one after
another:

```sh
c-stack loop beads-epic -v epic=Lunagrove-9bn --max-iterations 4 --land

# Land (or retry landing) a branch by hand
c-stack land beads-epic -v epic=Lunagrove-9bn   # same name derivation as loop
c-stack land beads-epic-lunagrove-9bn --dry-run
```

Landing only starts when the loop ends with exit code `0`. It then:

1. Waits for any other landing in the repository (a lock in the Git directory).
2. Fetches the target branch (`origin`'s HEAD branch, else `main`) and creates
   one `--no-ff` merge commit of `c-stack/<name>` on top of it, inside the
   worktree.
3. If the merge conflicts, runs an agent with
   [`prompts/land-resolve.md`](prompts/land-resolve.md) to resolve it.
4. Runs the repository's check command (below) in the worktree. If it fails,
   runs an agent with [`prompts/land-fix.md`](prompts/land-fix.md) to commit a
   fix, then checks again (`--fix-attempts`, default 2). A check that cannot
   start (exit 127, command not found) fails the landing without an agent.
5. Pushes to the remote without force, starting over from a fresh fetch if
   someone else pushed meanwhile.
6. Fast-forwards your local target branch. Your root checkout is updated in
   place when it is on that branch; no `git pull` is needed. If it has
   unpushed commits or local edits to the changed files, it is left alone with
   a warning.
7. Removes the worktree and deletes the branch.

If any step fails, the worktree is put back on its branch, nothing is pushed,
and `c-stack` exits with code `4`; fix the problem and rerun `c-stack land`.
The agents use the same harness options as the loop (`--harness`, `--model`,
`--auto`, passthrough after `--`).

The check command is chosen per repository, from the merged tree. The first
match wins:

1. `--check CMD`, or `--no-check` to land without a check.
2. `check_cmd` in a `.c-stack.toml` committed at the repository root. An empty
   string disables the check for that repository:

   ```toml
   [land]
   check_cmd = "just test test-release"
   ```

3. `just test`, when the repository root has a justfile with a `test` recipe.
   Only the worktree's own justfile counts, not one in a parent directory.
4. No check: c-stack lands anyway and prints a warning.

`c-stack init` writes `check_cmd` from `--check`, else `"just test"` when the
root justfile has a `test` recipe, else leaves it commented out (see
[Repository settings](#repository-settings-c-stacktoml)).

Set the remaining defaults per user in `config.toml`; flags override them per
run:

```toml
[land]
remote = "origin"
# branch = "main"         # default: the remote's HEAD branch, else main
push = true               # --no-push merges into the local branch only
cleanup = true            # --no-cleanup keeps the worktree and branch
fix_attempts = 2
```

`--check CMD` and `--no-check`, `--into BRANCH`, `--remote NAME`,
`--push/--no-push`, `--cleanup/--no-cleanup`, and `--fix-attempts N` work on
both `loop --land` and `land`. See
[ADR-0007](docs/adr/0007-landing-loop-worktree-branches.md).

#### Landing examples

Work through an epic and land it when it is done. Run this from the
repository's root checkout:

```sh
c-stack loop beads-epic -v epic=Lunagrove-9bn --max-iterations 4 --land
```

A successful run ends with output like this (paths and hashes shortened):

```text
[c-stack loop] stop token 'EPIC_DONE' matched on iteration 3; done.
[c-stack land] merging c-stack/beads-epic-lunagrove-9bn into main (3f2a9c1b7d40)
[c-stack land] running check: just test (from justfile test recipe)
...
[c-stack land] pushed 8be41d0c95a2 to origin/main
[c-stack land] fast-forwarded main in /home/me/workspace/lunagrove
[c-stack land] removed worktree /home/me/workspace/lunagrove/.c-stack/worktrees/beads-epic-lunagrove-9bn
[c-stack land] deleted branch c-stack/beads-epic-lunagrove-9bn
[c-stack land] landed c-stack/beads-epic-lunagrove-9bn into main
```

Run several epics in parallel, one terminal each. Each loop works in its own
worktree. When two finish at the same time, the second waits for the first to
land, then merges on top of it and runs the check against both epics:

```sh
# terminal 1
c-stack loop beads-epic -v epic=Lunagrove-9bn --max-iterations 4 --land
# terminal 2
c-stack loop beads-epic -v epic=Lunagrove-c2u --max-iterations 4 --land
```

Preview what would happen, including the target branch and which check
command would run and why, without changing anything:

```sh
c-stack loop beads-epic -v epic=Lunagrove-9bn --land --dry-run
c-stack land beads-epic -v epic=Lunagrove-9bn --dry-run
```

Choose the check for one run, or skip it:

```sh
c-stack loop beads-epic -v epic=Lunagrove-9bn --land --check "just test test-release"
c-stack loop beads-epic -v epic=Lunagrove-9bn --land --no-check
```

Configure the check once for a repository that does not use `just test`, by
committing a `.c-stack.toml` at its root (`c-stack init --check CMD` writes
it):

```toml
# Python project
[land]
check_cmd = "uv run pytest"
```

```toml
# Makefile project
[land]
check_cmd = "make lint test"
```

Land into another branch, land only locally without pushing, or keep the
worktree and branch afterwards for inspection:

```sh
c-stack loop beads-epic -v epic=Lunagrove-9bn --land --into develop
c-stack loop beads-epic -v epic=Lunagrove-9bn --land --no-push
c-stack loop beads-epic -v epic=Lunagrove-9bn --land --no-cleanup
```

Use a different harness or model for the conflict and fix agents when landing
by hand. The same options apply to `loop --land`, where they are shared with
the loop:

```sh
c-stack land beads-epic -v epic=Lunagrove-9bn --harness claude --model opus
c-stack land beads-epic-lunagrove-9bn --fix-attempts 0   # never start a fix agent
```

What to do after the loop exits:

| Exit code | Meaning | Next step |
| --- | --- | --- |
| `0` | Landed (or the branch was already in the target) | Nothing; `main` is pushed and up to date locally |
| `3` | The loop reached `--max-iterations` before `EPIC_DONE`; nothing was landed | Rerun the same `loop` command to continue in the same worktree, or land the partial work with `c-stack land` |
| `4` | Landing failed; the branch, the remote, and your `main` are unchanged | Read the `[c-stack land]` lines, fix the cause, then rerun `c-stack land` |

For example, if `just test` still failed after both fix attempts, fix it in the
worktree and land again:

```sh
cd .c-stack/worktrees/beads-epic-lunagrove-9bn
just test                # reproduce and fix the failure, then commit it
cd -
c-stack land beads-epic -v epic=Lunagrove-9bn
```

`c-stack land` accepts the worktree name (`beads-epic-lunagrove-9bn`), the
branch name (`c-stack/beads-epic-lunagrove-9bn`), or the template name with the
same `-v` variables as the loop. It works for any loop branch, including ones
created with `--worktree` but without `--land`.

If a landing warns that local `main` was left unchanged, the remote already has
the epic. Your root checkout had unpushed commits on `main`, or uncommitted
edits to files the epic changed. Commit or stash your work, then run
`git pull` to catch up.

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
worktree error), `3` (reached `--max-iterations`), `4` (landing failed), and
`130` (interrupted).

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
