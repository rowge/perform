#!/usr/bin/env python3
"""Regressions for fetch helper descriptors and whole-pattern final LF."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
SCRATCH = ROOT.parent / "scratch"


class Sweep2Processes(unittest.TestCase):
    def setUp(self):
        SCRATCH.mkdir(exist_ok=True)
        tmp = tempfile.TemporaryDirectory(prefix="sweep2-", dir=SCRATCH)
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)

    def build(self, name, source):
        listing = self.work / (name + ".perform")
        listing.write_text(source)
        result = subprocess.run(
            [sys.executable, str(ROOT / "compiler/compile.py"), str(listing)],
            cwd=self.work, capture_output=True, timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        return self.work / name

    def test_download_with_closed_standard_descriptors(self):
        bin_dir = self.work / "bin"
        bin_dir.mkdir()
        curl = bin_dir / "curl"
        curl.write_text(
            "#!/usr/bin/env python3\n"
            "import pathlib, sys\n"
            "pathlib.Path(sys.argv[sys.argv.index('--output') + 1]).write_bytes(b'FRESH')\n"
            "sys.stdout.write('200')\n"
        )
        curl.chmod(0o755)
        dest = self.work / "out.bin"
        binary = self.build(
            "download", f'download to a file\n  "http://example.invalid/file"\n'
            f'  "{dest}"\n  3\n',
        )
        env = dict(os.environ, PATH=str(bin_dir) + os.pathsep + os.environ["PATH"])
        for closed in ((), (0,), (1,), (2,), (0, 1), (0, 2), (1, 2), (0, 1, 2)):
            with self.subTest(closed=closed):
                dest.unlink(missing_ok=True)

                def close_descriptors():
                    for fd in closed:
                        os.close(fd)

                result = subprocess.run(
                    [binary], cwd=self.work, env=env, capture_output=True,
                    preexec_fn=close_descriptors, timeout=10,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(dest.read_bytes(), b"FRESH")

    def test_whole_pattern_with_terminal_lf(self):
        data = self.work / "input.txt"
        binary = self.build(
            "match", f'read a file as input\n  "{data}"\n'
            'match a pattern\n  whole\n  "abc$"\n  input\n',
        )
        for contents, expected in ((b"abc", b"abc\n"), (b"abc\n", b"abc\n"),
                                   (b"abc\nmore", b"")):
            with self.subTest(contents=contents):
                data.write_bytes(contents)
                result = subprocess.run([binary], cwd=self.work, capture_output=True,
                                        timeout=10)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, expected)


if __name__ == "__main__":
    unittest.main()
