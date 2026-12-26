"""Caught bad rows must release the delimiter search table."""
from pathlib import Path
import resource
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]
PROGRAM = '''read a file as rows
  "rows.txt"
read a file as delim
  "delim.txt"
read a file as iterations
  "iterations.txt"
repeat
  iterations
  choose
    keep lines
      from rows
      require fields
      delim
      "{fields}"
    --- on success
    nothing
    --- on error
    nothing
hand back a result
  "done"
'''


class KeepLinesPrefixLeak(unittest.TestCase):
    def test_caught_failure_under_memory_limit(self):
        with tempfile.TemporaryDirectory(prefix='v11-p7-keep-') as directory:
            work = Path(directory)
            (work / 'rows.txt').write_bytes(b'bad\nbad\n')
            (work / 'delim.txt').write_bytes(b'a' * 500_000)
            (work / 'iterations.txt').write_bytes(b'x\n' * 120)
            for fields in (1, 2):
                source = work / f'keep{fields}.perform'
                source.write_text(PROGRAM.format(fields=fields))
                build = subprocess.run([sys.executable, str(ROOT / 'perform'), 'build', str(source)],
                                       cwd=work, capture_output=True, timeout=90)
                self.assertEqual(build.returncode, 0, build.stderr)
                def limit():
                    resource.setrlimit(resource.RLIMIT_AS, (80_000 * 1024, 80_000 * 1024))
                run = subprocess.run([str(work / f'keep{fields}')], cwd=work,
                                     capture_output=True, timeout=15, preexec_fn=limit)
                self.assertEqual((run.returncode, run.stdout), (0, b'done\n'),
                                 (fields, run.stderr[-120:]))
                if fields == 2:
                    self.assertIn(b'keep lines expected 2 fields', run.stderr)


if __name__ == '__main__':
    unittest.main()
