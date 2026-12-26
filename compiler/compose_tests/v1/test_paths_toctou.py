"""Deterministic pathname swap regressions for recursive path operations."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(os.environ.get("PERFORM_ROOT", Path(__file__).resolve().parents[3])).resolve()
COMPILER = ROOT / "compiler" / "compile.py"
SCRATCH = Path(os.environ.get("PERFORM_SCRATCH", tempfile.gettempdir())).resolve()

HOOK = r'''
#define _GNU_SOURCE
#include <dlfcn.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <unistd.h>
#include <dirent.h>
static int swapped;
static void swap(const char *path) {
    const char *want = getenv("SWAP_PATH");
    const char *outside = getenv("SWAP_OUTSIDE");
    const char *tail = want ? strrchr(want, '/') : 0;
    if (!swapped && want && outside && (strcmp(path, want) == 0
        || (tail && strcmp(path, tail + 1) == 0))) {
        swapped = 1;
        syscall(SYS_renameat, AT_FDCWD, want, AT_FDCWD, "held");
        syscall(SYS_symlinkat, outside, AT_FDCWD, want);
    }
}
int mkdirat(int dir, const char *path, mode_t mode) {
    static int (*real_mkdirat)(int, const char *, mode_t);
    if (!real_mkdirat) real_mkdirat = dlsym(RTLD_NEXT, "mkdirat");
    int result = real_mkdirat(dir, path, mode);
    const char *want = getenv("SWAP_PATH");
    if (result == 0 && !swapped && want && strcmp(want, "dest") == 0
        && strncmp(path, ".perform-dir-", 13) == 0) {
        syscall(SYS_mkdirat, AT_FDCWD, want, 0700);
        swap(want);
    }
    return result;
}
int open(const char *path, int flags, ...) {
    static int (*real_open)(const char *, int, ...);
    if (!real_open) real_open = dlsym(RTLD_NEXT, "open");
    swap(path);
    if (flags & O_CREAT) {
        va_list ap; va_start(ap, flags);
        int mode = va_arg(ap, int); va_end(ap);
        return real_open(path, flags, mode);
    }
    return real_open(path, flags);
}
int open64(const char *path, int flags, ...) {
    swap(path);
    if (flags & O_CREAT) {
        va_list ap; va_start(ap, flags);
        int mode = va_arg(ap, int); va_end(ap);
        return syscall(SYS_openat, AT_FDCWD, path, flags, mode);
    }
    return syscall(SYS_openat, AT_FDCWD, path, flags, 0);
}
int __open_2(const char *path, int flags) {
    swap(path);
    return syscall(SYS_openat, AT_FDCWD, path, flags, 0);
}
int __open64_2(const char *path, int flags) {
    return __open_2(path, flags);
}
int openat(int dir, const char *path, int flags, ...) {
    static int (*real_openat)(int, const char *, int, ...);
    if (!real_openat) real_openat = dlsym(RTLD_NEXT, "openat");
    swap(path);
    if (flags & O_CREAT) {
        va_list ap; va_start(ap, flags);
        int mode = va_arg(ap, int); va_end(ap);
        return real_openat(dir, path, flags, mode);
    }
    return real_openat(dir, path, flags);
}
int __openat_2(int dir, const char *path, int flags) {
    swap(path);
    return syscall(SYS_openat, dir, path, flags, 0);
}
int __openat64_2(int dir, const char *path, int flags) {
    return __openat_2(dir, path, flags);
}
DIR *opendir(const char *path) {
    static DIR *(*real_opendir)(const char *);
    if (!real_opendir) real_opendir = dlsym(RTLD_NEXT, "opendir");
    swap(path);
    return real_opendir(path);
}
'''


class PathsToctou(unittest.TestCase):
    def test_swaps_and_controls(self):
        if not shutil.which("clang"):
            self.skipTest("clang required")
        SCRATCH.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="paths-toctou-", dir=SCRATCH) as tmp:
            base = Path(tmp)
            hook = base / "swap.c"
            library = base / "swap.so"
            hook.write_text(HOOK)
            subprocess.run(["clang", "-shared", "-fPIC", str(hook), "-ldl", "-o", str(library)], check=True)
            cases = {
                "delete_dir": ('move, copy, or delete\n  delete\n  "target"\n', "target", True),
                "copy_file": ('move, copy, or delete\n  copy\n  "target"\n  "dest"\n', "target", False),
                "copy_dir": ('move, copy, or delete\n  copy\n  "target"\n  "dest"\n', "target", True),
                "cleanup": ('move, copy, or delete\n  copy\n  "target"\n  "dest"\n', "dest", True),
                "strict_root": ('find files by age\n  "target"\n  newer than\n  "5200 weeks"\n  strict walk\n', "target", True),
                "strict_child": ('find files by age\n  "target"\n  newer than\n  "5200 weeks"\n  strict walk\n', "nested", True),
            }
            vulnerable = os.environ.get("PERFORM_EXPECT_VULNERABLE") == "1"
            for case, (listing, swap_path, directory) in cases.items():
                with self.subTest(case=case):
                    work = base / case
                    work.mkdir()
                    outside = work / "outside"
                    if case == "copy_file":
                        outside.write_text("OUTSIDE\n")
                    else:
                        outside.mkdir()
                        (outside / "secret").write_text("OUTSIDE\n")
                    target = work / "target"
                    target.mkdir() if directory else target.write_text("inside\n")
                    if case == "strict_child":
                        (target / "nested").mkdir()
                        swap_path = "target/nested"  # old path based walker
                    elif case == "cleanup":
                        os.mkfifo(target / "unsupported")
                    elif directory:
                        (target / "inside").write_text("inside\n")
                    source = work / "job.perform"
                    source.write_text(listing)
                    built = subprocess.run([sys.executable, str(COMPILER), str(source)],
                                           cwd=work, capture_output=True, text=True)
                    self.assertEqual(built.returncode, 0, built.stderr)
                    binary = work / "job"
                    control = subprocess.run([str(binary)], cwd=work, capture_output=True, text=True)
                    if case == "cleanup":
                        self.assertNotEqual(control.returncode, 0)
                    else:
                        self.assertEqual(control.returncode, 0, (case, control.stderr))
                    # Restore the inputs after the ordinary operation.
                    if case == "delete_dir":
                        target.mkdir()
                        (target / "inside").write_text("inside\n")
                    elif case.startswith("copy_"):
                        if (work / "dest").is_dir(): shutil.rmtree(work / "dest")
                        else: (work / "dest").unlink()
                    env = dict(os.environ, LD_PRELOAD=str(library), SWAP_PATH=swap_path,
                               SWAP_OUTSIDE=str(outside))
                    raced = subprocess.run([str(binary)], cwd=work, env=env,
                                           capture_output=True, text=True)
                    self.assertTrue((work / "held").exists(), f"swap hook did not run: {case}")
                    self.assertTrue((target / "nested").is_symlink() if case == "strict_child"
                                    else (work / "dest").is_symlink() if case == "cleanup"
                                    else target.is_symlink())
                    if case in ("delete_dir", "cleanup"):
                        exposed = not (outside / "secret").exists()
                    elif case == "copy_file":
                        exposed = (work / "dest").is_file() and (work / "dest").read_text() == "OUTSIDE\n"
                    elif case == "copy_dir":
                        exposed = (work / "dest" / "secret").exists()
                    else:
                        exposed = "secret" in raced.stdout
                    self.assertEqual(exposed, vulnerable, (case, raced.returncode, raced.stdout, raced.stderr))
                    if not vulnerable:
                        self.assertNotEqual(raced.returncode, 0, (case, raced.stdout, raced.stderr))
                    print(f"{case}: {'EXPOSED' if exposed else 'SAFE'}")


if __name__ == "__main__":
    unittest.main()
