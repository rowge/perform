"""Deterministic path swap regressions for entry operations."""
import os
import shutil
import stat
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
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <unistd.h>
static int fired, sources;
static const char *mode(void) { return getenv("RACE_MODE"); }
static void mark(void) { const char *p=getenv("RACE_LOG"); int fd=syscall(SYS_openat,AT_FDCWD,p,O_WRONLY|O_CREAT|O_APPEND,0600); if(fd>=0){syscall(SYS_write,fd,"fired\n",6);syscall(SYS_close,fd);} fired=1; }
static void file(const char *p,const char *s) { int fd=syscall(SYS_openat,AT_FDCWD,p,O_WRONLY|O_CREAT|O_EXCL,0600); if(fd>=0){syscall(SYS_write,fd,s,strlen(s));syscall(SYS_close,fd);} }
static void swap_dest(void) { syscall(SYS_renameat,AT_FDCWD,"dst",AT_FDCWD,"held"); if(strstr(mode(),"fifo")) syscall(SYS_mknodat,AT_FDCWD,"dst",S_IFIFO|0600,0); else file("dst","VICTIM"); }
static void swap_parent(void) { syscall(SYS_renameat,AT_FDCWD,"dstdir",AT_FDCWD,"helddir"); syscall(SYS_symlinkat,"outside",AT_FDCWD,"dstdir"); }
static void swap_source(void) { syscall(SYS_renameat,AT_FDCWD,"src",AT_FDCWD,"heldsrc"); file("src","ATTACK"); }
static void check(const char *p) {
 if(fired) return;
 if(!strcmp(p,"src") && !strncmp(mode(),"move_dest",9) && ++sources==2) { mark(); swap_dest(); }
 if(!strcmp(p,"src") && !strcmp(mode(),"source") && ++sources==2) { mark(); swap_source(); }

 if((!strcmp(p,"dst") || (strlen(p)>4 && !strcmp(p+strlen(p)-4,"/dst"))) && !strcmp(mode(),"parent")) { mark(); swap_parent(); }
}
int lstat(const char *p,struct stat *s) { static int(*real)(const char*,struct stat*); if(!real)real=dlsym(RTLD_NEXT,"lstat"); int r=real(p,s); check(p); return r; }
int fstatat(int d,const char *p,struct stat *s,int f) { static int(*real)(int,const char*,struct stat*,int); if(!real)real=dlsym(RTLD_NEXT,"fstatat"); int r=real(d,p,s,f); check(p); return r; }
int fsync(int fd) { static int(*real)(int); if(!real)real=dlsym(RTLD_NEXT,"fsync"); int r=real(fd); if(!fired && !strncmp(mode(),"replace_dest",12)) { mark(); swap_dest(); } if(!fired && !strcmp(mode(),"stage")) { DIR *dir=opendir("."); struct dirent *e; while((e=readdir(dir))) if(!strncmp(e->d_name,".perform-copy-",14)) { mark(); syscall(SYS_renameat,AT_FDCWD,e->d_name,AT_FDCWD,"heldstage"); file(e->d_name,"ATTACK"); break; } closedir(dir); } return r; }
int fchmod(int fd,mode_t m) { static int(*real)(int,mode_t); if(!real)real=dlsym(RTLD_NEXT,"fchmod"); if(!fired && !strcmp(mode(),"cleanup")) { mark(); swap_dest(); errno=EIO; return -1; } if(!fired && !strcmp(mode(),"cleanup_parent")) { mark(); swap_parent(); errno=EIO; return -1; } return real(fd,m); }
int mkdirat(int d,const char *p,mode_t m) { static int(*real)(int,const char*,mode_t); if(!real)real=dlsym(RTLD_NEXT,"mkdirat"); int r=real(d,p,m); if(!fired && r==0 && !strcmp(p,"dst") && !strcmp(mode(),"directory")) { mark(); syscall(SYS_renameat,d,p,AT_FDCWD,"helddir"); syscall(SYS_mkdirat,d,p,0700); file("dst/sentinel","SAFE"); } return r; }
int mkdir(const char *p,mode_t m) { static int(*real)(const char*,mode_t); if(!real)real=dlsym(RTLD_NEXT,"mkdir"); int r=real(p,m); if(!fired && r==0 && !strcmp(p,"dst") && !strcmp(mode(),"directory")) { mark(); syscall(SYS_renameat,AT_FDCWD,p,AT_FDCWD,"helddir"); syscall(SYS_mkdirat,AT_FDCWD,p,0700); file("dst/sentinel","SAFE"); } return r; }
struct dirent *readdir(DIR *d) { static struct dirent*(*real)(DIR*); if(!real)real=dlsym(RTLD_NEXT,"readdir"); if(!fired && !strcmp(mode(),"delete")) { mark(); syscall(SYS_renameat,AT_FDCWD,"dst",AT_FDCWD,"helddir"); syscall(SYS_mkdirat,AT_FDCWD,"dst",0700); } return real(d); }
'''

class Sweep3S4(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which('clang'): raise unittest.SkipTest('clang required')
        SCRATCH.mkdir(exist_ok=True)
        cls.tmp = tempfile.TemporaryDirectory(dir=SCRATCH, prefix='sweep3-s4-')
        cls.base = Path(cls.tmp.name)
        c = cls.base / 'hook.c'; c.write_text(HOOK)
        cls.so = cls.base / 'hook.so'
        subprocess.run(['clang','-shared','-fPIC',str(c),'-ldl','-o',str(cls.so)],check=True,timeout=10)
    @classmethod
    def tearDownClass(cls): cls.tmp.cleanup()
    def case(self, key, action, mode, setup, replace=False):
        work = self.base / key; work.mkdir(); setup(work)
        listing = work / 'job.perform'
        listing.write_text('move, copy, or delete\n  '+action+'\n  "src"\n  "'+('dstdir/dst' if 'parent' in mode else 'dst')+'"\n'+('  replace\n' if replace else ''))
        if action=='delete': listing.write_text('move, copy, or delete\n  delete\n  "dst"\n')
        b=subprocess.run([sys.executable,str(ROOT/'compiler/compile.py'),str(listing)],cwd=work,capture_output=True,text=True,timeout=15)
        self.assertEqual(b.returncode,0,b.stderr)
        control=work/'control'; shutil.copytree(work,control)
        ordinary=subprocess.run([str(control/'job')],cwd=control,capture_output=True,text=True,timeout=8)
        self.assertEqual(ordinary.returncode,0,ordinary.stderr)
        log=work/'hook.log'
        env=dict(os.environ,LD_PRELOAD=str(self.so),RACE_MODE=mode,RACE_LOG=str(log))
        result=subprocess.run([str(work/'job')],cwd=work,env=env,capture_output=True,text=True,timeout=8)
        self.assertTrue(log.exists(),mode+' hook did not fire')
        return work,result
    def test_move_replace_destination_swap(self):
        for mode in ('file','fifo'):
            def setup(w): (w/'src').write_text('PUBLIC'); (w/'dst').write_text('old')
            race='move_dest_fifo' if mode=='fifo' else 'move_dest'
            with self.subTest(mode=mode):
                w,r=self.case('move_replace_'+mode,'move',race,setup,True)
                self.assertNotEqual(r.returncode,0)
                if mode=='fifo': self.assertTrue(stat.S_ISFIFO((w/'dst').lstat().st_mode))
                else: self.assertEqual((w/'dst').read_text(),'VICTIM')
    def test_copy_replace_swaps(self):
        def setup(w): (w/'src').write_text('PUBLIC'); (w/'dst').write_text('old')
        for mode in ('replace_dest','replace_dest_fifo','stage'):
            with self.subTest(mode=mode):
                w,r=self.case('copy_replace_'+mode,'copy',mode,setup,True)
                self.assertNotEqual(r.returncode,0)
                if mode.endswith('fifo'): self.assertTrue(stat.S_ISFIFO((w/'dst').lstat().st_mode))
                else: self.assertEqual((w/'dst').read_text(),'VICTIM' if mode=='replace_dest' else 'old')
        def parent(w): (w/'src').write_text('PUBLIC'); (w/'dstdir').mkdir(); (w/'dstdir'/'dst').write_text('old'); (w/'outside').mkdir(); (w/'outside'/'dst').write_text('SAFE')
        w,r=self.case('copy_replace_parent','copy','parent',parent,True)
        self.assertEqual((w/'outside'/'dst').read_text(),'SAFE')
    def test_plain_copy_move_swaps_and_cleanup(self):
        def parent(w): (w/'src').write_text('PUBLIC'); (w/'dstdir').mkdir(); (w/'outside').mkdir()
        for action in ('copy','move'):
            with self.subTest(action=action):
                w,r=self.case('plain_'+action+'_parent',action,'parent',parent)
                self.assertFalse((w/'outside'/'dst').exists())
        def source(w): (w/'src').write_text('PUBLIC')
        with self.subTest(case='source'):
            w,r=self.case('plain_move_source','move','source',source)
            self.assertNotEqual(r.returncode,0); self.assertFalse((w/'dst').exists())
        def cleanup(w): (w/'src').write_text('PUBLIC')
        with self.subTest(case='cleanup'):
            w,r=self.case('plain_cleanup','copy','cleanup',cleanup)
            self.assertNotEqual(r.returncode,0); self.assertTrue((w/'dst').exists()); self.assertEqual((w/'dst').read_text(),'VICTIM')
        def cleanup_parent(w): parent(w); (w/'outside'/'dst').write_text('SAFE')
        with self.subTest(case='cleanup_parent'):
            w,r=self.case('plain_cleanup_parent','copy','cleanup_parent',cleanup_parent)
            self.assertTrue((w/'outside'/'dst').exists()); self.assertEqual((w/'outside'/'dst').read_text(),'SAFE')
    def test_directory_copy_substitution(self):
        def setup(w): (w/'src').mkdir(); (w/'src'/'item').write_text('PUBLIC'); (w/'outside').mkdir()
        w,r=self.case('directory','copy','directory',setup)
        self.assertFalse((w/'dst'/'item').exists()); self.assertEqual((w/'dst'/'sentinel').read_text(),'SAFE')
    def test_delete_renamed_directory(self):
        def setup(w): (w/'dst').mkdir(); (w/'dst'/'item').write_text('KEEP')
        w,r=self.case('delete','delete','delete',setup)
        self.assertNotEqual(r.returncode,0); self.assertTrue((w/'helddir'/'item').exists()); self.assertEqual((w/'helddir'/'item').read_text(),'KEEP')

if __name__=='__main__': unittest.main()
