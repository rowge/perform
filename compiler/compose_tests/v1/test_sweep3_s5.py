#!/usr/bin/env python3
"""Unzip publication and rollback race regressions."""
import io
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]
SCRATCH = ROOT.parent / 'scratch'
HOOK = r'''
#define _GNU_SOURCE
#include <dirent.h>
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
static int match(const char *s) { const char *m=getenv("RACE_MODE"); return m && !strcmp(m,s); }
static int active(void) { const char *p=getenv("RACE_EXE"); char b[4096]; ssize_t n=readlink("/proc/self/exe",b,sizeof b-1); if(n<0)return 0; b[n]=0; return p && !strcmp(p,b); }
static void mark(void) { const char *p=getenv("RACE_MARK"); if(p) { int fd=open(p,O_WRONLY|O_CREAT,0600); if(fd>=0)close(fd); } }
static void swapdir(void) { const char *p=getenv("RACE_DEST"); char a[4096],b[4096]; if(!p)return; snprintf(a,sizeof a,"%s/sub",p); snprintf(b,sizeof b,"%s/heldsub",p); if(rename(a,b)==0) mkdir(a,0755); }
static int fdpath(int fd,const char *needle) {char p[64],b[4096]; ssize_t n; snprintf(p,sizeof p,"/proc/self/fd/%d",fd); n=readlink(p,b,sizeof b-1); if(n<0)return 0; b[n]=0; return strstr(b,needle)!=NULL;}
struct dirent *readdir(DIR *dir) { static struct dirent *(*real)(DIR*); static int seen; if(!real)real=dlsym(RTLD_NEXT,"readdir"); if(active() && match("readerr") && fdpath(dirfd(dir),"perform-unzip-") && !fdpath(dirfd(dir),"backup")) { if(seen) {mark(); if(getenv("RACE_NOW")){errno=EIO;return NULL;} } struct dirent *e=real(dir); if(e && strcmp(e->d_name,".") && strcmp(e->d_name,".."))seen=1; return e; } return real(dir); }
int openat(int d,const char *n,int f,...) { static int (*real)(int,const char*,int,...); if(!real)real=dlsym(RTLD_NEXT,"openat"); mode_t mode=0; if(f&O_CREAT){va_list a;va_start(a,f);mode=va_arg(a,int);va_end(a);} if(active() && match("newdir") && !strcmp(n,"sub") && (f&O_DIRECTORY) && fdpath(d,"/dest")) { mark(); if(getenv("RACE_NOW"))swapdir(); } int fd=real(d,n,f,mode); if(active() && match("rollbackdir") && !strcmp(n,"sub") && (f&O_DIRECTORY) && fdpath(d,"perform-unzip-")) {mark();if(getenv("RACE_NOW")){swapdir();errno=EIO;return -1;}} return fd; }
int openat64(int d,const char *n,int f,...) {mode_t mode=0;if(f&O_CREAT){va_list a;va_start(a,f);mode=va_arg(a,int);va_end(a);}return openat(d,n,f,mode);}
int __openat_2(int d,const char *n,int f){return openat(d,n,f);}
int __openat64_2(int d,const char *n,int f){return openat(d,n,f);}
int link(const char *a,const char *b) {static int (*real)(const char*,const char*);if(!real)real=dlsym(RTLD_NEXT,"link");int rc=real(a,b);if(active() && match("publish") && rc==0 && strstr(b,".perform-unzip-backup-") && strstr(a,"/item")){mark();if(getenv("RACE_NOW")){const char *d=getenv("RACE_DEST");char p[4096],q[4096];snprintf(p,sizeof p,"%s/item",d);snprintf(q,sizeof q,"%s/victim",d);rename(p,q);int fd=open(p,O_CREAT|O_WRONLY|O_TRUNC,0600);if(fd>=0){write(fd,"SWAPPED_DESTINATION",19);close(fd);}}}return rc;}
int chmod(const char *p,mode_t m){static int (*real)(const char*,mode_t);if(!real)real=dlsym(RTLD_NEXT,"chmod");if(active() && match("cleanup") && strstr(p,"perform-unzip-") && !strstr(p,"/sub")){mark();if(getenv("RACE_NOW")){const char *d=getenv("RACE_OUTSIDE");char q[4096];snprintf(q,sizeof q,"%s/heldscratch",getenv("RACE_HOME"));rename(p,q);symlink(d,p);}}return real(p,m);}
int fchmod(int fd,mode_t m){static int (*real)(int,mode_t);if(!real)real=dlsym(RTLD_NEXT,"fchmod");if(active() && match("cleanup") && fdpath(fd,"perform-unzip-")){struct stat st;if(fstat(fd,&st)!=0 || !S_ISDIR(st.st_mode))return real(fd,m);mark();if(getenv("RACE_NOW")){char p[64],b[4096],q[4096];ssize_t n;snprintf(p,sizeof p,"/proc/self/fd/%d",fd);n=readlink(p,b,sizeof b-1);if(n>0){b[n]=0;snprintf(q,sizeof q,"%s/heldscratch",getenv("RACE_HOME"));rename(b,q);symlink(getenv("RACE_OUTSIDE"),b);}}}return real(fd,m);}
int renameat2(int a,const char *an,int b,const char *bn,unsigned int flags){static int (*real)(int,const char*,int,const char*,unsigned int);if(!real)real=dlsym(RTLD_NEXT,"renameat2");if(active() && match("backup") && !strcmp(bn,"second")){mark();if(getenv("RACE_NOW")){const char *d=getenv("RACE_DEST");DIR *dir=opendir(d);struct dirent *e;while(dir && (e=readdir(dir)))if(strstr(e->d_name,".perform-unzip-backup-")){char p[4096],q[4096];snprintf(p,sizeof p,"%s/%s",d,e->d_name);snprintf(q,sizeof q,"%s/heldbackup",d);rename(p,q);int fd=open(p,O_CREAT|O_WRONLY,0600);if(fd>=0){write(fd,"ATTACKER",8);close(fd);}break;}if(dir)closedir(dir);errno=EIO;return -1;}}return real(a,an,b,bn,flags);}
'''

class Sweep3S5(unittest.TestCase):
    def setUp(self):
        SCRATCH.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=SCRATCH)
        self.addCleanup(self.temp.cleanup)
        self.p = Path(self.temp.name)
        c = self.p/'hook.c'; c.write_text(HOOK)
        self.lib = self.p/'hook.so'
        r = subprocess.run(['clang','-shared','-fPIC',str(c),'-o',str(self.lib),'-ldl'],capture_output=True,text=True,timeout=20)
        self.assertEqual(r.returncode,0,r.stderr)
    def build(self, members):
        archive=self.p/'data.tgz'
        with tarfile.open(archive,'w:gz') as tf:
            for name,data in members:
                info=tarfile.TarInfo(name)
                if data is None: info.type=tarfile.DIRTYPE;info.mode=0o755;tf.addfile(info)
                elif isinstance(data,str): info.type=tarfile.SYMTYPE;info.linkname=data;tf.addfile(info)
                else: info.size=len(data);tf.addfile(info,io.BytesIO(data))
        dest=self.p/'dest';listing=self.p/'case.perform'
        listing.write_text(f'zip and unzip\n  unzip\n  "{dest}"\n  "{archive}"\n')
        r=subprocess.run([sys.executable,str(ROOT/'compiler/compile.py'),str(listing)],cwd=self.p,capture_output=True,text=True,timeout=35,env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'})
        self.assertEqual(r.returncode,0,r.stderr)
        return self.p/'case',dest
    def run_case(self,exe,dest,mode,attack=False,**extra):
        mark=self.p/'fired';mark.unlink(missing_ok=True)
        env={**os.environ,'LD_PRELOAD':str(self.lib),'RACE_EXE':str(exe),'RACE_MARK':str(mark),'RACE_DEST':str(dest),'RACE_MODE':mode,'RACE_HOME':str(self.p),'PYTHONDONTWRITEBYTECODE':'1',**extra}
        if attack:env['RACE_NOW']='1'
        r=subprocess.run([str(exe)],cwd=self.p,env=env,capture_output=True,timeout=20)
        self.assertTrue(mark.exists(),f'hook did not fire: {mode}: {r}')
        return r
    def test_readdir_error(self):
        exe,d=self.build([('a',b'A'),('b',b'B'),('c',b'C')]);d.mkdir()
        self.assertEqual(self.run_case(exe,d,'readerr').returncode,0)
        for p in d.iterdir():p.unlink()
        r=self.run_case(exe,d,'readerr',True)
        self.assertNotEqual(r.returncode,0,r)
        self.assertLess(len(list(d.iterdir())),3)
    def test_cleanup_chmod_does_not_follow_swap(self):
        exe,d=self.build([('item',b'data')]);outside=self.p/'outside';outside.mkdir();outside.chmod(0o500)
        common={'RACE_OUTSIDE':str(outside)}
        self.assertEqual(self.run_case(exe,d,'cleanup',**common).returncode,0)
        self.assertEqual(outside.stat().st_mode&0o777,0o500)
        (d/'item').unlink()
        self.run_case(exe,d,'cleanup',True,**common)
        self.assertEqual(outside.stat().st_mode&0o777,0o500)
    def test_new_directory_is_pinned(self):
        exe,d=self.build([('sub',None),('sub/item',b'PRIVATE')]);d.mkdir()
        self.assertEqual(self.run_case(exe,d,'newdir').returncode,0)
        self.assertEqual((d/'sub/item').read_bytes(),b'PRIVATE')
        (d/'sub/item').unlink();(d/'sub').rmdir()
        r=self.run_case(exe,d,'newdir',True)
        self.assertNotEqual(r.returncode,0,r)
        self.assertFalse((d/'sub/item').exists())
    def test_swapped_destination_not_overwritten(self):
        exe,d=self.build([('target',b'TARGET'),('item','target')]);d.mkdir();(d/'item').write_bytes(b'OLD')
        self.assertEqual(self.run_case(exe,d,'publish').returncode,0)
        (d/'item').unlink();(d/'item').write_bytes(b'OLD')
        r=self.run_case(exe,d,'publish',True)
        self.assertNotEqual(r.returncode,0,r)
        self.assertEqual((d/'item').read_bytes(),b'SWAPPED_DESTINATION')
    def test_replaced_backup_not_restored(self):
        exe,d=self.build([('first',b'NEW'),('second',b'NEXT')]);d.mkdir();(d/'first').write_bytes(b'ORIGINAL')
        self.assertEqual(self.run_case(exe,d,'backup').returncode,0)
        (d/'first').write_bytes(b'ORIGINAL');(d/'second').unlink()
        r=self.run_case(exe,d,'backup',True)
        self.assertNotEqual(r.returncode,0,r)
        self.assertNotEqual((d/'first').read_bytes(),b'ATTACKER')
        self.assertTrue((d/'heldbackup').exists())
    def test_replacement_directory_survives_rollback(self):
        exe,d=self.build([('sub',None),('sub/item',b'CONTENT')]);d.mkdir()
        self.assertEqual(self.run_case(exe,d,'rollbackdir').returncode,0)
        (d/'sub/item').unlink();(d/'sub').rmdir()
        r=self.run_case(exe,d,'rollbackdir',True)
        self.assertNotEqual(r.returncode,0,r)
        self.assertTrue((d/'sub').is_dir())

if __name__ == '__main__':unittest.main()
