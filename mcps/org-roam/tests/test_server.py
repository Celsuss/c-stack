import json
from datetime import timedelta
import os
from pathlib import Path
import sys
import tempfile
import unittest

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from server import MAX_BYTES, NoteStore


class NotesFixture:
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "notes"
        self.root.mkdir()
        (self.root / "nested").mkdir()
        (self.root / "alpha.org").write_text(
            ":PROPERTIES:\n:ID: alpha-id\n:END:\n#+title: Alpha café\n"
            "#+filetags: :work:ideas:\n* Heading\nA literal [bracket].\n"
            "[[id:beta-id][Beta]]\n#+include: ../outside.org\n",
            encoding="utf-8",
        )
        (self.root / "nested/beta.org").write_text(
            ":PROPERTIES:\n:ID: beta-id\n:END:\n#+TITLE: Beta\n* Child\n"
            ":PROPERTIES:\n:ID: heading-id\n:END:\nBeta body\n", encoding="utf-8",
        )
        self.outside = Path(self.tmp.name) / "outside.org"
        self.outside.write_text("OUTSIDE SECRET", encoding="utf-8")


class StoreTests(NotesFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.store = NoteStore(str(self.root))
        self.addCleanup(self.store.close)

    def test_metadata_and_inert_links(self):
        text = self.store.read("alpha.org")
        meta = self.store.metadata("alpha.org", text)
        self.assertEqual(meta["id"], "alpha-id")
        self.assertEqual(meta["title"], "Alpha café")
        self.assertEqual(meta["tags"], ["work", "ideas"])
        self.assertIn("#+include: ../outside.org", text)
        self.assertNotIn("OUTSIDE SECRET", text)

    def test_rejects_traversal_absolute_hidden_and_non_org(self):
        for path in ("../outside.org", str(self.outside), "nested/../../outside.org",
                     "", ".hidden.org", ".git/note.org", "note.txt", "bad\0.org"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.store.read(path)

    def test_rejects_symlink_files_and_directories(self):
        (self.root / "link.org").symlink_to(self.outside)
        (self.root / "linked-dir").symlink_to(self.outside.parent, target_is_directory=True)
        (self.root / "internal.org").symlink_to(self.root / "alpha.org")
        for path in ("link.org", "linked-dir/outside.org", "internal.org"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.store.read(path)
        self.assertEqual(self.store.paths(), ["alpha.org", "nested/beta.org"])

    def test_directory_replaced_by_symlink_cannot_escape(self):
        (self.root / "nested").rename(self.root / "old-nested")
        (self.root / "nested").symlink_to(self.outside.parent, target_is_directory=True)
        with self.assertRaises(ValueError):
            self.store.read("nested/outside.org")

    def test_open_root_stays_anchored_when_path_replaced(self):
        moved = self.root.with_name("moved")
        self.root.rename(moved)
        self.root.symlink_to(self.outside.parent, target_is_directory=True)
        self.assertIn("Alpha", self.store.read("alpha.org"))
        with self.assertRaises(ValueError):
            self.store.read("outside.org")

    def test_rejects_fifo_and_hardlink(self):
        os.mkfifo(self.root / "pipe.org")
        os.link(self.outside, self.root / "hard.org")
        for path in ("pipe.org", "hard.org"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.store.read(path)
        self.assertEqual(self.store.paths(), ["alpha.org", "nested/beta.org"])

    def test_invalid_utf8_and_large_notes_are_skipped(self):
        (self.root / "invalid.org").write_bytes(b"\xff")
        with (self.root / "large.org").open("wb") as stream:
            stream.truncate(MAX_BYTES + 1)
        notes, skipped = self.store.notes()
        self.assertEqual(len(notes), 2)
        self.assertEqual(skipped, 2)

    def test_no_note_content_or_mtime_changes(self):
        before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.root.rglob("*.org")}
        self.store.notes()
        self.assertEqual(before, {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in before})


class ProtocolTests(NotesFixture, unittest.IsolatedAsyncioTestCase):
    async def test_stdio_tools_and_read_only_boundary(self):
        params = StdioServerParameters(
            command=sys.executable,
            args=[str(Path(__file__).resolve().parents[1] / "server.py"), "--root", str(self.root)],
        )
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write, read_timeout_seconds=timedelta(seconds=15)) as session:
                await session.initialize()
                tools = (await session.list_tools()).tools
                self.assertEqual({t.name for t in tools}, {"list_notes", "search_notes", "read_note"})
                self.assertTrue(all(t.annotations.readOnlyHint for t in tools))

                async def call(name, args):
                    result = await session.call_tool(name, args)
                    self.assertFalse(result.isError, result.content)
                    return json.loads(result.content[0].text)

                page = await call("list_notes", {"limit": 1})
                self.assertEqual(page["total"], 2)
                self.assertEqual(page["next_offset"], 1)
                page = await call("list_notes", {"offset": 1})
                self.assertEqual(page["notes"][0]["path"], "nested/beta.org")
                self.assertIsNone(page["next_offset"])
                match = await call("search_notes", {"query": "CAFÉ"})
                self.assertEqual(match["matches"][0]["path"], "alpha.org")
                literal = await call("search_notes", {"query": "[bracket]"})
                self.assertEqual(literal["total"], 1)
                backlinks = await call("search_notes", {"query": "id:beta-id"})
                self.assertEqual(backlinks["matches"][0]["path"], "alpha.org")
                note = await call("read_note", {"note_id": "beta-id", "max_lines": 3})
                self.assertEqual(note["next_line"], 4)
                rest = await call("read_note", {"path": "nested/beta.org", "start_line": 4})
                self.assertIn("Beta body", rest["content"])
                self.assertIsNone(rest["next_line"])

                (self.root / "escape.org").symlink_to(self.outside)
                for args in ({"path": "../outside.org"}, {"path": str(self.outside)},
                             {"path": "escape.org"}, {"note_id": "heading-id"},
                             {"path": "alpha.org", "note_id": "alpha-id"}, {},
                             {"path": "alpha.org", "start_line": 0},
                             {"path": "alpha.org", "max_lines": 401}):
                    with self.subTest(args=args):
                        self.assertTrue((await session.call_tool("read_note", args)).isError)
                for args in ({"limit": 101}, {"offset": -1}):
                    self.assertTrue((await session.call_tool("list_notes", args)).isError)
                self.assertTrue((await session.call_tool("search_notes", {"query": " "})).isError)
                self.assertTrue((await session.call_tool("write_note", {"path": "new.org"})).isError)
                self.assertFalse((self.root / "new.org").exists())
                # Changes saved by Emacs are visible without restarting the server.
                (self.root / "new.org").write_text("#+title: Newly saved\n", encoding="utf-8")
                self.assertEqual((await call("search_notes", {"query": "Newly saved"}))["total"], 1)


if __name__ == "__main__":
    unittest.main()
