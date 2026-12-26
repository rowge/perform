"""Removing many watched files has linear scan cost."""
import os
from pathlib import Path
import select
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[3]


def cpu_seconds(pid):
    fields = Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()
    return (int(fields[11]) + int(fields[12])) / os.sysconf('SC_CLK_TCK')


class WatchDeleteLinear(unittest.TestCase):
    def test_delete_scaling_and_reappearance(self):
        with tempfile.TemporaryDirectory(prefix='v11-p7-') as tmp:
            work = Path(tmp)
            folder = work / 'watchbox'
            folder.mkdir()
            source = work / 'watch.perform'
            source.write_text('watch a path\n  "1"\n  "watchbox"\n  hand back a result\n    last\n')
            env = dict(os.environ, PERFORM_CACHE_DIR=str(work / 'cache'),
                       TMPDIR=str(work))
            built = subprocess.run([sys.executable, str(ROOT / 'perform'), 'build', str(source)],
                                   cwd=work, env=env, capture_output=True, timeout=90)
            self.assertEqual(built.returncode, 0, built.stderr)
            binary = source.with_suffix('')

            def measure(count):
                for i in range(count):
                    (folder / f'{i:05d}').touch()
                proc = subprocess.Popen([str(binary)], cwd=work, env=env,
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                try:
                    time.sleep(2.3)
                    self.assertIsNone(proc.poll())
                    start = cpu_seconds(proc.pid)
                    for path in folder.iterdir():
                        path.unlink()
                    time.sleep(4.5)
                    return cpu_seconds(proc.pid) - start
                finally:
                    proc.terminate()
                    proc.communicate(timeout=10)

            small = measure(10000)
            large = measure(40000)
            self.assertLess(large, small * 7 + 0.35, (small, large))
            proc = subprocess.Popen([str(binary)], cwd=work, env=env,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            try:
                time.sleep(1.3)
                (folder / 'new').write_text('hello')
                ready, _, _ = select.select([proc.stdout], [], [], 5)
                self.assertTrue(ready)
                self.assertIn(b'new', os.read(proc.stdout.fileno(), 4096))
            finally:
                proc.terminate()
                proc.communicate(timeout=10)


if __name__ == '__main__':
    unittest.main()
