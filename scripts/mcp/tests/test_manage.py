from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest

import json_config
from manage import HARNESSES, HttpServer, StdioServer, load, manage, registry, target


class ConfigTests(unittest.TestCase):
    def test_jsonc_edits_preserve_comments_and_unrelated_text(self):
        original = '''{
  // Keep the model and URL verbatim.
  "model": "abc", "url": "https://example.test/a//b/*x*/",
  "mcp": {"other": {"command": ["test",],},}, /* keep */
}'''
        value = {"type": "local", "command": ["/path with spaces/python", "server.py"]}
        edited = json_config.edit(original, ["mcp", "org-roam"], value)
        self.assertIn('// Keep the model and URL verbatim.', edited)
        self.assertIn('"model": "abc", "url": "https://example.test/a//b/*x*/",', edited)
        self.assertIn('/* keep */', edited)
        self.assertEqual(json_config.parse(edited)["mcp"]["org-roam"], value)
        removed = json_config.edit(edited, ["mcp", "org-roam"], None, remove=True)
        self.assertEqual(json_config.parse(removed), json_config.parse(original))

    def test_json_edit_member_positions(self):
        for original in ('{}', '{"a": 1}', '{"a": 1,}', '{"a":1,"b":2}',
                         '{"a":1,"b":2,}', '{/*before*/"a":1/*after*/,/*end*/}'):
            for name in ("a", "b", "new"):
                with self.subTest(original=original, name=name):
                    changed = json_config.edit(original, [name], {"test": "☕"})
                    self.assertEqual(json_config.parse(changed)[name], {"test": "☕"})
                    removed = json_config.edit(changed, [name], None, remove=True)
                    expected = json_config.parse(original)
                    expected.pop(name, None)
                    self.assertEqual(json_config.parse(removed), expected)

    def test_reject_duplicate_and_nonobject_json(self):
        for text in ('{"a":1,"a":2}', '[]', '{"mcp": {"a":1,"a":2}}'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                json_config.parse(text)


class ManagerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="mcp test ")
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name) / "repo"
        self.home = Path(self.tmp.name) / "home"
        self.project = self.repo / "mcps/org-roam"
        self.project.mkdir(parents=True)
        (self.project / "server.py").write_text("# fixture\n")
        (self.project / ".venv/bin").mkdir(parents=True)
        self.python = self.project / ".venv/bin/python"
        self.python.write_text("# fixture runtime\n")
        self.python.chmod(0o700)
        (self.repo / "mcps/servers.json").write_text(json.dumps({
            "org-roam": {"project": "org-roam", "script": "server.py"},
        }))

    def run_manage(self, action, targets=HARNESSES, version="v1"):
        with redirect_stdout(StringIO()):
            return manage(action, self.repo, self.home, targets, version)

    def write(self, harness, text, version="v1"):
        path, _ = target(self.home, harness, version)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def test_install_all_harness_formats_and_idempotence(self):
        self.assertEqual(self.run_manage("status"), 1)
        self.assertFalse(self.home.exists())
        self.assertEqual(self.run_manage("list"), 0)
        self.assertEqual(self.run_manage("install"), 0)
        self.assertEqual(self.run_manage("status"), 0)
        before = {}
        for harness in HARNESSES:
            path, keys = target(self.home, harness, "v1")
            text, data = load(path)
            before[path] = (text, path.stat().st_mtime_ns)
            for key in keys:
                data = data[key]
            entry = data["org-roam"]
            if harness == "opencode":
                self.assertEqual(entry["command"], [str(self.python), str(self.project / "server.py")])
                self.assertEqual(entry["type"], "local")
            else:
                self.assertEqual(entry["command"], str(self.python))
                self.assertEqual(entry["args"], [str(self.project / "server.py")])
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.run_manage("install"), 0)
        self.assertEqual(before, {path: (path.read_text(), path.stat().st_mtime_ns) for path in before})
        self.assertEqual(self.run_manage("uninstall"), 0)
        self.assertEqual(self.run_manage("status"), 1)
        self.assertEqual(self.run_manage("uninstall"), 0)

    def test_preserve_toml_settings_comments_and_other_servers(self):
        original = '# Keep comment\nmodel = "example" # model\n[mcp_servers.other]\ncommand = "test"\n'
        path = self.write("codex", original)
        path.chmod(0o640)
        self.run_manage("install", ["codex"])
        self.assertTrue(path.read_text().startswith(original))
        self.assertEqual(path.stat().st_mode & 0o777, 0o640)
        self.run_manage("uninstall", ["codex"])
        _, data = load(path)
        self.assertEqual(data["model"], "example")
        self.assertEqual(data["mcp_servers"], {"other": {"command": "test"}})
        self.assertIn('# Keep comment', path.read_text())

    def test_preserve_claude_project_config(self):
        path = self.write("claude", '{"projects":{"/tmp/project":{"mcpServers":{"org-roam":{"command":"custom"}}}}}')
        self.run_manage("install", ["claude"])
        data = json.loads(path.read_text())
        self.assertEqual(data["projects"]["/tmp/project"]["mcpServers"]["org-roam"], {"command": "custom"})

    def test_preserve_symlink_and_jsonc_comments(self):
        directory = self.home / ".config/opencode"
        directory.mkdir(parents=True)
        actual = self.home / "dotfiles/opencode.jsonc"
        actual.parent.mkdir()
        original = '{// Keep comment\n"model":"test", "mcp":{"other":{"type":"remote","url":"https://example.test"},},}'
        actual.write_text(original)
        link = directory / "opencode.jsonc"
        link.symlink_to(actual)
        self.run_manage("install", ["opencode"])
        self.assertTrue(link.is_symlink())
        self.assertIn('// Keep comment', actual.read_text())
        self.assertEqual(json_config.parse(actual.read_text())["model"], "test")
        self.run_manage("uninstall", ["opencode"])
        self.assertTrue(link.is_symlink())
        self.assertEqual(json_config.parse(actual.read_text()), json_config.parse(original))

    def test_external_collision_is_not_overwritten_or_removed(self):
        for value in ({"command": "external", "args": []}, None):
            path = self.write("claude", json.dumps({"mcpServers": {"org-roam": value}}))
            before = path.read_text()
            self.assertEqual(self.run_manage("install", ["claude"]), 1)
            self.assertEqual(path.read_text(), before)
            self.run_manage("uninstall", ["claude"])
            self.assertEqual(path.read_text(), before)

    def test_modified_registration_preserved_and_removable(self):
        self.run_manage("install", ["codex"])
        path, _ = target(self.home, "codex", "v1")
        path.write_text(path.read_text() + 'enabled = false\n')
        before = path.read_text()
        self.assertEqual(self.run_manage("status", ["codex"]), 1)
        self.assertEqual(self.run_manage("install", ["codex"]), 1)
        self.assertEqual(path.read_text(), before)
        self.run_manage("uninstall", ["codex"])
        self.assertNotIn("org-roam", load(path)[1].get("mcp_servers", {}))

    def test_invalid_config_prevents_all_config_writes(self):
        self.write("antigravity", '{"mcpServers": []}')
        with self.assertRaises(ValueError):
            self.run_manage("install")
        self.assertFalse((self.home / ".claude.json").exists())

    def test_unavailable_runtime(self):
        self.run_manage("install")
        self.python.unlink()
        self.assertEqual(self.run_manage("status"), 1)
        self.assertEqual(self.run_manage("uninstall"), 0)

    def test_opencode_v2(self):
        self.assertEqual(self.run_manage("install", ["opencode"], "v2"), 0)
        path, _ = target(self.home, "opencode", "v2")
        self.assertIn("org-roam", json.loads(path.read_text())["mcp"]["servers"])
        self.assertEqual(self.run_manage("status", ["opencode"], "v2"), 0)
        self.run_manage("uninstall", ["opencode"], "v2")

    def test_ambiguous_opencode_config_is_rejected(self):
        path = self.write("opencode", '{}')
        path.with_suffix(".jsonc").write_text('{}')
        with self.assertRaises(ValueError):
            self.run_manage("install")
        self.assertFalse((self.home / ".claude.json").exists())

    def test_remote_http_install_all_harnesses_and_preserve_auth(self):
        url = "https://modelibr.homelab.local/mcp"
        (self.repo / "mcps/servers.json").write_text(json.dumps({
            "org-roam": {"project": "org-roam", "script": "server.py"},
            "modelibr": {"transport": "http", "url": url, "oauth": False},
        }))
        parsed_registry = registry(self.repo)
        self.assertIsInstance(parsed_registry["org-roam"], StdioServer)
        self.assertEqual(parsed_registry["modelibr"], HttpServer(url=url, oauth=False))

        self.assertEqual(self.run_manage("status"), 1)
        self.assertEqual(self.run_manage("install"), 0)
        self.assertEqual(self.run_manage("status"), 0)

        for harness in HARNESSES:
            path, keys = target(self.home, harness, "v1")
            _, data = load(path)
            for key in keys:
                data = data[key]
            entry = data["modelibr"]
            if harness == "claude":
                self.assertEqual(entry, {"type": "http", "url": url})
            elif harness == "opencode":
                self.assertEqual(entry, {"type": "remote", "url": url, "oauth": False})
            else:
                self.assertEqual(entry, {"url": url})

        # Simulate user-added auth headers / token env var across harnesses.
        claude_path, _ = target(self.home, "claude", "v1")
        claude_data = json.loads(claude_path.read_text())
        claude_data["mcpServers"]["modelibr"]["headers"] = {"Authorization": "Bearer secret"}
        claude_path.write_text(json.dumps(claude_data, indent=2) + "\n")

        codex_path, _ = target(self.home, "codex", "v1")
        codex_path.write_text(
            codex_path.read_text()
            + 'bearer_token_env_var = "MODELIBR_MCP_TOKEN"\n'
            + '[mcp_servers.modelibr.http_headers]\n'
            + 'X-Modelibr-Mcp-Token = "secret"\n'
        )

        opencode_path, _ = target(self.home, "opencode", "v1")
        opencode_data = json.loads(opencode_path.read_text())
        opencode_data["mcp"]["modelibr"]["headers"] = {
            "Authorization": "Bearer {file:~/.config/modelibr/token}"
        }
        opencode_path.write_text(json.dumps(opencode_data, indent=2) + "\n")

        agy_path, _ = target(self.home, "antigravity", "v1")
        agy_data = json.loads(agy_path.read_text())
        agy_data["mcpServers"]["modelibr"]["headers"] = {"Authorization": "Bearer secret"}
        agy_path.write_text(json.dumps(agy_data, indent=2) + "\n")

        snapshots = {
            path: path.read_text()
            for path in (claude_path, codex_path, opencode_path, agy_path)
        }
        self.assertEqual(self.run_manage("status"), 0)
        self.assertEqual(self.run_manage("install"), 0)
        self.assertEqual(snapshots, {path: path.read_text() for path in snapshots})

        self.assertEqual(self.run_manage("uninstall"), 0)
        for harness in HARNESSES:
            path, keys = target(self.home, harness, "v1")
            _, data = load(path)
            for key in keys:
                data = data.get(key, {})
            self.assertNotIn("modelibr", data)

    def test_remote_http_opencode_v2(self):
        url = "https://modelibr.homelab.local/mcp"
        (self.repo / "mcps/servers.json").write_text(json.dumps({
            "modelibr": {"transport": "http", "url": url, "oauth": False},
        }))
        self.assertEqual(self.run_manage("install", ["opencode"], "v2"), 0)
        path, _ = target(self.home, "opencode", "v2")
        self.assertEqual(
            json.loads(path.read_text())["mcp"]["servers"]["modelibr"],
            {"type": "remote", "url": url, "oauth": False},
        )
        self.assertEqual(self.run_manage("status", ["opencode"], "v2"), 0)
        self.assertEqual(self.run_manage("uninstall", ["opencode"], "v2"), 0)
        self.assertNotIn("modelibr", json.loads(path.read_text())["mcp"]["servers"])

    def test_remote_http_external_and_modified_handling(self):
        url = "https://modelibr.homelab.local/mcp"
        (self.repo / "mcps/servers.json").write_text(json.dumps({
            "modelibr": {"transport": "http", "url": url, "oauth": False},
        }))
        # External collision: different URL or stdio command with same name.
        for external in (
            {"type": "http", "url": "https://other.homelab.local/mcp"},
            {"type": "stdio", "command": "/bin/echo", "args": [], "url": url},
        ):
            path = self.write("claude", json.dumps({"mcpServers": {"modelibr": external}}))
            before = path.read_text()
            self.assertEqual(self.run_manage("status", ["claude"]), 1)
            self.assertEqual(self.run_manage("install", ["claude"]), 1)
            self.assertEqual(path.read_text(), before)
            self.assertEqual(self.run_manage("uninstall", ["claude"]), 0)
            self.assertEqual(path.read_text(), before)

        # Modified owned registration: matching URL, wrong transport type.
        path = self.write(
            "claude",
            json.dumps({"mcpServers": {"modelibr": {"type": "sse", "url": url}}}),
        )
        before = path.read_text()
        self.assertEqual(self.run_manage("status", ["claude"]), 1)
        self.assertEqual(self.run_manage("install", ["claude"]), 1)
        self.assertEqual(path.read_text(), before)
        self.assertEqual(self.run_manage("uninstall", ["claude"]), 0)
        self.assertNotIn("modelibr", json.loads(path.read_text())["mcpServers"])

    def test_invalid_http_registry_entries_rejected(self):
        invalid_entries = [
            {"transport": "sse", "url": "https://modelibr.homelab.local/mcp/sse"},
            {"transport": "http"},
            {"transport": "http", "url": "ftp://modelibr.homelab.local/mcp"},
            {"transport": "http", "url": " https://modelibr.homelab.local/mcp "},
            {"transport": "http", "url": "https://modelibr.homelab.local/mcp", "oauth": "false"},
            {"transport": "http", "url": "https://modelibr.homelab.local/mcp", "project": "x"},
            {"project": "org-roam", "script": "server.py", "url": "https://example.test/mcp"},
        ]
        for entry in invalid_entries:
            with self.subTest(entry=entry):
                (self.repo / "mcps/servers.json").write_text(json.dumps({"bad": entry}))
                with self.assertRaises(ValueError):
                    registry(self.repo)


if __name__ == "__main__":
    unittest.main()
