"""Contract tests for the chat-native skill inventory CLI."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "discover_skills.py"


class DiscoverSkillsCliTests(unittest.TestCase):
    def run_cli(self, *roots: Path) -> dict[str, object]:
        command = [sys.executable, str(SCRIPT), "--format", "json"]
        for root in roots:
            command.extend(("--root", str(root)))
        result = subprocess.run(command, capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_inventory_is_sorted_and_records_relative_paths(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "skills"
            (root / "zeta").mkdir(parents=True)
            (root / "alpha").mkdir()
            (root / "zeta" / "SKILL.md").write_text(
                "---\nname: zeta\ndescription: Z skill\n---\nBody is data.\n",
                encoding="utf-8",
            )
            (root / "alpha" / "SKILL.md").write_text(
                "---\nname: alpha\ndescription: A skill\n---\nBody is data.\n",
                encoding="utf-8",
            )

            result = self.run_cli(root)

        skills = result["skills"]
        self.assertEqual([item["name"] for item in skills], ["alpha", "zeta"])
        self.assertEqual([item["path"] for item in skills], ["alpha/SKILL.md", "zeta/SKILL.md"])
        self.assertEqual([item["root_index"] for item in skills], [0, 0])
        self.assertTrue(all(item["valid"] for item in skills))

    def test_missing_root_is_reported_without_failing(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            result = self.run_cli(Path(directory) / "missing")

        self.assertEqual(result["skills"], [])
        self.assertIn("missing_root", [item["code"] for item in result["diagnostics"]])

    def test_missing_and_malformed_frontmatter_remain_visible_with_diagnostics(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "missing-meta").mkdir()
            (root / "missing-meta" / "SKILL.md").write_text("Plain text", encoding="utf-8")
            (root / "unclosed").mkdir()
            (root / "unclosed" / "SKILL.md").write_text(
                "---\nname: unclosed\ndescription: no closing fence\n", encoding="utf-8"
            )

            result = self.run_cli(root)

        self.assertEqual(len(result["skills"]), 2)
        by_path = {item["path"]: item for item in result["skills"]}
        self.assertFalse(by_path["missing-meta/SKILL.md"]["valid"])
        self.assertIn("missing_frontmatter", by_path["missing-meta/SKILL.md"]["diagnostics"])
        self.assertFalse(by_path["unclosed/SKILL.md"]["valid"])
        self.assertIn("unclosed_frontmatter", by_path["unclosed/SKILL.md"]["diagnostics"])

    def test_duplicate_names_are_reported_without_dropping_entries(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for folder in ("copy-a", "copy-b"):
                (root / folder).mkdir()
                (root / folder / "SKILL.md").write_text(
                    "---\nname: same\ndescription: duplicate fixture\n---\n",
                    encoding="utf-8",
                )

            result = self.run_cli(root)

        self.assertEqual(len(result["skills"]), 2)
        self.assertIn("duplicate_name", [item["code"] for item in result["diagnostics"]])

    def test_directory_symlink_is_not_traversed(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            root = base / "skills"
            outside = base / "outside"
            (root / "real").mkdir(parents=True)
            outside.mkdir()
            (root / "real" / "SKILL.md").write_text(
                "---\nname: real\ndescription: real skill\n---\n", encoding="utf-8"
            )
            (outside / "SKILL.md").write_text(
                "---\nname: outside\ndescription: must not be traversed\n---\n",
                encoding="utf-8",
            )
            try:
                os.symlink(outside, root / "linked", target_is_directory=True)
            except (NotImplementedError, OSError):
                self.skipTest("directory symlinks are not available")

            result = self.run_cli(root)

        self.assertEqual([item["name"] for item in result["skills"]], ["real"])

    def test_symlinked_skill_file_is_not_read(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            root = base / "skills"
            outside = base / "outside-SKILL.md"
            (root / "linked").mkdir(parents=True)
            outside.write_text(
                "---\nname: outside\ndescription: must not be read\n---\n",
                encoding="utf-8",
            )
            try:
                os.symlink(outside, root / "linked" / "SKILL.md")
            except (NotImplementedError, OSError):
                self.skipTest("file symlinks are not available")

            result = self.run_cli(root)

        self.assertEqual(result["skills"], [])
        self.assertIn("symlink_skill_file", [item["code"] for item in result["diagnostics"]])

    def test_skill_content_is_read_as_data_never_executed(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "skills"
            skill = root / "text-only" / "SKILL.md"
            skill.parent.mkdir(parents=True)
            sentinel = Path(directory) / "executed"
            skill.write_text(
                f"---\nname: text-only\ndescription: data only\n---\n"
                f"Path({str(sentinel)!r}).write_text('bad')\n",
                encoding="utf-8",
            )

            result = self.run_cli(root)

            self.assertEqual(len(result["skills"]), 1)
            self.assertFalse(sentinel.exists())


if __name__ == "__main__":
    unittest.main()
