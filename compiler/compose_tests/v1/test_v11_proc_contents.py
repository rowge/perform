"""EOF comparison for regular files whose stat size is zero."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


class ProcContents(unittest.TestCase):
    def test_proc_and_regular_files(self):
        with tempfile.TemporaryDirectory() as temp:
            work = Path(temp)
            def compare(first, second, extra=''):
                source = work / 'compare.perform'
                source.write_text('choose\n  same file contents\n'
                                  f'    "{first}"\n    "{second}"\n{extra}'
                                  '  ---\n  hand back a result\n    "EQUAL"\n'
                                  '  ---\n  hand back a result\n    "DIFFERENT"\n')
                build = subprocess.run([sys.executable, str(ROOT / 'perform'), 'build', str(source)],
                                       cwd=work, capture_output=True, timeout=60)
                self.assertEqual(build.returncode, 0, build.stderr)
                return subprocess.run([str(source.with_suffix(''))], cwd=work,
                                      capture_output=True, timeout=10)
            proc = Path('/proc/sys/kernel/osrelease')
            self.assertEqual(compare('/proc/version', proc).stdout, b'DIFFERENT\n')
            self.assertEqual(compare(proc, proc).stdout, b'EQUAL\n')
            copy = work / 'copy'
            copy.write_bytes(proc.read_bytes())
            self.assertEqual(compare(proc, copy).stdout, b'EQUAL\n')
            copy.write_bytes(b'')
            self.assertEqual(compare(proc, copy).stdout, b'DIFFERENT\n')
            self.assertEqual(compare(copy, copy).stdout, b'EQUAL\n')
            self.assertEqual(compare(copy, work / 'missing', '    second may be missing\n').stdout,
                             b'DIFFERENT\n')
            self.assertIn(b'requires separate files',
                          compare(copy, copy, '    require separate files\n').stderr)


if __name__ == '__main__':
    unittest.main()
