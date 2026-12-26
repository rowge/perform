"""A failed close of a staged POST body prevents curl from running."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]
HOOK = r'''
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
int close(int fd) {
    static int (*real_close)(int);
    char path[64], target[4096];
    if (!real_close) real_close = dlsym(RTLD_NEXT, "close");
    snprintf(path, sizeof path, "/proc/self/fd/%d", fd);
    ssize_t n = readlink(path, target, sizeof target - 1);
    if (n > 0) {
        target[n] = 0;
        if (strstr(target, "/perform-http-in-")) {
            fprintf(stderr, "FAULT_CLOSE\n");
            ftruncate(fd, 4);
            real_close(fd);
            errno = EIO;
            return -1;
        }
    }
    return real_close(fd);
}
'''


class HttpBodyClose(unittest.TestCase):
    def test_failed_body_close(self):
        with tempfile.TemporaryDirectory(prefix='v11-p7-') as tmp:
            work = Path(tmp)
            bindir = work / 'bin'
            bindir.mkdir()
            stub = bindir / 'curl'
            stub.write_text('''#!/usr/bin/python3
import pathlib, sys
a = sys.argv
pathlib.Path('invoked').write_text('yes')
data = a[a.index('--data-binary') + 1]
pathlib.Path('received').write_bytes(pathlib.Path(data[1:]).read_bytes())
pathlib.Path(a[a.index('--output') + 1]).write_text('ok')
print('200', end='')
''')
            stub.chmod(0o755)
            (work / 'body.json').write_text('{"payload":"abcdef"}')
            source = work / 'http.perform'
            source.write_text('HTTP request\n  POST\n  "http://127.0.0.1:12345/"\n  "3"\n  read JSON\n    "body.json"\n')
            env = dict(os.environ, PERFORM_CACHE_DIR=str(work / 'cache'),
                       TMPDIR=str(work),
                       PATH=str(bindir) + os.pathsep + os.environ['PATH'])
            built = subprocess.run([sys.executable, str(ROOT / 'perform'), 'build', str(source)],
                                   cwd=work, env=env, capture_output=True, timeout=90)
            self.assertEqual(built.returncode, 0, built.stderr)
            hook = work / 'hook.c'
            hook.write_text(HOOK)
            compiled = subprocess.run(['gcc', '-shared', '-fPIC', '-o', str(work / 'hook.so'),
                                       str(hook), '-ldl'], capture_output=True, timeout=20)
            self.assertEqual(compiled.returncode, 0, compiled.stderr)
            binary = source.with_suffix('')
            control = subprocess.run([str(binary)], cwd=work, env=env,
                                     capture_output=True, timeout=10)
            self.assertEqual(control.returncode, 0, control.stderr)
            self.assertEqual((work / 'received').read_bytes(), b'{"payload":"abcdef"}\n')
            (work / 'received').unlink()
            (work / 'invoked').unlink()
            fault = subprocess.run([str(binary)], cwd=work,
                                   env=dict(env, LD_PRELOAD=str(work / 'hook.so')),
                                   capture_output=True, timeout=10)
            self.assertIn(b'FAULT_CLOSE', fault.stderr)
            self.assertEqual(fault.returncode, 1, fault.stderr)
            self.assertIn(b'HTTP request could not reach http://127.0.0.1:12345/', fault.stderr)
            self.assertFalse((work / 'invoked').exists())
            self.assertFalse((work / 'received').exists())
            self.assertEqual(list(work.glob('perform-http-*')), [])


if __name__ == '__main__':
    unittest.main()
