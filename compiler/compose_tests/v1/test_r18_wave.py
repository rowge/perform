#!/usr/bin/env python3
"""Behavioral regressions for R18 file publication and external tools."""
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
for directory in (str(ROOT / "reader"), str(ROOT / "compiler")):
    if directory not in sys.path:
        sys.path.insert(0, directory)
from compose_tests.v1 import test_d, test_r16_wave, test_r17_wave  # noqa: E402


def retry_src(dest, archive, count=3):
    return ('do several at once\n  1\n  repeat\n    "one"\n'
            f'    retry a step\n      {count}\n      zip and unzip\n'
            f'        unzip\n        "{dest}"\n        "{archive}"\n')


# A single hook covers both regular and symbolic-link publish, including renameat2.
PUBLISH_HOOK = r'''
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
static char first[16];
static int member(const char *d) { return !strcmp(d,"s1") || !strcmp(d,"s2"); }
static int publish(const char *src, const char *dst) {
    const char *s = strrchr(src, '/'); s = s ? s+1 : src;
    const char *d = strrchr(dst, '/'); d = d ? d+1 : dst;
    if (strstr(s, ".perform-unzip-backup-") && first[0] && !strcmp(d, first)
        && getenv("R18_ROLLBACK_FAIL")) { errno = EIO; return -1; }
    if (strstr(s, ".perform-unzip-") && !strstr(s, "backup") && member(d)) {
        if (!first[0]) { snprintf(first,sizeof first,"%s",d); return 0; }
        if (strcmp(d, first)) {
            const char *m = getenv("R18_FIRST");
            if (m) { int fd=open(m,O_WRONLY|O_CREAT|O_TRUNC,0600);
                if(fd>=0){(void)write(fd,first,strlen(first));close(fd);} }
            m = getenv("R18_ATTEMPTS");
            if (m) { int fd = open(m, O_WRONLY|O_CREAT|O_APPEND, 0600);
                if (fd >= 0) { (void)write(fd, "1\n", 2); close(fd); } }
            errno = EACCES; return -1;
        }
    }
    return 0;
}
int rename(const char*a,const char*b) { static int(*f)(const char*,const char*);
    if(!f) f=dlsym(RTLD_NEXT,"rename"); if(publish(a,b))return -1;return f(a,b); }
int renameat(int a,const char*b,int c,const char*d) { static int(*f)(int,const char*,int,const char*);
    if(!f) f=dlsym(RTLD_NEXT,"renameat"); if(publish(b,d))return -1;return f(a,b,c,d); }
int renameat2(int a,const char*b,int c,const char*d,unsigned int e) {
    static int(*f)(int,const char*,int,const char*,unsigned int);
    if(!f) f=dlsym(RTLD_NEXT,"renameat2"); if(publish(b,d))return -1;return f(a,b,c,d,e); }
'''

BACKUP_HOOK = r'''
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
static int race(const char *dst) {
    if (!strstr(dst, ".perform-unzip-backup-")) return 0;
    int fd=open(dst,O_WRONLY|O_CREAT|O_EXCL,0600);
    if(fd>=0){(void)write(fd,"THIRD_PARTY_DATA",16);close(fd);}
    FILE *m=fopen(getenv("R18_RACES"),"a");if(m){fprintf(m,"%s\n",dst);fclose(m);}
    errno=EEXIST;return -1;
}
int link(const char*a,const char*b){static int(*f)(const char*,const char*);
    if(!f)f=dlsym(RTLD_NEXT,"link");
    if(strstr(b,".perform-unzip-backup-")){
        if(getenv("R18_EXDEV")){errno=EXDEV;return -1;}return race(b);
    }return f(a,b);}
int linkat(int a,const char*b,int c,const char*d,int e){static int(*f)(int,const char*,int,const char*,int);
    if(!f)f=dlsym(RTLD_NEXT,"linkat");
    if(strstr(d,".perform-unzip-backup-")){
        if(getenv("R18_EXDEV")){errno=EXDEV;return -1;}return race(d);
    }return f(a,b,c,d,e);}
int symlink(const char*a,const char*b){static int(*f)(const char*,const char*);
    if(!f)f=dlsym(RTLD_NEXT,"symlink");
    if(strstr(b,".perform-unzip-backup-"))return race(b);return f(a,b);}
'''

EINTR_HOOK = r'''
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
static int rd, sy;
static char first[32];
static int fail_second(const char *src,const char *dst){
    if(!strstr(src,".perform-unzip-") || strstr(src,"backup") ||
       (strcmp(dst,"lnk") && strcmp(dst,"second.txt"))) return 0;
    if(!first[0]){snprintf(first,sizeof first,"%s",dst);return 0;}
    if(strcmp(first,dst)){errno=EACCES;return 1;}
    return 0;
}
static void mark(const char *s){FILE*f=fopen(getenv("R18_EINTR_MARK"),"a");if(f){fputs(s,f);fclose(f);}}
int link(const char*a,const char*b){(void)a;(void)b;errno=EXDEV;return -1;}
int linkat(int a,const char*b,int c,const char*d,int e){(void)a;(void)b;(void)c;(void)d;(void)e;errno=EXDEV;return -1;}
ssize_t readlink(const char*a,char*b,size_t n){static ssize_t(*f)(const char*,char*,size_t);
    if(!f)f=dlsym(RTLD_NEXT,"readlink");
    if(!rd && strstr(a,"/lnk")){rd=1;mark("R");errno=EINTR;return -1;}return f(a,b,n);}
int symlink(const char*a,const char*b){static int(*f)(const char*,const char*);
    if(!f)f=dlsym(RTLD_NEXT,"symlink");
    if(!sy && strstr(b,".perform-unzip-backup-")){sy=1;mark("S");errno=EINTR;return -1;}return f(a,b);}
int renameat(int a,const char*b,int c,const char*d){static int(*f)(int,const char*,int,const char*);
    if(!f)f=dlsym(RTLD_NEXT,"renameat");
    if(fail_second(b,d))return -1;return f(a,b,c,d);}
int renameat2(int a,const char*b,int c,const char*d,unsigned int e){static int(*f)(int,const char*,int,const char*,unsigned int);
    if(!f)f=dlsym(RTLD_NEXT,"renameat2");
    if(fail_second(b,d))return -1;return f(a,b,c,d,e);}
'''


class TestR18Wave(test_d.StageDTestBase):
    setUp = test_r17_wave.TestR17Wave.setUp
    prepare = test_r17_wave.TestR17Wave.prepare
    run_src = test_r17_wave.TestR17Wave.run_src
    so = test_r17_wave.TestR17Wave.so
    unzip_src = test_r17_wave.TestR17Wave.unzip_src
    pair = test_r17_wave.TestR17Wave.pair

    def test_01_r18_1_incomplete_rollback_stops_retry(self):
        for rollback in (False, True):
            with self.subTest(rollback=rollback):
                dest = self.base / ('bad' if rollback else 'clean'); dest.mkdir()
                for n in (1, 2): (dest / f'f{n}.txt').write_bytes(f'ORIG_F{n}'.encode())
                tgz = self.base / (dest.name + '.tgz')
                test_r16_wave.make_tgz(tgz, [('f1.txt', b'NEW_F1', 0o644, None),
                                              ('f2.txt', b'NEW_F2', 0o644, None)])
                mark = self.base / (dest.name + '.attempts')
                worker = self.base / (dest.name + '.exit')
                env = dict(self.env, LD_PRELOAD=str(self.so('r17_hook', test_r17_wave.RENAME_HOOK)),
                           R17_ATTEMPTS=str(mark), R17_EXIT_MARK=str(worker),
                           R17_MARK=str(self.base / (dest.name + '.first')))
                if rollback: env['R17_ROLLBACK_FAIL'] = '1'
                r = self.run_src(retry_src(dest, tgz, 2), env=env)
                self.assertIn(b'zip and unzip could not unpack', r.stderr)
                self.assertEqual(len(mark.read_text().splitlines()), 1 if rollback else 2)
                # compose_runtime.c:5813 returns AT_ONCE_NO_REPLAY ('2') ahead of AT_ONCE_COMMITTED_OK ('4')
                # when incomplete rollback increments no_replay_active.
                self.assertEqual(worker.read_text(), '2' if rollback else '0')
                backups = list(dest.glob('.perform-unzip-backup-*'))
                self.assertEqual(len(backups), 1 if rollback else 0)
                if rollback:
                    first = Path((self.base / (dest.name + '.first')).read_text())
                    self.assertEqual(backups[0].read_bytes(), f'ORIG_{first.stem.upper()}'.encode())
                else:
                    for n in (1, 2): self.assertEqual((dest / f'f{n}.txt').read_bytes(), f'ORIG_F{n}'.encode())

    def test_02_r18_2_symlink_publish_sets_member_committed_and_stops_retry(self):
        so = self.so('publish', PUBLISH_HOOK)
        for rollback in (False, True):
            with self.subTest(rollback=rollback):
                dest = self.base / ('sym_bad' if rollback else 'sym_clean'); dest.mkdir()
                for n in (1, 2): (dest / f's{n}').symlink_to(f'/tmp/r18_orig_{n}')
                tgz = self.base / (dest.name + '.tgz')
                test_r16_wave.make_tgz(tgz, [(f's{n}', None, 0o777, f'/tmp/r18_new_{n}') for n in (1, 2)])
                mark = self.base / (dest.name + '.attempts')
                worker = self.base / (dest.name + '.exit')
                first_mark = self.base / (dest.name + '.first')
                env = dict(self.env, LD_PRELOAD=str(so), R18_ATTEMPTS=str(mark),
                           R18_FIRST=str(first_mark), R17_EXIT_MARK=str(worker))
                # The waitpid wrapper records the worker status.
                env['LD_PRELOAD'] = f'{so} {self.so("wait_hook", test_r17_wave.RENAME_HOOK)}'
                if rollback: env['R18_ROLLBACK_FAIL'] = '1'
                r = self.run_src(retry_src(dest, tgz, 2), env=env)
                self.assertIn(b'zip and unzip could not unpack', r.stderr)
                self.assertEqual(len(mark.read_text().splitlines()), 1 if rollback else 2)
                # compose_runtime.c:5813 returns AT_ONCE_NO_REPLAY ('2') ahead of AT_ONCE_COMMITTED_OK ('4')
                # when incomplete rollback increments no_replay_active.
                self.assertEqual(worker.read_text(), '2' if rollback else '0')
                backups = list(dest.glob('.perform-unzip-backup-*'))
                self.assertEqual(len(backups), 1 if rollback else 0)
                if rollback:
                    first = first_mark.read_text()
                    self.assertEqual(os.readlink(backups[0]),
                                     f'/tmp/r18_orig_{first[1:]}')
                else:
                    for n in (1, 2): self.assertEqual(os.readlink(dest / f's{n}'), f'/tmp/r18_orig_{n}')

    def test_03_r18_3_zip_backup_eexist_preserves_third_party_file(self):
        so = self.so('backup', BACKUP_HOOK)
        for symbolic in (False, True):
            with self.subTest(symbolic=symbolic):
                dest = self.base / f'race_{symbolic}'; dest.mkdir()
                target = dest / 'target'
                if symbolic: target.symlink_to('/tmp/r18_old')
                else: target.write_bytes(b'OLD')
                tgz = self.base / f'race_{symbolic}.tgz'
                test_r16_wave.make_tgz(tgz, [('target', None, 0o777, '/tmp/r18_new') if symbolic
                                              else ('target', b'NEW', 0o644, None)])
                marker = self.base / f'races_{symbolic}'
                env = dict(self.env, LD_PRELOAD=str(so), R18_RACES=str(marker))
                if symbolic: env['R18_EXDEV'] = '1'
                r = self.run_src(self.unzip_src(dest, tgz), env=env)
                self.assertEqual(r.returncode == 0, not symbolic, r.stderr)
                if symbolic: self.assertEqual(os.readlink(target), '/tmp/r18_old')
                else: self.assertEqual(target.read_bytes(), b'NEW')
                paths = [Path(p) for p in marker.read_text().splitlines()]
                self.assertTrue(paths)
                for path in paths: self.assertEqual(path.read_bytes(), b'THIRD_PARTY_DATA')

    def test_04_r18_4_unzip_new_regular_file_uses_umask(self):
        for mask, expected in ((0o022, 0o644), (0o077, 0o600)):
            with self.subTest(mask=mask):
                dest = self.base / f'mode_{mask}'; dest.mkdir()
                tgz = self.base / f'mode_{mask}.tgz'
                test_r16_wave.make_tgz(tgz, [('new', b'NEW', 0o777, None)])
                cmd = self.prepare(self.unzip_src(dest, tgz))
                r = subprocess.run(cmd, cwd=self.base, env=self.env, umask=mask, capture_output=True, timeout=20)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(stat.S_IMODE((dest / 'new').stat().st_mode), expected)
        dest = self.base / 'existing'; dest.mkdir()
        existing = dest / 'old'; existing.write_bytes(b'OLD'); existing.chmod(0o640)
        tgz = self.base / 'existing.tgz'
        test_r16_wave.make_tgz(tgz, [('old', b'NEW', 0o777, None)])
        r = subprocess.run(self.prepare(self.unzip_src(dest, tgz)), cwd=self.base, env=self.env,
                           umask=0o022, capture_output=True, timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(stat.S_IMODE(existing.stat().st_mode), 0o640)

    def test_05_r18_5_zip_backup_symlink_retries_eintr(self):
        dest = self.base / 'eintr'; dest.mkdir()
        (dest / 'lnk').symlink_to('/tmp/r18_original')
        tgz = self.base / 'eintr.tgz'
        test_r16_wave.make_tgz(tgz, [('lnk', None, 0o777, '/tmp/r18_new'),
                                      ('second.txt', b'NEW', 0o644, None)])
        marker = self.base / 'eintr_mark'
        env = dict(self.env, LD_PRELOAD=str(self.so('eintr_hook', EINTR_HOOK)), R18_EINTR_MARK=str(marker))
        r = self.run_src(self.unzip_src(dest, tgz), env=env)
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(os.readlink(dest / 'lnk'), '/tmp/r18_original')
        self.assertEqual(list(dest.glob('.perform-unzip-backup-*')), [])
        self.assertEqual(sorted(marker.read_text()), ['R', 'S'])

    def test_06_r18_6_j1_publish_temp_at_cleans_up_when_split_fails(self):
        source = (ROOT / 'compiler/runtime/commands.inc').read_text()
        start = source.index('static int j1_publish_temp_at_id(const char *')
        end = source.index('\nstatic int j1_publish_temp(', start)
        function = source[start:end]
        # The publish path removes the displaced entry through this helper.
        helper_start = source.index('static void j1_unlink_temp_at_id(')
        helper_end = source.index('\n}\n', helper_start) + 3
        function = source[helper_start:helper_end] + function
        c = self.base / 'split.c'; binary = self.base / 'split'
        c.write_text('''#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <linux/fs.h>
#include <stdlib.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <unistd.h>
#include <string.h>
struct j1_target { char *resolved; char *parent_dir; int exists; dev_t dev; ino_t ino; mode_t mode; dev_t parent_dev; ino_t parent_ino; };
static int member_committed;
static int j1_split_parent_leaf(const char*p,char**a,char**b){(void)p;*a=NULL;*b=NULL;errno=EINVAL;return -1;}
static int j1_revalidate(const char*p,const struct j1_target*t,int f){(void)p;(void)t;(void)f;return 0;}
''' + function + '''
int main(int argc,char**argv){if(argc!=2)return 10;int fd=open(argv[1],O_RDONLY|O_DIRECTORY);if(fd<0)return 11;
int tmp=openat(fd,".perform-test",O_WRONLY|O_CREAT|O_EXCL,0600);if(tmp<0)return 12;close(tmp);
struct j1_target t={0};t.resolved="/unused/dest";t.parent_dir=argv[1];
int rc=j1_publish_temp_at("/unused/dest",&t,fd,".perform-test",0);
int exists=faccessat(fd,".perform-test",F_OK,0)==0;close(fd);return rc==-1&&!exists?0:13;}
''')
        build = subprocess.run([os.environ.get('CC', 'cc'), '-std=gnu11', str(c), '-o', str(binary)], capture_output=True)
        self.assertEqual(build.returncode, 0, build.stderr)
        r = subprocess.run([binary, self.base], capture_output=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse((self.base / '.perform-test').exists())

    def test_07_r18_7_external_tools_dir_rename_race(self):
        bindir = self.base / 'bin'; bindir.mkdir()
        env = dict(self.env, PATH=str(bindir) + os.pathsep + self.env['PATH'])
        adapter = '''#!{python}
import os, pathlib, sys
args=sys.argv[1:]
kind=pathlib.Path(sys.argv[0]).name
if kind=='curl':
    pathlib.Path(os.environ['R18_ARGS']).write_text('\\n'.join(args))
    output=args[args.index('--output')+1]
    status=os.environ.get('R18_STATUS','200')
elif kind=='tar':
    output=args[args.index('-czf')+1]
else:
    output=args[-1]
p=pathlib.Path(output)
parent=pathlib.Path(os.environ['R18_PARENT'])
if os.environ.get('R18_MOVE')=='1':
    parent.rename(str(parent)+'.old')
    parent.mkdir()
with p.open('wb') as f: written=f.write(b'BODY')
pathlib.Path(os.environ['R18_WRITTEN']).write_text(str(written)+':'+p.read_bytes().hex())
if kind=='curl': sys.stdout.write(status)
'''.format(python=sys.executable)
        for name in ('curl', 'tar', 'magick'):
            script = bindir / name; script.write_text(adapter); script.chmod(0o755)

        def assert_no_temps(directory):
            self.assertEqual([p.name for p in directory.iterdir() if p.name.startswith('.perform-')], [])

        # Each tool writes to its staged path after the directory moves.
        for kind in ('curl', 'tar', 'magick'):
            with self.subTest(kind=kind):
                parent = self.base / f'{kind}_D'; parent.mkdir()
                old = Path(str(parent) + '.old')
                output = parent / 'out.bin'
                if kind == 'curl':
                    src = f'download to a file\n  "http://127.0.0.1/x"\n  "{output}"\n  2\n'
                elif kind == 'tar':
                    tree = self.base / 'tree'; tree.mkdir(exist_ok=True)
                    (tree / 'file').write_bytes(b'INPUT')
                    src = f'zip and unzip\n  zip\n  "{tree}"\n  "{output}"\n'
                else:
                    image = self.base / 'input.png'; image.write_bytes(b'INPUT')
                    src = f'resize an image\n  "{image}"\n  "{output}"\n  10\n  10\n'
                args = self.base / f'{kind}_args'
                written = self.base / f'{kind}_written'
                runenv = dict(env, R18_PARENT=str(parent), R18_MOVE='1',
                              R18_ARGS=str(args), R18_WRITTEN=str(written))
                r = self.run_src(src, env=runenv)
                self.assertNotEqual(r.returncode, 0, r.stderr)
                self.assertEqual(written.read_text(), '4:424f4459')
                self.assertEqual(list(parent.iterdir()), [])
                assert_no_temps(old)
                if kind == 'curl':
                    argv = args.read_text().splitlines()
                    self.assertNotIn('-L', argv)
                    self.assertNotIn('--location', argv)

        # A non-2xx status cannot replace existing data or leave a temp file.
        for status in ('301', '302', '404'):
            with self.subTest(status=status):
                parent = self.base / f'http_{status}'; parent.mkdir()
                output = parent / 'out.bin'; output.write_bytes(b'KEEP')
                src = f'download to a file\n  "http://127.0.0.1/{status}"\n  "{output}"\n  2\n'
                runenv = dict(env, R18_PARENT=str(parent), R18_MOVE='0', R18_STATUS=status,
                              R18_ARGS=str(self.base / f'args_{status}'),
                              R18_WRITTEN=str(self.base / f'written_{status}'))
                r = self.run_src(src, env=runenv)
                self.assertNotEqual(r.returncode, 0, r.stderr)
                self.assertEqual(output.read_bytes(), b'KEEP')
                assert_no_temps(parent)


if __name__ == '__main__':
    unittest.main()
