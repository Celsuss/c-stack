"""Tests for c_stack.prompts."""

from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from c_stack import repo_root
from c_stack.prompts import (
    PromptError,
    extract_variables,
    list_templates,
    load_template,
    parse_prompt_document,
    parse_var_assignments,
    render_variables,
)


class PromptsTests(unittest.TestCase):
    def test_parse_frontmatter_and_body(self) -> None:
        fields, body = parse_prompt_document(
            "---\n"
            "description: Test prompt\n"
            'stop_token: "DONE_NOW"\n'
            "max_iterations: 7\n"
            "---\n"
            "\n"
            "Work on {{epic}} with {literal_braces}.\n"
        )
        self.assertEqual(fields["description"], "Test prompt")
        self.assertEqual(fields["stop_token"], "DONE_NOW")
        self.assertEqual(fields["max_iterations"], "7")
        self.assertEqual(body, "Work on {{epic}} with {literal_braces}.\n")

    def test_render_variables_single_pass_and_preserves_braces(self) -> None:
        body = "Epic {{epic}}, JSON {\"a\": 1}, shell $HOME, again {{ epic }}."
        self.assertEqual(extract_variables(body), ("epic",))
        rendered = render_variables(body, {"epic": "{{not_expanded}}"})
        self.assertEqual(
            rendered,
            'Epic {{not_expanded}}, JSON {"a": 1}, shell $HOME, again {{not_expanded}}.',
        )

    def test_render_variables_errors_on_missing_or_extra(self) -> None:
        with self.assertRaises(PromptError):
            render_variables("Hello {{name}}", {})
        with self.assertRaises(PromptError):
            render_variables("Hello {{name}}", {"name": "x", "extra": "y"})

    def test_parse_var_assignments(self) -> None:
        self.assertEqual(
            parse_var_assignments(["epic=Skycarve-82m", "note=a=b=c"]),
            {"epic": "Skycarve-82m", "note": "a=b=c"},
        )
        with self.assertRaises(PromptError):
            parse_var_assignments(["missing-equals"])
        with self.assertRaises(PromptError):
            parse_var_assignments(["123bad=val"])

    def test_list_and_load_templates_skips_scaffolds(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "_scaffold.md").write_text("ignored\n", encoding="utf-8")
            (root / "sample.md").write_text(
                "---\ndescription: Sample\nstop_token: 0\n---\nTask {{id}}\n",
                encoding="utf-8",
            )
            templates = list_templates(root)
            self.assertEqual([t.name for t in templates], ["sample"])
            tmpl = load_template("sample", root)
            self.assertEqual(tmpl.stop_token, "0")
            self.assertEqual(tmpl.variables, ("id",))

            with self.assertRaises(PromptError):
                load_template("_scaffold", root)
            with self.assertRaises(PromptError):
                load_template("../escape", root)

    def test_repo_beads_epic_template_loads_and_renders(self) -> None:
        tmpl = load_template("beads-epic", repo_root() / "prompts")
        self.assertEqual(tmpl.stop_token, "EPIC_DONE")
        self.assertEqual(tmpl.variables, ("epic",))
        rendered = render_variables(tmpl.body, {"epic": "Skycarve-82m"})
        self.assertIn("Skycarve-82m", rendered)
        self.assertIn("EPIC_DONE", rendered)


if __name__ == "__main__":
    unittest.main()
