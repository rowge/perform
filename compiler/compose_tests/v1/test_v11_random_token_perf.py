"""Random token indexes large and UTF-8 alphabets without rescanning them."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]


class RandomTokenPerf(unittest.TestCase):
    def setUp(self):
        if not shutil.which("gcc"):
            self.skipTest("gcc required")
        temp = tempfile.TemporaryDirectory(prefix="v11-random-token-")
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)

    def build(self, count):
        source = self.work / f"token{count}.perform"
        source.write_text('read a file as alphabet\n  "alphabet.bin"\n'
                          f'random token\n  {count}\n  alphabet\n')
        result = subprocess.run([sys.executable, str(ROOT / "perform"), "build", str(source)],
                                cwd=self.work, capture_output=True, timeout=40)
        self.assertEqual(result.returncode, 0, result.stderr)
        return self.work / f"token{count}"

    def run_token(self, binary, alphabet, timeout=10):
        (self.work / "alphabet.bin").write_bytes(alphabet)
        return subprocess.run([str(binary)], cwd=self.work, capture_output=True,
                              timeout=timeout)

    def test_large_alphabet_and_count(self):
        binary = self.build(1000000)
        alphabet = b"abcdefghij" * 100000
        result = self.run_token(binary, alphabet)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(result.stdout), 1000001)
        self.assertEqual(result.stdout[-1:], b"\n")
        self.assertTrue(set(result.stdout[:-1]) <= set(alphabet))

    def test_utf8_controls_and_invalid_alphabet(self):
        binary = self.build(64)
        alphabet = "Aéß中🙂A".encode()
        result = self.run_token(binary, alphabet)
        self.assertEqual(result.returncode, 0, result.stderr)
        output = result.stdout.decode()
        self.assertEqual(len(output[:-1]), 64)
        self.assertEqual(output[-1], "\n")
        self.assertTrue(set(output[:-1]) <= set("Aéß中🙂"))

        result = self.run_token(binary, b"Z")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, b"Z" * 64 + b"\n")

        for alphabet in (b"", b"a\x00", b"\xc0\xaf"):
            with self.subTest(alphabet=alphabet):
                result = self.run_token(binary, alphabet)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, b"")


if __name__ == "__main__":
    unittest.main()
