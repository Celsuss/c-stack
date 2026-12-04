"""Select every repository tool as a global mise default."""

import argparse
import json
import os
from pathlib import Path
import shlex
import subprocess
import tomllib


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parent.parent
    with (root / "mise.toml").open("rb") as config:
        tools = tomllib.load(config)["tools"]
    if not tools or any(not isinstance(version, str) for version in tools.values()):
        parser.error("mise.toml must declare tools with version strings")
    environment = {**os.environ, "MISE_AUTO_INSTALL": "0"}
    installed = json.loads(subprocess.check_output(
        ["mise", "ls", "--current", "--json"], cwd=root, env=environment,
    ))
    for tool, version in tools.items():
        if not any(
            record["version"] == version and record["installed"]
            for record in installed.get(tool, [])
        ):
            parser.error(f"{tool}@{version} is missing; install locked tools first")
    # mise 2026.11.14 cannot config-set a nonexistent global file.
    if not args.dry_run:
        config_dir = Path(os.environ.get(
            "MISE_CONFIG_DIR",
            str(Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config"))) / "mise"),
        ))
        global_config = Path(os.environ.get("MISE_GLOBAL_CONFIG_FILE", str(config_dir / "config.toml")))
        global_config.parent.mkdir(parents=True, exist_ok=True)
        if not global_config.exists():
            with global_config.open("x"):
                pass
    # config set only edits configuration; it cannot install software.
    for tool, version in tools.items():
        command = [
            "mise", "config", "set", "--global", "--type", "string",
            f"tools.{json.dumps(tool)}", version,
        ]
        if args.dry_run:
            print(shlex.join(command))
        else:
            subprocess.run(command, cwd=root, env=environment, check=True)


if __name__ == "__main__":
    main()
