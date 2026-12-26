#!/usr/bin/env python3
"""Download staging, HTTP status, and size regressions."""
import http.server
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
for directory in (ROOT / "reader", ROOT / "compiler"):
    sys.path.insert(0, str(directory))
import compile as compiler  # noqa: E402
from compose_tests.v1 import test_d  # noqa: E402

LIMIT = 256 * 1024 * 1024


class DownloadSecurity(test_d.StageDTestBase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="perform-download-")
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.source = self.base / "job.perform"
        self.plan = self.base / "plan"
        self.dest = self.base / "out.bin"
        self.real_curl = shutil.which("curl")

    def run_download(self, url, env=None):
        self.source.write_text(f'download to a file\n  "{url}"\n  "{self.dest}"\n  3\n')
        rc, steps, _ = compiler.compile_bundle(self.source)
        self.assertEqual(rc, 0)
        self.plan.write_bytes(steps[0][1][0])
        return subprocess.run([self.plan_runner, self.plan], cwd=self.base,
                              env=env, capture_output=True, timeout=15)

    def server(self):
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                status = int(self.path.strip("/"))
                self.send_response(status)
                if status == 200:
                    body = b"FRESH"
                    self.send_header("Content-Length", str(len(body)))
                elif status == 206:
                    body = b"PART"
                    self.send_header("Content-Range", "bytes 0-3/20")
                    self.send_header("Content-Length", str(len(body)))
                elif status == 204:
                    body = b""
                else:
                    body = b""
                    self.send_header("Content-Length", str(LIMIT + 1))
                self.end_headers()
                if status == 209:
                    try:
                        chunk = b"x" * (1024 * 1024)
                        for _ in range(LIMIT // len(chunk)):
                            self.wfile.write(chunk)
                        self.wfile.write(b"x")
                    except BrokenPipeError:
                        pass
                elif body:
                    self.wfile.write(body)

            def log_message(self, *_args):
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_port}"

    def test_http_200_and_204_preserve_prior_on_partial(self):
        if self.real_curl is None:
            self.skipTest("curl is not installed")
        base = self.server()
        for status in (206,):
            with self.subTest(status=status):
                self.dest.write_bytes(b"PRIOR")
                result = self.run_download(f"{base}/{status}")
                self.assertNotEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.dest.read_bytes(), b"PRIOR")
        result = self.run_download(f"{base}/204")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.dest.read_bytes(), b"")
        result = self.run_download(f"{base}/200")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.dest.read_bytes(), b"FRESH")

    def test_real_curl_rejects_oversize_header(self):
        if self.real_curl is None:
            self.skipTest("curl is not installed")
        self.dest.write_bytes(b"PRIOR")
        result = self.run_download(f"{self.server()}/209")
        self.assertNotEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.dest.read_bytes(), b"PRIOR")

    def test_postcheck_rejects_unknown_length_sparse_output(self):
        bin_dir = self.base / "bin"
        bin_dir.mkdir()
        curl = bin_dir / "curl"
        curl.write_text("#!" + sys.executable + "\n"
                        "import os, sys\n"
                        "p=sys.argv[sys.argv.index('--output')+1]\n"
                        f"with open(p,'wb') as f: f.truncate({LIMIT + 1})\n"
                        "sys.stdout.write('200')\n")
        curl.chmod(0o755)
        self.dest.write_bytes(b"PRIOR")
        env = dict(os.environ, PATH=str(bin_dir) + os.pathsep + os.environ["PATH"])
        result = self.run_download("http://127.0.0.1/unknown", env)
        self.assertNotEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.dest.read_bytes(), b"PRIOR")

    def test_shared_dir_symlink_swap_cannot_write_victim(self):
        if self.real_curl is None:
            self.skipTest("curl is not installed")
        base = self.server()
        self.base.chmod(0o777)  # shared, non-sticky destination directory
        victim = self.base / "victim"
        victim.write_bytes(b"SECRET")
        self.dest.write_bytes(b"PRIOR")
        bin_dir = self.base / "bin"
        bin_dir.mkdir()
        marker = self.base / "swapped"
        curl = bin_dir / "curl"
        curl.write_text("#!" + sys.executable + "\n"
                        "import os, sys, time\n"
                        "for _ in range(500):\n"
                        "    if os.path.exists(os.environ['SWAP_MARKER']): break\n"
                        "    time.sleep(.01)\n"
                        "os.execv(os.environ['REAL_CURL'], [os.environ['REAL_CURL'], *sys.argv[1:]])\n")
        curl.chmod(0o755)
        env = dict(os.environ, PATH=str(bin_dir) + os.pathsep + os.environ["PATH"],
                   SWAP_MARKER=str(marker), REAL_CURL=self.real_curl)
        swapped = []

        def attacker():
            for _ in range(500):
                candidates = [p for p in self.base.glob(".perform-dl-*") if p.is_file()]
                if candidates:
                    candidates[0].unlink()
                    candidates[0].symlink_to(victim)
                    swapped.append(True)
                    marker.touch()
                    return
                time.sleep(.01)
            marker.touch()

        thread = threading.Thread(target=attacker)
        thread.start()
        try:
            self.run_download(f"{base}/200", env)
        finally:
            thread.join(timeout=6)
        self.assertTrue(swapped, "attacker did not reach staging window")
        self.assertEqual(victim.read_bytes(), b"SECRET")
        self.assertEqual(list(self.base.glob(".perform-dl-*")), [])


if __name__ == "__main__":
    unittest.main()
