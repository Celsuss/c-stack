"""Manage repository-declared MCP registrations without replacing harness configs."""

import argparse
from collections.abc import Mapping
from dataclasses import dataclass
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile
from urllib.parse import urlparse

import tomlkit

import json_config

HARNESSES = ("claude", "codex", "opencode", "antigravity")
MISSING = object()


@dataclass(frozen=True)
class StdioServer:
    project: Path
    script: Path


@dataclass(frozen=True)
class HttpServer:
    url: str
    oauth: bool | None = None


def registry(repo):
    entries = json.loads((repo / "mcps/servers.json").read_text())
    if not isinstance(entries, Mapping):
        raise ValueError("mcps/servers.json must contain a JSON object.")
    result = {}
    for name, entry in entries.items():
        if not isinstance(entry, Mapping):
            raise ValueError(f"Invalid MCP registry entry for {name}.")
        transport = entry.get("transport", "stdio")
        if transport == "http":
            if "project" in entry or "script" in entry:
                raise ValueError(f"HTTP MCP entry {name} cannot specify project or script.")
            url = entry.get("url")
            if not isinstance(url, str) or not url.strip() or url != url.strip():
                raise ValueError(f"HTTP MCP entry {name} requires a non-empty url without surrounding whitespace.")
            parsed = urlparse(url)
            if parsed.scheme not in ("http", "https") or not parsed.netloc:
                raise ValueError(f"HTTP MCP entry {name} must use an http(s) url.")
            oauth = entry.get("oauth")
            if oauth is not None and not isinstance(oauth, bool):
                raise ValueError(f"HTTP MCP entry {name} oauth setting must be a boolean.")
            result[name] = HttpServer(url=url, oauth=oauth)
        elif transport == "stdio":
            if "url" in entry or "oauth" in entry:
                raise ValueError(f"Stdio MCP entry {name} cannot specify url or oauth.")
            project_name = entry.get("project")
            script_name = entry.get("script")
            if not isinstance(project_name, str) or not isinstance(script_name, str):
                raise ValueError(f"Stdio MCP entry {name} requires string project and script paths.")
            project = (repo / "mcps" / project_name).resolve()
            script = (project / script_name).resolve()
            if not project.is_relative_to(repo / "mcps") or not script.is_relative_to(project):
                raise ValueError("MCP registry paths must stay inside mcps/.")
            if not script.is_file():
                raise ValueError(f"Missing MCP script for {name}.")
            result[name] = StdioServer(project=project, script=script)
        else:
            raise ValueError(f"Unsupported MCP transport for {name}: {transport}")
    return result


def target(home, harness, opencode_format):
    if harness == "claude":
        return home / ".claude.json", ["mcpServers"]
    if harness == "codex":
        return home / ".codex/config.toml", ["mcp_servers"]
    if harness == "antigravity":
        return home / ".gemini/config/mcp_config.json", ["mcpServers"]
    folder = home / ".config/opencode"
    candidates = [folder / "opencode.json", folder / "opencode.jsonc"]
    existing = [p for p in candidates if p.exists() or p.is_symlink()]
    if len(existing) > 1:
        raise ValueError("Both opencode.json and opencode.jsonc exist; consolidate them first.")
    return (existing[0] if existing else candidates[0]), (
        ["mcp"] if opencode_format == "v1" else ["mcp", "servers"]
    )


def desired(harness, server):
    if isinstance(server, HttpServer):
        if harness == "claude":
            return {"type": "http", "url": server.url}
        if harness == "opencode":
            entry = {"type": "remote", "url": server.url}
            if server.oauth is not None:
                entry["oauth"] = server.oauth
            return entry
        return {"url": server.url}
    command = str(server.project / ".venv/bin/python")
    args = [str(server.script)]
    if harness == "opencode":
        return {"type": "local", "command": [command, *args]}
    entry = {"command": command, "args": args}
    if harness == "claude":
        entry["type"] = "stdio"
    return entry


def owned(entry, expected, harness, server):
    if not isinstance(entry, Mapping):
        return False
    if isinstance(server, HttpServer):
        return "command" not in entry and entry.get("url") == expected["url"]
    if harness == "opencode":
        command = entry.get("command")
        return isinstance(command, list) and command[:2] == expected["command"][:2]
    args = entry.get("args")
    return (entry.get("command") == expected["command"] and isinstance(args, list)
            and args[:1] == expected["args"][:1])


def classify(entry, expected, harness, available, server):
    if entry is MISSING:
        return "missing"
    if not owned(entry, expected, harness, server):
        return "external"
    if (any(entry.get(key) != value for key, value in expected.items())
            or entry.get("enabled") is False or entry.get("disabled") is True):
        return "modified"
    return "ok" if available else "unavailable"


def load(path):
    if path.is_symlink() and not path.exists():
        raise ValueError(f"Broken config symlink: {path}")
    text = path.read_text(encoding="utf-8") if path.exists() else (
        "" if path.suffix == ".toml" else "{}\n"
    )
    data = tomlkit.parse(text).unwrap() if path.suffix == ".toml" else json_config.parse(text)
    return text, data


def table_at(data, keys):
    for key in keys:
        if not isinstance(data, Mapping):
            raise ValueError("MCP configuration containers must be objects/tables.")
        data = data.get(key, {})
    if not isinstance(data, Mapping):
        raise ValueError("MCP server container must be an object/table.")
    return data


def change(text, path, keys, value, remove=False):
    if path.suffix != ".toml":
        return json_config.edit(text, keys, value, remove=remove)
    data = tomlkit.parse(text)
    parent = data
    for key in keys[:-1]:
        if key not in parent:
            parent[key] = tomlkit.table()
        parent = parent[key]
    if remove:
        del parent[keys[-1]]
    else:
        parent[keys[-1]] = value
    return tomlkit.dumps(data)


def save(path, before, after):
    # Resolve symlinks before atomic replacement, preserving dotfile-manager links.
    destination = path.resolve()
    current, _ = load(path)
    if current != before:
        raise ValueError(f"Config changed during installation; retry: {path}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    mode = stat.S_IMODE(destination.stat().st_mode) if destination.exists() else 0o600
    fd, temporary = tempfile.mkstemp(prefix=".c-stack-mcp-", dir=destination.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(after)
            stream.flush()
            os.fchmod(stream.fileno(), mode)
        os.replace(temporary, destination)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def manage(action, repo, home, harnesses, opencode_format="v1"):
    entries = registry(repo)
    plans = []
    reports = []
    bad = False
    # Parse and validate every selected config before writing any of them.
    for harness in harnesses:
        path, keys = target(home, harness, opencode_format)
        before, data = load(path)
        servers = table_at(data, keys)
        after = before
        for name, server in entries.items():
            expected = desired(harness, server)
            entry = servers.get(name, MISSING)
            available = (
                True if isinstance(server, HttpServer)
                else os.access(server.project / ".venv/bin/python", os.X_OK)
            )
            state = classify(entry, expected, harness, available, server)
            label = f"{harness}/{name} ({path})"
            if action == "install":
                if state in ("external", "modified"):
                    reports.append(f"skipped   {label}: {state} registration")
                    bad = True
                elif not available:
                    raise ValueError(f"MCP runtime unavailable for {name}; run mcp-setup.")
                elif state == "ok":
                    reports.append(f"ok        {label}")
                else:
                    after = change(after, path, [*keys, name], expected)
                    reports.append(f"installed {label}")
            elif action == "uninstall":
                if owned(entry, expected, harness, server):
                    after = change(after, path, [*keys, name], None, remove=True)
                    reports.append(f"removed   {label}")
                else:
                    reports.append(f"{'absent' if entry is MISSING else 'skipped':9} {label}")
            else:
                reports.append(f"{state:9} {label}")
                bad |= state != "ok"
        if after != before:
            plans.append((path, before, after))
    for path, before, after in plans:
        save(path, before, after)
    for report in reports:
        print(report)
    return int(bad and action in ("install", "status"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("setup", "install", "uninstall", "list", "status"))
    parser.add_argument("--repo", required=True, type=Path)
    parser.add_argument("--home", type=Path, default=Path.home())
    parser.add_argument("--targets", nargs="+", choices=HARNESSES, default=list(HARNESSES))
    parser.add_argument("--opencode-format", choices=("v1", "v2"), default="v1")
    args = parser.parse_args()
    try:
        repo = args.repo.expanduser().resolve()
        if args.action == "setup":
            runtime_env = os.environ.copy()
            runtime_env.pop("VIRTUAL_ENV", None)
            for server in registry(repo).values():
                if isinstance(server, StdioServer):
                    subprocess.run(["uv", "sync", "--locked", "--project", str(server.project)],
                                   check=True, env=runtime_env)
            return 0
        return manage(args.action, repo, args.home.expanduser().absolute(),
                      args.targets, args.opencode_format)
    except (OSError, ValueError, tomlkit.exceptions.ParseError, subprocess.CalledProcessError) as exc:
        # Parser errors can contain config values; avoid printing potential secrets.
        if isinstance(exc, (json.JSONDecodeError, tomlkit.exceptions.ParseError)):
            parser.exit(1, "error: Invalid harness configuration; resolve it before retrying.\n")
        parser.exit(1, f"error: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
