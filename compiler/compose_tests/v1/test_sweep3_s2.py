"""S2: private builds, output identity, inode watches, regex deadline."""
import os
from pathlib import Path
import select
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[3]
SCRATCH = ROOT.parent / 'scratch'


class Sweep3S2(unittest.TestCase):
    def setUp(self):
        SCRATCH.mkdir(exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(dir=SCRATCH, prefix='s2-')
        self.addCleanup(self.tmp.cleanup)
        self.work = Path(self.tmp.name)

    def build(self, source, name='job', env=None, mask=None):
        listing = self.work / (name + '.perform')
        listing.write_text(source)
        options = {'umask': mask} if mask is not None else {}
        result = subprocess.run([sys.executable, str(ROOT / 'compiler/compile.py'), str(listing)],
                                cwd=self.work, env=env, capture_output=True, timeout=40, **options)
        return listing, result

    def wrapper(self):
        real = shutil.which('clang')
        self.assertIsNotNone(real)
        bindir = self.work / 'bin'
        bindir.mkdir()
        wrapper = bindir / 'clang'
        wrapper.write_text('''#!/usr/bin/python3
import os, subprocess, sys, stat
from pathlib import Path
args=sys.argv[1:]
r=subprocess.run([os.environ['REAL_CLANG'], *args])
if '-o' in args:
    out=Path(args[args.index('-o')+1])
    if out.name.startswith('.pf-') and r.returncode == 0:
        with open(os.environ['HOOK_LOG'], 'a') as f: f.write(str(stat.S_IMODE(out.stat().st_mode))+'\\n')
        if os.environ['HOOK_MODE'] == 'inspect':
            p=subprocess.run([str(out), '-t'], capture_output=True)
            Path(os.environ['HOOK_TEXT']).write_bytes(p.stdout)
        if os.environ['HOOK_MODE'] == 'replace':
            out.unlink()
            os.link(os.environ['VICTIM'], out)
sys.exit(r.returncode)
''')
        wrapper.chmod(0o755)
        env = dict(os.environ, PATH=str(bindir) + os.pathsep + os.environ.get('PATH', ''),
                   REAL_CLANG=real, HOOK_LOG=str(self.work / 'hook.log'),
                   HOOK_TEXT=str(self.work / 'hook.txt'), HOOK_MODE='none',
                   VICTIM=str(self.work / 'victim'))
        return env

    def test_private_linker_output_and_final_mode(self):
        env = self.wrapper()
        env['HOOK_MODE'] = 'inspect'
        source = 'hand back a result\n  "private words"\n'
        listing = self.work / 'job.perform'
        listing.write_text(source)
        listing.chmod(0o600)
        built = subprocess.run([sys.executable, str(ROOT / 'compiler/compile.py'), str(listing)],
                               cwd=self.work, env=env, umask=0o022, capture_output=True, timeout=40)
        self.assertEqual(built.returncode, 0, built.stderr)
        modes = (self.work / 'hook.log').read_text().splitlines()
        self.assertTrue(modes, 'clang hook did not fire')
        self.assertEqual(int(modes[-1]), 0o700)
        self.assertIn(b'private words', (self.work / 'hook.txt').read_bytes())
        self.assertEqual(stat.S_IMODE((self.work / 'job').stat().st_mode), 0o700)
        self.assertEqual(subprocess.run([self.work / 'job'], capture_output=True, timeout=5).stdout,
                         b'private words\n')

    def test_substituted_linker_output_is_rejected(self):
        env = self.wrapper()
        victim_src = self.work / 'victim.c'
        victim_src.write_text('#include <stdio.h>\nint main(void){puts("REPLACED");return 0;}\n')
        subprocess.run([env['REAL_CLANG'], str(victim_src), '-o', env['VICTIM']],
                       check=True, capture_output=True, timeout=20)
        env['HOOK_MODE'] = 'replace'
        _, bad = self.build('hand back a result\n  "good"\n', env=env)
        self.assertTrue((self.work / 'hook.log').exists(), 'swap hook did not fire')
        self.assertNotEqual(bad.returncode, 0, bad.stderr)
        self.assertFalse((self.work / 'job').exists())
        env['HOOK_MODE'] = 'none'
        _, good = self.build('hand back a result\n  "good"\n', env=env)
        self.assertEqual(good.returncode, 0, good.stderr)
        self.assertEqual(subprocess.run([self.work / 'job'], capture_output=True, timeout=5).stdout, b'good\n')

    def test_watch_replaced_inode_same_size_and_mtime(self):
        target = self.work / 'watched'
        target.write_bytes(b'old')
        source = f'watch a path\n  1\n  "{target}"\n  hand back a result\n    "changed"\n'
        _, built = self.build(source)
        self.assertEqual(built.returncode, 0, built.stderr)
        proc = subprocess.Popen([self.work / 'job'], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            time.sleep(1.2)
            old = target.stat()
            replacement = self.work / 'next'
            replacement.write_bytes(b'new')
            os.utime(replacement, ns=(old.st_atime_ns, old.st_mtime_ns))
            replacement.replace(target)
            self.assertNotEqual(target.stat().st_ino, old.st_ino)
            ready, _, _ = select.select([proc.stdout], [], [], 4.5)
            first = os.read(proc.stdout.fileno(), 4096) if ready else b''
            self.assertEqual(first, b'changed\n')
        finally:
            proc.terminate()
            proc.communicate(timeout=3)
        # Control: an ordinary size change still reports.
        proc = subprocess.Popen([self.work / 'job'], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            time.sleep(1.2)
            target.write_bytes(b'longer')
            ready, _, _ = select.select([proc.stdout], [], [], 4.5)
            self.assertEqual(os.read(proc.stdout.fileno(), 4096) if ready else b'', b'changed\n')
        finally:
            proc.terminate()
            proc.communicate(timeout=3)

    def test_regex_compilation_shares_one_second_deadline(self):
        source = ('read a file as pattern\n  standard input\n'
                  'match a pattern\n  search\n  pattern\n  "a"\n')
        _, built = self.build(source)
        self.assertEqual(built.returncode, 0, built.stderr)
        binary = self.work / 'job'
        start = time.monotonic()
        slow = subprocess.run([binary], input=b'a?' * 25000, capture_output=True, timeout=5)
        elapsed = time.monotonic() - start
        self.assertEqual(slow.returncode, 1, slow.stderr)
        self.assertLess(elapsed, 2.5)
        normal = subprocess.run([binary], input=b'a?', capture_output=True, timeout=5)
        self.assertEqual((normal.returncode, normal.stdout, normal.stderr), (0, b'a\n', b''))


if __name__ == '__main__':
    unittest.main()
