"""An EXDEV move rolls back a published copy when source removal fails."""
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


class ExdevMoveRollback(unittest.TestCase):
    def setUp(self):
        if not shutil.which("gcc"):
            self.skipTest("gcc required for LD_PRELOAD shim")
        temp = tempfile.TemporaryDirectory(prefix="v11-p4-exdev-")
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

    def test_read_only_directory_rolls_back(self):
        src = self.work / "src"
        src.mkdir()
        (src / "file").write_text("contents")
        src.chmod(0o555)
        self.addCleanup(src.chmod, 0o755)
        result = self.move()
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn(b"move, copy, or delete could not move", result.stderr)
        self.assertEqual((src / "file").read_text(), "contents")
        self.assertFalse((self.work / "dst").exists())

    def test_writable_directory_moves(self):
        src = self.work / "src"
        src.mkdir()
        (src / "file").write_text("contents")
        result = self.move()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(src.exists())
        self.assertEqual((self.work / "dst" / "file").read_text(), "contents")

    def test_regular_file_moves(self):
        src = self.work / "src"
        src.write_text("contents")
        result = self.move()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(src.exists())
        self.assertEqual((self.work / "dst").read_text(), "contents")


if __name__ == "__main__":
    unittest.main()
