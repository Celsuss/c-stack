"""Manage repository-owned stdio MCP registrations without replacing harness configs."""

import argparse
from collections.abc import Mapping
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile

import tomlkit

import json_config

HARNESSES = ("claude", "codex", "opencode", "antigravity")
MISSING = object()


def registry(repo):
    entries = json.loads((repo / "mcps/servers.json").read_text())
    result = {}
    for name, entry in entries.items():
        project = (repo / "mcps" / entry["project"]).resolve()
        script = (project / entry["script"]).resolve()
        if not project.is_relative_to(repo / "mcps") or not script.is_relative_to(project):
            raise ValueError("MCP registry paths must stay inside mcps/.")
        if not script.is_file():
            raise ValueError(f"Missing MCP script for {name}.")
        result[name] = (project, script)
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


def desired(harness, project, script):
    command = str(project / ".venv/bin/python")
    args = [str(script)]
    if harness == "opencode":
        return {"type": "local", "command": [command, *args]}
    entry = {"command": command, "args": args}
    if harness == "claude":
        entry["type"] = "stdio"
    return entry


def owned(entry, expected, harness):
    if not isinstance(entry, Mapping):
        return False
    if harness == "opencode":
        command = entry.get("command")
        return isinstance(command, list) and command[:2] == expected["command"][:2]
    args = entry.get("args")
    return (entry.get("command") == expected["command"] and isinstance(args, list)
            and args[:1] == expected["args"][:1])


def classify(entry, expected, harness, available):
    if entry is MISSING:
        return "missing"
    if not owned(entry, expected, harness):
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
        for name, (project, script) in entries.items():
            expected = desired(harness, project, script)
            entry = servers.get(name, MISSING)
            available = os.access(project / ".venv/bin/python", os.X_OK)
            state = classify(entry, expected, harness, available)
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
                if owned(entry, expected, harness):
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
            for project, _ in registry(repo).values():
                subprocess.run(["uv", "sync", "--locked", "--project", str(project)],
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
