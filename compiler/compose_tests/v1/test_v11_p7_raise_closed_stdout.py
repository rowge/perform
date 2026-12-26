"""Privilege helper captures output when stdout was initially closed."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]


class RaiseClosedStdout(unittest.TestCase):
    def test_closed_stdout(self):
        compiler = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
        if compiler is None:
            self.skipTest("C compiler required")
        with tempfile.TemporaryDirectory(prefix="v11-p7-") as tmp:
            work = Path(tmp)
            source = work / "case.perform"
            source.write_text('raise privileges\n  "/bin/echo"\n  "hello"\n')
            env = dict(os.environ, PERFORM_CACHE_DIR=str(work / "cache"),
                       TMPDIR=str(work))
            built = subprocess.run([sys.executable, str(ROOT / "compiler/compile.py"), str(source)],
                                   cwd=work, env=env, capture_output=True, timeout=90)
            self.assertEqual(built.returncode, 0, built.stderr)
            stub = work / "pkexec"
            stub.write_text('#!/bin/sh\nexec "$@"\n')
            stub.chmod(0o755)
            env["PATH"] = str(work) + os.pathsep + env["PATH"]
            shim = work / "capture.c"
            shim.write_text(r'''#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stdlib.h>
#include <sys/syscall.h>
#include <unistd.h>
ssize_t write(int fd, const void *buf, size_t len) {
    static ssize_t (*real_write)(int, const void *, size_t);
    if (!real_write) real_write = dlsym(RTLD_NEXT, "write");
    if (fd == 1 && fcntl(1, F_GETFD) < 0 && errno == EBADF) {
        const char *path = getenv("CAPTURE_CLOSED_STDOUT");
        if (path) {
            int out = syscall(SYS_openat, AT_FDCWD, path, O_WRONLY | O_CREAT | O_APPEND, 0600);
            if (out < 0) return -1;
            ssize_t n = syscall(SYS_write, out, buf, len);
            syscall(SYS_close, out);
            return n;
        }
    }
    return real_write(fd, buf, len);
}
''')
            library = work / "capture.so"
            compiled = subprocess.run([compiler, "-shared", "-fPIC", str(shim), "-ldl",
                                       "-o", str(library)], capture_output=True, timeout=15)
            self.assertEqual(compiled.returncode, 0, compiled.stderr)
            binary = str(work / "case")
            control = subprocess.run([binary], cwd=work, env=env,
                                     capture_output=True, timeout=10)
            capture = work / "closed-output"
            closed_env = dict(env, LD_PRELOAD=str(library), CAPTURE_CLOSED_STDOUT=str(capture))
            closed = subprocess.run([binary], cwd=work, env=closed_env,
                                    capture_output=True, timeout=10,
                                    preexec_fn=lambda: os.close(1))
            self.assertEqual(control.returncode, 0, control.stderr)
            self.assertEqual(control.stdout, b"hello\n")
            self.assertEqual(closed.returncode, 0, closed.stderr)
            self.assertEqual(capture.read_bytes() if capture.exists() else b"", control.stdout,
                             closed.stderr)


if __name__ == "__main__":
    unittest.main()
