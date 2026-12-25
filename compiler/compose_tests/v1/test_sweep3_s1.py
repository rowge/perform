"""S1 reader regressions."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
SCRATCH = ROOT.parent / "scratch"
sys.path.insert(0, str(ROOT / "reader"))
import check  # noqa: E402
import read  # noqa: E402


class Sweep3S1(unittest.TestCase):
    def setUp(self):
        SCRATCH.mkdir(exist_ok=True)
        temp = tempfile.TemporaryDirectory(prefix="sweep3-s1-", dir=SCRATCH)
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)

    def source(self, table, cell="row", second=False):
        return ("name a value\n  row\n  \"x\"\n"
                "write a table\n  whole\n"
                f'  "{table}"\n  columns\n  "a"\n  row\n  {cell}\n'
                + ("  row\n  \"y\"\n" if second else ""))

    def test_stored_row_is_cell_and_separator_still_works(self):
        if not shutil.which("clang"):
            self.skipTest("clang required")
        for cell in ('"x"', "row"):
            with self.subTest(cell=cell):
                table = self.work / ("stored.csv" if cell == "row" else "literal.csv")
                listing = self.work / ("stored.perform" if cell == "row" else "literal.perform")
                listing.write_text(self.source(table, cell, second=cell == "row"))
                built = subprocess.run([sys.executable, str(ROOT / "compiler/compile.py"), str(listing)],
                                       cwd=self.work, capture_output=True, timeout=20)
                self.assertEqual(built.returncode, 0, built.stderr)
                run = subprocess.run([str(listing.with_suffix(""))], cwd=self.work,
                                     capture_output=True, timeout=5)
                self.assertEqual(run.returncode, 0, run.stderr)
                self.assertEqual(table.read_bytes(), b"a\nx\ny\n" if cell == "row" else b"a\nx\n")

    def test_whole_form_is_classified(self):
        source = self.source(self.work / "classified.csv", '"x"')
        self.assertIn(35, check.classify_source_text(source)["op_ids"])

    def test_source_lines_are_linear_and_cr_errors_keep_line(self):
        script = ("import sys; sys.path.insert(0, sys.argv[1]); import read; "
                  "data = (b'abcdefghijk\\n' * 240000); "
                  "print(len(read.decode_source_bytes(data)))")
        result = subprocess.run([sys.executable, "-c", script, str(ROOT / "reader")],
                                capture_output=True, timeout=4)
        self.assertEqual((result.returncode, result.stdout), (0, b"240000\n"), result.stderr)
        self.assertEqual(read.decode_source_bytes(b"a\nb\r\nc"), [(1, "a"), (2, "b"), (3, "c")])
        for data, line in ((b"a\rb\n", 1), (b"a\n\rb", 2), (b"a\r", 1)):
            with self.subTest(data=data):
                with self.assertRaises(read.ReadError) as raised:
                    read.decode_source_bytes(data)
                self.assertIn(f"line {line}: stray carriage return", str(raised.exception))

    def test_directory_input_does_not_leak_descriptors(self):
        listing = self.work / "valid.perform"
        listing.write_text('hand back a result\n  "ok"\n')
        self.assertEqual(len(read.read_listing_bundle(listing)["nodes"]), 1)
        before = len(os.listdir("/proc/self/fd"))
        for _ in range(64):
            with self.assertRaises(OSError):
                read.read_listing_bundle(self.work)
        self.assertEqual(len(os.listdir("/proc/self/fd")), before)
        self.assertEqual(len(read.read_listing_bundle(listing)["nodes"]), 1)


if __name__ == "__main__":
    unittest.main()
