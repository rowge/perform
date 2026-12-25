"""Regressions for curl URL handling and download staging cleanup."""
import http.server
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SCRATCH = ROOT.parent / 'scratch'


class ServicesHTTP(unittest.TestCase):
    def setUp(self):
        SCRATCH.mkdir(exist_ok=True)
        temporary = tempfile.TemporaryDirectory(prefix='services-http-', dir=SCRATCH)
        self.addCleanup(temporary.cleanup)
        self.work = Path(temporary.name)
        self.bin = self.work / 'bin'
        self.bin.mkdir()
        self.dest = self.work / 'out'

    def build(self, name, listing):
        source = self.work / (name + '.perform')
        source.write_text(listing)
        result = subprocess.run([sys.executable, str(ROOT / 'compiler/compile.py'), str(source)],
                                cwd=self.work, capture_output=True, text=True, timeout=35)
        self.assertEqual(result.returncode, 0, result.stderr)
        return self.work / name

    def run_job(self, exe, extra=None):
        env = dict(os.environ, PATH=str(self.bin) + os.pathsep + os.environ.get('PATH', ''))
        env.update(extra or {})
        return subprocess.run([str(exe)], cwd=self.work, env=env,
                              capture_output=True, timeout=12)

    def stub(self, body):
        curl = self.bin / 'curl'
        curl.write_text('#!' + sys.executable + '\n' + body)
        curl.chmod(0o755)

    def test_14_curl_globbing_is_off_for_requests_and_downloads(self):
        url = 'http://127.0.0.1:8765/{first,second}'
        range_url = 'http://127.0.0.1:8765/item[1-3]'
        log = self.work / 'argv.jsonl'
        real_curl = Path('/usr/bin/curl')
        if real_curl.is_file():
            paths = []

            class Handler(http.server.BaseHTTPRequestHandler):
                def do_GET(self):
                    paths.append(('GET', self.path))
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(b'body')

                def do_POST(self):
                    paths.append(('POST', self.path))
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(b'body')

                def log_message(self, *_args):
                    pass

            server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)
            url = f'http://127.0.0.1:{server.server_port}/{{first,second}}'
            range_url = f'http://127.0.0.1:{server.server_port}/item[1-3]'
        else:
            self.stub('import json, os, sys\n'
                      'a=sys.argv[1:]\n'
                      'with open(os.environ["CURL_LOG"],"a") as f: f.write(json.dumps(a)+"\\n")\n'
                      'open(a[a.index("--output")+1],"wb").write(b"body")\n'
                      'sys.stdout.write("200")\n')
        cases = [
            ('request', f'HTTP request\n  POST\n  "{url}"\n  3\n', url, 'POST'),
            ('request_headers', f'HTTP request\n  GET\n  "{range_url}"\n  3\n  "Accept"\n  "text/plain"\n', range_url, 'GET'),
            ('download', f'download to a file\n  "{url}"\n  "{self.dest}"\n  3\n', url, 'GET'),
            ('download_range', f'download to a file\n  "{range_url}"\n  "{self.dest}"\n  3\n', range_url, 'GET'),
        ]
        for name, listing, _url, _method in cases:
            with self.subTest(name=name):
                exe = self.build(name, listing)
                result = self.run_job(exe, {'CURL_LOG': str(log)})
                self.assertEqual(result.returncode, 0, result.stderr)
        if real_curl.is_file():
            self.assertEqual(paths, [('POST', '/{first,second}'), ('GET', '/item[1-3]'),
                                     ('GET', '/{first,second}'), ('GET', '/item[1-3]')])
        else:
            args = [json.loads(line) for line in log.read_text().splitlines()]
            self.assertEqual(len(args), 4, 'curl stub did not run for every operation')
            for argv, (name, _, expected, _) in zip(args, cases):
                with self.subTest(name=name):
                    self.assertIn('--globoff', argv)
                    self.assertEqual(argv[-1], expected)

    def test_15_saved_url_trims_one_final_lf_only(self):
        self.stub('import json, os, sys\n'
                  'a=sys.argv[1:]\n'
                  'with open(os.environ["CURL_LOG"],"a") as f: f.write(json.dumps(a)+"\\n")\n'
                  'if "\\n" in a[-1]: sys.exit(3)\n'
                  'open(a[a.index("--output")+1],"wb").write(b"NEW")\n'
                  'sys.stdout.write("200")\n')
        url_file = self.work / 'url.txt'
        log = self.work / 'url-args.jsonl'
        exe = self.build('saved', f'read a file as address\n  "{url_file}"\n'
                         f'download to a file\n  address\n  "{self.dest}"\n  3\n')
        url = 'http://127.0.0.1:8765/one'
        self.dest.write_bytes(b'OLD')
        url_file.write_text(url + '\n')
        result = self.run_job(exe, {'CURL_LOG': str(log)})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.dest.read_bytes(), b'NEW')
        args = [json.loads(line) for line in log.read_text().splitlines()]
        self.assertEqual(args[0][-1], url)
        url_file.write_text(url + '\nsecond')
        self.dest.write_bytes(b'OLD')
        result = self.run_job(exe, {'CURL_LOG': str(log)})
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.dest.read_bytes(), b'OLD')
        self.assertEqual(len(log.read_text().splitlines()), 1)

    def test_16_signals_remove_partial_download(self):
        marker = self.work / 'curl-started'
        self.stub('import os, sys, time\n'
                  'a=sys.argv[1:]\n'
                  'open(a[a.index("--output")+1],"wb").write(b"partial")\n'
                  'if os.environ.get("CURL_SLOW"):\n'
                  '    open(os.environ["CURL_MARKER"],"w").write("started")\n'
                  '    time.sleep(30)\n'
                  'else: sys.stdout.write("200")\n')
        exe = self.build('signal', f'download to a file\n  "http://127.0.0.1:8765/one"\n'
                         f'  "{self.dest}"\n  3\n')
        env = dict(os.environ, PATH=str(self.bin) + os.pathsep + os.environ.get('PATH', ''),
                   CURL_MARKER=str(marker))
        control = subprocess.run([str(exe)], cwd=self.work, env=env,
                                 capture_output=True, timeout=12)
        self.assertEqual(control.returncode, 0, control.stderr)
        self.assertEqual(self.dest.read_bytes(), b'partial')
        for sig in (signal.SIGTERM, signal.SIGINT):
            with self.subTest(signal=sig):
                marker.unlink(missing_ok=True)
                self.dest.write_bytes(b'OLD')
                proc = subprocess.Popen([str(exe)], cwd=self.work,
                                        env=dict(env, CURL_SLOW='1'),
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                try:
                    deadline = time.monotonic() + 8
                    while not marker.exists() and time.monotonic() < deadline:
                        self.assertIsNone(proc.poll(), 'download ended before curl wrote body')
                        time.sleep(.02)
                    self.assertTrue(marker.exists(), 'curl stub never reached partial write')
                    proc.send_signal(sig)
                    proc.communicate(timeout=8)
                    self.assertNotEqual(proc.returncode, 0)
                    self.assertEqual(self.dest.read_bytes(), b'OLD')
                    self.assertEqual(list(self.work.glob('.perform-dl-*')), [])
                finally:
                    if proc.poll() is None:
                        proc.kill()
                        proc.communicate(timeout=5)


if __name__ == '__main__':
    unittest.main()
