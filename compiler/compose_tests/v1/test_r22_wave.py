#!/usr/bin/env python3
"""R22 behavioral regressions."""
import os
import re
import resource
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
for directory in (str(ROOT / 'reader'), str(ROOT / 'compiler')):
    if directory not in sys.path:
        sys.path.insert(0, directory)
from compose_tests.v1 import test_r20_wave, test_r17_wave, test_d  # noqa: E402

SORTDIR = ROOT / 'examples' / 'use-cases'


class TestR22Wave(test_d.StageDTestBase):
    setUp = test_r17_wave.TestR17Wave.setUp
    prepare = test_r17_wave.TestR17Wave.prepare
    run_src = test_r17_wave.TestR17Wave.run_src
    so = test_r20_wave.TestR20Wave.so
    preload = test_r20_wave.TestR20Wave.preload
    temps = test_r20_wave.TestR20Wave.temps
    zip = test_r20_wave.TestR20Wave.zip
    tool = test_r20_wave.TestR20Wave.tool

    def run_limited(self, src, env=None, limit=None):
        def cap():
            if limit is not None:
                resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
        start = time.monotonic()
        r = subprocess.run(self.prepare(src), cwd=self.base, env=env or self.env,
                           capture_output=True, timeout=5, preexec_fn=cap)
        self.assertLess(time.monotonic() - start, 5)
        return r

    def test_r22_1_fifo_tar_lookup(self):
        real_tar = shutil.which('tar')
        if real_tar is None:
            self.skipTest('tar unavailable')
        first = self.base / 'first'; first.mkdir()
        os.mkfifo(first / 'tar')
        second = self.base / 'second'; second.mkdir()
        (second / 'tar').symlink_to(real_tar)
        for label, path, success in (('fallback', f'{first}:{second}:{self.env["PATH"]}', True),
                                     ('fifo_only', str(first), False)):
            with self.subTest(label=label):
                archive = self.base / (label + '.tgz')
                r = self.run_limited(self.zip(archive), env=dict(self.env, PATH=path))
                if success:
                    self.assertEqual(r.returncode, 0, r.stderr)
                    with tarfile.open(archive) as tf:
                        self.assertTrue(any(m.name.endswith('file.txt') for m in tf))
                else:
                    self.assertNotEqual(r.returncode, 0, r.stderr)
                    self.assertIn(b'zip and unzip could not pack the folder', r.stderr)
                    self.assertFalse(archive.exists())

    def test_r22_2_execute_only_elf(self):
        if os.geteuid() == 0:
            self.skipTest('execute-only permission test needs non-root')
        cc = shutil.which('cc') or shutil.which('gcc')
        real_tar = shutil.which('tar')
        if not cc or not real_tar:
            self.skipTest('C compiler and tar required')
        source = self.base / 'tar.c'
        source.write_text('#include <fcntl.h>\n#include <stdlib.h>\n#include <unistd.h>\n'
                          'int main(int argc,char **argv){const char *m=getenv("R22_MARK");'
                          'int fd=open(m,O_WRONLY|O_CREAT|O_TRUNC,0600);if(fd>=0)close(fd);'
                          'argv[0]=(char*)getenv("R22_REAL_TAR");execv(argv[0],argv);return 127;}\n')
        for mode in ('file', 'directory'):
            with self.subTest(mode=mode):
                bindir = self.base / mode; bindir.mkdir()
                tool = bindir / 'tar'
                subprocess.run([cc, str(source), '-o', str(tool)], check=True)
                tool.chmod(0o111)
                if mode == 'directory':
                    bindir.chmod(0o711)
                    self.addCleanup(bindir.chmod, 0o755)
                mark = self.base / (mode + '.mark')
                archive = self.base / (mode + '.tgz')
                env = dict(self.env, PATH=str(bindir) + os.pathsep + self.env['PATH'], R22_MARK=str(mark), R22_REAL_TAR=real_tar)
                r = self.run_src(self.zip(archive), env=env)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertTrue(mark.exists(), r.stderr)
                with tarfile.open(archive) as tf:
                    self.assertTrue(any(m.name.endswith('file.txt') for m in tf))

    def test_r22_3_nonregular_read(self):
        bad = self.run_limited('read a file\n  "/dev/zero"\n', limit=256 * 1024 * 1024)
        self.assertNotEqual(bad.returncode, 0, bad.stderr)
        self.assertIn(b'read a file could not read /dev/zero', bad.stderr)
        good = self.run_limited('read a file\n  "/dev/null"\n', limit=256 * 1024 * 1024)
        self.assertEqual(good.returncode, 0, good.stderr)
        self.assertEqual(good.stdout, b'')

    def test_r22_4_copy_into_self_no_mkdir(self):
        hook = r'''
#define _GNU_SOURCE
#include <dlfcn.h>
#include <fcntl.h>
#include <stdlib.h>
#include <sys/stat.h>
#include <unistd.h>
static void mark(void){const char *p=getenv("R22_MKDIR_LOG");int f=open(p,O_WRONLY|O_CREAT|O_APPEND,0600);if(f>=0){write(f,"1",1);close(f);}}
int mkdir(const char *p,mode_t m){static int(*real)(const char*,mode_t);if(!real)real=dlsym(RTLD_NEXT,"mkdir");mark();return real(p,m);}
int mkdirat(int fd,const char *p,mode_t m){static int(*real)(int,const char*,mode_t);if(!real)real=dlsym(RTLD_NEXT,"mkdirat");mark();return real(fd,p,m);}
'''
        so = self.so('mkdir_trace', hook)
        src = self.base / 'src'; src.mkdir(); (src / 'item').write_text('data')
        link = self.base / 'link'; link.symlink_to(src, target_is_directory=True)
        for label, dest in (('direct', src / 'sub'), ('symlink', link / 'sub')):
            with self.subTest(label=label):
                log = self.base / (label + '.mkdir')
                env = self.preload(so, R22_MKDIR_LOG=str(log))
                r = self.run_src(f'move, copy, or delete\n  copy\n  "{src}"\n  "{dest}"\n', env=env)
                self.assertNotEqual(r.returncode, 0, r.stderr)
                self.assertIn(b'could not copy', r.stderr)
                self.assertFalse((src / 'sub').exists())
                self.assertEqual(log.read_bytes() if log.exists() else b'', b'')

    def random_from_file(self, kind, value):
        count = self.base / 'count.txt'; count.write_text(value)
        src = f'read a file as limit_val\n  "{count}"\n{kind}\n  limit_val\n'
        if kind == 'random token':
            src += '  "abc"\n'
        return self.run_src(src)

    def test_r22_5_and_6_runtime_random_limits(self):
        for value in ('1048577', '9007199254740993'):
            with self.subTest(kind='token', value=value):
                r = self.random_from_file('random token', value)
                self.assertNotEqual(r.returncode, 0, r.stderr)
                self.assertIn(f'random token could not draw {value}'.encode(), r.stderr)
        for value in ('9007199254740993', '9223372036854775807'):
            with self.subTest(kind='number', value=value):
                r = self.random_from_file('random number', value)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertTrue(re.fullmatch(rb'[0-9]+\n', r.stdout), r.stdout)
                self.assertLess(int(r.stdout), int(value))
        for value in ('9223372036854775808', '9007199254740992.5', '0', '-1', '+5', 'abc'):
            with self.subTest(kind='number', value=value):
                r = self.random_from_file('random number', value)
                self.assertNotEqual(r.returncode, 0, r.stderr)
                self.assertIn(b'random number could not draw', r.stderr)

    def test_r22_7_sqlite_newline_column(self):
        if not shutil.which('sqlite3'):
            self.skipTest('sqlite3 binary unavailable')
        db = self.base / 'rows.sqlite'
        with sqlite3.connect(db) as con:
            con.execute('CREATE TABLE items ("id" TEXT, "a\nb" TEXT)')
            con.execute('INSERT INTO items VALUES (?, ?)', ('key', 'value'))
        field_file = self.base / 'field.txt'; field_file.write_text('a\nb')
        for field, value in (('"id"', 'key'), ('field', 'value')):
            with self.subTest(field=field):
                prefix = ''
                if field == 'field':
                    prefix = f'read a file as field\n  "{field_file}"\n'
                r = self.run_src(prefix + f'find a row\n  "{db}"\n  "items"\n  {field}\n  "{value}"\n')
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(r.stdout, b'key\nvalue\n')

    def test_r22_9_missing_locked_heading(self):
        env_path = os.environ.get('PERFORM_LOCKED_SPEC')
        if env_path:
            locked = Path(env_path)
            self.assertTrue(locked.is_file(), f'PERFORM_LOCKED_SPEC is missing: {locked}')
        else:
            candidates = (ROOT / 'per47-v1-spec-LOCKED-r4.md',
                          Path('/tmp/per47-v1-spec-LOCKED-r4.md'),
                          Path('/tmp/per47-review/per47-v1-spec-LOCKED-r4.md'),
                          Path('/tmp/per47-r5/per47-v1-spec-LOCKED-r4.md'))
            locked = next((p for p in candidates if p.is_file()), None)
            if locked is None:
                self.skipTest('locked spec unavailable')
        text = locked.read_text()
        self.assertRegex(text, r'(?m)^## 75\. ')
        modified = re.sub(r'(?m)^## 75\. .*\n', '', text, count=1)
        broken = self.base / 'broken-spec.md'; broken.write_text(modified)
        r = subprocess.run([sys.executable, str(ROOT / 'compiler/spec_check.py'),
                            '--strict', '--spec', str(broken)], cwd=ROOT,
                           capture_output=True, timeout=30)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn(b'75', r.stdout + r.stderr)

    def test_r22_10_keep_lines_example(self):
        src = (SORTDIR / 'keep-lines.perform').read_text()
        (self.base / 'report.txt').write_text(''.join(f'line {i}\n' for i in range(1, 31)))
        r = self.run_src(src)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, b''.join(f'line {i}\n'.encode() for i in range(1, 6)))


if __name__ == '__main__':
    import unittest
    unittest.main()
