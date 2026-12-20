"""Contract tests for the explicit, secret-conscious run-record writer."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "write_run_record.py"


def valid_record() -> dict[str, object]:
    return {
        "run_id": "run-001",
        "started_at": "2026-12-19T10:00:00Z",
        "task_summary": "Inspect the sample project and run its unit tests.",
        "skills_used": [{"name": "test-driven-development", "path": ".agents/skills/test-driven-development/SKILL.md"}],
        "files_changed": ["src/example.py", "tests/test_example.py"],
        "checks": [{"label": "unit-tests", "exit_code": 0, "summary": "12 tests passed"}],
        "self_review": {"status": "self_review", "findings": []},
        "limitations": ["No independent reviewer was used."],
    }


class WriteRunRecordCliTests(unittest.TestCase):
    def invoke(
        self,
        record: dict[str, object],
        directory: Path,
        *,
        extra_env: dict[str, str] | None = None,
    ) -> tuple[subprocess.CompletedProcess[str], Path]:
        input_path = directory / "input.json"
        output_dir = directory / "runs"
        input_path.write_text(json.dumps(record), encoding="utf-8")
        environment = os.environ.copy()
        if extra_env:
            environment.update(extra_env)
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--input", str(input_path), "--out", str(output_dir)],
            capture_output=True,
            text=True,
            check=False,
            env=environment,
        )
        self.assertNotIn("can't open file", result.stderr, "the writer CLI must exist")
        return result, output_dir

    def test_valid_record_writes_matching_json_and_markdown(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            result, output_dir = self.invoke(valid_record(), Path(temporary))
            self.assertEqual(result.returncode, 0, result.stderr)
            saved = json.loads((output_dir / "run-001.json").read_text(encoding="utf-8"))
            markdown = (output_dir / "run-001.md").read_text(encoding="utf-8")

        self.assertEqual(saved["run_id"], "run-001")
        self.assertEqual(saved["checks"][0]["exit_code"], 0)
        self.assertIn("Self-review", markdown)
        self.assertIn("12 tests passed", markdown)

    def test_missing_required_fields_write_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            result, output_dir = self.invoke({"run_id": "incomplete"}, Path(temporary))

            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(output_dir.exists())

    def test_failed_check_remains_failed_and_is_labeled_self_review(self) -> None:
        record = valid_record()
        record["checks"] = [{"label": "unit-tests", "exit_code": 1, "summary": "2 tests failed"}]
        with tempfile.TemporaryDirectory() as temporary:
            result, output_dir = self.invoke(record, Path(temporary))
            self.assertEqual(result.returncode, 0, result.stderr)
            saved = json.loads((output_dir / "run-001.json").read_text(encoding="utf-8"))
            markdown = (output_dir / "run-001.md").read_text(encoding="utf-8")

        self.assertEqual(saved["checks"][0]["exit_code"], 1)
        self.assertEqual(saved["self_review"]["status"], "self_review")
        self.assertIn("2 tests failed", markdown)
        self.assertNotIn("**independent review completed**", markdown.lower())
        self.assertIn("no independent reviewer was used", markdown.lower())

    def test_markdown_escapes_untrusted_html(self) -> None:
        record = valid_record()
        record["task_summary"] = "Review <script>alert('no')</script> safely"
        with tempfile.TemporaryDirectory() as temporary:
            result, output_dir = self.invoke(record, Path(temporary))
            self.assertEqual(result.returncode, 0, result.stderr)
            markdown = (output_dir / "run-001.md").read_text(encoding="utf-8")

        self.assertIn("&lt;script&gt;", markdown)
        self.assertNotIn("<script>", markdown)

    def test_nested_credential_fields_and_secret_shaped_values_are_rejected(self) -> None:
        records = []
        field_record = valid_record()
        field_record["self_review"] = {"status": "self_review", "findings": [], "api_key": "not-real"}
        records.append(field_record)
        value_record = valid_record()
        value_record["task_summary"] = "Found token ghp_abcdefghijklmnopqrstuvwxyz012345"
        records.append(value_record)

        for record in records:
            with self.subTest(record=record):
                with tempfile.TemporaryDirectory() as temporary:
                    result, output_dir = self.invoke(record, Path(temporary))
                    self.assertNotEqual(result.returncode, 0)
                    self.assertFalse(output_dir.exists())

    def test_existing_run_id_is_never_overwritten(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output_dir = root / "runs"
            output_dir.mkdir()
            existing = output_dir / "run-001.json"
            existing.write_text("keep this", encoding="utf-8")
            result, _ = self.invoke(valid_record(), root)

            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(existing.read_text(encoding="utf-8"), "keep this")
            self.assertFalse((output_dir / "run-001.md").exists())

    def test_repository_paths_cannot_escape_the_workspace(self) -> None:
        for unsafe_path in ("../outside.py", "src/../../outside.py", ".", "/etc/passwd", "src\\\\file.py"):
            with self.subTest(path=unsafe_path):
                record = valid_record()
                record["files_changed"] = [unsafe_path]
                with tempfile.TemporaryDirectory() as temporary:
                    result, output_dir = self.invoke(record, Path(temporary))
                    self.assertNotEqual(result.returncode, 0)
                    self.assertFalse(output_dir.exists())

    def test_writer_does_not_serialize_environment_secrets(self) -> None:
        fake_key = "arena_agt_test_only_secret_value_123456789"
        with tempfile.TemporaryDirectory() as temporary:
            result, output_dir = self.invoke(
                valid_record(), Path(temporary), extra_env={"ARENA_AGENT_KEY": fake_key}
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            serialized = "".join(path.read_text(encoding="utf-8") for path in output_dir.iterdir())

        self.assertNotIn(fake_key, serialized)


if __name__ == "__main__":
    unittest.main()
