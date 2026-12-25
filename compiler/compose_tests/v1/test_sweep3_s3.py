"""S3 regressions for SQLite, mail, watch and append publication."""
import os
from pathlib import Path
import select
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[3]
SCRATCH = ROOT.parent / 'scratch'

HOOK = r'''
#define _GNU_SOURCE
#include <dlfcn.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
static int fired;
int open(const char *path, int flags, ...) {
    static int (*real_open)(const char *, int, ...);
    if (!real_open) real_open = dlsym(RTLD_NEXT, "open");
    const char *target = getenv("SWAP_TARGET");
    if (!fired && target && strcmp(path, target) == 0 && !(flags & O_DIRECTORY)) {
        fired = 1;
        int m = real_open(getenv("SWAP_MARK"), O_WRONLY|O_CREAT, 0600);
        if (m >= 0) close(m);
        if (getenv("SWAP_NOW")) {
            rename(target, getenv("SWAP_OLD"));
            mkfifo(target, 0600);
        }
    }
    return real_open(path, flags);
}
int open64(const char *path, int flags, ...) { return open(path, flags); }
int __open_2(const char *path, int flags) { return open(path, flags); }
int __open64_2(const char *path, int flags) { return open(path, flags); }
'''

class Sweep3S3(unittest.TestCase):
    def setUp(self):
        SCRATCH.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=SCRATCH)
        self.addCleanup(self.temp.cleanup)
        self.work = Path(self.temp.name)

    def build(self, name, listing):
        source = self.work / (name + '.perform')
        source.write_text(listing)
        r = subprocess.run([sys.executable, str(ROOT/'compiler/compile.py'), str(source)],
                           cwd=self.work, capture_output=True, timeout=35,
                           env={**os.environ, 'PYTHONDONTWRITEBYTECODE':'1'})
        self.assertEqual(r.returncode, 0, r.stderr)
        return self.work/name

    def run_bin(self, binary, env=None):
        return subprocess.run([str(binary)], cwd=self.work, env=env,
                              capture_output=True, timeout=5)

    def test_change_row_text_id_and_integer_control(self):
        db = self.work/'rows.db'
        with sqlite3.connect(db) as c:
            c.execute('CREATE TABLE items (id TEXT PRIMARY KEY, name TEXT)')
            c.execute("INSERT INTO items VALUES ('alpha','Ada')")
        exe = self.build('textid', f'change a row\n  "{db}"\n  "items"\n  "id"\n  "alpha"\n  "name"\n  "Bea"\n')
        r = self.run_bin(exe)
        self.assertEqual((r.returncode,r.stdout,r.stderr),(0,b'alpha\n',b''))
        with sqlite3.connect(db) as c:
            self.assertEqual(c.execute('SELECT id,name FROM items').fetchall(), [('alpha','Bea')])
            c.execute('DROP TABLE items')
            c.execute('CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT)')
            c.execute("INSERT INTO items VALUES (1,'Ada')")
        exe = self.build('integerid', f'change a row\n  "{db}"\n  "items"\n  "id"\n  "1"\n  "name"\n  "Bea"\n')
        self.assertEqual(self.run_bin(exe).stdout, b'1\n')

    def test_mail_url_globbing_disabled(self):
        tools = self.work/'tools'; tools.mkdir()
        stub = tools/'curl'; args = self.work/'args'
        stub.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > "$MAIL_ARGS"\nexit 0\n')
        stub.chmod(0o755)
        exe = self.build('mail', 'name a value\n  pw\n  "secret"\nsend mail\n  "smtps://127.0.0.1:2525/{first,second}"\n  "a@b"\n  "c@d"\n  "subject"\n  pw\n  ---\n  "body"\n')
        env = {**os.environ, 'PATH':str(tools)+':'+os.environ.get('PATH',''), 'MAIL_ARGS':str(args)}
        self.run_bin(exe, env)
        self.assertTrue(args.exists(), 'curl stub did not run')
        argv = args.read_text().splitlines()
        self.assertIn('smtps://127.0.0.1:2525/{first,second}', argv)
        self.assertEqual(argv.count('--globoff'), 1)

    def test_watch_touch_does_not_restart_stability(self):
        folder = self.work/'watched'; folder.mkdir()
        exe = self.build('watch', f'watch a path\n  1\n  "{folder}"\n  hand back a result\n    "ready"\n')
        def case(touch):
            item = folder/('touched' if touch else 'control')
            proc = subprocess.Popen([str(exe)], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            try:
                time.sleep(1.2)
                item.write_bytes(b'steady')
                deadline = time.monotonic()+4.4
                while time.monotonic() < deadline:
                    if touch:
                        os.utime(item, None)
                    ready,_,_ = select.select([proc.stdout], [], [], 0.2)
                    if ready:
                        self.assertEqual(os.read(proc.stdout.fileno(), 4096), b'ready\n')
                        return
                self.fail('steady-size file never reported')
            finally:
                proc.terminate()
                try: proc.communicate(timeout=2)
                except subprocess.TimeoutExpired: proc.kill(); proc.communicate(timeout=2)
                item.unlink(missing_ok=True)
        case(False)
        case(True)

    def test_fifo_swap_rejected_without_hang(self):
        hook = self.work/'hook.c'; lib = self.work/'hook.so'
        hook.write_text(HOOK)
        subprocess.run(['clang','-shared','-fPIC',str(hook),'-ldl','-o',str(lib)],
                       check=True, capture_output=True, timeout=15)
        for kind in ('table','append'):
            with self.subTest(kind=kind):
                target = self.work/(kind+'.txt'); old = self.work/(kind+'.old'); mark = self.work/(kind+'.fired')
                target.write_text('a\n' if kind == 'table' else 'old\n')
                listing = (f'write a table\n  "{target}"\n  "b"\n' if kind == 'table'
                           else f'append\n  "{target}"\n  "new"\n')
                exe = self.build(kind, listing)
                env = {**os.environ,'LD_PRELOAD':str(lib),'SWAP_TARGET':str(target),
                       'SWAP_OLD':str(old),'SWAP_MARK':str(mark)}
                control = self.run_bin(exe, env)
                self.assertTrue(mark.exists(), 'hook did not fire in control run')
                self.assertEqual(control.returncode, 0, control)
                mark.unlink(); target.write_text('a\n' if kind == 'table' else 'old\n')
                attack = self.run_bin(exe, {**env,'SWAP_NOW':'1'})
                self.assertTrue(mark.exists(), 'hook did not fire in swap run')
                self.assertNotEqual(attack.returncode, 0, attack)
                self.assertTrue(target.is_fifo() if hasattr(target,'is_fifo') else not target.is_file())

if __name__ == '__main__':
    unittest.main()
