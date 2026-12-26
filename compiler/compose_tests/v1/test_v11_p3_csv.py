"""CSV column names are decoded correctly and scanned once."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]


class CSVColumnLookup(unittest.TestCase):
    def setUp(self):
        if not shutil.which("gcc"):
            self.skipTest("gcc required")
        temp = tempfile.TemporaryDirectory(prefix="v11-p3-csv-")
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        source = self.work / "lookup.perform"
        source.write_text('read a table\n  "data.csv"\nrepeat\n  last\n  read a table\n    column\n    "target"\n    this item\n')
        build = subprocess.run([sys.executable, str(ROOT / "perform"), "build", str(source)],
                               cwd=self.work, capture_output=True, timeout=40)
        self.assertEqual(build.returncode, 0, build.stderr)
        self.binary = self.work / "lookup"

    def lookup(self, data, timeout=5):
        (self.work / "data.csv").write_bytes(data)
        return subprocess.run([str(self.binary)], cwd=self.work, capture_output=True,
                              timeout=timeout)

    def test_quoted_duplicate_and_short_rows(self):
        data = b'"other,field","tar""get","target",target\r\nv,skip,first,second\r\nv,skip\r\nv,skip,,second\r\n'
        result = self.lookup(data)
        self.assertEqual((result.returncode, result.stdout, result.stderr),
                         (0, b'first\n', b''))
        for data in (b'other,target\r\nv\r\n', b'other,target\r\nv,\r\n',
                     b'other,missing\r\nv,secret\r\n'):
            with self.subTest(data=data):
                result = self.lookup(data)
                self.assertEqual((result.returncode, result.stdout, result.stderr),
                                 (0, b'', b''))

    def test_late_column_scales_linearly(self):
        count = 80000
        data = b'x,' * count + b'target\n' + b'v,' * count + b'secret\n'
        result = self.lookup(data, timeout=3)
        self.assertEqual((result.returncode, result.stdout, result.stderr),
                         (0, b'secret\n', b''))


if __name__ == "__main__":
    unittest.main()
