"""A delayed error closing a staged directory prevents publication."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[3]
PROGRAM = 'move, copy, or delete\n  copy\n  "srcdir"\n  "destdir"\n'
SHIM = r'''#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static void mark(const char *suffix) {
    char path[4096];
    const char *base = getenv("COPY_DIR_MARKER");
    if (!base) return;
    snprintf(path, sizeof path, "%s%s", base, suffix);
    int fd = open(path, O_WRONLY | O_CREAT | O_TRUNC, 0600);
    if (fd >= 0) {
        int (*real_close)(int) = dlsym(RTLD_NEXT, "close");
        real_close(fd);
    }
}

int close(int fd) {
    static int (*real_close)(int);
    char link[64], path[4096];
    ssize_t n;
    if (!real_close) real_close = dlsym(RTLD_NEXT, "close");
    snprintf(link, sizeof link, "/proc/self/fd/%d", fd);
    n = readlink(link, path, sizeof path - 1);
    if (n > 0) {
        path[n] = 0;
        if (strstr(path, "/.perform-dir-") && !strstr(path, "/.perform-copy-")) {
            real_close(fd);
            mark(".close");
            errno = EIO;
            return -1;
        }
    }
    return real_close(fd);
}

int renameat2(int olddir, const char *oldpath, int newdir,
              const char *newpath, unsigned int flags) {
    static int (*real_renameat2)(int, const char *, int, const char *, unsigned int);
    if (strncmp(oldpath, ".perform-dir-", 13) == 0) mark(".rename");
    if (!real_renameat2) real_renameat2 = dlsym(RTLD_NEXT, "renameat2");
    return real_renameat2(olddir, oldpath, newdir, newpath, flags);
}
'''


class CopyDirectoryCloseTest(unittest.TestCase):
    def test_staged_directory_close(self):
        if not shutil.which("gcc"):
            self.skipTest("gcc required for LD_PRELOAD shim")
        with tempfile.TemporaryDirectory(prefix="v11-copy-dir-close-") as tmp:
            work = Path(tmp)
            source = work / "copy.perform"
            source.write_text(PROGRAM)
            built = subprocess.run([sys.executable, str(ROOT / "perform"), "build", str(source)],
                                   cwd=work, capture_output=True, timeout=90)
            self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
            hook = work / "close.c"
            hook.write_text(SHIM)
            preload = work / "close.so"
            compiled = subprocess.run(["gcc", "-shared", "-fPIC", "-o", str(preload),
                                       str(hook), "-ldl"], capture_output=True, timeout=20)
            self.assertEqual(compiled.returncode, 0, compiled.stderr)
            binary = work / "copy"
            src = work / "srcdir"
            dest = work / "destdir"
            src.mkdir()
            (src / "file").write_bytes(b"payload")

            control = subprocess.run([str(binary)], cwd=work, capture_output=True, timeout=15)
            self.assertEqual(control.returncode, 0, control.stdout + control.stderr)
            self.assertEqual((dest / "file").read_bytes(), b"payload")
            self.assertEqual(list(work.glob(".perform-dir-*")), [])
            shutil.rmtree(dest)

            marker = work / "fault"
            env = dict(os.environ, LD_PRELOAD=str(preload), COPY_DIR_MARKER=str(marker))
            fault = subprocess.run([str(binary)], cwd=work, env=env,
                                   capture_output=True, timeout=15)
            self.assertTrue((work / "fault.close").exists(), "close hook did not fire")
            self.assertEqual(fault.returncode, 1, fault.stdout + fault.stderr)
            self.assertIn(b"move, copy, or delete could not copy", fault.stderr)
            self.assertFalse((work / "fault.rename").exists(), "staged directory was published")
            self.assertFalse(dest.exists())
            self.assertEqual(list(work.glob(".perform-dir-*")), [])


if __name__ == "__main__":
    unittest.main()
