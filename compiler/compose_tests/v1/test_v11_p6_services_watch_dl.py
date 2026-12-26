"""Watch scan scaling and download private-directory cleanup regressions."""
import os
from pathlib import Path
import resource
import select
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[3]
PRELOAD = r'''
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
static int target(int fd) {
    char path[128], link[4096];
    snprintf(path, sizeof path, "/proc/self/fd/%d", fd);
    ssize_t n = readlink(path, link, sizeof link - 1);
    if (n < 0) return 0;
    link[n] = 0;
    return strstr(link, ".perform-dl-") && strstr(link, ".d");
}
int openat(int fd, const char *name, int flags, ...) {
    static int (*real)(int, const char *, int, ...) = 0;
    if (!real) real = dlsym(RTLD_NEXT, "openat");
    if (getenv("FAIL_KIND") && strcmp(getenv("FAIL_KIND"), "openat") == 0
        && (flags & O_DIRECTORY) && strstr(name, ".perform-dl-") && strstr(name, ".d")) {
        errno = EMFILE; return -1;
    }
    return real(fd, name, flags);
}
int openat64(int fd, const char *name, int flags, ...) {
    static int (*real)(int, const char *, int, ...) = 0;
    if (!real) real = dlsym(RTLD_NEXT, "openat64");
    if (getenv("FAIL_KIND") && strcmp(getenv("FAIL_KIND"), "openat") == 0
        && (flags & O_DIRECTORY) && strstr(name, ".perform-dl-") && strstr(name, ".d")) {
        errno = EMFILE; return -1;
    }
    return real(fd, name, flags);
}
int __openat_2(int fd, const char *name, int flags) {
    static int (*real)(int, const char *, int) = 0;
    if (!real) real = dlsym(RTLD_NEXT, "__openat_2");
    if (getenv("FAIL_KIND") && strcmp(getenv("FAIL_KIND"), "openat") == 0
        && (flags & O_DIRECTORY) && strstr(name, ".perform-dl-") && strstr(name, ".d")) {
        errno = EMFILE; return -1;
    }
    return real(fd, name, flags);
}
int fstat(int fd, struct stat *st) {
    static int (*real)(int, struct stat *) = 0;
    if (!real) real = dlsym(RTLD_NEXT, "fstat");
    if (getenv("FAIL_KIND") && strcmp(getenv("FAIL_KIND"), "fstat") == 0
        && target(fd)) { errno = EIO; return -1; }
    return real(fd, st);
}
'''

class ServicesWatchDownload(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not (shutil.which('clang') or shutil.which('gcc')):
            raise unittest.SkipTest('C compiler required')
        cls.tmp = tempfile.TemporaryDirectory(prefix='services-p6-', dir=ROOT / 'scratch/tmp')
        cls.work = Path(cls.tmp.name)
        cls.watchdir = cls.work / 'watchdir'
        cls.watchdir.mkdir()
        cls.dldir = cls.work / 'dlprobe'
        cls.dldir.mkdir()
        programs = {
            'watch': 'watch a path\n  1\n  "watchdir"\n  hand back a result\n    "changed"\n',
            'download': 'download to a file\n  "http://127.0.0.1:18765/empty"\n  "dlprobe/output"\n  "2"\n',
        }
        for name, source in programs.items():
            path = cls.work / (name + '.perform')
            path.write_text(source)
            env = dict(os.environ, PERFORM_CACHE_DIR=str(ROOT / 'scratch/cache'),
                       TMPDIR=str(ROOT / 'scratch/tmp'))
            built = subprocess.run([sys.executable, str(ROOT / 'compiler/compile.py'), str(path)],
                                   cwd=cls.work, env=env, capture_output=True, timeout=90)
            if built.returncode: raise AssertionError(built.stderr)
        (cls.work / 'fail.c').write_text('#include <stdio.h>\n' + PRELOAD)
        compiler = shutil.which('clang') or shutil.which('gcc')
        built = subprocess.run([compiler, '-shared', '-fPIC', '-o', str(cls.work / 'fail.so'),
                                str(cls.work / 'fail.c'), '-ldl'], capture_output=True)
        if built.returncode: raise AssertionError(built.stderr)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def watch_cpu(self, count):
        for path in self.watchdir.iterdir(): path.unlink()
        for i in range(count): (self.watchdir / f'{i:05d}').touch()
        before = resource.getrusage(resource.RUSAGE_CHILDREN).ru_utime
        proc = subprocess.Popen([str(self.work / 'watch')], cwd=self.work,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            time.sleep(3)
            self.assertIsNone(proc.poll())
        finally:
            proc.terminate()
            proc.communicate(timeout=10)
        return resource.getrusage(resource.RUSAGE_CHILDREN).ru_utime - before

    def test_watch_scaling_and_event(self):
        small = self.watch_cpu(4000)
        large = self.watch_cpu(16000)
        self.assertLess(large, small * 5 + .03, (small, large))
        for path in self.watchdir.iterdir(): path.unlink()
        proc = subprocess.Popen([str(self.work / 'watch')], cwd=self.work,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            time.sleep(1.2)
            (self.watchdir / 'new').write_text('ready')
            ready, _, _ = select.select([proc.stdout], [], [], 5)
            self.assertTrue(ready)
            self.assertEqual(os.read(proc.stdout.fileno(), 4096), b'changed\n')
            (self.watchdir / 'new').unlink()
            time.sleep(1.2)
            (self.watchdir / 'new').write_text('again')
            ready, _, _ = select.select([proc.stdout], [], [], 5)
            self.assertTrue(ready)
            self.assertEqual(os.read(proc.stdout.fileno(), 4096), b'changed\n')
        finally:
            proc.terminate()
            proc.communicate(timeout=5)

    def test_download_openat_failure_cleans_directory(self):
        env = dict(os.environ, LD_PRELOAD=str(self.work / 'fail.so'), FAIL_KIND='openat',
                   PERFORM_CACHE_DIR=str(ROOT / 'scratch/cache'), TMPDIR=str(ROOT / 'scratch/tmp'))
        result = subprocess.run([str(self.work / 'download')], cwd=self.work, env=env,
                                capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 1)
        self.assertIn(b'could not write dlprobe/output', result.stderr)
        self.assertEqual(list(self.dldir.glob('.perform-dl-*.d')), [])

    def test_download_fstat_failure_cleans_directory(self):
        env = dict(os.environ, LD_PRELOAD=str(self.work / 'fail.so'), FAIL_KIND='fstat',
                   PERFORM_CACHE_DIR=str(ROOT / 'scratch/cache'), TMPDIR=str(ROOT / 'scratch/tmp'))
        result = subprocess.run([str(self.work / 'download')], cwd=self.work, env=env,
                                capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 1)
        self.assertIn(b'could not write dlprobe/output', result.stderr)
        self.assertEqual(list(self.dldir.glob('.perform-dl-*.d')), [])
