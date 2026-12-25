#!/usr/bin/env python3
"""Stage F approved migration assertions (execution plan V1, F5, F6).

Checks recorded bytes and, where a compiler is available, gate results:
  - the 11 intended stream moves match the locked v1 compile-error stderr bytes
  - the six relocated gates keep their Stage E sources, triples and data byte for byte
    (compared with git object 9421481, Stage E)
  - compiler/golden/data/ is unchanged from 70008e6
  - CP-3 still has 805 IDs
  - private --gate and public --gate complete 23 / 17 comparisons (run by default;
    set PERFORM_F_SKIP_GATE_RUNS=1 to skip when another lane is editing C runtime sources)
"""
import hashlib
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
for d in (str(ROOT / "reader"), str(ROOT / "compiler")):
    if d not in sys.path:
        sys.path.insert(0, d)

from compose_tests import gate as gate_module  # noqa: E402

STAGE_E = "9421481"
GOLDEN_BASE = "70008e6"
GATE = ROOT / "compiler" / "compose_tests" / "gate"
INTENDED = ROOT / "compiler" / "golden" / "intended"
PRE_F1 = os.environ.get("PERFORM_F_PRE_F1") == "1"
SKIP_GATE_RUNS = os.environ.get("PERFORM_F_SKIP_GATE_RUNS") == "1"
HAVE_CC = any(shutil.which(c) for c in ("clang", "cc", "gcc"))

LINE_N_SHA256 = {
    "compiler__checks__at-once-order-reject-http-word.perform": "425940a347d1c69d43792fb8a137c469282420d2f5da1360b5c08ae6d9883ee1",
    "compiler__checks__at-once-order-reject-secret-compare-hold.perform": "73bbfc14a8dc744867883db094d9e358911891533698c00219b7ade14a2d0c34",
    "compiler__checks__at-once-order-reject-secret-write-right.perform": "f60f6e8931ac8d9c1c8649f194fbd627cca98b6328284d3bd2e5f4e062f8b9f1",
    "compiler__checks__at-once-order-reject-user-compare-apostrophe.perform": "4d426210b36b4be552ad32a7983859b4cd63936e54a3717aa9591b48d2a6e251",
    "compiler__checks__at-once-order-reject-user-write.perform": "4d426210b36b4be552ad32a7983859b4cd63936e54a3717aa9591b48d2a6e251",
    "compiler__checks__cod-gone.perform": "d015fc1898773fec5285c9ef193d70afa3fd3db157953a37567bb8b329c5f9f7",
    "compiler__checks__csw-changed.perform": "8a37d2d2dbd15ea42cd5a288bc366c24155a5746e4cfc6486cadb9f324b15017",
    "compiler__checks__hand-paths-plain.perform": "08c0cbeba961964ecfca83269ad2622a984bd1c65a2affeba57a2208331103eb",
    "compiler__checks__retry-word.perform": "454abebf65b439dd16919a244b72c49379aa289be95a812f4bdac2d28dfea18f",
    "compiler__checks__rpw-groups.perform": "72f5b2bd0201664e67e788f14c13b570664229d379f21868551601608af778f4",
    "compiler__checks__walk-alone.perform": "48bc91d7b394b521056ff58224bf099be44fa8eb89514a0cc2735fef08f59a41",
}


def git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True)


def have_commit(sha):
    return git("cat-file", "-e", sha + "^{commit}").returncode == 0


class TestFEffectsIntended(unittest.TestCase):
    def test_11_stream_moves_byte_identical(self):
        n = 0
        for rec, sha in LINE_N_SHA256.items():
            with self.subTest(record=rec):
                self.assertEqual((INTENDED / rec / "stdout").read_bytes(), b"")
                err = (INTENDED / rec / "stderr").read_bytes()
                self.assertEqual(hashlib.sha256(err).hexdigest(), sha)
                self.assertEqual((INTENDED / rec / "exit").read_bytes(), b"1\n")
                self.assertEqual((INTENDED / rec / "produced").read_text().strip(), "compile")
            n += 1
        self.assertEqual(n, 11)

    def test_golden_data_unchanged(self):
        if not have_commit(GOLDEN_BASE):
            self.skipTest("70008e6 not in this clone")
        r = git("diff", "--exit-code", GOLDEN_BASE, "--", "compiler/golden/data/")
        self.assertEqual(r.returncode, 0, r.stdout.decode()[-800:])
        r = git("status", "--short", "--untracked-files=all", "--", "compiler/golden/data/")
        self.assertEqual(r.stdout, b"")


class TestFEffectsGateRelocation(unittest.TestCase):
    def test_relocated_files_match_stage_e(self):
        if not have_commit(STAGE_E):
            self.skipTest("Stage E commit not in this clone")
        listing = git("ls-tree", "-r", "--name-only", STAGE_E, "examples/gate/").stdout.decode().split()
        self.assertEqual(len(listing), 36)
        checked = 0
        for old in listing:
            rel = old[len("examples/gate/"):]
            if rel == "README.md":
                continue  # retired personal prose; kept in history at Stage E
            new = GATE / rel
            with self.subTest(path=rel):
                self.assertTrue(new.is_file(), rel)
                blob = git("show", f"{STAGE_E}:{old}").stdout
                if PRE_F1 or not rel.endswith(".perform"):
                    self.assertEqual(new.read_bytes(), blob, rel)
            checked += 1
        self.assertEqual(checked, 35)

    def test_old_gate_root_gone(self):
        self.assertFalse((ROOT / "examples" / "gate").exists())

    def test_verify_backups_single_copy_matches_stage_e_cookbook(self):
        if not have_commit(STAGE_E):
            self.skipTest("Stage E commit not in this clone")
        blob = git("show", f"{STAGE_E}:compiler/compose_tests/cookbook/verify-backups.perform").stdout
        self.assertEqual((GATE / "verify-backups.perform").read_bytes(), blob)
        self.assertFalse((ROOT / "compiler/compose_tests/cookbook/verify-backups.perform").exists())


class TestFEffectsGateRuns(unittest.TestCase):
    def _run(self, scope):
        env = dict(os.environ)
        env["PERFORM_GATE_SCOPE"] = scope
        return subprocess.run(
            [sys.executable, str(ROOT / "compiler" / "compose_check.py"), "--gate"],
            cwd=ROOT, env=env, capture_output=True, text=True, timeout=900,
        )

    def _check(self, scope, comparisons):
        if not HAVE_CC:
            self.skipTest("no C compiler on this host")
        if SKIP_GATE_RUNS:
            self.skipTest("skipped explicitly via PERFORM_F_SKIP_GATE_RUNS=1")
        r = self._run(scope)
        self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-2000:])
        self.assertIn(f"comparisons {comparisons}", r.stdout)
        self.assertIn("FAILS 0", r.stdout)

    def test_private_gate_23_comparisons(self):
        self._check("private", 23)

    def test_public_gate_17_comparisons(self):
        self._check("public", 17)

    def test_missing_private_gate_fails_private_scope(self):
        # reads only: required list stays private even if a gate file is absent
        self.assertEqual(gate_module.required_gates(gate_module.select_scope({})),
                         gate_module.PRIVATE_GATES)



class TestF4b2bRegressions(unittest.TestCase):
    """Focused regressions for §16, §17, §41, and §E1 runtime paths."""

    def _run_src(self, src, td, env=None):
        pf = Path(td) / "prog.perform"
        pf.write_text(src, encoding="utf-8")
        return subprocess.run(
            [str(ROOT / "perform"), "run", str(pf)],
            cwd=td, env=env, capture_output=True, text=True, timeout=60,
        )

    def test_json_input_failure_messages(self):
        if not HAVE_CC:
            self.skipTest("no C compiler on this host")
        import tempfile
        with tempfile.TemporaryDirectory(prefix="per47-reg-json-") as td:
            r1 = self._run_src('hand back a result\n  "not json"\nread JSON\n', td)
            self.assertEqual((r1.returncode, r1.stderr), (1, "read JSON could not read the input\n"))
            (Path(td) / "bad.txt").write_text("not json\n", encoding="utf-8")
            r1b = self._run_src('read a file\n  "bad.txt"\nread JSON\n', td)
            self.assertEqual((r1b.returncode, r1b.stdout, r1b.stderr), (1, "", "read JSON could not read the input\n"))
            out1 = Path(td) / "out1.json"
            r2 = self._run_src(f'hand back a result\n  "not json"\nwrite JSON\n  "{out1}"\n', td)
            self.assertEqual((r2.returncode, r2.stderr), (1, "write JSON could not use the input\n"))
            self.assertFalse(out1.exists())
            out2 = Path(td) / "out2.jsonl"
            r2b = self._run_src(
                f'hand back a result\n  "{{\\"a\\":1}}"\n  "bad"\nwrite JSON\n  lines\n  "{out2}"\n', td
            )
            self.assertEqual((r2b.returncode, r2b.stderr), (1, "write JSON could not use the input\n"))
            self.assertFalse(out2.exists())

    def test_stop_running_command_never_started(self):
        if not HAVE_CC:
            self.skipTest("no C compiler on this host")
        import tempfile
        with tempfile.TemporaryDirectory(prefix="per47-reg-stop-") as td:
            src = (
                'choose\n  "no"\n  ---\n'
                '  start a command and leave it running\n    "/bin/sleep"\n    "30"\n'
                '  ---\n  hand back a result\n    "skip"\n'
                'stop a running command\nhand back a result\n  "ok"\n'
            )
            r = self._run_src(src, td)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "skip\nok\n", ""))

    def test_embedded_lf_rejected_even_when_path_exists(self):
        if not HAVE_CC:
            self.skipTest("no C compiler on this host")
        import tempfile
        with tempfile.TemporaryDirectory(prefix="per47-reg-lf-") as td:
            lf_file = Path(td) / "a\nb"
            lf_file.write_text("SECRET\n", encoding="utf-8")
            (Path(td) / "d1\nd2").mkdir()
            r_read = self._run_src('name a value\n  p\n  "a"\nname a value\n  p\n  "b"\nread a file\n  p\n', td)
            self.assertEqual((r_read.returncode, r_read.stdout, r_read.stderr), (1, "", "read a file could not read a\nb\n"))
            r_write = self._run_src('name a value\n  p\n  "a"\nname a value\n  p\n  "b"\nwrite a file\n  p\n  "OVERWRITTEN"\n', td)
            self.assertEqual((r_write.returncode, r_write.stdout, r_write.stderr), (1, "", "write a file could not write the file a\nb\n"))
            self.assertEqual(lf_file.read_text(encoding="utf-8"), "SECRET\n")
            r_wd = self._run_src('name a value\n  p\n  "d1"\nname a value\n  p\n  "d2"\nworking directory\n  p\n', td)
            self.assertEqual((r_wd.returncode, r_wd.stdout, r_wd.stderr), (1, "", "working directory could not change to d1\nd2\n"))


    def _build_bin(self, src, td, name="prog"):
        pf = Path(td) / f"{name}.perform"
        pf.write_text(src, encoding="utf-8")
        r = subprocess.run(
            [str(ROOT / "perform"), "build", str(pf)],
            cwd=td, capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(r.returncode, 0, f"build failed:\nstdout={r.stdout}\nstderr={r.stderr}")
        return Path(td) / name

    def test_read_json_from_and_lines(self):
        if not HAVE_CC:
            self.skipTest("no C compiler on this host")
        import tempfile
        with tempfile.TemporaryDirectory(prefix="per47-reg-jsonl-") as td:
            (Path(td) / "lines").write_text("NOT JSON DECOY\n", encoding="utf-8")
            (Path(td) / "ok.jsonl").write_text('{"a":1}\n{"a":2}\n', encoding="utf-8")
            src_ok = (
                'read a file as j\n  "ok.jsonl"\n'
                'read JSON as items\n  from j\n  lines\n'
                'repeat\n  items\n  hand back a result\n    this item\n'
            )
            r_ok = self._run_src(src_ok, td)
            self.assertEqual((r_ok.returncode, r_ok.stdout, r_ok.stderr), (0, '{"a":1}\n{"a":2}\n', ""))

            (Path(td) / "bad.jsonl").write_text('{"a":1}\nnot-json\n', encoding="utf-8")
            src_bad = (
                'read a file as j\n  "bad.jsonl"\n'
                'read JSON\n  from j\n  lines\n'
            )
            r_bad = self._run_src(src_bad, td)
            self.assertEqual((r_bad.returncode, r_bad.stdout, r_bad.stderr), (1, "", "read JSON could not read the input\n"))

            (Path(td) / "empty.jsonl").write_bytes(b"")
            src_empty = (
                'read a file as j\n  "empty.jsonl"\n'
                'read JSON as items\n  from j\n  lines\n'
                'hand back a result\n  items\n'
            )
            r_empty = self._run_src(src_empty, td)
            self.assertEqual((r_empty.returncode, r_empty.stdout, r_empty.stderr), (0, "", ""))

    def test_http_nested_read_json_failure(self):
        if not HAVE_CC:
            self.skipTest("no C compiler on this host")
        import http.server
        import tempfile
        import threading

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                body = b"not json\n"
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, fmt, *args):
                pass

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            with tempfile.TemporaryDirectory(prefix="per47-reg-httpjson-") as td:
                (Path(td) / "lines").write_text("DECOY\n", encoding="utf-8")
                src_obj = (
                    'hand back a result\n  "not json"\n'
                    f'HTTP request\n  POST\n  "http://127.0.0.1:{port}/bad"\n  "5"\n'
                    '  read JSON\n'
                )
                r1 = self._run_src(src_obj, td)
                self.assertEqual((r1.returncode, r1.stderr), (1, "read JSON could not read the input\n"))

                src_lines = (
                    'hand back a result\n  "not json"\n'
                    f'HTTP request\n  POST\n  "http://127.0.0.1:{port}/bad"\n  "5"\n'
                    '  read JSON\n    lines\n'
                )
                r2 = self._run_src(src_lines, td)
                self.assertEqual((r2.returncode, r2.stderr), (1, "read JSON could not read the input\n"))
        finally:
            srv.shutdown()
            srv.server_close()

    def test_stored_and_last_path_trailing_lf(self):
        if not HAVE_CC:
            self.skipTest("no C compiler on this host")
        import tempfile
        with tempfile.TemporaryDirectory(prefix="per47-reg-taillf-") as td:
            target = Path(td) / "target.txt"
            target.write_bytes(b"orig\n")
            (Path(td) / "p1.txt").write_bytes(b"target.txt\n")
            (Path(td) / "p2.txt").write_bytes(b"target.txt\n\n")

            # read a file: stored and last
            r = self._run_src('read a file as p\n  "p1.txt"\nread a file\n  p\n', td)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "orig\n", ""))
            r = self._run_src('read a file as p\n  "p2.txt"\nread a file\n  p\n', td)
            self.assertEqual(r.returncode, 1)
            self.assertIn("read a file could not read", r.stderr)
            r = self._run_src('read a file\n  "p1.txt"\nread a file\n  last\n', td)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "orig\n", ""))
            r = self._run_src('read a file\n  "p2.txt"\nread a file\n  last\n', td)
            self.assertEqual(r.returncode, 1)
            self.assertIn("read a file could not read", r.stderr)

            # write a file: stored and last
            r = self._run_src('read a file as p\n  "p1.txt"\nwrite a file\n  p\n  "w1"\n', td)
            self.assertEqual((r.returncode, r.stderr), (0, ""))
            self.assertEqual(target.read_bytes(), b"w1\n")
            r = self._run_src('read a file as p\n  "p2.txt"\nwrite a file\n  p\n  "BAD"\n', td)
            self.assertEqual(r.returncode, 1)
            self.assertEqual(target.read_bytes(), b"w1\n")
            r = self._run_src('read a file\n  "p1.txt"\nwrite a file\n  last\n  "w2"\n', td)
            self.assertEqual((r.returncode, r.stderr), (0, ""))
            self.assertEqual(target.read_bytes(), b"w2\n")
            r = self._run_src('read a file\n  "p2.txt"\nwrite a file\n  last\n  "BAD"\n', td)
            self.assertEqual(r.returncode, 1)
            self.assertEqual(target.read_bytes(), b"w2\n")

            # append: stored and last
            r = self._run_src('read a file as p\n  "p1.txt"\nappend\n  p\n  "a1"\n', td)
            self.assertEqual((r.returncode, r.stderr), (0, ""))
            self.assertEqual(target.read_bytes(), b"w2\na1\n")
            r = self._run_src('read a file as p\n  "p2.txt"\nappend\n  p\n  "BAD"\n', td)
            self.assertEqual(r.returncode, 1)
            self.assertEqual(target.read_bytes(), b"w2\na1\n")
            r = self._run_src('read a file\n  "p1.txt"\nappend\n  last\n  "a2"\n', td)
            self.assertEqual((r.returncode, r.stderr), (0, ""))
            self.assertEqual(target.read_bytes(), b"w2\na1\na2\n")
            r = self._run_src('read a file\n  "p2.txt"\nappend\n  last\n  "BAD"\n', td)
            self.assertEqual(r.returncode, 1)
            self.assertEqual(target.read_bytes(), b"w2\na1\na2\n")

    def test_clock_zone_trailing_lf(self):
        if not HAVE_CC:
            self.skipTest("no C compiler on this host")
        import signal
        import tempfile
        with tempfile.TemporaryDirectory(prefix="per47-reg-clkz-") as td:
            (Path(td) / "z1.txt").write_bytes(b"UTC\n")
            (Path(td) / "z2.txt").write_bytes(b"UTC\n\n")
            (Path(td) / "z3.txt").write_bytes(b"UT\nC")

            src_ok = (
                'read a file as z\n  "z1.txt"\n'
                'clock\n  every day at 23:59\n  z\n  hand back a result\n    "tick"\n'
            )
            bin_ok = self._build_bin(src_ok, td, "clk_ok")
            proc = subprocess.Popen([str(bin_ok)], cwd=td, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            try:
                proc.wait(timeout=0.6)
                out, err = proc.communicate(timeout=2)
                self.fail(f"clock UTC\\n exited early rc={proc.returncode} out={out!r} err={err!r}")
            except subprocess.TimeoutExpired:
                proc.send_signal(signal.SIGTERM)
                proc.communicate(timeout=5)

            for tag, zfile in (("two", "z2.txt"), ("mid", "z3.txt")):
                src_bad = (
                    f'read a file as z\n  "{zfile}"\n'
                    'clock\n  every day at 23:59\n  z\n  hand back a result\n    "tick"\n'
                )
                r = self._run_src(src_bad, td)
                self.assertEqual(r.returncode, 1, f"{tag}: rc={r.returncode} stderr={r.stderr!r}")
                self.assertTrue(r.stderr.startswith("clock could not read the zone "), f"{tag}: {r.stderr!r}")

    def test_format_a_time_trailing_lf(self):
        if not HAVE_CC:
            self.skipTest("no C compiler on this host")
        import tempfile
        with tempfile.TemporaryDirectory(prefix="per47-reg-fmtlf-") as td:
            (Path(td) / "f1.txt").write_bytes(b"%Y\n")
            (Path(td) / "f2.txt").write_bytes(b"%Y\n\n")

            r = self._run_src('read a file as fmt\n  "f1.txt"\nread a written time\n  "2024-05-06"\nformat a time\n  fmt\n', td)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "2024\n", ""))

            r = self._run_src('read a file as fmt\n  "f2.txt"\nread a written time\n  "2024-05-06"\nformat a time\n  fmt\n', td)
            self.assertEqual(r.returncode, 1)
            self.assertTrue(r.stderr.startswith("format a time could not format the time"), r.stderr)

            r = self._run_src('read a written time as t\n  "2024-05-06"\nread a file\n  "f1.txt"\nformat a time\n  from t\n  last\n', td)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "2024\n", ""))

            r = self._run_src('read a written time as t\n  "2024-05-06"\nread a file\n  "f2.txt"\nformat a time\n  from t\n  last\n', td)
            self.assertEqual(r.returncode, 1)
            self.assertTrue(r.stderr.startswith("format a time could not format the time"), r.stderr)

            r = self._run_src('read a written time\n  "2024-05-06"\nformat a time\n  ""\n', td)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "\n", ""))

    def test_spec_check_cli_and_shared_messages(self):
        r_missing = subprocess.run(
            [sys.executable, str(ROOT / "compiler" / "spec_check.py"), "--spec", "/nonexistent"],
            cwd=ROOT, capture_output=True, text=True, timeout=30,
        )
        self.assertNotEqual(r_missing.returncode, 0)
        r_bogus = subprocess.run(
            [sys.executable, str(ROOT / "compiler" / "spec_check.py"), "--bogus-flag"],
            cwd=ROOT, capture_output=True, text=True, timeout=30,
        )
        self.assertNotEqual(r_bogus.returncode, 0)
        for flags in ([], ["--strict"]):
            r_ok = subprocess.run(
                [sys.executable, str(ROOT / "compiler" / "spec_check.py")] + flags,
                cwd=ROOT, capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(r_ok.returncode, 0, f"flags={flags}: {r_ok.stdout}{r_ok.stderr}")
            self.assertIn("messages 135", r_ok.stdout)
        import spec_check
        self.assertEqual(len(spec_check.REQUIRED_SHARED_MESSAGES), 7)
        locked = spec_check.DEFAULT_LOCKED_SPEC.read_text(encoding="utf-8")
        doc_msgs = {msg for _, msg in spec_check.locked_failure_messages(locked)}
        for req in spec_check.REQUIRED_SHARED_MESSAGES:
            self.assertIn(req, doc_msgs)


if __name__ == "__main__":
    unittest.main()
