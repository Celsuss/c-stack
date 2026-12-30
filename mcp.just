mcp_repo := justfile_directory()
mcp_home := env("HOME")
mcp_targets := "claude codex opencode antigravity"
# The installed OpenCode is V1; select v2 after upgrading.
mcp_opencode_format := "v1"

# Install locked runtime dependencies for local stdio MCPs in mcps/servers.json.
mcp-setup:
    mise exec --locked -- uv run --locked --project "{{ mcp_repo }}/scripts/mcp" python "{{ mcp_repo }}/scripts/mcp/manage.py" setup --repo "{{ mcp_repo }}"

# Register all repository MCPs in each harness's user configuration.
mcp-install: mcp-setup
    mise exec --locked -- uv run --locked --project "{{ mcp_repo }}/scripts/mcp" python "{{ mcp_repo }}/scripts/mcp/manage.py" install --repo "{{ mcp_repo }}" --home "{{ mcp_home }}" --opencode-format {{ mcp_opencode_format }} --targets {{ mcp_targets }}

# Remove only registrations that still point to this repository's MCPs.
mcp-uninstall:
    mise exec --locked -- uv run --locked --project "{{ mcp_repo }}/scripts/mcp" python "{{ mcp_repo }}/scripts/mcp/manage.py" uninstall --repo "{{ mcp_repo }}" --home "{{ mcp_home }}" --opencode-format {{ mcp_opencode_format }} --targets {{ mcp_targets }}

# Show configured, missing, modified, or external registrations.
mcp-list:
    mise exec --locked -- uv run --locked --project "{{ mcp_repo }}/scripts/mcp" python "{{ mcp_repo }}/scripts/mcp/manage.py" list --repo "{{ mcp_repo }}" --home "{{ mcp_home }}" --opencode-format {{ mcp_opencode_format }} --targets {{ mcp_targets }}

# Fail if a repository MCP is missing, modified, or unavailable.
mcp-status:
    mise exec --locked -- uv run --locked --project "{{ mcp_repo }}/scripts/mcp" python "{{ mcp_repo }}/scripts/mcp/manage.py" status --repo "{{ mcp_repo }}" --home "{{ mcp_home }}" --opencode-format {{ mcp_opencode_format }} --targets {{ mcp_targets }}

# Validate configuration merging and ownership using temporary directories.
mcp-test:
    mise exec --locked -- uv run --locked --directory "{{ mcp_repo }}/scripts/mcp" python -m unittest discover -s tests -v

# Install only the locked org-roam MCP dependencies.
org-roam-setup:
    mise exec --locked -- uv sync --locked --project "{{ mcp_repo }}/mcps/org-roam"

# Launch the read-only org-roam stdio MCP.
org-roam:
    @mise exec --locked -- uv run --locked --project "{{ mcp_repo }}/mcps/org-roam" python "{{ mcp_repo }}/mcps/org-roam/server.py"

# Test against temporary notes, never the real second brain.
org-roam-test:
    mise exec --locked -- uv run --locked --directory "{{ mcp_repo }}/mcps/org-roam" python -m unittest discover -s tests -v

# Install only the locked Forgejo MCP dependencies.
forgejo-setup:
    mise exec --locked -- uv sync --locked --directory "{{ mcp_repo }}/mcps/forgejo"

# Run the Forgejo MCP server on stdio (requires FORGEJO_TOKEN).
forgejo:
    @mise exec --locked -- uv run --locked --directory "{{ mcp_repo }}/mcps/forgejo" forgejo-mcp

# Run the Forgejo MCP tests against a mocked Forgejo API.
forgejo-test:
    mise exec --locked -- uv run --locked --directory "{{ mcp_repo }}/mcps/forgejo" pytest -q

# Install only the locked ComfyUI MCP dependencies.
comfyui-setup:
    mise exec --locked -- uv sync --locked --directory "{{ mcp_repo }}/mcps/comfyui"

# Run the ComfyUI MCP server on stdio.
comfyui:
    @mise exec --locked -- uv run --locked --directory "{{ mcp_repo }}/mcps/comfyui" comfyui-mcp

# Run the ComfyUI MCP tests against a mocked ComfyUI/llama-swap API.
comfyui-test:
    mise exec --locked -- uv run --locked --directory "{{ mcp_repo }}/mcps/comfyui" pytest -q
