"""HTTP 204 publishes an empty download."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CURL_STUB = '''#!/usr/bin/python3
import os, sys
args = sys.argv[1:]
out = args[args.index('--output') + 1]
open(out, 'wb').write(os.environ.get('STUB_BODY', 'PAYLOAD').encode())
sys.stdout.write(os.environ.get('STUB_STATUS', '200'))
'''


class Download204(unittest.TestCase):
    def test_statuses_and_destination(self):
        with tempfile.TemporaryDirectory() as temp:
            work = Path(temp)
            stub_dir = work / 'bin'
            stub_dir.mkdir()
            stub = stub_dir / 'curl'
            stub.write_text(CURL_STUB)
            stub.chmod(0o755)
            dest = work / 'out.bin'
            source = work / 'download.perform'
            source.write_text(f'download to a file\n  "http://example.test/file"\n  "{dest}"\n  2\n')
            build = subprocess.run([sys.executable, str(ROOT / 'perform'), 'build', str(source)],
                                   cwd=work, capture_output=True, timeout=60)
            self.assertEqual(build.returncode, 0, build.stderr)
            binary = source.with_suffix('')
            def run(status, body):
                env = dict(os.environ, PATH=str(stub_dir) + os.pathsep + os.environ['PATH'],
                           STUB_STATUS=str(status), STUB_BODY=body)
                return subprocess.run([str(binary)], cwd=work, env=env,
                                      capture_output=True, timeout=10)
            self.assertEqual(run(200, '').returncode, 0)
            self.assertEqual(dest.read_bytes(), b'')
            dest.write_bytes(b'OLD')
            result = run(204, '')
            self.assertEqual((result.returncode, dest.read_bytes()), (0, b''), result.stderr)
            for status in (206, 302, 404, 500):
                dest.write_bytes(b'OLD')
                result = run(status, '')
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(dest.read_bytes(), b'OLD')


if __name__ == '__main__':
    unittest.main()
