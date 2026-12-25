"""Listener request buffers stay bounded while serving later clients."""
from pathlib import Path
import socket
import subprocess
import tempfile
import time
import unittest

from compiler.compose_tests.v1.test_closed_fd1 import make_runner


class ListenLimits(unittest.TestCase):
    def test_oversized_requests_then_small_request(self):
        with tempfile.TemporaryDirectory(prefix="perform-listen-limit-") as directory:
            root = Path(directory)
            with socket.socket() as probe:
                probe.bind(("127.0.0.1", 0))
                port = probe.getsockname()[1]
            runner, plan = make_runner(root, f'listen for HTTP\n  {port}\n  POST\n  "/echo"\n'
                                       '  hand back a result\n    last\n')
            proc = subprocess.Popen([str(runner), str(plan)], cwd=root,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            self.addCleanup(lambda: (proc.terminate(), proc.communicate(timeout=5)) if proc.poll() is None else None)
            for _ in range(100):
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=.1):
                        break
                except OSError:
                    time.sleep(.05)
            else:
                self.fail("listener did not start")

            def exchange(payload):
                with socket.create_connection(("127.0.0.1", port), timeout=5) as conn:
                    conn.settimeout(5)
                    try:
                        conn.sendall(payload)
                    except (BrokenPipeError, ConnectionResetError):
                        pass
                    try:
                        return conn.recv(128)
                    except ConnectionResetError:
                        return b''

            prefix = b'POST /echo HTTP/1.1\r\nHost: x\r\n'
            responses = [
                exchange(prefix + b'X-Pad: ' + b'a' * 70000 + b'\r\n\r\n'),
                exchange(prefix + b'Content-Length: 16777217\r\n\r\n'
                         + b'a' * 16777217),
                exchange(prefix + b'Transfer-Encoding: chunked\r\n\r\n'
                         + b'1000001\r\n' + b'a' * 16777217 + b'\r\n0\r\n\r\n'),
            ]
            self.assertIn(b'HTTP/1.1 200', exchange(prefix + b'Content-Length: 2\r\n\r\nhi'))
            self.assertIn(b'HTTP/1.1 200', exchange(prefix + b'Transfer-Encoding: chunked\r\n\r\n'
                                                      b'5\r\nhello\r\n0\r\n\r\n'))
            self.assertEqual([reply.startswith(b'HTTP/1.1 200') for reply in responses],
                             [False, False, False], "oversized requests reached the route")


if __name__ == "__main__":
    unittest.main()
