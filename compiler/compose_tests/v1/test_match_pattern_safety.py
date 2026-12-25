"""Byte-accurate and bounded POSIX pattern matching regressions."""
import time

from compose_tests.v1 import test_d, test_r17_wave


class TestMatchPatternSafety(test_d.StageDTestBase):
    setUp = test_r17_wave.TestR17Wave.setUp
    prepare = test_r17_wave.TestR17Wave.prepare
    run_src = test_r17_wave.TestR17Wave.run_src
    def test_embedded_nul_search_and_whole(self):
        data = self.base / "nul.bin"
        data.write_bytes(b"a\x00b")
        for mode, pattern, expected in (
            ("search", "b", b"b\n"),
            ("search", "a", b"a\n"),
            ("whole", "b", b""),
            ("whole", "a", b""),
        ):
            with self.subTest(mode=mode, pattern=pattern):
                result = self.run_src(
                    f'read a file as input\n  "{data}"\n'
                    f'match a pattern\n  {mode}\n  "{pattern}"\n  input\n'
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, expected)

    def test_slow_pattern_is_bounded_and_simple_large_search_still_works(self):
        data = self.base / "large.txt"
        data.write_bytes(b"a" * 100_000 + b"x")
        start = time.monotonic()
        result = self.run_src(
            f'read a file as input\n  "{data}"\n'
            'match a pattern\n  search\n  "(a+)+b"\n  input\n',
            timeout=3,
        )
        self.assertLess(time.monotonic() - start, 2)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"match a pattern could not use the pattern", result.stderr)

        data.write_bytes(b"a" * 100_000 + b"ab")
        start = time.monotonic()
        result = self.run_src(
            f'read a file as input\n  "{data}"\n'
            'match a pattern\n  search\n  "(ab)"\n  input\n',
            timeout=3,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, b"ab\n")
        self.assertLess(time.monotonic() - start, 0.1)

    def test_captures_and_whole(self):
        result = self.run_src(
            'match a pattern as m\n  whole\n  "([a-z]+)-([0-9]+)"\n  "foo-42"\n'
            'hand back a result\n  m.1\n  m.2\n'
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, b"foo\n42\n")
