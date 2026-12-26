"""Replace text handles long near matches and preserves byte semantics."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[3]
PROGRAM = '''read a file as old
  "old.txt"
read a file as input
  standard input
replace text
  from input
  old
  ---
  "x"
'''


class ReplaceTextLinear(unittest.TestCase):
    def setUp(self):
        if not (shutil.which("clang") or shutil.which("gcc")):
            self.skipTest("C compiler required")
        temp = tempfile.TemporaryDirectory(prefix="v11-p3-replace-")
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        source = self.work / "replace.perform"
        source.write_text(PROGRAM)
        proc = subprocess.run([sys.executable, str(ROOT / "perform"), "build", str(source)],
                              cwd=self.work, capture_output=True, timeout=40)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.binary = self.work / "replace"

    def replace(self, old, data):
        (self.work / "old.txt").write_bytes(old)
        start = time.monotonic()
        proc = subprocess.run([str(self.binary)], input=data, cwd=self.work,
                              capture_output=True, timeout=12)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc.stdout, time.monotonic() - start

    def test_near_match_scales_linearly(self):
        short, short_time = self.replace(b"a" * 25000 + b"b", b"a" * 250000)
        long, long_time = self.replace(b"a" * 100000 + b"b", b"a" * 1000000)
        self.assertEqual(short, b"a" * 250000)
        self.assertEqual(long, b"a" * 1000000)
        self.assertLess(long_time, short_time * 8 + 0.5)

    def test_nonoverlap_and_binary_bytes(self):
        result, _ = self.replace(b"a\x00a", b"a\x00aa\x00a")
        self.assertEqual(result, b"xx")
        result, _ = self.replace(b"aa", b"aaaaa")
        self.assertEqual(result, b"xxa")


if __name__ == "__main__":
    unittest.main()
