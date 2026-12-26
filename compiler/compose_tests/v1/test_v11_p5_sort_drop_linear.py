"""Correctness and large-input timing for line sorting and deduplication."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[3]
PROGRAMS = {
    'list': 'list a directory\n  "listed"\n',
    'sort_asc': 'read a file\n  standard input\nsort lines\n  a to z\n',
    'sort_desc': 'read a file\n  standard input\nsort lines\n  z to a\n',
    'sort_field': 'read a file\n  standard input\nsort lines\n  smallest first\n  spaces\n  1\n',
    'drop': 'read a file\n  standard input\ndrop repeated lines\n',
    'groups': 'read a file\n  standard input\ncount each group\n',
}


class SortDropLinear(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which('clang'):
            raise unittest.SkipTest('clang required')
        cls.temp = tempfile.TemporaryDirectory(prefix='v11-p5-sort-')
        cls.work = Path(cls.temp.name)
        for name, program in PROGRAMS.items():
            source = cls.work / (name + '.perform')
            source.write_text(program)
            build = subprocess.run([sys.executable, str(ROOT / 'compiler/compile.py'),
                                    str(source)], cwd=cls.work, capture_output=True,
                                   timeout=120)
            if build.returncode:
                raise AssertionError((name, build.stderr))

    @classmethod
    def tearDownClass(cls):
        if hasattr(cls, 'temp'):
            cls.temp.cleanup()

    def run_case(self, name, data=b'', limit=None):
        start = time.monotonic()
        result = subprocess.run([str(self.work / name)], input=data,
                                cwd=self.work, capture_output=True, timeout=15)
        elapsed = time.monotonic() - start
        self.assertEqual(result.returncode, 0, result.stderr)
        if limit is not None:
            self.assertLess(elapsed, limit, (name, elapsed))
        return result.stdout

    def test_exact_results(self):
        folder = self.work / 'listed'
        folder.mkdir(exist_ok=True)
        for name in ('z', 'B', 'a', '10', '.dot'):
            (folder / name).touch()
        self.assertEqual(self.run_case('list'), b'.dot\n10\nB\na\nz\n')
        self.assertEqual(self.run_case('sort_asc', b'b\na\na\n\n'), b'\na\na\nb\n')
        self.assertEqual(self.run_case('sort_desc', b'b\na\na\n\n'), b'b\na\na\n\n')
        self.assertEqual(self.run_case('sort_asc', b'10\n-2\n2\n-10\n'), b'-10\n-2\n2\n10\n')
        self.assertEqual(self.run_case('sort_field', b'2 second\n-1 first\n2 third\n'),
                         b'-1 first\n2 second\n2 third\n')
        self.assertEqual(self.run_case('drop', b'b\n\na\nb\n\na\n'), b'b\n\na\n')
        self.assertEqual(self.run_case('groups', b'b\n\na\nb\n\na\n'),
                         b'2 b\n2 \n2 a\n')

    def test_large_inputs(self):
        folder = self.work / 'listed'
        folder.mkdir(exist_ok=True)
        for i in range(32000):
            (folder / f'{i:05d}').touch()
        names = self.run_case('list', limit=0.5).splitlines()
        self.assertEqual(names, sorted(names))
        data = b''.join(f'{i:06d}\n'.encode() for i in range(200000, 0, -1))
        output = self.run_case('sort_asc', data, limit=2.0)
        self.assertEqual(output[:7], b'000001\n')
        self.assertEqual(output[-7:], b'200000\n')
        distinct = b''.join(f'{i:05d}\n'.encode() for i in range(32000))
        self.assertEqual(self.run_case('drop', distinct, limit=0.5), distinct)
        self.assertEqual(self.run_case('groups', distinct, limit=0.5).count(b'\n'), 32000)

    def test_standalone_parity(self):
        harness = self.work / 'standalone.c'
        harness.write_text('#include "' + str(ROOT / "compiler/companion.c") + '"\n' + '''int main(int argc, char **argv) {
    size_t cap = 1024, n = 0;
    char *buf = malloc(cap);
    int ch;
    while ((ch = getchar()) != EOF) {
        if (n == cap) { cap *= 2; buf = realloc(buf, cap); }
        buf[n++] = (char)ch;
    }
    kept_block = buf;
    kept_block_length = n;
    if (argv[1][0] == 's') {
        struct result_line dir = {.text = "a to z", .length = 6};
        sort_lines(&dir, 1);
    } else if (argv[1][0] == 'd') drop_repeated_lines(NULL, 0);
    else if (argv[1][0] == 'g') {
        struct result_line fields[2] = {
            {.text = "the count", .length = 9},
            {.text = "the group", .length = 9}
        };
        count_each_group(fields, 2);
    } else count_each_group(NULL, 0);
    free(buf);
    return 0;
}
''')
        binary = self.work / 'standalone'
        build = subprocess.run(['clang', '-O2', '-ffunction-sections', '-fdata-sections',
                                '-Wl,--gc-sections', str(harness), '-o', str(binary)],
                               capture_output=True, timeout=120)
        self.assertEqual(build.returncode, 0, build.stderr)
        for mode, composed, data in (
            ('s', 'sort_asc', b'2\n-1\n2\n'),
            ('d', 'drop', b'b\n\na\nb\n'),
            ('g', 'groups', b'b\n\na\nb\n'),
        ):
            result = subprocess.run([str(binary), mode], input=data, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            expected = b'2\nb\n1\n\n1\na\n' if mode == 'g' else self.run_case(composed, data)
            self.assertEqual(result.stdout, expected)
        data = b''.join(f'{i:06d}\n'.encode() for i in range(200000, 0, -1))
        start = time.monotonic()
        result = subprocess.run([str(binary), 's'], input=data, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertLess(time.monotonic() - start, 2.0)
        self.assertEqual(result.stdout[:7], b'000001\n')
        distinct = b''.join(f'{i:05d}\n'.encode() for i in range(32000))
        for mode in ('d', 'g'):
            start = time.monotonic()
            result = subprocess.run([str(binary), mode], input=distinct,
                                    capture_output=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertLess(time.monotonic() - start, 0.5)


if __name__ == '__main__':
    unittest.main()
