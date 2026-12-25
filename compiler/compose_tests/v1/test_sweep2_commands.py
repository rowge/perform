"""Regression for a destination swap at staged-write publication."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
SCRATCH = ROOT.parent / "scratch"
HOOK = r'''
#define _GNU_SOURCE
#include <dlfcn.h>
#include <fcntl.h>
#include <stdlib.h>
#include <string.h>
#include <sys/syscall.h>
#include <unistd.h>

static int fired;
static void swap(int dirfd, const char *dest) {
    if (fired || strcmp(dest, "target") != 0) return;
    fired = 1;
    const char *marker = getenv("SWAP_MARKER");
    int fd = open(marker, O_WRONLY | O_CREAT | O_EXCL, 0600);
    if (fd >= 0) close(fd);
    syscall(SYS_renameat, dirfd, "target", dirfd, "held");
    syscall(SYS_renameat, dirfd, "victim", dirfd, "target");
}

int renameat(int oldfd, const char *old, int newfd, const char *dest) {
    static int (*real_fn)(int, const char *, int, const char *);
    if (!real_fn) real_fn = dlsym(RTLD_NEXT, "renameat");
    swap(newfd, dest);
    return real_fn(oldfd, old, newfd, dest);
}

int renameat2(int oldfd, const char *old, int newfd, const char *dest, unsigned int flags) {
    static int (*real_fn)(int, const char *, int, const char *, unsigned int);
    if (!real_fn) real_fn = dlsym(RTLD_NEXT, "renameat2");
    swap(newfd, dest);
    return real_fn(oldfd, old, newfd, dest, flags);
}
'''


class StagedWriteSwap(unittest.TestCase):
    def test_existing_target_swapped_at_publish(self):
        SCRATCH.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="sweep2-commands-", dir=SCRATCH) as tmp:
            work = Path(tmp)
            source = work / "job.perform"
            source.write_text('write a file\n  exact bytes\n  "target"\n  "replacement"\n')
            build = subprocess.run([sys.executable, str(ROOT / "compiler/compile.py"), str(source)],
                                   cwd=work, capture_output=True, text=True, timeout=20)
            self.assertEqual(build.returncode, 0, build.stderr)
            binary = work / "job"

            target = work / "target"
            target.write_text("original")
            control = subprocess.run([str(binary)], cwd=work, capture_output=True, text=True, timeout=5)
            self.assertEqual(control.returncode, 0, control.stderr)
            self.assertEqual(target.read_text(), "replacement")

            target.write_text("original")
            (work / "victim").write_text("victim")
            marker = work / "hook-fired"
            hook = work / "swap.c"
            library = work / "swap.so"
            hook.write_text(HOOK)
            subprocess.run(["clang", "-shared", "-fPIC", str(hook), "-ldl", "-o", str(library)],
                           check=True, capture_output=True, text=True, timeout=20)
            env = dict(os.environ, LD_PRELOAD=str(library), SWAP_MARKER=str(marker))
            raced = subprocess.run([str(binary)], cwd=work, env=env,
                                   capture_output=True, text=True, timeout=5)
            self.assertTrue(marker.exists(), "rename hook did not fire")
            self.assertNotEqual(raced.returncode, 0,
                                f"swapped destination was accepted: target={target.read_text()!r}, "
                                f"victim_exists={(work / 'victim').exists()}")
            self.assertEqual(target.read_text(), "victim")
            self.assertEqual((work / "held").read_text(), "original")
            self.assertFalse((work / "victim").exists())
            self.assertFalse(list(work.glob(".perform-*")), "staging file left behind")


if __name__ == "__main__":
    unittest.main()
