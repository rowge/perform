"""Interrupted replace copies remove their staging file and preserve the destination."""
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]
PROGRAM = 'move, copy, or delete\n  copy\n  "bigsrc"\n  "dst"\n  replace\n'
HOOK = r'''#define _GNU_SOURCE
#include <dlfcn.h>
#include <signal.h>
#include <sys/stat.h>
#include <unistd.h>
ssize_t write(int fd, const void *buf, size_t n) {
    static ssize_t (*real_write)(int, const void *, size_t);
    if (!real_write) real_write = dlsym(RTLD_NEXT, "write");
    ssize_t result = real_write(fd, buf, n);
    struct stat st;
    if (result > 0 && n >= 8192 && fstat(fd, &st) == 0 && S_ISREG(st.st_mode))
        raise(STOP_SIGNAL);
    return result;
}
'''


class CopyReplaceSignal(unittest.TestCase):
    def setUp(self):
        if not shutil.which("gcc"):
            self.skipTest("gcc required")
        temp = tempfile.TemporaryDirectory(prefix="v11-copy-replace-")
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        source = self.work / "replace.perform"
        source.write_text(PROGRAM)
        proc = subprocess.run([sys.executable, str(ROOT / "perform"), "build", str(source)],
                              cwd=self.work, capture_output=True, timeout=40)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.binary = self.work / "replace"
        (self.work / "bigsrc").write_bytes(b"x" * 1048576)

    def run_copy(self, preload=None):
        env = os.environ.copy()
        if preload is not None:
            env["LD_PRELOAD"] = str(preload)
        return subprocess.run([str(self.binary)], cwd=self.work, env=env,
                              capture_output=True, timeout=10)

    def test_interrupted_replace(self):
        dst = self.work / "dst"
        for name in ("SIGTERM", "SIGINT", "SIGHUP"):
            with self.subTest(signal=name):
                dst.write_bytes(b"old")
                hook_source = self.work / (name + ".c")
                hook_so = self.work / (name + ".so")
                hook_source.write_text(HOOK.replace("STOP_SIGNAL", name))
                proc = subprocess.run(["gcc", "-shared", "-fPIC", "-o", str(hook_so),
                                       str(hook_source), "-ldl"], capture_output=True, timeout=15)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                result = self.run_copy(hook_so)
                number = getattr(signal, name)
                self.assertIn(result.returncode, (-number, 128 + number), result.stderr)
                self.assertEqual(dst.read_bytes(), b"old")
                self.assertEqual(list(self.work.glob(".perform-copy-*")), [])

    def test_normal_replace(self):
        dst = self.work / "dst"
        for kind in ("file", "symlink", "missing"):
            with self.subTest(destination=kind):
                dst.unlink(missing_ok=True)
                if kind == "file":
                    dst.write_bytes(b"old")
                elif kind == "symlink":
                    target = self.work / "target"
                    target.write_bytes(b"old")
                    dst.symlink_to(target)
                result = self.run_copy()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertFalse(dst.is_symlink())
                self.assertEqual(dst.read_bytes(), b"x" * 1048576)
                self.assertEqual(list(self.work.glob(".perform-copy-*")), [])
                if kind == "symlink":
                    self.assertEqual(target.read_bytes(), b"old")


if __name__ == "__main__":
    unittest.main()
