#!/usr/bin/env python3
"""Compiled Perform binaries carry the default Linux hardening."""
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
COMPILER = ROOT / "compiler" / "compile.py"

# A tiny listing; the runtime it links in is enough to pull in fortified calls.
TINY = 'read a file\n  "note.txt"\n'


class TestHardening(unittest.TestCase):
    def readelf(self, *args):
        r = subprocess.run(["readelf", "-W", *args], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def test_binary_is_hardened(self):
        if shutil.which("readelf") is None:
            self.skipTest("readelf is not installed")
        if shutil.which("clang") is None:
            self.skipTest("clang is not installed")
        with tempfile.TemporaryDirectory(prefix="perform-hardening-") as td:
            base = Path(td)
            (base / "note.txt").write_text("hello\n")
            listing = base / "tiny.perform"
            listing.write_text(TINY)
            comp = subprocess.run(
                [sys.executable, str(COMPILER), str(listing)],
                cwd=base, capture_output=True, text=True,
            )
            self.assertEqual(comp.returncode, 0, comp.stdout + comp.stderr)
            self.assertEqual(comp.stderr, "", "clang warned while building")
            binary = base / "tiny"
            run = subprocess.run([str(binary)], cwd=base, capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(run.stdout, "hello\n")

            header = self.readelf("-h", str(binary))
            self.assertRegex(header, r"Type:\s+DYN\b", "not a PIE (DYN)")

            segments = self.readelf("-l", str(binary))
            stack = [ln for ln in segments.splitlines() if "GNU_STACK" in ln]
            self.assertEqual(len(stack), 1, segments)
            flags = stack[0].split()[-2]
            self.assertEqual(flags, "RW", f"GNU_STACK flags {flags!r}, want RW")
            self.assertIn("GNU_RELRO", segments, "no GNU_RELRO segment")

            dynamic = self.readelf("-d", str(binary))
            self.assertRegex(dynamic, r"\bNOW\b", "RELRO is not full (no BIND_NOW/NOW)")

            dynsyms = self.readelf("--dyn-syms", str(binary))
            names = set(re.findall(r"\b(__\w+_chk(?:_fail)?)@", dynsyms))
            self.assertIn("__stack_chk_fail", names, "no stack protector")
            fortified = sorted(n for n in names if n != "__stack_chk_fail")
            self.assertTrue(fortified, "no fortified glibc __*_chk symbols")


if __name__ == "__main__":
    unittest.main()
