"""Repeated named lookups must scale with rows, including a missing name."""
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[3]
PROGRAM = '''read a table
  "input.csv"
repeat
  last
  read a table
    column
    "{name}"
    this item
'''


class TableNamedCellLinear(unittest.TestCase):
    def test_missing_column_and_semantics(self):
        with tempfile.TemporaryDirectory(prefix='v11-p7-table-') as directory:
            work = Path(directory)
            for name in ('a', ''):
                source = work / ('lookup' + ('a' if name else 'empty') + '.perform')
                source.write_text(PROGRAM.format(name=name))
                build = subprocess.run([sys.executable, str(ROOT / 'perform'), 'build', str(source)],
                                       cwd=work, capture_output=True, timeout=90)
                self.assertEqual(build.returncode, 0, build.stderr)
            def run(data, name='a'):
                (work / 'input.csv').write_bytes(data)
                start = time.monotonic()
                result = subprocess.run([str(work / ('lookupa' if name else 'lookupempty'))],
                                        cwd=work, capture_output=True, timeout=15)
                self.assertEqual(result.returncode, 0, result.stderr)
                return result.stdout, time.monotonic() - start
            for data, expected, name in (
                (b'a,a\nfirst,second\n', b'first\n', 'a'),
                (b'"a",b\nquoted,x\n', b'quoted\n', 'a'),
                (b',b\nempty,x\n', b'empty\n', ''),
                (b'b,a\nx\n', b'', 'a'),
            ):
                self.assertEqual(run(data, name)[0], expected)
            count = 16000
            header = b','.join(f'x{i}'.encode() for i in range(count))
            missing, elapsed = run(header + b'\n' + b'z\n' * count)
            self.assertEqual(missing, b'')
            self.assertLess(elapsed, 0.75, elapsed)


    def test_header_changes_in_one_process(self):
        with tempfile.TemporaryDirectory(prefix='v11-p7-table-change-') as directory:
            work = Path(directory)
            source = work / 'change.perform'
            source.write_text(PROGRAM.replace('input.csv', 'first.csv').format(name='a')
                              + PROGRAM.replace('input.csv', 'second.csv').format(name='a'))
            (work / 'first.csv').write_text('a,b\nfirst,wrong\n')
            (work / 'second.csv').write_text('b,a\nwrong,second\n')
            build = subprocess.run([sys.executable, str(ROOT / 'perform'), 'build', str(source)],
                                   cwd=work, capture_output=True, timeout=90)
            self.assertEqual(build.returncode, 0, build.stderr)
            result = subprocess.run([str(work / 'change')], cwd=work,
                                    capture_output=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, b'second\n')


if __name__ == '__main__':
    unittest.main()
