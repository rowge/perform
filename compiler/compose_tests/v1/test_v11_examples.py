"""Compile and run every agent bootcamp and advanced example."""
import hashlib
import http.server
import os
import socket
import sqlite3
import stat
import subprocess
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PERFORM = ROOT / "perform"
EXAMPLES = ROOT / "examples"
CURL_BIN = "/tmp/per138-bin"


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path == "/ok":
            body, status = b"PAYLOAD", 200
        elif self.path == "/json":
            body, status = b'{"name": "amy"}\n', 200
        elif self.path == "/redir":
            self.send_response(302)
            self.send_header("Location", "/ok")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        else:
            body, status = b"missing", 404
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class ExamplesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = "http://127.0.0.1:%d" % cls.server.server_address[1]
        cls.bindir = tempfile.TemporaryDirectory(prefix="per138-bin-")
        cls.bins = {}
        for pack, count in (("bootcamp", 16), ("advanced", 20)):
            files = sorted((EXAMPLES / pack).glob("*.perform"))
            if len(files) != count:
                raise AssertionError("%s has %d examples" % (pack, len(files)))
            for src in files:
                proc = subprocess.run(
                    [str(PERFORM), "build", str(src)],
                    cwd=cls.bindir.name,
                    capture_output=True,
                    timeout=120,
                )
                if proc.returncode != 0:
                    raise AssertionError("build failed %s: %s" % (src, proc.stderr.decode()))
                built = Path(cls.bindir.name) / src.stem
                if not built.exists():
                    raise AssertionError("no binary for %s" % src)
                cls.bins[(pack, src.name)] = built

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.bindir.cleanup()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="per138-run-")
        self.work = Path(self.tmp.name)
        self.env = os.environ.copy()
        self.env["PATH"] = CURL_BIN + os.pathsep + self.env.get("PATH", "")

    def tearDown(self):
        self.tmp.cleanup()

    def run_ex(self, pack, name, args=(), timeout=15):
        return subprocess.run(
            [str(self.bins[(pack, name)]), "--", *args],
            cwd=self.work,
            env=self.env,
            capture_output=True,
            timeout=timeout,
        )

    def write(self, name, data):
        path = self.work / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(data, str):
            data = data.encode()
        path.write_bytes(data)
        return path

    def test_00_counts_and_native_only(self):
        boot = sorted(p.name for p in (EXAMPLES / "bootcamp").glob("*.perform"))
        adv = sorted(p.name for p in (EXAMPLES / "advanced").glob("*.perform"))
        self.assertEqual(len(boot), 16)
        self.assertEqual(len(adv), 20)
        users = []
        for pack in ("bootcamp", "advanced"):
            for src in (EXAMPLES / pack).glob("*.perform"):
                text = src.read_text()
                if "run a command" in text:
                    users.append(src.name)
                for bad in ("python3", "/bin/sh", "/bin/bash", "awk", "sed", "perl"):
                    self.assertIsNone(__import__("re").search(r"(^|[^a-z])" + bad + r"([^a-z]|$)", text), src.name)
        self.assertEqual(users, ["19_run_command_safe.perform"])

    def test_bootcamp_01(self):
        p = self.run_ex("bootcamp", "01_args_basic.perform", ["alpha", "beta"])
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout, b"count=\n2\nfirst=\nalpha\n")

    def test_bootcamp_02(self):
        p = self.run_ex("bootcamp", "02_args_nth.perform", ["2", "--", "a", "--", "b"])
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout, b"b\n")
        p = self.run_ex("bootcamp", "02_args_nth.perform", ["5", "a"])
        self.assertEqual(p.returncode, 1)
        self.assertIn(b"no argument at that index", p.stderr)

    def test_bootcamp_03(self):
        p = self.run_ex("bootcamp", "03_bindings_and_math.perform")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout, b"total=\n50\nhalf=\n25\n")

    def test_bootcamp_04(self):
        p = self.run_ex("bootcamp", "04_compare_and_choose.perform", ["go"])
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout, b"word=go\n\nnumber=big\n\n")
        p = self.run_ex("bootcamp", "04_compare_and_choose.perform", ["3"])
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout, b"word=other\n\nnumber=small\n\n")

    def test_bootcamp_05(self):
        self.write("items.txt", "ok one\nskip\nok two\n")
        p = self.run_ex("bootcamp", "05_repeat_and_filter.perform")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout, b"kept:\nok one\nkept:\nok two\n")

    def test_bootcamp_06(self):
        p = self.run_ex("bootcamp", "06_error_handling.perform")
        self.assertEqual(p.returncode, 1)
        self.assertIn(b"input.txt is missing", p.stderr)
        self.write("input.txt", "hi\n")
        p = self.run_ex("bootcamp", "06_error_handling.perform")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout, b"hi\n")

    def test_bootcamp_07(self):
        p = self.run_ex("bootcamp", "07_files_read_write_append.perform")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout, b"alpha\nbeta\n")
        mode = stat.S_IMODE((self.work / "notes.txt").stat().st_mode)
        self.assertEqual(mode, 0o600)

    def test_bootcamp_08(self):
        self.write("app.yaml", "port: 8080\n")
        p = self.run_ex("bootcamp", "08_config_file.perform")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout, b"port=\n8080\n")
        self.write("app.yaml", "name: other\n")
        p = self.run_ex("bootcamp", "08_config_file.perform")
        self.assertEqual(p.returncode, 1)
        self.assertIn(b"app.yaml has no usable port", p.stderr)

    def test_bootcamp_09(self):
        self.write("in.json", '{"name": "amy", "n": 2}\n')
        p = self.run_ex("bootcamp", "09_json_read_write.perform")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout, b"amy\n")
        self.assertEqual((self.work / "out.json").read_bytes(), b'{"name": "amy", "n": 2}\n')
        self.assertEqual(stat.S_IMODE((self.work / "out.json").stat().st_mode), 0o600)

    def test_bootcamp_10(self):
        self.write("in.jsonl", '{"name":"a"}\n{"name":"b"}\n')
        p = self.run_ex("bootcamp", "10_json_lines.perform")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout, b"a\nb\n")
        self.assertEqual((self.work / "out.jsonl").read_bytes(), b'{"name":"a"}\n{"name":"b"}\n')

    def test_bootcamp_11(self):
        self.write("in.csv", "name,status\namy,ok\nbob,no\n")
        p = self.run_ex("bootcamp", "11_table_csv.perform")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout, b"amy\n")
        self.assertEqual((self.work / "out.csv").read_bytes(), b"name,status\namy,ok\n")

    def test_bootcamp_12(self):
        self.write("src/a.txt", "x\n")
        p = self.run_ex("bootcamp", "12_dirs_copy_move_delete.perform")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout, b"source kept\n")
        self.assertTrue((self.work / "src/a.txt").exists())
        self.assertFalse((self.work / "src-copy").exists())
        self.assertFalse((self.work / "src-moved").exists())

    def test_bootcamp_13(self):
        self.write("payload/data.txt", "p\n")
        p = self.run_ex("bootcamp", "13_zip_unzip.perform")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual((self.work / "restored/data.txt").read_bytes(), b"p\n")

    def test_bootcamp_14(self):
        p = self.run_ex("bootcamp", "14_download_http200.perform", [self.base + "/ok"])
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout, b"PAYLOAD")
        p = self.run_ex("bootcamp", "14_download_http200.perform", [self.base + "/missing"])
        self.assertEqual(p.returncode, 1)
        self.assertEqual((self.work / "download.bin").read_bytes(), b"PAYLOAD")

    def test_bootcamp_15(self):
        p = self.run_ex("bootcamp", "15_sqlite_crud.perform")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout, b"found:\n1\nalpha\nchanged:\n1\nbeta deleted\n")
        db = sqlite3.connect(self.work / "app.db")
        rows = db.execute("select id, name from items order by id").fetchall()
        db.close()
        self.assertEqual(rows, [(1, "alpha2")])

    def test_bootcamp_16(self):
        p = self.run_ex("bootcamp", "16_env_token_hash_clock.perform")
        self.assertEqual(p.returncode, 0, p.stderr)
        token = (self.work / "token.txt").read_bytes()
        self.assertEqual(len(token), 17)
        self.assertTrue(token.endswith(b"\n"))
        digest = hashlib.sha256(token).hexdigest().encode()
        self.assertIn(b"sha256=\n" + digest + b"\n", p.stdout)
        self.assertRegex(p.stdout.decode(), r"year=\n20[0-9][0-9]\n")
        env = (self.work / "environ.bin").read_bytes()
        self.assertIn(b"PATH=", env)
        self.assertIn(b"\0", env)
        self.assertEqual(stat.S_IMODE((self.work / "token.txt").stat().st_mode), 0o600)

    def test_advanced_01(self):
        self.write("access.log", "user=amy status=500\n\nbad line\n")
        p = self.run_ex("advanced", "01_regex_validate_lines.perform")
        self.assertEqual(p.returncode, 1)
        self.assertIn(b"Invalid access.log line", p.stderr)
        self.write("access.log", "user=amy status=500\n\nuser=bob status=200\n")
        p = self.run_ex("advanced", "01_regex_validate_lines.perform")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout, b"all lines valid\n")

    def test_advanced_02(self):
        self.write("access.log", "user=amy status=500\nuser=bob status=200\nuser=cy status=500\n")
        p = self.run_ex("advanced", "02_regex_capture_extract.perform")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout, b"amy\ncy\n")

    def test_advanced_03(self):
        self.write("access.log", "user=amy status=500\nuser=bob status=200\nuser=cy status=500\n")
        p = self.run_ex("advanced", "03_regex_search_and_replace.perform")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(
            p.stdout,
            b"user=amy status=500\nuser=cy status=500\n"
            b"user=amy status=done\nuser=bob status=200\nuser=cy status=done\n"
            b"anchored match\n",
        )

    def test_advanced_04(self):
        p = self.run_ex("advanced", "04_regex_nonmatch_branch.perform", ["abc"])
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout, b"valid\n")
        p = self.run_ex("advanced", "04_regex_nonmatch_branch.perform", ["ABC"])
        self.assertEqual(p.returncode, 1)
        self.assertIn(b"word must be lowercase letters", p.stderr)

    def test_advanced_05(self):
        names = ["a b", "-rf", 'q"q', "*", "?"]
        for name in names:
            self.write(name, name.encode())
        (self.work / "copies").mkdir()
        p = self.run_ex("advanced", "05_hostile_filenames.perform", names)
        self.assertEqual(p.returncode, 0, p.stderr)
        for name in names:
            self.assertEqual((self.work / "copies" / name).read_bytes(), name.encode())

    def test_advanced_06(self):
        self.write("out.json", '{"a":1}\n')
        self.write("in.json", "{bad")
        p = self.run_ex("advanced", "06_atomic_write_preserve_prior.perform")
        self.assertEqual(p.returncode, 1)
        self.assertEqual((self.work / "out.json").read_bytes(), b'{"a":1}\n')
        self.write("in.json", '{"b":2}\n')
        p = self.run_ex("advanced", "06_atomic_write_preserve_prior.perform")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual((self.work / "out.json").read_bytes(), b'{"b":2}\n')

    def test_advanced_07(self):
        for path in ("/missing", "/redir"):
            self.write("download.bin", b"OLD")
            p = self.run_ex("advanced", "07_download_reject_404_302.perform", [self.base + path])
            self.assertEqual(p.returncode, 1, path)
            self.assertEqual((self.work / "download.bin").read_bytes(), b"OLD")
        p = self.run_ex("advanced", "07_download_reject_404_302.perform", [self.base + "/ok"])
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual((self.work / "download.bin").read_bytes(), b"PAYLOAD")

    def test_advanced_08(self):
        self.write("blob.bin", b"AAA\0\x01")
        self.write("x", b"x\ny")
        self.write("y", b"z")
        self.write("parts.lst", "x\ny\n")
        p = self.run_ex("advanced", "08_exact_bytes_binary.perform")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual((self.work / "copy.bin").read_bytes(), b"AAA\0\x01")
        self.assertEqual((self.work / "joined.bin").read_bytes(), b"x\ny\nz")

    def test_advanced_09(self):
        self.write("tree/f", "f\n")
        os.symlink("f", self.work / "tree/l")
        os.symlink("nowhere", self.work / "tree/d")
        p = self.run_ex("advanced", "09_symlinks_and_dangling.perform")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue((self.work / "tree-copy/l").is_symlink())
        self.assertEqual(os.readlink(self.work / "tree-copy/l"), "f")
        self.assertTrue((self.work / "tree-copy/d").is_symlink())
        self.assertEqual(os.readlink(self.work / "tree-copy/d"), "nowhere")
        p = self.run_ex("advanced", "09_symlinks_and_dangling.perform")
        self.assertEqual(p.returncode, 1)
        self.assertIn(b"could not replace", p.stderr)

    def test_advanced_10(self):
        self.write("new.txt", "new\n")
        self.write("target.txt", "old\n")
        p = self.run_ex("advanced", "10_copy_replace_atomic.perform")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual((self.work / "target.txt").read_bytes(), b"new\n")

    def test_advanced_11(self):
        db = sqlite3.connect(self.work / "app.db")
        db.execute("create table items (id integer primary key, name text, code text)")
        db.execute("insert into items values (1, 'amy', 'txt-9')")
        db.commit()
        db.close()
        p = self.run_ex("advanced", "11_sqlite_text_and_int_ids.perform")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(
            p.stdout,
            b"by id:\n1\namy\ntxt-9\nby code:\n1\namy\ntxt-9\nmissing row handled\n",
        )

    def test_advanced_12(self):
        self.write("in.jsonl", '{"name":"amy","code":"c1"}\n{"name":"bob","code":"c2"}\n')
        p = self.run_ex("advanced", "12_sqlite_json_ingest.perform")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout, b"2\nbob\nc2\n")

    def test_advanced_13(self):
        p = self.run_ex("advanced", "13_parallel_fanout.perform")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout, b"c.txt\n")
        for name in ("a.txt", "b.txt", "c.txt"):
            self.assertEqual((self.work / name).read_bytes(), (name + "\n").encode())

    def test_advanced_14(self):
        p = self.run_ex("advanced", "14_http_request_json.perform", [self.base + "/json"])
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout, b"200\namy\n")

    def test_advanced_15(self):
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()
        proc = subprocess.Popen(
            [str(self.bins[("advanced", "15_http_server_route.perform")]), "--", str(port)],
            cwd=self.work,
            env=self.env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            body = None
            for _ in range(50):
                try:
                    with urllib.request.urlopen("http://127.0.0.1:%d/health" % port, timeout=2) as resp:
                        body = (resp.status, resp.read())
                    break
                except Exception:
                    time.sleep(0.1)
            self.assertEqual(body, (200, b'{"ok": true}\n'))
            with self.assertRaises(urllib.error.HTTPError) as caught:
                urllib.request.urlopen("http://127.0.0.1:%d/nope" % port, timeout=2)
            self.assertEqual(caught.exception.code, 404)
        finally:
            proc.terminate()
            proc.communicate(timeout=5)

    def test_advanced_16(self):
        self.write("pipeline.yaml", "input: in.jsonl\noutput: out2.jsonl\n")
        self.write("in.jsonl", '{"name":"amy","status":"ok"}\n{"name":"bob","status":"no"}\n')
        p = self.run_ex("advanced", "16_config_driven_pipeline.perform")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual((self.work / "out2.jsonl").read_bytes(), b'{"name":"amy","status":"ok"}\n')
        self.assertEqual(stat.S_IMODE((self.work / "out2.jsonl").stat().st_mode), 0o600)

    def test_advanced_17(self):
        self.write("payload/data.txt", "p\n")
        (self.work / "outside").mkdir()
        p = self.run_ex("advanced", "17_archive_and_verify.perform")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout, b"archive verified\n")
        self.assertEqual((self.work / "restored/data.txt").read_bytes(), b"p\n")
        self.assertTrue((self.work / "outside/payload.tgz").exists())

    def test_advanced_18(self):
        self.write("access.log", "user=amy status=500\n\nuser=bob status=200\nuser=cy status=500\n")
        p = self.run_ex("advanced", "18_log_triage_pipeline.perform")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout, b"amy\ncy\n")
        self.write("access.log", "user=amy status=500\nbad\n")
        p = self.run_ex("advanced", "18_log_triage_pipeline.perform")
        self.assertEqual(p.returncode, 1)
        self.assertIn(b"Invalid access.log line", p.stderr)

    def test_advanced_19(self):
        self.write("sp ace", "abc")
        p = self.run_ex("advanced", "19_run_command_safe.perform", ["sp ace", "other"])
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout, b"3 sp ace\n")

    def test_advanced_20(self):
        digest = hashlib.sha256(b"PAYLOAD").hexdigest()
        self.write("deploy.yaml", "url: %s/ok\nsha256: %s\n" % (self.base, digest))
        self.write("current.bin", b"OLD")
        p = self.run_ex("advanced", "20_multi_step_atomic_deploy.perform")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout, b"deployed\n")
        self.assertEqual((self.work / "current.bin").read_bytes(), b"PAYLOAD")
        self.write("deploy.yaml", "url: %s/ok\nsha256: %s\n" % (self.base, "0" * 64))
        p = self.run_ex("advanced", "20_multi_step_atomic_deploy.perform")
        self.assertEqual(p.returncode, 1)
        self.assertIn(b"checksum mismatch", p.stderr)
        self.assertEqual((self.work / "current.bin").read_bytes(), b"PAYLOAD")


if __name__ == "__main__":
    unittest.main()
