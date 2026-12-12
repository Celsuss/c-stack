mcp_dir := justfile_directory() / "mcp"

# Sync dependencies for every MCP server from its uv.lock.
mcp-sync:
    for dir in "{{ mcp_dir }}"/*/; do mise exec --locked -- uv sync --locked --directory "$dir"; done

# Run the test suite of every MCP server.
mcp-test:
    for dir in "{{ mcp_dir }}"/*/; do mise exec --locked -- uv run --locked --directory "$dir" pytest -q; done

# Run the Forgejo MCP server on stdio (requires FORGEJO_TOKEN).
mcp-forgejo:
    @mise exec --locked -- uv run --locked --directory "{{ mcp_dir }}/forgejo" forgejo-mcp
