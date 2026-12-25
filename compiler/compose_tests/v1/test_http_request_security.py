"""Live curl regressions for HTTP request URL and response bounds."""
import http.server
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
COMPILER = ROOT / "compiler" / "compile.py"
LIMIT = 16 * 1024 * 1024


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = b"ok\n"
        if self.path in ("/large", "/stream"):
            body = b"x" * (LIMIT + 1)
        self.send_response(200)
        if self.path != "/stream":
            self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        self.rfile.read(length)
        self.do_GET()

    def log_message(self, *args):
        pass


class TestHTTPRequestSecurity(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="perform-http-security-")
        self.addCleanup(self.tmp.cleanup)
        self.work = Path(self.tmp.name)
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.port = self.server.server_address[1]

    def run_listing(self, source, *, discard_output=False):
        listing = self.work / "request.perform"
        listing.write_text(source)
        compiled = subprocess.run(
            [sys.executable, str(COMPILER), str(listing)], cwd=self.work,
            capture_output=True, text=True,
        )
        self.assertEqual(compiled.returncode, 0, compiled.stdout + compiled.stderr)
        return subprocess.run(
            [str(self.work / "request")], cwd=self.work,
            stdout=subprocess.DEVNULL if discard_output else subprocess.PIPE,
            stderr=subprocess.PIPE, timeout=15,
        )

    @staticmethod
    def request(url, method="GET", extra=""):
        return f'HTTP request\n  {method}\n  {url}\n  "5"\n{extra}'

    def test_gopher_rejected_before_socket_receives_bytes(self):
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(0.5)
        self.addCleanup(listener.close)
        port = listener.getsockname()[1]
        for extra in ("", '  "X-Test"\n  "yes"\n'):
            with self.subTest(extra=extra):
                result = self.run_listing(self.request(f'"gopher://127.0.0.1:{port}/_PING"', extra=extra))
                self.assertNotEqual(result.returncode, 0)
                try:
                    peer, _ = listener.accept()
                except socket.timeout:
                    received = b""
                else:
                    with peer:
                        peer.settimeout(0.5)
                        received = peer.recv(1024)
                self.assertEqual(received, b"", f"non-HTTP bytes sent: {received!r}")

    def test_saved_url_trailing_lf_and_normal_get_post(self):
        url = f"http://127.0.0.1:{self.port}/ok"
        (self.work / "url.txt").write_text(url + "\n")
        prefix = 'read a file as address\n  "url.txt"\n'
        for extra in ("", '  "X-Test"\n  "yes"\n'):
            with self.subTest(extra=extra):
                result = self.run_listing(prefix + self.request("address", extra=extra))
                self.assertEqual((result.returncode, result.stdout), (0, b"200\nok\n"), result.stderr)
        result = self.run_listing(self.request(f'"{url}"'))
        self.assertEqual((result.returncode, result.stdout), (0, b"200\nok\n"), result.stderr)
        result = self.run_listing('hand back a result\n  "{}"\n' + self.request(f'"{url}"', "POST"))
        self.assertEqual((result.returncode, result.stdout), (0, b"{}\n200\nok\n"), result.stderr)

    def test_embedded_newline_rejected(self):
        (self.work / "url.txt").write_text(f"http://127.0.0.1:{self.port}/ok\n\n")
        result = self.run_listing('read a file as address\n  "url.txt"\n' + self.request("address"))
        self.assertNotEqual(result.returncode, 0)

    def test_oversized_response_rejected(self):
        for path, extra in (("large", ""), ("stream", '  "X-Test"\n  "yes"\n')):
            with self.subTest(path=path):
                url = f'"http://127.0.0.1:{self.port}/{path}"'
                result = self.run_listing(self.request(url, extra=extra), discard_output=True)
                self.assertNotEqual(result.returncode, 0)


if __name__ == "__main__":
    unittest.main()
