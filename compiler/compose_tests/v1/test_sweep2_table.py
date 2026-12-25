"""Regression for an empty one-column record in minimal table output."""

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
COMPILER = ROOT / "compiler" / "compile.py"
SCRATCH = ROOT.parent / "scratch"


class Sweep2Table(unittest.TestCase):
    def test_minimal_one_column_empty_row_round_trips(self):
        if not shutil.which("clang"):
            self.skipTest("clang required")
        SCRATCH.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="sweep2-table-", dir=SCRATCH) as temp:
            work = Path(temp)

            def run(name, source):
                listing = work / f"{name}.perform"
                listing.write_text(source, encoding="utf-8")
                built = subprocess.run(
                    [sys.executable, str(COMPILER), str(listing)], cwd=work,
                    capture_output=True, timeout=20,
                )
                self.assertEqual(built.returncode, 0, built.stderr)
                return subprocess.run(
                    [str(work / name)], cwd=work, capture_output=True, timeout=10,
                )

            cases = (
                ("minimal_one", "  minimal quotes\n", '  "x"\n', '  ""\n', b'x\n""\n'),
                ("default_one", "", '  "x"\n', '  ""\n', b'x\n""\n'),
                ("minimal_two", "  minimal quotes\n", '  "x"\n  "y"\n',
                 '  ""\n  ""\n', b'x,y\n,\n'),
            )
            for name, mode, headers, cells, expected in cases:
                with self.subTest(name=name):
                    table = work / f"{name}.csv"
                    source = (
                        "write a table\n" + mode + "  whole\n"
                        + f'  "{table}"\n  columns\n' + headers
                        + "  row\n" + cells
                    )
                    written = run(name, source)
                    self.assertEqual(written.returncode, 0, written.stderr)
                    self.assertEqual(table.read_bytes(), expected)
                    read = run(f"read_{name}", f'read a table\n  "{table}"\n')
                    self.assertEqual(read.returncode, 0, read.stderr)
                    self.assertEqual(read.stdout, expected.split(b"\n", 1)[1])


if __name__ == "__main__":
    unittest.main()
