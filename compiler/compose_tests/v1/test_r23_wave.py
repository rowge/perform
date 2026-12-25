#!/usr/bin/env python3
"""R23 regressions for tool lookup, text validation and examples."""
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
for directory in (str(ROOT / 'reader'), str(ROOT / 'compiler')):
    if directory not in sys.path:
        sys.path.insert(0, directory)
from compose_tests.v1 import test_d, test_r17_wave, test_r22_wave  # noqa: E402


class TestR23Wave(test_d.StageDTestBase):
    setUp = test_r17_wave.TestR17Wave.setUp
    prepare = test_r17_wave.TestR17Wave.prepare
    run_src = test_r17_wave.TestR17Wave.run_src
    unzip_src = test_r17_wave.TestR17Wave.unzip_src
    pair = test_r17_wave.TestR17Wave.pair

    def test_r23_1_unzip_ignores_cwd_gzip(self):
        for index, path in enumerate(('.:/usr/bin:/bin', ':/usr/bin:/bin',
                                      '/usr/bin:/bin:', '::/usr/bin:/bin')):
            with self.subTest(path=path):
                dest, archive = self.pair(f'unzip_{index}')
                marker = self.base / f'marker_{index}'
                decoy = self.base / 'gzip'
                decoy.write_text(f'#!/bin/sh\ntouch "{marker}"\nexit 1\n')
                decoy.chmod(0o755)
                r = subprocess.run(self.prepare(self.unzip_src(dest, archive)),
                                   cwd=self.base, env=dict(self.env, PATH=path),
                                   capture_output=True, timeout=5)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertFalse(marker.exists())
                self.assertEqual((dest / 'f1.txt').read_bytes(), b'NEW_F1')

    def test_r23_2_random_token_file_line_ending(self):
        value = self.base / 'limit.txt'
        src = 'read a file as limit_val\n  "limit.txt"\nrandom token\n  limit_val\n  "abc"\n'
        for contents, valid in (('16\n', True), ('16\n\n', False)):
            with self.subTest(contents=contents):
                value.write_text(contents)
                r = self.run_src(src)
                self.assertEqual(r.returncode == 0, valid, r.stderr)
                if valid:
                    self.assertEqual(len(r.stdout.strip()), 16)
                else:
                    self.assertIn(b'random token could not draw', r.stderr)

    def test_r23_2_listen_port_file_line_ending(self):
        port = self.base / 'port.txt'
        src = ('read a file as port_value\n  "port.txt"\n'
               'listen for HTTP\n  port_value\n  GET\n  "/"\n'
               '  hand back a result\n    "OK"\n')
        # A double LF must be rejected before bind. A single LF is accepted.
        import socket
        with socket.socket() as probe:
            probe.bind(('127.0.0.1', 0))
            port_number = probe.getsockname()[1]
        port.write_text(f'{port_number}\n\n')
        bad = subprocess.run(self.prepare(src), cwd=self.base, env=self.env,
                             capture_output=True, timeout=5)
        self.assertNotEqual(bad.returncode, 0, bad.stderr)
        self.assertIn(b'listen for HTTP could not listen', bad.stderr)
        port.write_text(f'{port_number}\n')
        proc = subprocess.Popen(self.prepare(src), cwd=self.base, env=self.env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            for _ in range(30):
                try:
                    with socket.create_connection(('127.0.0.1', port_number), timeout=0.1) as conn:
                        conn.sendall(b'GET / HTTP/1.1\r\nHost: localhost\r\n\r\n')
                        self.assertIn(b'OK', conn.recv(4096))
                        break
                except ConnectionRefusedError:
                    import time
                    time.sleep(0.05)
            else:
                self.fail('single-LF port did not bind')
        finally:
            proc.terminate()
            proc.communicate(timeout=5)

    def test_r23_3_fifo_inputs_return_quickly(self):
        fifo = self.base / 'input.fifo'
        os.mkfifo(fifo)
        cases = ('read a config file\n  "input.fifo"\n  "key"\n',
                 'read a table\n  "input.fifo"\n',
                 'read JSON\n  "input.fifo"\n')
        try:
            for src in cases:
                with self.subTest(src=src.splitlines()[0]):
                    r = subprocess.run(self.prepare(src), cwd=self.base, env=self.env,
                                       capture_output=True, timeout=5)
                    self.assertNotEqual(r.returncode, 0, r.stderr)
        finally:
            fifo.unlink(missing_ok=True)

    def test_r23_4_random_token_rejects_spaces(self):
        for value in (' 16', '16 ', ' 16 '):
            with self.subTest(value=value):
                (self.base / 'spaced-limit.txt').write_text(value)
                src = ('read a file as limit_val\n  "spaced-limit.txt"\n'
                       'random token\n  limit_val\n  "abc"\n')
                r = self.run_src(src)
                self.assertNotEqual(r.returncode, 0, r.stderr)
                self.assertIn(b'random token could not draw', r.stderr)

    def test_r23_5_locked_heading_count_and_env(self):
        locked = Path('/tmp/per47-v1-spec-LOCKED-r4.md')
        original = (locked if locked.is_file() else ROOT / 'LANGUAGE.md').read_text()
        heading = next(line for line in original.splitlines() if line.startswith('## 75. '))
        for label, modified in (('missing', original.replace(heading + '\n', '', 1)),
                                ('duplicate', original + '\n' + heading + '\n')):
            with self.subTest(label=label):
                spec = self.base / (label + '.md')
                spec.write_text(modified)
                r = subprocess.run([sys.executable, str(ROOT / 'compiler/spec_check.py'),
                                    '--strict', '--spec', str(spec)], cwd=ROOT,
                                   capture_output=True, timeout=30)
                self.assertNotEqual(r.returncode, 0)
                self.assertIn(f'{label} numbered section 75'.encode(), r.stdout + r.stderr)
        with patch.dict(os.environ, {'PERFORM_LOCKED_SPEC': str(self.base / 'absent.md')}):
            with self.assertRaises(AssertionError):
                test_r22_wave.TestR22Wave.test_r22_9_missing_locked_heading(self)

    def test_r23_10_ordered_example(self):
        src = (ROOT / 'examples/use-cases/do-several-in-order.perform').read_text()
        self.assertNotIn('ffmpeg failed', src)
        self.prepare(src)


if __name__ == '__main__':
    import unittest
    unittest.main()
