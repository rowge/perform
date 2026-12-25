#!/usr/bin/env python3
"""R19 publication, child output, and image sidecar regressions."""
import os
import subprocess
import shutil
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
for directory in (str(ROOT / 'reader'), str(ROOT / 'compiler')):
    if directory not in sys.path:
        sys.path.insert(0, directory)
from compose_tests.v1 import test_d, test_r17_wave


UNDUMPABLE = r'''
#define _GNU_SOURCE
#include <sys/prctl.h>
__attribute__((constructor)) static void nondumpable(void) { prctl(PR_SET_DUMPABLE, 0, 0, 0, 0); }
'''

UNLINK_RACE = r'''
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
static int fired;
int unlink(const char *name) {
    static int (*real)(const char *);
    if (!real) real=dlsym(RTLD_NEXT,"unlink");
    if (!fired && strstr(name,".perform-unzip-backup-")) {
        fired=1;
        char tmp[4096];
        snprintf(tmp,sizeof(tmp),"%s.victim",name);
        int fd=open(tmp,O_WRONLY|O_CREAT|O_EXCL,0600);
        if(fd>=0){(void)write(fd,"VICTIM",6);close(fd);rename(tmp,name);}
        const char *mark=getenv("R19_MARK");
        if(mark){int m=open(mark,O_WRONLY|O_CREAT|O_TRUNC,0600);
            if(m>=0){(void)write(m,name,strlen(name));close(m);}}
        errno=EAGAIN;return -1;
    }
    return real(name);
}
'''

PUBLISH_RACE = r'''
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
static int fired;
static int race(int fd,const char *src,const char *dst) {
    if(fired || !strstr(src,".perform-dl-") || strstr(src,"backup")
       || strcmp(dst,"out.bin")) return 0;
    fired=1;
    char tmp[4096];
    snprintf(tmp,sizeof(tmp),"%s.victim",src);
    int victim=openat(fd,tmp,O_WRONLY|O_CREAT|O_EXCL,0600);
    if(victim>=0){(void)write(victim,"VICTIM",6);close(victim);
        if(renameat(fd,tmp,fd,src)!=0){unlinkat(fd,tmp,0);return 0;}}
    const char *mark=getenv("R19_MARK");
    if(mark){int m=open(mark,O_WRONLY|O_CREAT|O_TRUNC,0600);
        if(m>=0){(void)write(m,src,strlen(src));close(m);}}
    errno=EAGAIN;return -1;
}
int renameat(int a,const char*b,int c,const char*d) {
    static int(*real)(int,const char*,int,const char*);
    if(!real)real=dlsym(RTLD_NEXT,"renameat");
    if(race(a,b,d))return -1;return real(a,b,c,d);
}
int renameat2(int a,const char*b,int c,const char*d,unsigned int flags) {
    static int(*real)(int,const char*,int,const char*,unsigned int);
    if(!real)real=dlsym(RTLD_NEXT,"renameat2");
    if(race(a,b,d))return -1;return real(a,b,c,d,flags);
}
'''


class TestR19Wave(test_d.StageDTestBase):
    setUp = test_r17_wave.TestR17Wave.setUp
    prepare = test_r17_wave.TestR17Wave.prepare
    run_src = test_r17_wave.TestR17Wave.run_src
    so = test_r17_wave.TestR17Wave.so
    unzip_src = test_r17_wave.TestR17Wave.unzip_src
    pair = test_r17_wave.TestR17Wave.pair

    def _tools(self, body):
        directory = self.base / 'bin'; directory.mkdir(exist_ok=True)
        for name in ('curl', 'magick'):
            tool = directory / name
            tool.write_text(f'#!{sys.executable}\n' + body)
            tool.chmod(0o755)
        return dict(self.env, PATH=str(directory) + os.pathsep + self.env['PATH'])

    def _download(self, path):
        return f'download to a file\n  "http://127.0.0.1/x"\n  "{path}"\n  2\n'

    def _resize(self, path):
        image = self.base / 'input.png'; image.write_bytes(b'INPUT')
        return f'resize an image\n  "{image}"\n  "{path}"\n  10\n  10\n'

    def _no_temps(self, folder):
        self.assertEqual([p.name for p in folder.iterdir() if p.name.startswith('.perform-')], [])

    def test_01_r19_1_nondumpable_tar_and_fake_tools(self):
        preload = str(self.so('undumpable', UNDUMPABLE))
        tree = self.base / 'tree'; tree.mkdir(); (tree / 'file').write_bytes(b'INPUT')
        archive = self.base / 'archive.tgz'
        src = f'zip and unzip\n  zip\n  "{tree}"\n  "{archive}"\n'
        r = self.run_src(src, env=dict(self.env, LD_PRELOAD=preload))
        self.assertEqual(r.returncode, 0, r.stderr)
        with tarfile.open(archive) as tar:
            self.assertIn(b'INPUT', [tar.extractfile(m).read() for m in tar if m.isfile()])
        unpack = self.base / 'unpacked'; unpack.mkdir()
        r = self.run_src(self.unzip_src(unpack, archive), env=dict(self.env, LD_PRELOAD=preload))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((unpack / 'file').read_bytes(), b'INPUT')
        # The wrapper moves the destination before GNU tar writes its archive.
        tar_binary = shutil.which('tar')
        self.assertIsNotNone(tar_binary)
        bindir = self.base / 'tarbin'; bindir.mkdir()
        wrapper = bindir / 'tar'
        wrapper.write_text(f'#!{sys.executable}\nimport os,pathlib\np=pathlib.Path(os.environ["R19_MOVE"])\np.rename(str(p)+".old")\np.mkdir()\nos.execv({tar_binary!r}, [{tar_binary!r}, *os.sys.argv[1:]])\n')
        wrapper.chmod(0o755)
        moved = self.base / 'tar_moved'; moved.mkdir()
        moved_archive = moved / 'archive.tgz'
        tar_env = dict(self.env, LD_PRELOAD=preload,
                       PATH=str(bindir) + os.pathsep + self.env['PATH'], R19_MOVE=str(moved))
        r = self.run_src(f'zip and unzip\n  zip\n  "{tree}"\n  "{moved_archive}"\n', env=tar_env)
        self.assertNotEqual(r.returncode, 0, r.stderr)
        self.assertEqual(list(moved.iterdir()), [])
        self._no_temps(Path(str(moved) + '.old'))

        body = '''import os,pathlib,sys
args=sys.argv[1:]
out=args[args.index('--output')+1] if pathlib.Path(sys.argv[0]).name=='curl' else args[-1]
parent=os.environ.get('R19_MOVE')
if parent:
    pathlib.Path(parent).rename(parent+'.old')
    pathlib.Path(parent).mkdir()
with open(out,'wb') as f: f.write(b'BODY')
pathlib.Path(os.environ['R19_WRITTEN']).write_bytes(b'BODY')
if pathlib.Path(sys.argv[0]).name=='curl': print('200',end='')
'''
        env = self._tools(body); env['LD_PRELOAD'] = preload
        for kind in ('curl', 'magick'):
            for moved in (False, True):
                with self.subTest(kind=kind, moved=moved):
                    folder = self.base / f'{kind}_{moved}'; folder.mkdir()
                    output = folder / 'out.bin'; output.write_bytes(b'KEEP')
                    mark = self.base / f'{kind}_{moved}.written'
                    runenv = dict(env, R19_WRITTEN=str(mark))
                    if moved: runenv['R19_MOVE'] = str(folder)
                    source = self._download(output) if kind == 'curl' else self._resize(output)
                    r = self.run_src(source, env=runenv)
                    self.assertEqual(mark.read_bytes(), b'BODY')
                    if moved:
                        self.assertNotEqual(r.returncode, 0, r.stderr)
                        self.assertFalse(output.exists())
                        old = Path(str(folder) + '.old')
                        self.assertEqual((old / 'out.bin').read_bytes(), b'KEEP')
                        self._no_temps(old)
                    else:
                        self.assertEqual(r.returncode, 0, r.stderr)
                        self.assertEqual(output.read_bytes(), b'BODY')

    def test_02_r19_2_resize_multiframe_no_zero_byte_no_sidecars(self):
        body = '''import os,pathlib,sys
out=pathlib.Path(sys.argv[-1])
if os.environ.get('R19_SIDE')=='1':
    out.with_name(out.stem+'-0.png').write_bytes(b'FRAME0')
    out.with_name(out.stem+'-1.png').write_bytes(b'FRAME1')
    if os.environ.get('R19_EMPTY')=='1': out.write_bytes(b'')
else: out.write_bytes(b'VALID')
'''
        env = self._tools(body)
        for existing in (False, True):
            for empty in (False, True):
                with self.subTest(existing=existing, empty=empty):
                    folder = self.base / f'frames_{existing}_{empty}'; folder.mkdir()
                    output = folder / 'out.png'
                    if existing: output.write_bytes(b'KEEP')
                    r = self.run_src(self._resize(output), env=dict(env, R19_SIDE='1', R19_EMPTY=str(int(empty))))
                    self.assertNotEqual(r.returncode, 0, r.stderr)
                    self.assertEqual(output.read_bytes() if output.exists() else None,
                                     b'KEEP' if existing else None)
                    self.assertEqual(sorted(p.name for p in folder.iterdir()), ['out.png'] if existing else [])
        folder = self.base / 'valid'; folder.mkdir(); output = folder / 'out.png'
        r = self.run_src(self._resize(output), env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(output.read_bytes(), b'VALID')
        self._no_temps(folder)

    def test_03_r19_3_zip_backup_unlink_fail_preserves_replacement(self):
        dest, archive = self.pair('backup_race')
        mark = self.base / 'backup_race_mark'
        env = dict(self.env, LD_PRELOAD=str(self.so('unlink_race', UNLINK_RACE)), R19_MARK=str(mark))
        r = self.run_src(self.unzip_src(dest, archive), env=env)
        self.assertNotEqual(r.returncode, 0, r.stderr)
        victim = Path(mark.read_text())
        self.assertEqual(victim.read_bytes(), b'VICTIM')

    def test_04_r19_4_publish_temp_at_cleanup_preserves_replacement(self):
        body = '''import pathlib,sys
pathlib.Path(sys.argv[sys.argv.index('--output')+1]).write_bytes(b'BODY')
print('200',end='')
'''
        env = self._tools(body)
        folder = self.base / 'publish_race'; folder.mkdir()
        output = folder / 'out.bin'; output.write_bytes(b'KEEP')
        mark = self.base / 'publish_race_mark'
        env.update(LD_PRELOAD=str(self.so('publish_race', PUBLISH_RACE)), R19_MARK=str(mark))
        r = self.run_src(self._download(output), env=env)
        self.assertNotEqual(r.returncode, 0, r.stderr)
        self.assertEqual(output.read_bytes(), b'KEEP')
        self.assertEqual((folder / mark.read_text()).read_bytes(), b'VICTIM')


if __name__ == '__main__':
    import unittest
    unittest.main()
