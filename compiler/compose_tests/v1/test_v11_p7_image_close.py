"""Image staging and generated-image close errors reject publication."""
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
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
int close(int fd) {
    static int (*real_close)(int);
    static int count;
    char path[64], target[4096];
    if (!real_close) real_close = dlsym(RTLD_NEXT, "close");
    snprintf(path, sizeof path, "/proc/self/fd/%d", fd);
    ssize_t n = readlink(path, target, sizeof target - 1);
    if (n > 0) {
        target[n] = 0;
        if (strstr(target, "/.perform-img-") && !strstr(target, "/.perform-img-dir-")) {
            count++;
            if (count == atoi(getenv("FAIL_CLOSE_NUMBER"))) {
                real_close(fd);
                fprintf(stderr, "INJECTED_CLOSE_EIO\n");
                errno = EIO;
                return -1;
            }
        }
    }
    return real_close(fd);
}
'''


class ImageClose(unittest.TestCase):
    def test_close_errors(self):
        with tempfile.TemporaryDirectory(prefix='v11-p7-') as tmp:
            work = Path(tmp)
            bindir = work / 'bin'
            bindir.mkdir()
            stub = bindir / 'magick'
            stub.write_text('#!/bin/sh\ncp "$1" "$4"\n')
            stub.chmod(0o755)
            (work / 'input.png').write_bytes(b'fixture image')
            source = work / 'image.perform'
            source.write_text('resize an image\n  "input.png"\n  "output.png"\n  "10"\n  "10"\n')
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
            self.assertEqual((work / 'output.png').read_bytes(), b'fixture image')
            (work / 'output.png').unlink()
            for number in (1, 2):
                with self.subTest(close_number=number):
                    fault = subprocess.run([str(binary)], cwd=work,
                                           env=dict(env, LD_PRELOAD=str(work / 'hook.so'),
                                                    FAIL_CLOSE_NUMBER=str(number)),
                                           capture_output=True, timeout=10)
                    self.assertIn(b'INJECTED_CLOSE_EIO', fault.stderr)
                    self.assertEqual(fault.returncode, 1, fault.stderr)
                    self.assertIn(b'resize an image could not write output.png', fault.stderr)
                    self.assertFalse((work / 'output.png').exists())
                    self.assertEqual(list(work.glob('.perform-img*')), [])


if __name__ == '__main__':
    unittest.main()
