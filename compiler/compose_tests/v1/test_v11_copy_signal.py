"""Interrupted copies leave no public or staged output."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]
SOURCES = {
    "copy": 'move, copy, or delete\n  copy\n  "src"\n  "dst"\n',
    "copydir": 'move, copy, or delete\n  copy\n  "tree"\n  "out"\n',
}

PRELOADS = {
    "stopwrite": r'''#define _GNU_SOURCE
#include <unistd.h>
#include <dlfcn.h>
#include <signal.h>
#include <sys/stat.h>
ssize_t write(int fd,const void *buf,size_t n){static ssize_t (*real)(int,const void*,size_t); if(!real) real=dlsym(RTLD_NEXT,"write"); ssize_t r=real(fd,buf,n); struct stat st; if(r>0 && fstat(fd,&st)==0 && S_ISREG(st.st_mode) && n>=8192) raise(SIGTERM); return r;}
''',
    "stopdir": r'''#define _GNU_SOURCE
#include <sys/stat.h>
#include <dlfcn.h>
#include <signal.h>
#include <string.h>
int mkdirat(int dirfd,const char *path,mode_t mode){static int (*real)(int,const char*,mode_t);if(!real)real=dlsym(RTLD_NEXT,"mkdirat");int r=real(dirfd,path,mode);if(r==0 && strstr(path,".perform-dir-")==path)raise(SIGTERM);return r;}
''',
}


class CopySignal(unittest.TestCase):
    def setUp(self):
        if not shutil.which("gcc"):
            self.skipTest("gcc required")
        temp = tempfile.TemporaryDirectory(prefix="v11-copy-")
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)

    def build(self, name):
        source = self.work / (name + ".perform")
        source.write_text(SOURCES[name])
        proc = subprocess.run([sys.executable, str(ROOT / "perform"), "build", str(source)],
                              cwd=self.work, capture_output=True, timeout=40)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return self.work / name

    def preload(self, name, signal="SIGTERM"):
        so = self.work / (name + signal + ".so")
        source = self.work / (name + signal + ".c")
        source.write_text(PRELOADS[name].replace("SIGTERM", signal))
        proc = subprocess.run(["gcc", "-shared", "-fPIC", "-o", str(so),
                               str(source), "-ldl"],
                              capture_output=True, timeout=15)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return so

    def run_case(self, binary, preload=None):
        env = os.environ.copy()
        if preload:
            env["LD_PRELOAD"] = str(preload)
        return subprocess.run([str(binary)], cwd=self.work, env=env,
                              capture_output=True, timeout=10)

    def test_regular_interruption_and_control(self):
        binary = self.build("copy")
        (self.work / "src").write_bytes(b"x" * 1048576)
        stop = self.preload("stopwrite")
        for sig, number in (("SIGTERM", 15), ("SIGINT", 2), ("SIGHUP", 1)):
            with self.subTest(signal=sig):
                result = self.run_case(binary, stop if sig == "SIGTERM" else self.preload("stopwrite", sig))
                self.assertIn(result.returncode, (-number, 128 + number))
                self.assertFalse((self.work / "dst").exists())
                self.assertEqual(list(self.work.glob(".perform-copy-*")), [])
        result = self.run_case(binary)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.work / "dst").stat().st_size, 1048576)
        self.assertEqual(list(self.work.glob(".perform-copy-*")), [])
        result = self.run_case(binary)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual((self.work / "dst").stat().st_size, 1048576)

    def test_directory_interruption_and_control(self):
        binary = self.build("copydir")
        tree = self.work / "tree"
        tree.mkdir()
        (tree / "a").write_text("contents")
        stop = self.preload("stopdir")
        for sig, number in (("SIGTERM", 15), ("SIGINT", 2), ("SIGHUP", 1)):
            with self.subTest(signal=sig):
                result = self.run_case(binary, stop if sig == "SIGTERM" else self.preload("stopdir", sig))
                self.assertIn(result.returncode, (-number, 128 + number))
                self.assertFalse((self.work / "out").exists())
                self.assertEqual(list(self.work.glob(".perform-dir-*")), [])
        result = self.run_case(binary)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.work / "out" / "a").read_text(), "contents")
        self.assertEqual(list(self.work.glob(".perform-dir-*")), [])


if __name__ == "__main__":
    unittest.main()
