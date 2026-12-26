"""A failed close of the reserved download file rejects the download."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]


class DownloadTempClose(unittest.TestCase):
    def test_failed_staging_close_and_control(self):
        if not shutil.which('gcc'):
            self.skipTest('gcc required')
        with tempfile.TemporaryDirectory(prefix='v11-download-close-') as directory:
            work = Path(directory)
            bindir = work / 'bin'
            bindir.mkdir()
            curl = bindir / 'curl'
            curl.write_text('#!/usr/bin/python3\nimport sys\na=sys.argv\nopen(a[a.index("--output")+1],"wb").write(b"payload")\nprint("200",end="")\n')
            curl.chmod(0o755)
            hook = work / 'close.c'
            hook.write_text(r'''#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
int close(int fd) {
    static int (*real_close)(int);
    static int failed;
    char link[64], target[4096];
    if (!real_close) real_close = dlsym(RTLD_NEXT, "close");
    snprintf(link, sizeof link, "/proc/self/fd/%d", fd);
    ssize_t n = readlink(link, target, sizeof target - 1);
    if (!failed && n > 0) {
        target[n] = 0;
        char *leaf = strrchr(target, '/');
        if (leaf && strncmp(leaf + 1, ".perform-dl-", 12) == 0
            && !strchr(leaf + 1, '/')) {
            failed = 1;
            real_close(fd);
            errno = EIO;
            return -1;
        }
    }
    return real_close(fd);
}
''')
            preload = work / 'close.so'
            compiled = subprocess.run(['gcc', '-shared', '-fPIC', '-o', str(preload),
                                       str(hook), '-ldl'], capture_output=True, timeout=20)
            self.assertEqual(compiled.returncode, 0, compiled.stderr)
            dest = work / 'out'
            source = work / 'download.perform'
            source.write_text(f'download to a file\n  "http://127.0.0.1:9/x"\n  "{dest}"\n  1\n')
            built = subprocess.run([sys.executable, str(ROOT / 'perform'), 'build', str(source)],
                                   cwd=work, capture_output=True, timeout=60)
            self.assertEqual(built.returncode, 0, built.stderr)
            binary = source.with_suffix('')
            env = dict(os.environ, PATH=str(bindir) + os.pathsep + os.environ['PATH'])
            failed = subprocess.run([str(binary)], cwd=work,
                                    env=dict(env, LD_PRELOAD=str(preload)),
                                    capture_output=True, timeout=10)
            self.assertEqual(failed.returncode, 1, failed.stderr)
            self.assertEqual(failed.stderr, f'download to a file could not write {dest}\n'.encode())
            self.assertFalse(dest.exists())
            self.assertEqual(list(work.glob('.perform-dl-*')), [])
            control = subprocess.run([str(binary)], cwd=work, env=env,
                                     capture_output=True, timeout=10)
            self.assertEqual(control.returncode, 0, control.stderr)
            self.assertEqual(dest.read_bytes(), b'payload')
            self.assertEqual(list(work.glob('.perform-dl-*')), [])


if __name__ == '__main__':
    unittest.main()
