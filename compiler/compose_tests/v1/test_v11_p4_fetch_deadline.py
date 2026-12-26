"""A fetch deadline still applies after curl closes its output pipes."""
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
STUB = '''#!/usr/bin/python3
import os, sys
args = sys.argv[1:]
if '--output' in args:
    with open(args[args.index('--output') + 1], 'wb') as output:
        output.write(b'PAYLOAD')
os.write(1, b'200')
if os.environ.get('STUB_SLOW') == '1':
    os.execv('/bin/sh', ['sh', '-c', 'exec 1>&- 2>&-; sleep 3'])
os.close(1)
os.close(2)
'''


@unittest.skipUnless(shutil.which('cc') and shutil.which('sleep') and Path('/bin/sh').exists(),
                     'C compiler, sleep, and shell required')
class FetchDeadline(unittest.TestCase):
    def test_closed_pipes_do_not_bypass_deadline(self):
        with tempfile.TemporaryDirectory() as temp:
            work = Path(temp)
            stub_dir = work / 'bin'
            stub_dir.mkdir()
            stub = stub_dir / 'curl'
            stub.write_text(STUB)
            stub.chmod(0o755)
            destination = work / 'download.bin'
            sources = {
                'http': 'HTTP request\n  GET\n  "http://example.test/file"\n  1\n',
                'download': f'download to a file\n  "http://example.test/file"\n  "{destination}"\n  1\n',
            }
            env = dict(os.environ, PATH=str(stub_dir) + os.pathsep + os.environ.get('PATH', ''))
            for name, source_text in sources.items():
                source = work / (name + '.perform')
                source.write_text(source_text)
                build = subprocess.run([sys.executable, str(ROOT / 'perform'), 'build', str(source)],
                                       cwd=work, capture_output=True, timeout=60)
                self.assertEqual(build.returncode, 0, build.stderr)
                binary = source.with_suffix('')
                slow_env = dict(env, STUB_SLOW='1')
                started = time.monotonic()
                slow = subprocess.run([str(binary)], cwd=work, env=slow_env,
                                      capture_output=True, timeout=5)
                elapsed = time.monotonic() - started
                with self.subTest(name=name, mode='slow'):
                    self.assertLess(elapsed, 2.2)
                    self.assertEqual(slow.returncode, 1, slow.stderr)
                    self.assertIn((name == 'http' and b'HTTP request could not reach' or
                                   b'download to a file could not reach'), slow.stderr)
                    if name == 'download':
                        self.assertFalse(destination.exists())
                fast = subprocess.run([str(binary)], cwd=work, env=env,
                                      capture_output=True, timeout=5)
                with self.subTest(name=name, mode='fast'):
                    self.assertEqual(fast.returncode, 0, fast.stderr)
                    if name == 'http':
                        self.assertIn(b'PAYLOAD', fast.stdout)
                    else:
                        self.assertEqual(destination.read_bytes(), b'PAYLOAD')


if __name__ == '__main__':
    unittest.main()
