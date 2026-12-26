"""Search text preserves byte matching and scans long near matches linearly."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[3]
PROGRAM = '''read a file as needle
  "needle.bin"
read a file as doc
  "input.bin"
search text
  from doc
  needle
'''


class SearchTextLinear(unittest.TestCase):
    def setUp(self):
        if not (shutil.which("clang") or shutil.which("gcc")):
            self.skipTest("C compiler required")
        temp = tempfile.TemporaryDirectory(prefix="v11-p5-search-")
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        source = self.work / "search.perform"
        source.write_text(PROGRAM)
        build = subprocess.run([sys.executable, str(ROOT / "perform"), "build", str(source)],
                               cwd=self.work, capture_output=True, timeout=40)
        self.assertEqual(build.returncode, 0, build.stderr)
        self.binary = self.work / "search"

    def search(self, needle, data):
        (self.work / "needle.bin").write_bytes(needle)
        (self.work / "input.bin").write_bytes(data)
        start = time.monotonic()
        result = subprocess.run([str(self.binary)], cwd=self.work,
                                capture_output=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout, time.monotonic() - start

    def test_edges_and_positions(self):
        cases = (
            (b"", b"abc\n\nxyz\n", b"abc\n\nxyz\n"),
            (b"longer", b"short\n", b""),
            (b"abc", b"abc!\n", b"abc!\n"),
            (b"abc", b"!abc!\n", b"!abc!\n"),
            (b"abc", b"!abc\n", b"!abc\n"),
            (b"aaab", b"aaaaaaac\naaaaaaab\n", b"aaaaaaab\n"),
            (b"ababac", b"abababababac\n", b"abababababac\n"),
            (b"a\x00b", b"a\x00c\na\x00b\n", b"a\x00b\n"),
            (b"hit", b"miss\nhit\nmiss\nhit\n", b"hit\nhit\n"),
        )
        for needle, data, expected in cases:
            with self.subTest(needle=needle, data=data):
                output, _ = self.search(needle, data)
                self.assertEqual(output, expected)

    def test_near_match_scaling(self):
        for n, limit in ((40_000, 0.05), (80_000, 0.05), (200_000, 0.15)):
            with self.subTest(n=n):
                data = b"a" * (2 * n) + b"\n"
                control, control_time = self.search(b"z", data)
                output, elapsed = self.search(b"a" * (n - 1) + b"b", data)
                self.assertEqual(control, b"")
                self.assertEqual(output, b"")
                self.assertLess(elapsed, limit)
                self.assertLess(elapsed, control_time * 8 + 0.04)


if __name__ == "__main__":
    unittest.main()
