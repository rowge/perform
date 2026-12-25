#!/usr/bin/env python3
"""R20 filesystem, tool lookup, and child process regressions."""
import os
import re
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
for directory in (str(ROOT / 'reader'), str(ROOT / 'compiler')):
    if directory not in sys.path:
        sys.path.insert(0, directory)
from compose_tests.v1 import test_d, test_r17_wave  # noqa: E402

FSTAT_HOOK = r'''
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
static int failed_fd=-1;
static int matched;
static void logfd(const char *tag,int fd) {
    const char *p=getenv("R20_LOG"); if(!p)return;
    int saved=errno, out=open(p,O_WRONLY|O_CREAT|O_APPEND,0600);
    if(out>=0){char b[80];int n=snprintf(b,sizeof b,"%s=%d\n",tag,fd);
        if(n>0){(void)write(out,b,(size_t)n);}close(out);}errno=saved;
}
int fstat(int fd,struct stat *st) {
    static int(*real)(int,struct stat*);
    if(!real)real=dlsym(RTLD_NEXT,"fstat");
    const char *prefix=getenv("R20_PREFIX");
    if(failed_fd<0 && prefix){char proc[64],path[4096];
        snprintf(proc,sizeof proc,"/proc/self/fd/%d",fd);
        ssize_t n=readlink(proc,path,sizeof path-1);
        if(n>=0){path[n]=0;const char *leaf=strrchr(path,'/');leaf=leaf?leaf+1:path;
            if(strncmp(leaf,prefix,strlen(prefix))==0 && ++matched > (getenv("R20_SKIP") ? atoi(getenv("R20_SKIP")) : 0)){failed_fd=fd;
                logfd("FAILED_FD",fd);errno=EIO;return -1;}}}
    return real(fd,st);
}
int close(int fd) {
    static int(*real)(int);if(!real)real=dlsym(RTLD_NEXT,"close");
    if(fd==failed_fd)logfd("CLOSED_FD",fd);
    return real(fd);
}
int link(const char *a,const char *b) {
    static int(*real)(const char*,const char*);if(!real)real=dlsym(RTLD_NEXT,"link");
    if(getenv("R20_LINK_FAIL") && strstr(b,".perform-unzip-backup-")){errno=EPERM;return -1;}
    return real(a,b);
}
'''

WORK_HOOK = r'''
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
static int fired;
static void marker(int fd,const char *leaf) {
    int dir=openat(fd,leaf,O_RDONLY|O_DIRECTORY);
    if(dir>=0){int f=openat(dir,"victim.txt",O_WRONLY|O_CREAT|O_EXCL,0600);
        if(f>=0){(void)write(f,"VICTIM",6);close(f);}close(dir);}
}
int mkdirat(int fd,const char *name,mode_t mode) {
    static int(*real)(int,const char*,mode_t);if(!real)real=dlsym(RTLD_NEXT,"mkdirat");
    const char *kind=getenv("R20_WORK");
    if(kind && strstr(name,".perform-img-dir-") && !fired){
        if(!strcmp(kind,"eexist")){fired=1;if(real(fd,name,0700)==0)marker(fd,name);errno=EEXIST;return -1;}
        if(!strcmp(kind,"deny")){fired=1;errno=EACCES;return -1;}}
    return real(fd,name,mode);
}
static void r20_maybe_swap(int fd,const char *name) {
    const char *kind=getenv("R20_WORK");
    if(kind && !strcmp(kind,"swap") && !fired && strstr(name,".perform-img-dir-")){
        fired=1;char aside[128];snprintf(aside,sizeof aside,"%s.aside",name);
        if(renameat(fd,name,fd,aside)==0 && mkdirat(fd,name,0755)==0)marker(fd,name);
    }
}
int openat(int fd,const char *name,int flags,...) {
    static int(*real)(int,const char*,int,...);if(!real)real=dlsym(RTLD_NEXT,"openat");
    r20_maybe_swap(fd,name);
    return real(fd,name,flags,0600);
}
int __openat_2(int fd,const char *name,int flags) {
    static int(*real)(int,const char*,int);if(!real)real=dlsym(RTLD_NEXT,"__openat_2");
    r20_maybe_swap(fd,name);
    return real(fd,name,flags);
}
'''


class R20Helpers:
    setUp = test_r17_wave.TestR17Wave.setUp
    prepare = test_r17_wave.TestR17Wave.prepare
    run_src = test_r17_wave.TestR17Wave.run_src
    unzip_src = test_r17_wave.TestR17Wave.unzip_src
    pair = test_r17_wave.TestR17Wave.pair

    def so(self, name, code):
        src = self.base / (name + '.c'); out = self.base / (name + '.so')
        src.write_text(code)
        cc = subprocess.run(['gcc', '-shared', '-fPIC', '-O2', '-Wall', '-Wextra',
                             '-Werror', '-o', str(out), str(src), '-ldl'], capture_output=True)
        self.assertEqual(cc.returncode, 0, cc.stderr)
        return out

    def preload(self, so, **extra):
        env = dict(self.env)
        prev = env.get('LD_PRELOAD', '')
        env['LD_PRELOAD'] = f'{so}:{prev}' if prev else str(so)
        env.update(extra)
        return env

    def resize(self, dest):
        image = self.base / 'input.png'; image.write_bytes(b'INPUT')
        return f'resize an image\n  "{image}"\n  "{dest}"\n  10\n  10\n'

    def download(self, dest):
        return f'download to a file\n  "http://127.0.0.1/x"\n  "{dest}"\n  2\n'

    def zip(self, dest):
        tree = self.base / 'tree'; tree.mkdir(exist_ok=True)
        (tree / 'file.txt').write_bytes(b'BODY')
        return f'zip and unzip\n  zip\n  "{tree}"\n  "{dest}"\n'

    def temps(self, folder, prefix):
        return sorted(p.name for p in folder.iterdir() if p.name.startswith(prefix))

    def tool(self, name, body):
        bindir = self.base / 'bin'; bindir.mkdir(exist_ok=True)
        path = bindir / name
        path.write_text(f'#!{sys.executable}\n' + body)
        path.chmod(0o755)
        return dict(self.env, PATH=str(bindir) + os.pathsep + self.env['PATH'])



class TestR20Wave(R20Helpers, test_d.StageDTestBase):
    def test_01_r20_1_nested_sidecar_cleanup(self):
        env = self.tool('magick', 'import pathlib,sys\np=pathlib.Path(sys.argv[-1]);p.write_bytes(b"IMAGE")\nq=pathlib.Path("sidecar");q.mkdir();(q/"frame.png").write_bytes(b"FRAME")\n')
        dest = self.base / 'dest'; dest.mkdir()
        r = self.run_src(self.resize(dest / 'out.png'), env=env)
        self.assertNotEqual(r.returncode, 0, r.stderr)
        self.assertIn(b'could not write', r.stderr)
        self.assertEqual(self.temps(dest, '.perform-img-'), [])
        deep = self.base / 'deep'; deep.mkdir()
        body = 'import pathlib,sys\np=pathlib.Path(sys.argv[-1]);p.write_bytes(b"IMAGE")\nq=pathlib.Path("sidecar")\nfor i in range(18): q=q/str(i);q.mkdir(parents=True,exist_ok=True)\n(q/"frame.png").write_bytes(b"FRAME")\n'
        env = self.tool('magick', body)
        r = self.run_src(self.resize(deep / 'out.png'), env=env)
        self.assertNotEqual(r.returncode, 0, r.stderr)
        self.assertIn(b'could not write', r.stderr)
        # remove_dir_contents_at() enforces an intentional depth >= 16 ELOOP cap,
        # so an 18-level sidecar tree stops safely with .perform-img-dir-* remaining.
        self.assertEqual(len(self.temps(deep, '.perform-img-')), 1)
        mid = self.base / 'mid'; mid.mkdir()
        body_mid = 'import pathlib,sys\np=pathlib.Path(sys.argv[-1]);p.write_bytes(b"IMAGE")\nq=pathlib.Path("sidecar")\nfor i in range(14): q=q/str(i);q.mkdir(parents=True,exist_ok=True)\n(q/"frame.png").write_bytes(b"FRAME")\n'
        r_mid = self.run_src(self.resize(mid / 'out.png'), env=self.tool('magick', body_mid))
        self.assertNotEqual(r_mid.returncode, 0, r_mid.stderr)
        self.assertIn(b'could not write', r_mid.stderr)
        self.assertEqual(self.temps(mid, '.perform-img-'), [])

    def test_02_r20_2_save_a_row_fstat_fail_closes_fd_and_cleans_temp(self):
        dest = self.base / 'dbdir'; dest.mkdir(); log = self.base / 'db.log'
        env = self.preload(self.so('fstat', FSTAT_HOOK),
                   R20_PREFIX='.perform-db-', R20_LOG=str(log))
        src = f'save a row\n  "{dest / "db.sqlite"}"\n  "items"\n  "name"\n  "a"\n'
        r = self.run_src(src, env=env)
        self.assertNotEqual(r.returncode, 0, r.stderr)
        lines = log.read_text().splitlines()
        failed = [x.split('=')[1] for x in lines if x.startswith('FAILED_FD=')]
        closed = [x.split('=')[1] for x in lines if x.startswith('CLOSED_FD=')]
        self.assertEqual(len(failed), 1, lines)
        self.assertIn(failed[0], closed)
        self.assertEqual(self.temps(dest, '.perform-db-'), [])

    def test_03_r20_2_temp_fstat_fail_other_callers(self):
        so = self.so('all_fstat', FSTAT_HOOK)
        cases = []
        folder = self.base / 'write'; folder.mkdir()
        cases.append(('write', folder, '.perform-', f'write a file\n  "{folder / "out"}"\n  "DATA"\n', {}))
        folder = self.base / 'zip'; folder.mkdir()
        cases.append(('zip', folder, '.perform-zip-', self.zip(folder / 'out.tgz'), {}))
        folder = self.base / 'image'; folder.mkdir()
        cases.append(('image', folder, '.perform-img-', self.resize(folder / 'out.png'), {}))
        folder = self.base / 'download'; folder.mkdir()
        curl_env = self.tool('curl', 'import pathlib,sys\np=pathlib.Path(sys.argv[sys.argv.index("--output")+1]);p.write_bytes(b"BODY");print("200",end="")\n')
        cases.append(('download', folder, '.perform-dl-', self.download(folder / 'out'), curl_env))
        for label, folder, prefix, src, extra in cases:
            with self.subTest(label=label):
                log = self.base / (label + '.log')
                env = dict(self.env)
                env.update(extra)
                prev = env.get('LD_PRELOAD', '')
                env['LD_PRELOAD'] = f'{so}:{prev}' if prev else str(so)
                env['R20_PREFIX'] = prefix
                env['R20_LOG'] = str(log)
                r = self.run_src(src, env=env)
                self.assertNotEqual(r.returncode, 0, r.stderr)
                self.assertIn('FAILED_FD=', log.read_text(), label)
                self.assertEqual(self.temps(folder, prefix), [])
                if label == 'image': self.assertIn(b'could not write', r.stderr)
        for fallback in (False, True):
            with self.subTest(backup_fallback=fallback):
                dest, archive = self.pair('backup_' + str(fallback))
                log = self.base / ('backup_' + str(fallback) + '.log')
                env = self.preload(so, R20_PREFIX='.perform-unzip-backup-', R20_LOG=str(log))
                if fallback:
                    env['R20_LINK_FAIL'] = '1'
                    env['R20_SKIP'] = '1'
                r = self.run_src(self.unzip_src(dest, archive), env=env)
                self.assertNotEqual(r.returncode, 0, r.stderr)
                self.assertIn('FAILED_FD=', log.read_text())
                self.assertEqual(self.temps(dest, '.perform-unzip-backup-'), [])

    def test_04_r20_3_save_a_row_dir_rename_race(self):
        dest = self.base / 'dest_dir'; dest.mkdir()
        body = 'import os,pathlib,sys\na=sys.argv[1:]; db=next((x for x in a if ".perform-db-" in x),None)\nif db:\n p=pathlib.Path(os.environ["R20_DEST"]);pathlib.Path(os.environ["R20_MARK"]).write_text(db);p.rename(str(p)+".old");p.mkdir();pathlib.Path(db).write_bytes(b"DB")\nfor line in sys.stdin:\n if "COMMIT;" in line: print("PERFORM_COMMIT_OK")\n'
        env = self.tool('sqlite3', body); env['R20_DEST'] = str(dest)
        env['R20_MARK'] = str(self.base / 'sqlite_arg')
        src = f'save a row\n  "{dest / "db.sqlite"}"\n  "items"\n  "name"\n  "a"\n'
        r = self.run_src(src, env=env)
        self.assertTrue((self.base / 'sqlite_arg').exists(), r.stderr)
        self.assertTrue(dest.exists(), r.stderr)
        self.assertEqual(list(dest.iterdir()), [])
        self.assertNotIn('/', (self.base / 'sqlite_arg').read_text())
        self.assertTrue(r.returncode != 0 or (Path(str(dest)+'.old') / 'db.sqlite').exists())

    def test_05_r20_4_multicall_tar_preserves_argv0(self):
        bindir = self.base / 'bin'; bindir.mkdir()
        binary = bindir / 'busybox_stub'; marker = self.base / 'argv0'
        binary.write_text('#!/bin/sh\nprintf "%s" "$0" > "$R20_ARGV"\n[ "${0##*/}" = tar ] || exit 1\nexec "$R20_REAL_TAR" "$@"\n')
        binary.chmod(0o755); (bindir / 'tar').symlink_to(binary)
        archive = self.base / 'out.tgz'
        env = dict(self.env, PATH=str(bindir)+os.pathsep+self.env['PATH'], R20_ARGV=str(marker),
                   R20_REAL_TAR=shutil.which('tar'))
        r = self.run_src(self.zip(archive), env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(archive.exists())
        self.assertTrue(marker.read_text().endswith('/tar'))

    def test_06_r20_5_resize_workdir_eexist_and_swap(self):
        so = self.so('work', WORK_HOOK)
        for mode in ('eexist', 'swap'):
            with self.subTest(mode=mode):
                dest = self.base / mode; dest.mkdir()
                env = self.preload(so, R20_WORK=mode)
                r = self.run_src(self.resize(dest / 'out.png'), env=env)
                self.assertNotEqual(r.returncode, 0, r.stderr)
                self.assertIn(b'could not write', r.stderr)
                dirs = list(dest.glob('.perform-img-dir-*'))
                victims = [p for p in dirs if p.is_dir() and (p / 'victim.txt').exists()]
                self.assertEqual(len(victims), 1, dirs)
                self.assertEqual((victims[0] / 'victim.txt').read_bytes(), b'VICTIM')
                for p in dirs:
                    if p.is_dir(): shutil.rmtree(p)

    def test_07_r20_8_path_dir_skipped(self):
        bindir = self.base / 'bin'; bindir.mkdir(); (bindir / 'tar').mkdir(); (bindir / 'tar').chmod(0o755)
        archive = self.base / 'out.tgz'
        r = self.run_src(self.zip(archive), env=dict(self.env, PATH=str(bindir)+os.pathsep+self.env['PATH']))
        self.assertEqual(r.returncode, 0, r.stderr)
        with tarfile.open(archive) as tf:
            self.assertTrue(any(m.name.endswith('file.txt') for m in tf))

    def test_08_r20_9_relative_path_gzip_not_run_from_dest(self):
        for path_prefix in ('.', ''):
            with self.subTest(path_prefix=path_prefix):
                dest = self.base / ('relative' if path_prefix else 'empty'); dest.mkdir()
                stub = dest / 'gzip'; stub.write_text('#!/bin/sh\ntouch GZIP_PWNED\nexit 1\n'); stub.chmod(0o755)
                r = self.run_src(self.zip(dest / 'out.tgz'), env=dict(self.env, PATH=path_prefix+':'+self.env['PATH']))
                self.assertFalse((dest / 'GZIP_PWNED').exists())
                self.assertEqual(r.returncode, 0, r.stderr)

    def test_09_r20_11_resize_staging_failure_could_not_write(self):
        dest = self.base / 'denied'; dest.mkdir()
        env = self.preload(self.so('deny', WORK_HOOK), R20_WORK='deny')
        r = self.run_src(self.resize(dest / 'out.png'), env=env)
        self.assertNotEqual(r.returncode, 0, r.stderr)
        self.assertIn(b'could not write', r.stderr)
        self.assertNotIn(b'could not read', r.stderr)

    def test_10_r20_10_and_backup_swap(self):
        processes = (ROOT / 'compiler/runtime/processes.inc').read_text(encoding='utf-8')
        helper = processes[processes.index('static void reset_tool_signals('):processes.index('static int run_fetch_at(')]
        for signal in ('SIGTERM', 'SIGINT', 'SIGHUP', 'SIGQUIT', 'SIGPIPE'):
            self.assertIn(signal, helper)
        self.assertRegex(helper, r'sigaction\(\s*signals\[i\]\s*,\s*&sa\s*,\s*NULL\s*\)')
        self.assertRegex(processes, r'pid = fork\(\);\s*if\s*\(pid == 0\)\s*\{\s*(?:int[^;]*;\s*)*reset_tool_signals\(\);')
        hook = r"""
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
static int linked, fired;
int link(const char *a,const char *b) {
 static int(*real)(const char*,const char*);if(!real)real=dlsym(RTLD_NEXT,"link");
 int rc=real(a,b);
 if(rc==0 && strstr(b,".perform-unzip-backup-")) linked=1;
 return rc;
}
int renameat(int a,const char *b,int c,const char *d) {
 static int(*real)(int,const char*,int,const char*);if(!real)real=dlsym(RTLD_NEXT,"renameat");
 if(fired && strstr(b,".perform-unzip-") && !strstr(b,"backup")){errno=EIO;return -1;}
 return real(a,b,c,d);
}
int lstat(const char *p,struct stat *st) {
 static int(*real)(const char*,struct stat*);if(!real)real=dlsym(RTLD_NEXT,"lstat");
 int rc=real(p,st);
 if(linked && !fired && rc==0 && strstr(p,".perform-unzip-backup-") && getenv("R21_SWAP")) {
  fired=1;unlink(p);int f=open(p,O_WRONLY|O_CREAT|O_EXCL,0600);
  if(f>=0){write(f,"REPLACEMENT",11);close(f);}
  int m=open(getenv("R21_SWAP"),O_WRONLY|O_CREAT,0600);if(m>=0)close(m);
 }
 return rc;
}
"""
        dest, archive = self.pair('backup_swap')
        marker = self.base / 'backup_swapped'
        env = dict(self.env)
        so = self.so('backup_swap', hook)
        prev = env.get('LD_PRELOAD', '')
        env['LD_PRELOAD'] = f'{so}:{prev}' if prev else str(so)
        env['R21_SWAP'] = str(marker)
        r = self.run_src(self.unzip_src(dest, archive), env=env)
        self.assertTrue(marker.exists(), r.stderr)
        backups = list(dest.glob('.perform-unzip-backup-*'))
        self.assertTrue(backups, f'rc={r.returncode} stderr={r.stderr} files={list(dest.iterdir())}')
        self.assertTrue(any(p.read_bytes() == b'REPLACEMENT' for p in backups))


if __name__ == '__main__':
    import unittest
    unittest.main()
