"""Regression coverage for YAML scalar values in read a config file."""

from compose_tests.v1 import test_d, test_r17_wave


class TestConfigYaml(test_d.StageDTestBase):
    setUp = test_r17_wave.TestR17Wave.setUp
    prepare = test_r17_wave.TestR17Wave.prepare
    run_src = test_r17_wave.TestR17Wave.run_src
    def test_scalar_values(self):
        cases = (
            (b"key:   value\n", b"value\n"),
            (b"key:\t value\n", b"value\n"),
            (b'key: "A\\tB"\n', b"A\tB\n"),
            (b'key: "A\\\\B"\n', b"A\\B\n"),
            (b'key: "A\\"B"\n', b'A"B\n'),
            (b'key: "A\\nB" # comment\n', b"A\nB\n"),
            (b'key: "A\\rB"\n', b"A\rB\n"),
            (b'key: "A\\u0042"\n', b"AB\n"),
            (b'key: "A\\U0001F600"\n', "A😀\n".encode()),
            (b"key: 'A''B' # comment\n", b"A'B\n"),
            (b"key: value # comment\n", b"value\n"),
            (b"key: value\n", b"value\n"),
        )
        for content, expected in cases:
            with self.subTest(content=content):
                (self.base / "app.yaml").write_bytes(content)
                result = self.run_src('read a config file\n  "app.yaml"\n  "key"\n')
                self.assertEqual((result.returncode, result.stdout, result.stderr),
                                 (0, expected, b""))

    def test_bad_escapes_are_rejected(self):
        for content in (b'key: "A\\qB"\n', b'key: "A\\0B"\n',
                        b'key: "A\\x00"\n', b'key: "A\\uD800"\n',
                        b'key: "A\\xGG"\n'):
            with self.subTest(content=content):
                (self.base / "app.yaml").write_bytes(content)
                result = self.run_src('read a config file\n  "app.yaml"\n  "key"\n')
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, b"")
                self.assertIn(b"read a config file could not use the value of key", result.stderr)
