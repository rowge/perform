#!/usr/bin/env python3
"""R21 runtime fault injection regressions."""
import os
import re
import shutil
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[3]
for directory in (str(ROOT / "reader"), str(ROOT / "compiler")):
    if directory not in sys.path:
        sys.path.insert(0, directory)
from compose_tests.v1 import test_r20_wave  # noqa: E402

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
#include <unistd.h>
static int fired;
static void mark(void){const char *p=getenv("R21_MARK");if(p){int f=open(p,O_WRONLY|O_CREAT|O_TRUNC,0600);if(f>=0){write(f,"1",1);close(f);}}}
static int hit(const char *s,const char *prefix){return s && strstr(s,prefix)!=NULL;}
static int r21_img_open_block(const char *s){
 if(!fired && getenv("R21_MODE") && !strcmp(getenv("R21_MODE"),"img_open") && hit(s,".perform-img-dir-")){fired=1;mark();errno=EMFILE;return 1;}
 return 0;
}
int openat(int fd,const char *s,int flags,...){
 static int(*real)(int,const char*,int,...);if(!real)real=dlsym(RTLD_NEXT,"openat");
 if(r21_img_open_block(s))return -1;
 return real(fd,s,flags,0600);
}
int __openat_2(int fd,const char *s,int flags){
 static int(*real)(int,const char*,int);if(!real)real=dlsym(RTLD_NEXT,"__openat_2");
 if(r21_img_open_block(s))return -1;
 return real(fd,s,flags);
}
int fstat(int fd,struct stat *st){
 static int(*real)(int,struct stat*);if(!real)real=dlsym(RTLD_NEXT,"fstat");
 const char *mode=getenv("R21_MODE");char proc[64],p[4096];
 if(!fired && mode && !strcmp(mode,"img_fstat")){
  snprintf(proc,sizeof proc,"/proc/self/fd/%d",fd);ssize_t n=readlink(proc,p,sizeof p-1);
  if(n>0){p[n]=0;if(hit(p,".perform-img-dir-")){fired=1;mark();errno=EIO;return -1;}}}
 return real(fd,st);
}
int link(const char *a,const char *b){static int(*real)(const char*,const char*);if(!real)real=dlsym(RTLD_NEXT,"link");
 int rc=real(a,b);const char *mode=getenv("R21_MODE");
 if(rc==0 && mode && !strcmp(mode,"backup_lstat") && hit(b,".perform-unzip-backup-")){fired=1;mark();}
 return rc;}
int lstat(const char *s,struct stat *st){static int(*real)(const char*,struct stat*);if(!real)real=dlsym(RTLD_NEXT,"lstat");
 const char *mode=getenv("R21_MODE");if(fired && mode && !strcmp(mode,"backup_lstat") && hit(s,".perform-unzip-backup-")){fired=2;errno=EIO;return -1;}
 return real(s,st);}
int symlinkat(const char *target,int fd,const char *s){static int(*real)(const char*,int,const char*);if(!real)real=dlsym(RTLD_NEXT,"symlinkat");
 int rc=real(target,fd,s);const char *mode=getenv("R21_MODE");if(rc==0 && mode && !strcmp(mode,"stage_stat") && hit(s,".perform-unzip-")){fired=1;mark();}return rc;}
int fstatat(int fd,const char *s,struct stat *st,int flags){static int(*real)(int,const char*,struct stat*,int);if(!real)real=dlsym(RTLD_NEXT,"fstatat");
 const char *mode=getenv("R21_MODE");if(fired==1 && mode && !strcmp(mode,"stage_stat") && hit(s,".perform-unzip-") && (flags&AT_SYMLINK_NOFOLLOW)){fired=2;errno=EIO;return -1;}
 return real(fd,s,st,flags);}
char *realpath(const char *s,char *resolved){static char*(*real)(const char*,char*);if(!real)real=dlsym(RTLD_NEXT,"realpath");
 const char *mode=getenv("R21_MODE");if(!fired && mode && !strcmp(mode,"tool_swap") && getenv("R21_TOOL") && !strcmp(s,getenv("R21_TOOL"))){
  const char *link=getenv("R21_LINK"),*evil=getenv("R21_EVIL");if(link&&evil){unlink(link);symlink(evil,link);fired=1;mark();}}
 return real(s,resolved);}
'''

class TestR21Wave(test_r20_wave.R20Helpers, test_r20_wave.test_d.StageDTestBase):
    def preload(self, so, **extra):
        env = dict(self.env)
        prev = env.get('LD_PRELOAD', '')
        env['LD_PRELOAD'] = f'{so}:{prev}' if prev else str(so)
        env.update(extra)
        return env

    def test_r21_1_img_dir_open_emfile_and_fstat_eio(self):
        so = self.so('r21_img', HOOK)
        for mode in ('img_open', 'img_fstat'):
            with self.subTest(mode=mode):
                dest = self.base / mode; dest.mkdir()
                mark = self.base / (mode + '.mark')
                r = self.run_src(self.resize(dest / 'out.png'), env=self.preload(so, R21_MODE=mode, R21_MARK=str(mark)))
                self.assertTrue(mark.exists(), r.stderr)
                self.assertNotEqual(r.returncode, 0, r.stderr)
                self.assertIn(b'could not write', r.stderr)
                self.assertEqual(self.temps(dest, '.perform-img-dir-'), [])

    def test_r21_2_curl_dash_q_first_arg(self):
        log = self.base / 'curl_args'
        body = 'import os,pathlib,sys\npathlib.Path(os.environ["R21_ARGS"]).write_text("\\n".join(sys.argv[1:]))\np=pathlib.Path(sys.argv[sys.argv.index("--output")+1]);p.write_bytes(b"BODY")\nprint("200",end="")\n'
        env = self.tool('curl', body); env['R21_ARGS'] = str(log)
        out = self.base / 'out'; r = self.run_src(self.download(out), env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        args = log.read_text().splitlines()
        self.assertEqual(args[0], '-q')
        for flag in ('--fail', '--proto', '=http,https', '--write-out', '%{http_code}'):
            self.assertIn(flag, args)
        self.assertNotIn('-L', args); self.assertNotIn('--location', args)

    def test_r21_3_path_colon_cwd_and_empty_segments(self):
        import subprocess
        for name, path in (('w:', ':/usr/bin:/bin'), ('a:b', '.:/usr/bin:/bin'),
                           ('trailing', '/usr/bin:/bin:'), ('double', '::/usr/bin:/bin'),
                           ('normal', '.:/usr/bin:/bin')):
            with self.subTest(name=name, path=path):
                dest = self.base / name; dest.mkdir()
                decoy = dest / 'gzip'; decoy.write_text('#!/bin/sh\ntouch GZIP_PWNED\nexit 1\n'); decoy.chmod(0o755)
                cmd = self.prepare(self.zip(dest / 'out.tgz'))
                run_cwd = dest
                r = subprocess.run(cmd, cwd=run_cwd, env=dict(self.env, PATH=path), capture_output=True, timeout=20)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertFalse((dest / 'GZIP_PWNED').exists())

    def test_r21_4_zip_backup_lstat_eio_no_leak(self):
        dest, archive = self.pair('backup_eio'); mark = self.base / 'backup_mark'
        env = self.preload(self.so('r21_backup', HOOK), R21_MODE='backup_lstat', R21_MARK=str(mark))
        r = self.run_src(self.unzip_src(dest, archive), env=env)
        self.assertTrue(mark.exists(), r.stderr)
        self.assertNotEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.temps(dest, '.perform-unzip-backup-'), [])

    def test_r21_5_zip_stage_symlink_fstatat_eio_no_leak(self):
        dest, archive = self.pair('symlink_eio', extra=(('link', b'', 0o777, 'file.txt'),))
        mark = self.base / 'symlink_mark'
        env = self.preload(self.so('r21_stage', HOOK), R21_MODE='stage_stat', R21_MARK=str(mark))
        r = self.run_src(self.unzip_src(dest, archive), env=env)
        self.assertTrue(mark.exists(), r.stderr)
        self.assertNotEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.temps(dest, '.perform-unzip-'), [])

    def test_r21_6_tool_symlink_swap_blocked_and_multicall_argv0(self):
        import subprocess
        # 1) ELF multicall symlink swap: fexecve binds to original inode AND preserves argv[0] ending in /tar.
        bindir = self.base / 'tools_elf'; bindir.mkdir()
        good_c = self.base / 'good.c'; good = bindir / 'good'
        evil_c = self.base / 'evil.c'; evil = bindir / 'evil'
        good_c.write_text(
            '#include <fcntl.h>\n#include <stdlib.h>\n#include <string.h>\n#include <unistd.h>\n'
            'int main(int argc, char **argv) {\n'
            '  (void)argc;\n'
            '  const char *p = getenv("R21_ARGV");\n'
            '  if (p) { int f = open(p, O_WRONLY|O_CREAT|O_TRUNC, 0600); if (f >= 0) { (void)write(f, argv[0], strlen(argv[0])); close(f); } }\n'
            '  const char *rt = getenv("R21_REAL_TAR");\n'
            '  argv[0] = (char *)rt;\n'
            '  execv(rt, argv);\n'
            '  return 127;\n'
            '}\n'
        )
        evil_c.write_text(
            '#include <fcntl.h>\n#include <stdlib.h>\n#include <unistd.h>\n'
            'int main(void) {\n'
            '  const char *p = getenv("R21_EVIL_MARK");\n'
            '  if (p) { int f = open(p, O_WRONLY|O_CREAT|O_TRUNC, 0600); if (f >= 0) close(f); }\n'
            '  return 1;\n'
            '}\n'
        )
        cc = shutil.which('cc') or shutil.which('gcc')
        subprocess.run([cc, str(good_c), '-o', str(good)], check=True)
        subprocess.run([cc, str(evil_c), '-o', str(evil)], check=True)
        link = bindir / 'tar'; link.symlink_to(good); mark = self.base / 'argv0'
        env = self.preload(self.so('r21_tool', HOOK), R21_MODE='tool_swap', R21_TOOL=str(bindir),
                           R21_LINK=str(link), R21_EVIL=str(evil), R21_MARK=str(self.base/'swap_mark'))
        env.update(PATH=str(bindir)+':'+self.env['PATH'], R21_ARGV=str(mark),
                   R21_REAL_TAR=shutil.which('tar'), R21_EVIL_MARK=str(self.base/'evil_mark'))
        r = self.run_src(self.zip(self.base / 'tool_out.tgz'), env=env)
        self.assertTrue((self.base/'swap_mark').exists(), r.stderr)
        self.assertFalse((self.base/'evil_mark').exists())
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(mark.read_text().endswith('/tar'), mark.read_text())
        # 2) #! script symlink swap: ESTALE check blocks evil from running.
        shdir = self.base / 'tools_sh'; shdir.mkdir()
        sh_good = shdir / 'good'; sh_evil = shdir / 'evil'; sh_link = shdir / 'tar'
        sh_good.write_text('#!/bin/sh\nexec "$R21_REAL_TAR" "$@"\n')
        sh_evil.write_text('#!/bin/sh\ntouch "$R21_EVIL_MARK"\nexit 1\n')
        sh_good.chmod(0o755); sh_evil.chmod(0o755); sh_link.symlink_to(sh_good)
        env2 = self.preload(self.so('r21_tool', HOOK), R21_MODE='tool_swap', R21_TOOL=str(shdir),
                            R21_LINK=str(sh_link), R21_EVIL=str(sh_evil), R21_MARK=str(self.base/'sh_swap_mark'))
        env2.update(PATH=str(shdir)+':'+self.env['PATH'], R21_REAL_TAR=shutil.which('tar'),
                    R21_EVIL_MARK=str(self.base/'sh_evil_mark'))
        r2 = self.run_src(self.zip(self.base / 'tool_sh_out.tgz'), env=env2)
        self.assertTrue((self.base/'sh_swap_mark').exists(), r2.stderr)
        self.assertFalse((self.base/'sh_evil_mark').exists())
        self.assertNotEqual(r2.returncode, 0, r2.stderr)

    def test_r21_8_remove_dir_contents_checks_st_dev(self):
        src = (ROOT/'compiler/runtime/services.inc').read_text()
        body = src[src.index('static int remove_dir_contents_at('):src.index('int resize_an_image(')]
        self.assertRegex(body, r'remove_dir_contents_at\s*\(\s*int\s+dirfd\s*,\s*int\s+depth\s*,\s*dev_t\s+root_dev')
        self.assertRegex(body, r'(?:before|now)\.st_dev\s*!=\s*root_dev')
        # A live cross-device mount requires CAP_SYS_ADMIN.

    def test_r21_10_new_db_bad_shebang_sqlite3_error(self):
        bindir = self.base / 'badbin'; bindir.mkdir()
        bad = bindir / 'sqlite3'; bad.write_text('#!/nonexistent/interp\n'); bad.chmod(0o755)
        env = dict(self.env, PATH=str(bindir))
        src = f'save a row\n  "{self.base / "new.sqlite"}"\n  "items"\n  "name"\n  "a"\n'
        r = self.run_src(src, env=env)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn(b'could not run sqlite3', r.stderr)
        self.assertNotIn(b'could not save the row', r.stderr)

    def test_r21_7_save_a_row_no_double_close_ebadf(self):
        hook = r"""
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
static int watched=-1, failed;
int openat(int d,const char *p,int f,...){static int(*real)(int,const char*,int,...);if(!real)real=dlsym(RTLD_NEXT,"openat");int fd=real(d,p,f,0600);if(fd>=0 && strstr(p,".perform-db-"))watched=fd;return fd;}
int renameat2(int a,const char *b,int c,const char *d,unsigned int f){static int(*real)(int,const char*,int,const char*,unsigned int);if(!real)real=dlsym(RTLD_NEXT,"renameat2");if(strstr(b,".perform-db-") && !failed){failed=1;const char *mark=getenv("R21_RENAME_MARK");if(mark){int m=open(mark,O_WRONLY|O_CREAT|O_TRUNC,0600);if(m>=0)close(m);}errno=EIO;return -1;}return real(a,b,c,d,f);}
int close(int fd){static int(*real)(int);if(!real)real=dlsym(RTLD_NEXT,"close");int rc=real(fd);if(fd==watched){int saved=errno;const char *p=getenv("R21_CLOSE_LOG");int out=open(p,O_WRONLY|O_CREAT|O_APPEND,0600);if(out>=0){char b[64];int n=snprintf(b,sizeof b,"%d %d %d\n",fd,rc,saved);write(out,b,n);real(out);}errno=saved;}return rc;}
"""
        body = "import pathlib,sys\np=pathlib.Path(sys.argv[-1]);p.write_bytes(b\"DB\")\nfor line in sys.stdin:\n if \"COMMIT;\" in line: print(\"1\"); print(\"PERFORM_COMMIT_OK\")\n"
        env = self.tool('sqlite3', body)
        so = self.so('r21_close', hook); prev = env.get('LD_PRELOAD', '')
        env['LD_PRELOAD'] = f'{so}:{prev}' if prev else str(so)
        log = self.base/'close.log'; env['R21_CLOSE_LOG'] = str(log)
        rename_mark = self.base/'rename.mark'; env['R21_RENAME_MARK'] = str(rename_mark)
        src = f'save a row\n  "{self.base / "close.sqlite"}"\n  "items"\n  "name"\n  "a"\n'
        r = self.run_src(src, env=env)
        self.assertNotEqual(r.returncode, 0, r.stderr)
        self.assertTrue(rename_mark.exists(), r.stderr)
        self.assertTrue(log.exists(), r.stderr)
        self.assertFalse(any(line.split()[1] == '-1' and line.split()[2] == '9' for line in log.read_text().splitlines()))

    def test_r21_11_zip_publish_symlink_swap_rejected(self):
        hook = r"""
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#include <stdio.h>
static int fired;
int fstatat(int a,const char *b,struct stat *st,int flags){static int(*real)(int,const char*,struct stat*,int);if(!real)real=dlsym(RTLD_NEXT,"fstatat");
 int rc=real(a,b,st,flags);
 if(!fired && rc==0 && (flags&AT_SYMLINK_NOFOLLOW) && strstr(b,".perform-unzip-") && !strstr(b,"backup") && S_ISLNK(st->st_mode)){
  fired=1;unlinkat(a,".r21-evil-tmp",0);symlinkat("EVIL_TARGET",a,".r21-evil-tmp");renameat(a,".r21-evil-tmp",a,b);
  int m=open(getenv("R21_MARK"),O_CREAT|O_WRONLY,0600);if(m>=0)close(m);
 }return rc;}
"""
        dest, archive = self.pair('publish_swap', extra=(('link', b'', 0o777, 'file.txt'),))
        mark = self.base/'publish_swap_mark'
        env = self.preload(self.so('r21_publish', hook), R21_MARK=str(mark))
        r = self.run_src(self.unzip_src(dest, archive), env=env)
        self.assertTrue(mark.exists(), r.stderr)
        self.assertNotEqual(r.returncode, 0, r.stderr)
        self.assertFalse((dest/'link').is_symlink() and os.readlink(dest/'link') == 'EVIL_TARGET')

if __name__ == '__main__':
    import unittest
    unittest.main()
