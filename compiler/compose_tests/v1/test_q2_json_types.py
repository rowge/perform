"""Typed JSON fields and file parse diagnostics."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(os.environ.get("PERFORM_Q2_ROOT", Path(__file__).resolve().parents[3]))
PERFORM = ROOT / "perform"


class TestQ2JSON(unittest.TestCase):
    def run_program(self, source, files=None):
        with tempfile.TemporaryDirectory(prefix="q2-json-") as directory:
            root = Path(directory)
            (root / "case.perform").write_text(source)
            for name, content in (files or {}).items():
                (root / name).write_text(content)
            return subprocess.run(
                ["python3", str(PERFORM), "run", "case.perform"],
                cwd=root, capture_output=True, text=True,
                env={**os.environ, "HOME": "/scratch/per125/lanes/Q2/scratch/home"},
            )

    def test_each_json_kind_and_mismatches(self):
        values = {
            "word": ('"ops"', "string", "ops"),
            "quoted_number": ('"7"', "string", "7"),
            "number": ("7", "number", "7"),
            "boolean": ("true", "boolean", "true"),
            "null": ("null", "null", "null"),
            "array": ("[]", "array", "[]"),
            "object": ("{}", "object", "{}"),
        }
        for name, (value, kind, displayed) in values.items():
            source = f'read JSON\n  "data.json"\nget one field\n  "{name}"\n  type {kind}\n'
            with self.subTest(name=name, kind=kind):
                result = self.run_program(source, {"data.json": '{"' + name + '":' + value + '}'})
                self.assertEqual((result.returncode, result.stdout, result.stderr), (0, displayed, ""))
            wrong = "number" if kind == "string" else "string"
            with self.subTest(name=name, wrong=wrong):
                result = self.run_program(source.replace("type " + kind, "type " + wrong),
                                          {"data.json": '{"' + name + '":' + value + '}'})
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout, "")
                self.assertIn(f"get one field key {name} expected {wrong}, got {kind}", result.stderr)

    def test_explicit_source_and_lines_repeat(self):
        source = ('read JSON as records\n  lines\n  "data.jsonl"\n'
                  'repeat\n  records\n'
                  '  get one field as id\n    from this item\n    "id"\n    type number\n'
                  '  get one field\n    from this item\n    "name"\n    type string\n'
                  '  hand back a result\n    id\n    last\n')
        result = self.run_program(source, {"data.jsonl": '{"id":1,"name":"Ada"}\n{"id":2,"name":"Lin"}\n'})
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "1\nAda\n2\nLin\n", ""))

    def test_parse_error_and_missing_file(self):
        bad = self.run_program('read JSON\n  lines\n  "data.jsonl"\n',
                               {"data.jsonl": '{"ok":1}\n{bad\n'})
        self.assertEqual((bad.returncode, bad.stdout, bad.stderr),
                         (1, "", "read JSON invalid JSON in data.jsonl at line 2\n"))
        single = self.run_program('read JSON\n  "data.json"\n', {"data.json": "{bad"})
        self.assertEqual((single.returncode, single.stdout, single.stderr),
                         (1, "", "read JSON invalid JSON in data.json\n"))
        missing = self.run_program('read JSON\n  "missing.json"\n')
        self.assertEqual((missing.returncode, missing.stdout, missing.stderr),
                         (1, "", "read JSON could not read missing.json\n"))

    def test_unqualified_field(self):
        result = self.run_program('read JSON\n  "data.json"\nget one field\n  "n"\n',
                                  {"data.json": '{"n":"7"}'})
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "7", ""))


if __name__ == "__main__":
    unittest.main()
