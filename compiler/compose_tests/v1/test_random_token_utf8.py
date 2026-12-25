"""Random-token alphabets must contain RFC 3629 UTF-8 characters."""
from compose_tests.v1 import test_d, test_r17_wave


class TestRandomTokenUtf8(test_d.StageDTestBase):
    setUp = test_r17_wave.TestR17Wave.setUp
    prepare = test_r17_wave.TestR17Wave.prepare
    run_src = test_r17_wave.TestR17Wave.run_src

    def test_invalid_encodings_rejected(self):
        source = 'read a file as alphabet\n  "alphabet.bin"\nrandom token\n  1\n  alphabet\n'
        for value in (b'\xc0\xaf', b'\xe0\x80\xaf', b'\xf0\x80\x80\xaf',
                      b'\xed\xa0\x80', b'\xf4\x90\x80\x80', b'\xf5\x80\x80\x80'):
            with self.subTest(value=value):
                (self.base / 'alphabet.bin').write_bytes(value)
                result = self.run_src(source)
                self.assertNotEqual(result.returncode, 0, result.stdout)
                self.assertEqual(result.stdout, b'')
                self.assertIn(b'random token could not draw 1', result.stderr)

    def test_valid_ascii_and_multibyte(self):
        source = 'read a file as alphabet\n  "alphabet.bin"\nrandom token\n  1\n  alphabet\n'
        for value in (b'A', 'é'.encode(), '中'.encode(), '🚀'.encode()):
            with self.subTest(value=value):
                (self.base / 'alphabet.bin').write_bytes(value)
                result = self.run_src(source)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, value + b'\n')
