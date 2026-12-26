"""EXDEV directory moves retain a complete copy after partial source deletion."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]
PROGRAM = 'move, copy, or delete\n  move\n  "src"\n  "dst"\n'
SHIM = r'''#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <string.h>
int renameat2(int olddir, const char *oldpath, int newdir,
              const char *newpath, unsigned int flags) {
    static int (*real_renameat2)(int, const char *, int, const char *, unsigned int);
    if (strcmp(oldpath, "src") == 0 && strcmp(newpath, "dst") == 0) {
        errno = EXDEV;
        return -1;
    }
    if (!real_renameat2) real_renameat2 = dlsym(RTLD_NEXT, "renameat2");
    return real_renameat2(olddir, oldpath, newdir, newpath, flags);
}
'''


class ExdevPartialRollback(unittest.TestCase):
    def setUp(self):
        if not shutil.which("gcc"):
            self.skipTest("gcc required for LD_PRELOAD shim")
        temp = tempfile.TemporaryDirectory(prefix="v11-p5-exdev-")
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        source = self.work / "move.perform"
        source.write_text(PROGRAM)
        result = subprocess.run([sys.executable, str(ROOT / "perform"), "build", str(source)],
                                cwd=self.work, capture_output=True, timeout=40)
        self.assertEqual(result.returncode, 0, result.stderr)
        shim = self.work / "exdev.c"
        shim.write_text(SHIM)
        self.preload = self.work / "exdev.so"
        result = subprocess.run(["gcc", "-shared", "-fPIC", "-o", str(self.preload),
                                 str(shim), "-ldl"], capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)

    def move(self):
        env = os.environ.copy()
        env["LD_PRELOAD"] = str(self.preload)
        return subprocess.run([str(self.work / "move")], cwd=self.work, env=env,
                              capture_output=True, timeout=10)

    @staticmethod
    def restore_mode(path):
        if path.exists():
            path.chmod(0o755)

    def test_intact_failure_rolls_back(self):
        src = self.work / "src"
        src.mkdir()
        (src / "file").write_bytes(b"original file\n")
        src.chmod(0o555)
        self.addCleanup(self.restore_mode, src)
        result = self.move()
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn(b"move, copy, or delete could not move", result.stderr)
        self.assertEqual((src / "file").read_bytes(), b"original file\n")
        self.assertFalse((self.work / "dst").exists())

    def make_nested(self, mode):
        src = self.work / "src"
        locked = src / "locked"
        locked.mkdir(parents=True)
        (src / "a").write_bytes(b"first original\x00bytes")
        (locked / "vital").write_bytes(b"vital original\nbytes")
        self.addCleanup(self.restore_mode, locked)
        self.addCleanup(self.restore_mode, self.work / "dst" / "locked")
        locked.chmod(mode)
        return src

    def assert_copy(self):
        dst = self.work / "dst"
        self.assertEqual((dst / "a").read_bytes(), b"first original\x00bytes")
        self.assertEqual((dst / "locked" / "vital").read_bytes(), b"vital original\nbytes")

    def test_partial_failure_mode_0500(self):
        self.check_partial_failure(0o500)

    def test_partial_failure_mode_0555(self):
        self.check_partial_failure(0o555)

    def check_partial_failure(self, mode):
        src = self.make_nested(mode)
        result = self.move()
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn(b"move, copy, or delete could not move", result.stderr)
        self.assert_copy()
        self.assertFalse((src / "a").exists())
        self.assertEqual((src / "locked" / "vital").read_bytes(), b"vital original\nbytes")

    def test_writable_nested_directory_moves(self):
        src = self.make_nested(0o700)
        result = self.move()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(src.exists())
        self.assert_copy()


if __name__ == "__main__":
    unittest.main()
