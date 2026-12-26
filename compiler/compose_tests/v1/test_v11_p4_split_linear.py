"""Split and join lines scans long near matches in linear time."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[3]
PROGRAM = '''read a file as data
  "input.bin"
read a file as delim
  "delimiter.bin"
split and join lines
  data
  ---
  delim
'''


class SplitAndJoinLinear(unittest.TestCase):
    def setUp(self):
        if not (shutil.which("clang") or shutil.which("gcc")):
            self.skipTest("C compiler required")
        temp = tempfile.TemporaryDirectory(prefix="v11-p4-split-")
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.binary = self.work / "split"

    def split(self, delimiter, data):
        source = self.work / "split.perform"
        source.write_text(PROGRAM)
        build = subprocess.run([sys.executable, str(ROOT / "perform"), "build", str(source)],
                               cwd=self.work, capture_output=True, timeout=40)
        self.assertEqual(build.returncode, 0, build.stderr)
        (self.work / "input.bin").write_bytes(data)
        (self.work / "delimiter.bin").write_bytes(delimiter)
        start = time.monotonic()
        result = subprocess.run([str(self.binary)], cwd=self.work,
                                capture_output=True, timeout=3)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout, time.monotonic() - start

    def test_long_near_match(self):
        data = b"a" * 8_000_000
        output, elapsed = self.split(b"a" * 65_536 + b"b", data)
        self.assertEqual(output, data + b"\n")
        self.assertLess(elapsed, 3.0)

    def test_delimiter_positions_and_prefixes(self):
        cases = (
            (b"aab", b"aaaabaab", b"aa\n\n\n"),
            (b"aba", b"ababa", b"\nba\n"),
            (b",", b"a,b,c", b"a\nb\nc\n"),
            (b"::", b"::middle::", b"\nmiddle\n\n"),
        )
        for delimiter, data, expected in cases:
            with self.subTest(delimiter=delimiter, data=data):
                output, _ = self.split(delimiter, data)
                self.assertEqual(output, expected)


if __name__ == "__main__":
    unittest.main()
