#!/usr/bin/env python3
"""PER-129 service regressions."""
import io
import os
from pathlib import Path
import select
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[3]
SCRATCH = ROOT.parent / 'scratch'

class ServicesCore(unittest.TestCase):
    def setUp(self):
        SCRATCH.mkdir(exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(dir=SCRATCH)
        self.addCleanup(self.tmp.cleanup)
        self.p = Path(self.tmp.name)

    def build(self, name, listing):
        src = self.p / (name + '.perform')
        src.write_text(listing)
        r = subprocess.run([sys.executable, str(ROOT / 'compiler/compile.py'), str(src)],
                           capture_output=True, text=True, timeout=35, cwd=self.p,
                           env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'})
        self.assertEqual(r.returncode, 0, r.stderr)
        return self.p / name

    def run_bin(self, exe, env=None):
        return subprocess.run([str(exe)], capture_output=True, timeout=20, env=env)

    def archive(self, name, entries):
        path = self.p / name
        with tarfile.open(path, 'w:gz') as tf:
            for filename, data, link in entries:
                info = tarfile.TarInfo(filename)
                if link is not None:
                    info.type = tarfile.SYMTYPE; info.linkname = link
                    tf.addfile(info)
                elif data is None:
                    info.type = tarfile.DIRTYPE; info.mode = 0o755; tf.addfile(info)
                else:
                    info.size = len(data); tf.addfile(info, io.BytesIO(data))
        return path

    def test_symlink_chain_escape(self):
        archive = self.archive('chain.tgz', [('sub', None, None),
            ('sub/a', None, '..'), ('sub/b', None, 'a/../outside')])
        dest = self.p / 'dest'
        exe = self.build('unzip', f'zip and unzip\n  unzip\n  "{dest}"\n  "{archive}"\n')
        r = self.run_bin(exe)
        self.assertEqual(r.returncode, 1, r)
        self.assertIn(b'could not unpack', r.stderr)
        self.assertFalse((dest / 'sub/b').is_symlink())
        safe = self.archive('safe.tgz', [('sub', None, None), ('sub/file', b'data', None),
                                         ('sub/link', None, 'file')])
        ok = self.build('safe', f'zip and unzip\n  unzip\n  "{self.p / "safe-dest"}"\n  "{safe}"\n')
        self.assertEqual(self.run_bin(ok).returncode, 0)

    def test_swapped_destination_directory(self):
        archive = self.archive('data.tgz', [('sub', None, None), ('sub/data', b'data', None)])
        dest = self.p / 'dest'; (dest / 'sub').mkdir(parents=True)
        victim = self.p / 'victimdir'; victim.mkdir()
        exe = self.build('unzip', f'zip and unzip\n  unzip\n  "{dest}"\n  "{archive}"\n')
        hook = self.p / 'swap.c'; lib = self.p / 'swap.so'; marker = self.p / 'fired'
        hook.write_text(r'''#define _GNU_SOURCE
#include <dlfcn.h>
#include <fcntl.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#include <stdarg.h>
int openat(int dirfd, const char *name, int flags, ...) {
    static int (*real_openat)(int,const char*,int,...);
    if (!real_openat) real_openat=dlsym(RTLD_NEXT,"openat");
    mode_t mode=0; if(flags & O_CREAT) {va_list ap; va_start(ap,flags); mode=va_arg(ap,int); va_end(ap);}
    int fd=real_openat(dirfd,name,flags,mode);
    if(fd>=0 && !strcmp(name,"sub") && (flags&O_DIRECTORY) && getenv("SWAP_DEST")) {
        char *dest=getenv("SWAP_DEST"), *mark=getenv("SWAP_MARK");
        struct stat a,b;
        if(fstat(dirfd,&a)==0 && stat(dest,&b)==0 && a.st_ino==b.st_ino && a.st_dev==b.st_dev) {
            int m=open(mark,O_CREAT|O_WRONLY,0600); if(m>=0) close(m);
            if(getenv("SWAP_NOW")) { char old[4096],path[4096];
                snprintf(old,sizeof old,"%s/sub-old",dest); snprintf(path,sizeof path,"%s/sub",dest);
                rename(path,old); symlink("../victimdir",path);
            }
        }
    }
    return fd;
}
int openat64(int dirfd, const char *name, int flags, ...) {
    mode_t mode=0; if(flags & O_CREAT) {va_list ap; va_start(ap,flags); mode=va_arg(ap,int); va_end(ap);}
    return openat(dirfd,name,flags,mode);
}
int __openat_2(int dirfd, const char *name, int flags) { return openat(dirfd,name,flags); }
int __openat64_2(int dirfd, const char *name, int flags) { return openat(dirfd,name,flags); }
'''.replace('#include <stdarg.h>', '#include <stdarg.h>\n#include <stdio.h>'))
        cc = subprocess.run(['clang', '-shared', '-fPIC', str(hook), '-o', str(lib), '-ldl'],
                            capture_output=True, text=True, timeout=20)
        self.assertEqual(cc.returncode, 0, cc.stderr)
        env = {**os.environ, 'LD_PRELOAD': str(lib), 'SWAP_DEST': str(dest), 'SWAP_MARK': str(marker)}
        control = self.run_bin(exe, env)
        self.assertEqual(control.returncode, 0, control)
        self.assertTrue(marker.exists(), f'hook did not fire in control run: {control}')
        self.assertEqual((dest/'sub/data').read_bytes(), b'data')
        (dest/'sub/data').unlink(); marker.unlink()
        r = self.run_bin(exe, {**env, 'SWAP_NOW': '1'})
        self.assertTrue(marker.exists(), 'hook did not fire in attack run')
        self.assertFalse((victim/'data').exists(), r)
        self.assertNotEqual(r.returncode, 0, r)

    def test_watch_same_size_rewrite(self):
        folder = self.p/'watched'; folder.mkdir(); item=folder/'item'; item.write_bytes(b'old')
        exe = self.build('watch', f'watch a path\n  1\n  "{folder}"\n  hand back a result\n    "changed"\n')
        proc = subprocess.Popen([str(exe)], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            time.sleep(1.2)
            self.assertIsNone(proc.poll())
            item.write_bytes(b'new')
            ready,_,_ = select.select([proc.stdout], [], [], 5)
            self.assertTrue(ready, 'same-size rewrite had no event')
            self.assertEqual(os.read(proc.stdout.fileno(), 4096), b'changed\n')
        finally:
            proc.terminate()
            try: proc.communicate(timeout=3)
            except subprocess.TimeoutExpired: proc.kill(); proc.communicate(timeout=3)

    def test_change_id_output(self):
        db=self.p/'rows.db'
        with sqlite3.connect(db) as c:
            c.execute('CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT)')
            c.execute("INSERT INTO items VALUES (1,'Ada')")
        exe=self.build('change', f'change a row\n  "{db}"\n  "items"\n  "id"\n  "1"\n  "id"\n  "9"\n')
        r=self.run_bin(exe)
        self.assertEqual((r.returncode,r.stdout,r.stderr), (0,b'9\n',b''))
        with sqlite3.connect(db) as c:
            self.assertEqual(c.execute('SELECT id FROM items').fetchall(), [(9,)])

    def test_find_deleted_between_count_and_fetch(self):
        db=self.p/'rows.db'
        with sqlite3.connect(db) as c:
            c.execute('CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT)')
            c.execute("INSERT INTO items VALUES (1,'Ada')")
        exe=self.build('find', f'find a row\n  "{db}"\n  "items"\n  "id"\n  "1"\n')
        bindir=self.p/'bin'; bindir.mkdir(); marker=self.p/'deleted'
        wrapper=bindir/'sqlite3'
        wrapper.write_text('''#!/usr/bin/python3
import os,sqlite3,subprocess,sys
script=sys.stdin.buffer.read()
if b'COUNT(*) OVER()' in script:
    if os.environ['RACE_MODE']=='delete':
        with sqlite3.connect(os.environ['RACE_DB']) as c: c.execute('DELETE FROM items WHERE id=1')
    open(os.environ['RACE_MARK'],'w').close()
r=subprocess.run(['/usr/bin/sqlite3',*sys.argv[1:]],input=script,capture_output=True)
sys.stdout.buffer.write(r.stdout); sys.stderr.buffer.write(r.stderr)
if b'SELECT COUNT(*) FROM' in script and b'items' in script and r.returncode==0:
    if os.environ['RACE_MODE']=='delete':
        with sqlite3.connect(os.environ['RACE_DB']) as c: c.execute('DELETE FROM items WHERE id=1')
    open(os.environ['RACE_MARK'],'w').close()
sys.exit(r.returncode)
'''); wrapper.chmod(0o755)
        env={**os.environ,'PATH':str(bindir)+':'+os.environ.get('PATH',''),
             'RACE_DB':str(db),'RACE_MARK':str(marker),'RACE_MODE':'control'}
        control=self.run_bin(exe,env)
        self.assertTrue(marker.exists(), 'sqlite wrapper did not fire in control run')
        self.assertEqual((control.returncode,control.stdout,control.stderr),(0,b'1\nAda\n',b''))
        marker.unlink()
        env['RACE_MODE']='delete'
        r=self.run_bin(exe,env)
        self.assertTrue(marker.exists(), 'sqlite wrapper did not fire')
        self.assertEqual((r.returncode,r.stdout,r.stderr),(0,b'',b''))
        self.assertEqual(self.run_bin(exe).stdout,b'')

if __name__ == '__main__':
    unittest.main()
