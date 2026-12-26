"""Deterministic path swap regressions for copy, move, and delete."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SCRATCH = ROOT.parent / 'scratch'
HOOK = r'''
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <unistd.h>
static int fired, target_checks;
static const char *mode(void) { const char *p=getenv("SWAP_MODE"); return p?p:""; }
static void mark(void) { if (!fired++) { const char *p=getenv("SWAP_LOG"); int fd=syscall(SYS_openat,AT_FDCWD,p,O_WRONLY|O_CREAT|O_APPEND,0600); if(fd>=0){syscall(SYS_write,fd,"fired\n",6);syscall(SYS_close,fd);} } }
static void swap_source(void) {
  syscall(SYS_renameat,AT_FDCWD,"src",AT_FDCWD,"held");
  if (!strcmp(mode(),"replace_fifo") || !strcmp(mode(),"move_fifo")) syscall(SYS_mknodat,AT_FDCWD,"src",S_IFIFO|0600,0);
  else if (!strcmp(mode(),"move_link")) syscall(SYS_symlinkat,"outside",AT_FDCWD,"src");
  else { int fd=syscall(SYS_openat,AT_FDCWD,"src",O_WRONLY|O_CREAT|O_EXCL,0600); if(fd>=0){syscall(SYS_write,fd,"PRIVATE",7);syscall(SYS_close,fd);} }
}
static void swap_target(int dir, const char *name) {
  syscall(SYS_renameat,dir,name,AT_FDCWD,"held");
  if (!strcmp(mode(),"delete_dir")) syscall(SYS_mkdirat,dir,name,0700);
  else { int fd=syscall(SYS_openat,dir,name,O_WRONLY|O_CREAT|O_EXCL,0600); if(fd>=0){syscall(SYS_write,fd,"VICTIM",6);syscall(SYS_close,fd);} }
}
int lstat(const char *p, struct stat *s) {
  static int (*real)(const char*,struct stat*); if(!real) real=dlsym(RTLD_NEXT,"lstat");
  int r=real(p,s);
  if(!fired && !strcmp(p,"dst") && (!strncmp(mode(),"replace_",8)||!strncmp(mode(),"move_",5))) {mark();swap_source();}
  return r;
}
int mkdir(const char *p, mode_t m) {
  static int (*real)(const char*,mode_t); if(!real) real=dlsym(RTLD_NEXT,"mkdir"); int r=real(p,m);
  if(!fired && r==0 && !strcmp(p,"dst") && !strcmp(mode(),"copy_dir")) {mark();syscall(SYS_renameat,AT_FDCWD,"dst",AT_FDCWD,"held");syscall(SYS_symlinkat,"outside",AT_FDCWD,"dst");}
  return r;
}
int mkdirat(int d,const char *p,mode_t m) {
  static int (*real)(int,const char*,mode_t); if(!real) real=dlsym(RTLD_NEXT,"mkdirat"); int r=real(d,p,m);
  if(!fired && r==0 && !strncmp(p,".perform-dir-",13) && !strcmp(mode(),"copy_dir")) {mark();syscall(SYS_symlinkat,"outside",d,"dst");}
  if(!fired && r==0 && !strcmp(p,"dst") && !strcmp(mode(),"copy_dir")) {mark();syscall(SYS_renameat,d,p,AT_FDCWD,"held");syscall(SYS_symlinkat,"outside",d,p);}
  return r;
}
int fstatat(int d,const char *p,struct stat *s,int f) {
  static int (*real)(int,const char*,struct stat*,int); if(!real) real=dlsym(RTLD_NEXT,"fstatat");
  int r=real(d,p,s,f);
  if(!strcmp(p,"target") && !strncmp(mode(),"delete_",7) && ++target_checks == (!strcmp(mode(),"delete_dir") ? 2 : 1)) {mark();swap_target(d,p);}
  return r;
}
int renameat2(int a,const char *b,int c,const char *d,unsigned int flags) {
  static int (*real)(int,const char*,int,const char*,unsigned int); if(!real) real=dlsym(RTLD_NEXT,"renameat2");
  if(!strcmp(mode(),"exdev")){errno=EXDEV;return -1;} return real(a,b,c,d,flags);
}
static int after_open(int r,const char *p) {
  if(!fired && r>=0 && !strcmp(p,"src") && !strcmp(mode(),"exdev")){mark();swap_source();}
  return r;
}
int __openat_2(int d,const char *p,int f) { return after_open(syscall(SYS_openat,d,p,f,0),p); }
int __openat64_2(int d,const char *p,int f) { return __openat_2(d,p,f); }
int openat64(int d,const char *p,int f,...) {
  mode_t m=0; if(f&O_CREAT){va_list ap;va_start(ap,f);m=va_arg(ap,int);va_end(ap);}
  return after_open(syscall(SYS_openat,d,p,f,m),p);
}
int openat(int d,const char *p,int f,...) {
  static int (*real)(int,const char*,int,...); if(!real) real=dlsym(RTLD_NEXT,"openat");
  mode_t m=0; if(f&O_CREAT){va_list ap;va_start(ap,f);m=va_arg(ap,int);va_end(ap);}
  int r=real(d,p,f,m);
  return after_open(r,p);
}
'''

class Sweep2Paths(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which('clang'):
            raise unittest.SkipTest('clang required')
        SCRATCH.mkdir(parents=True, exist_ok=True)
        cls.tmp = tempfile.TemporaryDirectory(dir=SCRATCH, prefix='sweep2-')
        cls.base = Path(cls.tmp.name)
        c = cls.base / 'hook.c'
        c.write_text(HOOK)
        cls.so = cls.base / 'hook.so'
        subprocess.run(['clang', '-shared', '-fPIC', str(c), '-ldl', '-o', str(cls.so)], check=True, timeout=10)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def run_case(self, name, operation, mode, setup):
        work = self.base / name
        work.mkdir()
        setup(work)
        listing = work / 'job.perform'
        listing.write_text('move, copy, or delete\n  ' + operation + '\n  "' + ('target' if operation == 'delete' else 'src') + '"\n' + ('' if operation == 'delete' else '  "dst"\n') + ('  replace\n' if 'replace' in mode or mode.startswith('move_') else ''))
        build = subprocess.run([sys.executable, str(ROOT / 'compiler/compile.py'), str(listing)], cwd=work, capture_output=True, text=True, timeout=15)
        self.assertEqual(build.returncode, 0, build.stderr)
        # A separate ordinary run proves the operation works before the swap run.
        control = work / 'control'
        shutil.copytree(work, control, symlinks=True)
        ordinary = subprocess.run([str(control / 'job')], cwd=control, capture_output=True, text=True, timeout=8)
        self.assertEqual(ordinary.returncode, 0, ordinary.stderr)
        log = work / 'hook.log'
        env = dict(os.environ, LD_PRELOAD=str(self.so), SWAP_MODE=mode, SWAP_LOG=str(log))
        try:
            result = subprocess.run([str(work / 'job')], cwd=work, env=env, capture_output=True, text=True, timeout=8)
        except subprocess.TimeoutExpired:
            self.fail(mode + ' hung')
        self.assertTrue(log.exists(), mode + ' hook did not fire')
        return work, result

    def test_copy_directory_destination_swap(self):
        def setup(w):
            (w/'src').mkdir(); (w/'src'/'item').write_text('inside')
            (w/'outside').mkdir()
        w, r = self.run_case('directory', 'copy', 'copy_dir', setup)
        self.assertFalse((w/'outside'/'item').exists())
        self.assertNotEqual(r.returncode, 0)

    def test_copy_replace_mode_swap(self):
        def setup(w):
            (w/'src').write_text('PUBLIC'); (w/'dst').write_text('old')
        w, r = self.run_case('replace_mode', 'copy', 'replace_mode', setup)
        self.assertEqual((w/'src').read_text(), 'PRIVATE')
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual((w/'dst').read_text(), 'old')

    def test_copy_replace_fifo_swap(self):
        def setup(w):
            (w/'src').write_text('PUBLIC'); (w/'dst').write_text('old')
        w, r = self.run_case('replace_fifo', 'copy', 'replace_fifo', setup)
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual((w/'dst').read_text(), 'old')

    def test_move_replace_link_swap(self):
        def setup(w):
            (w/'src').write_text('PUBLIC'); (w/'dst').write_text('old'); (w/'outside').write_text('safe')
        w, r = self.run_case('move_link', 'move', 'move_link', setup)
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse((w/'dst').is_symlink())

    def test_move_replace_fifo_swap(self):
        def setup(w):
            (w/'src').write_text('PUBLIC'); (w/'dst').write_text('old')
        w, r = self.run_case('move_fifo', 'move', 'move_fifo', setup)
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual((w/'dst').read_text(), 'old')

    def test_cross_device_move_preserves_replacement(self):
        def setup(w): (w/'src').write_text('PUBLIC')
        w, r = self.run_case('exdev', 'move', 'exdev', setup)
        self.assertTrue((w/'src').exists())
        self.assertEqual((w/'src').read_text(), 'PRIVATE')
        self.assertNotEqual(r.returncode, 0)

    def test_delete_file_swap(self):
        def setup(w): (w/'target').write_text('PUBLIC')
        w, r = self.run_case('delete_file', 'delete', 'delete_file', setup)
        self.assertEqual((w/'target').read_text(), 'VICTIM')
        self.assertNotEqual(r.returncode, 0)

    def test_delete_directory_swap(self):
        def setup(w): (w/'target').mkdir()
        w, r = self.run_case('delete_dir', 'delete', 'delete_dir', setup)
        self.assertTrue((w/'target').is_dir())
        self.assertNotEqual(r.returncode, 0)

if __name__ == '__main__':
    unittest.main()
