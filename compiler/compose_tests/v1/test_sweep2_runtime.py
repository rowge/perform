"""Regressions for retry reporting and linewise pattern matching."""
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
SCRATCH = Path(os.environ.get("PERFORM_SCRATCH", ROOT.parent / "scratch"))


class Sweep2Runtime(unittest.TestCase):
    def setUp(self):
        SCRATCH.mkdir(parents=True, exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(prefix="sweep2-", dir=SCRATCH)
        self.addCleanup(self.tmp.cleanup)
        self.work = Path(self.tmp.name)

    def run_listing(self, listing, input_bytes=b"", timeout=8):
        path = self.work / "case.perform"
        path.write_text(listing)
        compiled = subprocess.run(
            ["python3", str(ROOT / "compiler" / "compile.py"), str(path)],
            cwd=self.work, capture_output=True, timeout=30,
        )
        self.assertEqual(compiled.returncode, 0, compiled.stderr.decode(errors="replace"))
        start = time.monotonic()
        result = subprocess.run(
            [str(path.with_suffix(""))], input=input_bytes, cwd=self.work,
            capture_output=True, timeout=timeout,
        )
        return result, time.monotonic() - start

    def test_quiet_retry_block_reports_unhandled_command(self):
        command = '    run a command\n      "sh"\n      "-c"\n      "exit 7"\n'
        block = '  do several in order and stop at the first failure\n' + command
        quiet, _ = self.run_listing('retry a step\n  1\n  quiet failure\n' + block)
        self.assertEqual((quiet.returncode, quiet.stdout, quiet.stderr),
                         (1, b"", b"run a command finished with status 7 sh\n"))
        ordinary, _ = self.run_listing('retry a step\n  1\n' + block)
        self.assertEqual((ordinary.returncode, ordinary.stderr),
                         (1, b"run a command finished with status 7 sh\n"))

    def test_each_line_matches_after_nul(self):
        listing = ('read a file as input\n  standard input\n'
                   'match a pattern\n  search\n  "b"\n  input\n  each line\n')
        result, _ = self.run_listing(listing, b"a\0b\n")
        self.assertEqual((result.returncode, result.stdout, result.stderr),
                         (0, b"a\0b\n", b""))
        plain, _ = self.run_listing('read a file as input\n  standard input\n'
                                    'match a pattern\n  search\n  "b"\n  input\n', b"a\0b\n")
        self.assertEqual((plain.returncode, plain.stdout, plain.stderr),
                         (0, b"b\n", b""))

    def test_each_line_regex_is_bounded(self):
        listing = ('read a file as input\n  standard input\n'
                   'match a pattern\n  search\n  "(a+)+b"\n  input\n  each line\n')
        result, elapsed = self.run_listing(listing, b"a" * 40000 + b"\n", timeout=6)
        self.assertEqual((result.returncode, result.stdout, result.stderr),
                         (1, b"", b"match a pattern could not use the pattern (a+)+b\n"))
        self.assertLess(elapsed, 3)
        control, _ = self.run_listing(listing, b"ab\n")
        self.assertEqual((control.returncode, control.stdout, control.stderr),
                         (0, b"ab\n", b""))


if __name__ == "__main__":
    unittest.main()
