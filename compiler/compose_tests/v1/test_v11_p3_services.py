"""Regression checks for unzip hardlinks, download close, and zip signals."""
import io
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[3]


class ServicesPass3(unittest.TestCase):
    def setUp(self):
        if not all(shutil.which(tool) for tool in ('gcc', 'tar')):
            self.skipTest('gcc and tar required')
        temp = tempfile.TemporaryDirectory(prefix='v11-p3-services-')
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.tmp = self.work / 'tmp'
        self.tmp.mkdir()

    def build(self, name, source):
        path = self.work / (name + '.perform')
        path.write_text(source)
        result = subprocess.run([sys.executable, str(ROOT / 'perform'), 'build', str(path)],
                                cwd=self.work, capture_output=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        return path.with_suffix('')

    def run_program(self, binary, **extra):
        return subprocess.run([str(binary)], cwd=self.work,
                              env=dict(os.environ, TMPDIR=str(self.tmp), **extra),
                              capture_output=True, timeout=30)

    def test_unzip_hardlinks_count_each_copy(self):
        binary = self.build('unpack', 'zip and unzip\n  unzip\n  "out"\n  "payload.tar.gz"\n')
        archive = self.work / 'payload.tar.gz'
        for mb, accepted in ((60, True), (90, False)):
            with self.subTest(megabytes=mb):
                with tarfile.open(archive, 'w:gz') as tar:
                    info = tarfile.TarInfo('base')
                    info.size = mb * 1024 * 1024
                    tar.addfile(info, io.BytesIO(b'x' * info.size))
                    for alias in ('alias0', 'alias1'):
                        link = tarfile.TarInfo(alias)
                        link.type = tarfile.LNKTYPE
                        link.linkname = 'base'
                        tar.addfile(link)
                result = self.run_program(binary)
                self.assertEqual(result.returncode == 0, accepted, result.stderr)
                if accepted:
                    self.assertEqual(sum(p.stat().st_size for p in (self.work / 'out').iterdir()),
                                     3 * mb * 1024 * 1024)
                    shutil.rmtree(self.work / 'out')
                else:
                    self.assertFalse((self.work / 'out').exists())
                    self.assertIn(b'could not unpack the archive', result.stderr)

    def test_download_failed_close(self):
        bindir = self.work / 'bin'
        bindir.mkdir()
        curl = bindir / 'curl'
        curl.write_text('#!/usr/bin/python3\nimport sys\na=sys.argv\nopen(a[a.index("--output")+1],"wb").write(b"payload")\nprint("200",end="")\n')
        curl.chmod(0o755)
        hook = self.work / 'close.c'
        hook.write_text(r'''#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <string.h>
#include <unistd.h>
#include <stdio.h>
int close(int fd) {
    static int (*real_close)(int);
    char path[64], target[4096];
    if (!real_close) real_close = dlsym(RTLD_NEXT, "close");
    snprintf(path, sizeof path, "/proc/self/fd/%d", fd);
    ssize_t n = readlink(path, target, sizeof target - 1);
    if (n > 0) {
        target[n] = 0;
        if (strstr(target, "/.perform-dl-") && strstr(target, "/body")) {
            real_close(fd); errno = EIO; return -1;
        }
    }
    return real_close(fd);
}
''')
        so = self.work / 'close.so'
        result = subprocess.run(['gcc', '-shared', '-fPIC', '-o', str(so), str(hook), '-ldl'],
                                capture_output=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        binary = self.build('download', 'download to a file\n  "http://127.0.0.1:9/x"\n  "out"\n  1\n')
        env = {'PATH': str(bindir) + os.pathsep + os.environ['PATH'], 'LD_PRELOAD': str(so)}
        result = self.run_program(binary, **env)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b'download to a file could not write out', result.stderr)
        self.assertFalse((self.work / 'out').exists())
        self.assertEqual(list(self.work.glob('.perform-dl-*')), [])

    def test_zip_termination_cleans_pack_directory(self):
        source = self.work / 'zip_src'
        source.mkdir()
        (source / 'file').write_text('hello')
        binary = self.build('pack', 'zip and unzip\n  zip\n  "./zip_src"\n  "./out.tgz"\n')
        bindir = self.work / 'bin'
        bindir.mkdir()
        mark = self.work / 'mark'
        stub = bindir / 'tar'
        stub.write_text('#!/bin/sh\ntouch "' + str(mark) + '"\nexec sleep 30\n')
        stub.chmod(0o755)
        env = dict(os.environ, TMPDIR=str(self.tmp), PATH=str(bindir) + os.pathsep + os.environ['PATH'])
        for signum in (signal.SIGTERM, signal.SIGHUP):
            with self.subTest(signal=signum):
                mark.unlink(missing_ok=True)
                proc = subprocess.Popen([str(binary)], cwd=self.work, env=env,
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                try:
                    deadline = time.monotonic() + 10
                    while not mark.exists() and time.monotonic() < deadline:
                        time.sleep(.02)
                    self.assertTrue(mark.exists())
                    proc.send_signal(signum)
                    proc.communicate(timeout=10)
                    self.assertIn(proc.returncode, (-signum, 128 + signum))
                    self.assertEqual(list(self.tmp.glob('perform-pack-*')), [])
                finally:
                    if proc.poll() is None:
                        proc.kill()
                        proc.communicate()


if __name__ == '__main__':
    unittest.main()
