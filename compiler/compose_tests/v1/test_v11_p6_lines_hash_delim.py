"""Regression for keyed line tables and linear delimiter matching."""
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[3]
PROGRAMS = {
    'drop': 'read a file\n  standard input\ndrop repeated lines\n',
    'groups': 'read a file\n  standard input\ncount each group\n',
    'take': 'read a file as delim\n  "delim.txt"\nread a file\n  standard input\ntake a field\n  delim\n  1\n',
    'take2': 'read a file as delim\n  "delim.txt"\nread a file\n  standard input\ntake a field\n  delim\n  2\n',
    'keep': 'read a file as delim\n  "delim.txt"\nread a file\n  standard input\nkeep lines\n  require fields\n  delim\n  1\n',
}


class LinesHashDelim(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix='v11-p6-lines-')
        cls.work = Path(cls.temp.name)
        for name, source in PROGRAMS.items():
            path = cls.work / (name + '.perform')
            path.write_text(source)
            result = subprocess.run([sys.executable, str(ROOT / 'perform'), 'build', str(path)],
                                    cwd=cls.work, capture_output=True, timeout=90)
            if result.returncode:
                raise AssertionError((name, result.stderr))

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def run_case(self, name, data, delimiter=None):
        if delimiter is not None:
            (self.work / 'delim.txt').write_bytes(delimiter)
        start = time.monotonic()
        result = subprocess.run([str(self.work / name)], input=data, cwd=self.work,
                                capture_output=True, timeout=15)
        return result, time.monotonic() - start

    def test_hash_collisions_and_edges(self):
        self.assertEqual(self.run_case('drop', b'b\n\na\nb\n\na\n')[0].stdout, b'b\n\na\n')
        self.assertEqual(self.run_case('groups', b'b\n\na\nb\n\na\n')[0].stdout,
                         b'2 b\n2 \n2 a\n')
        # Build the adversarial input in optimized C; Python would spend most of
        # the test time finding candidates, obscuring the runtime measurement.
        generator = self.work / 'collide.c'
        generator.write_text(r'''#include <stdint.h>
#include <stdio.h>
int main(void) {
    unsigned found = 0;
    for (uint64_t n = 0; found < 16384; n++) {
        char line[17];
        snprintf(line, sizeof line, "%016llx", (unsigned long long)n);
        uint64_t h = UINT64_C(14695981039346656037);
        for (int i = 0; i < 16; i++) { h ^= (unsigned char)line[i]; h *= UINT64_C(1099511628211); }
        if ((h & 32767) == 0) { puts(line); found++; }
    }
}''')
        binary = self.work / 'collide'
        subprocess.run(['clang', '-O2', str(generator), '-o', str(binary)], check=True)
        data = subprocess.run([str(binary)], capture_output=True, check=True, timeout=60).stdout
        self.assertEqual(data.count(b'\n'), 16384)
        control = b''.join(f'{i:016x}\n'.encode() for i in range(16384))
        for name in ('drop', 'groups'):
            baseline, control_elapsed = self.run_case(name, control)
            self.assertEqual(baseline.returncode, 0, baseline.stderr)
            result, elapsed = self.run_case(name, data)
            self.assertEqual(result.returncode, 0, result.stderr)
            expected = data if name == 'drop' else b''.join(b'1 ' + row + b'\n' for row in data.splitlines())
            self.assertEqual(result.stdout, expected)
            self.assertLess(elapsed, min(0.5, control_elapsed * 8 + 0.10),
                            (name, control_elapsed, elapsed))

    def test_take_near_match_and_edges(self):
        result, elapsed = self.run_case('take', b'a' * 2_000_000 + b'\n', b'a' * 64_000 + b'b')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, b'a' * 2_000_000 + b'\n')
        self.assertLess(elapsed, 0.5, elapsed)
        for delim, data, expected in ((b'aba', b'ababa\n', b'\n'),
                                      (b'aab', b'aaaab\n', b'aa\n'),
                                      (b'::', b'abc\n', b'abc\n')):
            self.assertEqual(self.run_case('take', data, delim)[0].stdout, expected)
        self.assertEqual(self.run_case('take2', b'abc\n', b'::')[0].stdout, b'\n')

    def test_keep_near_match_and_edges(self):
        row = b'a' * 400_000 + b'\n'
        result, elapsed = self.run_case('keep', row, b'a' * 200_000 + b'b')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, row)
        self.assertLess(elapsed, 0.5, elapsed)
        for delim, data, ok in ((b'aba', b'ababa\n', False),
                                (b'aba', b'xxx\n', True),
                                (b'::', b'\n', False)):
            result, _ = self.run_case('keep', data, delim)
            self.assertEqual(result.returncode == 0, ok)


if __name__ == '__main__':
    unittest.main()
