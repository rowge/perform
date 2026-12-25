#!/usr/bin/env python3
"""Stage F regressions for value lifetimes, control flow and operation contracts."""
import http.client
import os
import select
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
for d in (str(ROOT / "reader"), str(ROOT / "compiler")):
    if d not in sys.path:
        sys.path.insert(0, d)

import compile as compiler  # noqa: E402
from compose_tests.v1 import test_d  # noqa: E402

BLOCK = "do several in order and stop at the first failure"
STDIN = "read a file\n  standard input\n"


class TestRuntime(test_d.StageDTestBase):
    """Use Stage D's native plan reader and a private directory for each test."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.source = self.base / "job.perform"
        self.plan = self.base / "plan"
        self.env = dict(os.environ, PATH=str(self.base) + os.pathsep + os.environ["PATH"])

    def prepare(self, src):
        self.source.write_text(src, encoding="utf-8")
        rc, steps, _ = compiler.compile_bundle(self.source)
        self.assertEqual(rc, 0, src)
        self.plan.write_bytes(steps[0][1][0])
        return [self.plan_runner, self.plan]

    def expect(self, src, stdout=b"", stderr=b"", rc=0, data=b""):
        p = subprocess.run(self.prepare(src), cwd=self.base, env=self.env,
                           input=data, capture_output=True, timeout=10)
        self.assertEqual((p.returncode, p.stdout, p.stderr), (rc, stdout, stderr), src)

    def invalid(self, src, message):
        self.source.write_text(src, encoding="utf-8")
        p = subprocess.run([ROOT / "perform", "check", self.source], cwd=self.base,
                           capture_output=True, timeout=10)
        self.assertEqual((p.returncode, p.stdout), (1, b""))
        self.assertTrue(p.stderr.startswith(b"line "), p.stderr)
        self.assertIn(message, p.stderr)
        return p.stderr.decode()

    def _load_compile_mod(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("compile_mod_r13", ROOT / "compiler/compile.py")
        cmod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cmod)
        return cmod

    def helper(self, name, body):
        path = self.base / name
        path.write_text(f"#!{sys.executable}\n" + body, encoding="utf-8")
        path.chmod(0o700)

    def test_b1_uncertain_worker_commit(self):
        real = shutil.which("sqlite3")
        self.assertIsNotNone(real)
        self.helper("sqlite3", f"""import subprocess, sys
p = subprocess.run([{real!r}, *sys.argv[1:]], stdout=subprocess.PIPE)
sys.stdout.buffer.write(p.stdout.replace(b"PERFORM_COMMIT_OK\\n", b""))
sys.exit(p.returncode)
""")
        insert = 'save a row\n  "db"\n  "events"\n  "tag"\n  this item\n'
        for caught in (False, True):
            with self.subTest(caught=caught), sqlite3.connect(self.base / "db") as db:
                self.addCleanup(db.close)
                db.executescript("DROP TABLE IF EXISTS events;"
                                 "CREATE TABLE events(id INTEGER PRIMARY KEY, tag TEXT);")
                work = insert
                if caught:
                    work = ("choose\n" + "".join("  " + s for s in insert.splitlines(True))
                            + "  --- on success\n  nothing\n  --- on error\n  nothing\n")
                src = (f"retry a step\n  2\n  {BLOCK}\n    do several at once\n"
                       '      1\n      repeat\n        "work"\n'
                       + "".join("        " + s for s in work.splitlines(True))
                       + '    fail with a short message\n      "later"\n')
                self.expect(src, stderr=b"save a row could not run sqlite3\nlater\n", rc=1)
                self.assertEqual(db.execute("SELECT * FROM events").fetchall(), [(1, "work")])

    def test_b2_append_never_reopens_capture_or_retries_display(self):
        # Fail the first attempt to reopen stdout capture after publication.
        fault = self.base / "fault.c"
        fault.write_text(r"""
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <string.h>
int __real_open(const char *, int, ...);
int __wrap_open(const char *path, int flags, ...) {
    static int failed;
    if (!failed && flags == O_RDONLY && strstr(path, "/perform-cap-")) {
        failed = 1;
        errno = EIO;
        return -1;
    }
    if (flags & O_CREAT) {
        va_list ap;
        va_start(ap, flags);
        int mode = va_arg(ap, int);
        va_end(ap);
        return __real_open(path, flags, mode);
    }
    return __real_open(path, flags);
}
""")
        runner = self.base / "runner"
        subprocess.run(["clang", "-w", Path(self._tmp_dir.name) / "plan_runner.c",
                        ROOT / "compiler/companion.c", fault, "-Wl,--wrap=open", "-o", runner],
                       check=True)
        cmd = self.prepare('retry a step\n  2\n  write a table\n    "t"\n    "red"\n')
        table = self.base / "t"
        with open("/dev/full", "wb") as full:
            for executable, dest in [(runner, subprocess.PIPE), (cmd[0], full)]:
                with self.subTest(dest=dest):
                    table.write_bytes(b"name\n")
                    p = subprocess.run([executable, self.plan], cwd=self.base, stdout=dest,
                                       stderr=subprocess.PIPE, timeout=10)
                    self.assertEqual((p.returncode, p.stderr), (0, b""))
                    self.assertEqual(table.read_bytes(), b"name\nred\n")
                    if dest == subprocess.PIPE:
                        self.assertEqual(p.stdout, table.read_bytes())

    def test_b3_paths_are_checked_before_publication(self):
        target = self.base / "doc"
        target.write_bytes(b"original")
        for op, body in [("write JSON", '  from "true"\n  p\n'),
                         ("write a table", '  columns\n  p\n  "n"\n')]:
            for path in [b"doc\0rest", b"doc\r\n", b"doc\n\n"]:
                with self.subTest(op=op, path=path):
                    self.expect("read a file as p\n  standard input\n" + op + "\n" + body,
                                stderr=op.encode() + b" could not write " + path.removesuffix(b"\n") + b"\n",
                                rc=1, data=path)
                    self.assertEqual(target.read_bytes(), b"original")
                    self.assertFalse((self.base / "doc\r").exists())

    def test_h1_change_time_form(self):
        self.expect('change a time\n  30\n  subtract\n  "2 seconds"\n', b"28\n")
        plan = self.plan.read_bytes()
        self.assertEqual(plan[21:23], bytes([66, 0]))
        self.plan.write_bytes(plan[:22] + b"\x01" + plan[23:])
        p = subprocess.run([self.plan_runner, self.plan], capture_output=True, cwd=self.base)
        self.assertEqual((p.returncode, p.stdout, p.stderr), (1, b"", b"invalid Perform plan\n"))

    def test_h2_m3_directory_role_and_depth_first_order(self):
        (self.base / "d/a").mkdir(parents=True)
        for name in ["d/a/x", "d/a!"]:
            (self.base / name).write_bytes(b"x")
        for kind, select_by in [("permission", "owner can read"), ("size", 'larger than\n  "0 bytes"')]:
            with self.subTest(kind=kind):
                self.expect(f'name a value\n  root\n  "d"\nfind files by {kind}\n  root\n  {select_by}\n',
                            b"d/a/x\nd/a!\n")

    def test_h3_compare_preserves_live_file(self):
        f = self.base / "f"
        f.write_bytes(b"x")
        self.expect('read a file\n  "f"\nchoose\n  compare\n    1\n    1\n    equal\n'
                    '  --- on success\n  replace text\n    in place\n    "x"\n    ---\n    "y"\n'
                    '  --- on error\n  nothing\n', b"y")
        self.assertEqual(f.read_bytes(), b"y")

    def test_h4_delete_and_blank(self):
        for edit in (False, True):
            for new, want in [("", b"A"), ('  ""\n', b"\nA\n")]:
                with self.subTest(edit=edit, new=new):
                    f = self.base / "f"
                    f.write_bytes(b"X\nAX\n")
                    src = 'read a file\n  "f"\nreplace text\n' + ("  in place\n" if edit else "")
                    self.expect(src + '  "X"\n  ---\n' + new, want)
                    self.assertEqual(f.read_bytes(), want if edit else b"X\nAX\n")
        self.invalid('replace text\n  from "abc"\n  ""\n  ---\n', b"nonempty")
        self.expect('name a value\n  x\n  ""\nchoose\n  replace text\n    from "abc"\n    x\n'
                    '    ---\n    "y"\n  --- on success\n  nothing\n  --- on error\n'
                    '  hand back a result\n    "caught"\n', b"caught\n",
                    b"replace text could not write the lines\n")

    def test_replace_owns_all_lines(self):
        for n, m in [(1, 15), (1, 16), (1, 17), (1, 20), (20, 1), (20, 20), (30, 30)]:
            with self.subTest(old=n, new=m):
                old = [f"old{i}" for i in range(n)]
                new = [f"new{i}" for i in range(m)]
                src = (STDIN + "replace text\n" + "".join(f'  "{s}"\n' for s in old)
                       + "  ---\n" + "".join(f'  "{s}"\n' for s in new))
                self.expect(src, ("\n".join(new) + "\n").encode(),
                            data=("\n".join(old) + "\n").encode())

    def test_h5_explicit_empty_scalar(self):
        self.expect('name a value\n  blank\n  ""\nwrite a file\n  "out"\n  "a"\n  ""\n  "b"\n'
                    'append\n  "out"\n  blank\nsplit and join lines\n  "a"\n  blank\n  "b"\n',
                    b"a\n\nb\n")
        self.assertEqual((self.base / "out").read_bytes(), b"a\n\nb\n\n")
        self.expect(STDIN + 'split and join lines\n  "a"\n  last\n  "b"\n', b"a\nb\n")

    def test_h6_selected_json_string(self):
        for value, saved in [("{}", False), ("hello", True)]:
            with self.subTest(value=value):
                src = STDIN + "read JSON\nget one field" + (' as val' if saved else '') + '\n  "a"\n'
                src += "write JSON\n" + ("  from val\n" if saved else "") + '  "out"\n'
                want = f'"{value}"\n'.encode()
                self.expect(src, want, data=f'{{"a":"{value}"}}'.encode())
                self.assertEqual((self.base / "out").read_bytes(), want)

    def test_h7_json_bytes(self):
        self.expect('read JSON\n  from "  42  "\n', b"42\n")
        (self.base / "j").write_bytes(b'  { "id" : 1 }  \n\n')
        self.expect('read JSON\n  "j"\n', b'{ "id" : 1 }\n')
        want = b'{"n":"a b"}\n{"n":2}\n'
        self.expect(STDIN + 'write JSON\n  lines\n  "out"\n', want,
                    data=b' { "n" : "a b" } \n {"n":  2}')
        self.assertEqual((self.base / "out").read_bytes(), want)

    def test_h8_nested_request_body(self):
        self.helper("curl", """import sys, pathlib
body = pathlib.Path(sys.argv[sys.argv.index('--data-binary') + 1][1:]).read_bytes()
pathlib.Path(sys.argv[sys.argv.index('--output') + 1]).write_bytes(body)
print('200', end='')
""")
        self.expect('read JSON\n  from "{"i":1}"\nHTTP request\n  POST\n  "http://127.0.0.1/"\n'
                    '  2\n  read JSON\n    from "{"i":2}"\n', b'200\n{"i":2}\n')

    def service(self, src):
        p = subprocess.Popen(self.prepare(src), cwd=self.base,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)

        def stop():
            p.terminate()
            _, err = p.communicate(timeout=5)
            self.assertEqual(err, b"")

        self.addCleanup(stop)
        return p

    def test_h9_h10_request_scope_and_named_route(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        self.service(f'name a value\n  route\n  "/named"\nlisten for HTTP\n  {port}\n'
                     '  POST\n  route\n  hand back a result\n    last\n  POST\n  "/local"\n'
                     '  choose\n    "yes"\n    ---\n    name a value\n      here\n      last\n'
                     '    hand back a result\n      here\n    ---\n    nothing\n')
        for path, body in [("/local", b"one"), ("/local", b"two"), ("/named", b"abc")]:
            with self.subTest(path=path, body=body):
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
                try:
                    for attempt in range(100):
                        try:
                            conn.connect()
                            break
                        except ConnectionRefusedError:
                            time.sleep(.02)
                    conn.request("POST", path, body)
                    r = conn.getresponse()
                    self.assertEqual((r.status, r.read()), (200, body + b"\n"))
                finally:
                    conn.close()

    def test_h9_tick_scope(self):
        p = self.service('clock\n  every 1 second\n  name a value\n    scratch\n    "x"\n'
                         '  hand back a result\n    "tick"\n    scratch\n')
        for _ in range(2):
            self.assertTrue(select.select([p.stdout], [], [], 4)[0])
            self.assertEqual(os.read(p.stdout.fileno(), 128), b"tick\nx\n")

    def test_h11_direct_commands_publish(self):
        cmd = '  run a command as got\n    "echo"\n    "hello"\n'
        self.expect(BLOCK + "\n" + cmd + '  hand back a result\n    "value"\n    got\n',
                    b"value\nhello\n")
        for wrapper in [BLOCK, "retry a step"]:
            with self.subTest(wrapper=wrapper):
                self.expect(wrapper + "\n" + cmd)

    def test_h12_named_final_result(self):
        self.expect('repeat as gathered\n  "abc"\n  count\n')
        self.expect('choose as x\n  "yes"\n  ---\n  repeat\n    "abc"\n    count\n  ---\n  nothing\n')
        self.expect('run a command as x\n  "sh"\n  "-c"\n  "echo hidden && exit 1"\n', rc=1)

    def test_h13_nonzero_test_stays_pending(self):
        command = 'choose\n  run a command\n    "false"\n'
        self.expect(command + '  --- on success\n  hand back a result\n    "done"\n'
                    '  --- on error\n  nothing\n', b"done\n", rc=1)
        self.expect(command + '  ---\n  nothing\n  ---\n  hand back a result\n    command status\n',
                    b"1\n", rc=1)
        self.expect(command + "  ---\n  nothing\n  ---\n  nothing\n"
                    "choose\n  command status\n  ---\n  nothing\n  ---\n  nothing\n")

    def test_h14_start_failure_handleable(self):
        self.expect('retry a step\n  1\n  run a command\n    "./missing"\nchoose\n'
                    '  command status\n  ---\n  nothing\n  ---\n  hand back a result\n    "caught"\n',
                    b"caught\n", b"run a command could not start ./missing\n")

    def test_h15_exhaustion_is_empty(self):
        self.expect('retry a step\n  1\n  run a command\n    "sh"\n    "-c"\n    "echo wrong && exit 3"\n'
                    'hand back a result\n  "first"\n  last\n  "last"\n', b"first\nlast\n",
                    b"run a command finished with status 3 sh\n", 1)

    def test_h16_stop_and_hand_back(self):
        self.expect('repeat as gathered\n  "abc"\n  count\n  stop\nhand back a result\n'
                    '  "done"\n  gathered\n', b"done\n")
        self.expect('do several at once\n  1\n  repeat\n    "a"\n    count\n    stop\n')
        self.expect('repeat\n  "a"\n  hand back a result\n    "z"\n  count\n', b"z\n1\n")

    def test_h17_complete_members(self):
        for parallel in (False, True):
            for seed, work, want in [
                ('match a pattern as aa\n  whole\n  "(abc)"\n  "abc"\n'
                 'match a pattern as bb\n  whole\n  "(def)"\n  "def"\n',
                 "  hand back a result\n    last.1\n", b"abc\ndef\n"),
                ("math as aa\n  1\n  1\n  add\nmath as bb\n  2\n  1\n  add\n",
                 '  format a time\n    "%S"\n', b"02\n03\n"),
            ]:
                with self.subTest(parallel=parallel, work=work):
                    body = "repeat\n  aa\n  bb\n" + work
                    if parallel:
                        body = "do several at once\n  1\n" + "".join(
                            "  " + s for s in body.splitlines(True))
                    self.expect(seed + body, want)

    def test_h18_false_read_and_fresh_slot(self):
        (self.base / "f").write_bytes(b"no")
        self.expect('choose\n  read a file as x\n    "f"\n  ---\n  nothing\n  ---\n'
                    '  name a value\n    x\n    "branch"\nhand back a result\n  x\n', b"branch\n")

    def test_h19_append_may_lose_match(self):
        self.invalid('match a pattern as m\n  whole\n  "(a)"\n  "a"\nname a value\n  m\n  m\n'
                     'hand back a result\n  m.1\n', b"match result")

    def test_h19_propagate_until_stable(self):
        src = ('match a pattern\n  whole\n  "(a)"\n  "b"\n'
               + "".join(f"name a value\n  v{i}\n" for i in range(33))
               + "repeat\n" + '  "abc"\n' * 33
               + "".join(f"  name a value\n    v{i}\n    v{i-1}\n" for i in range(32, 0, -1))
               + "  name a value\n    v0\nhand back a result\n  v32.1\n")
        self.invalid(src, b"match result")

    def test_h20_success_kinds(self):
        for wrapper in [BLOCK, "retry a step"]:
            with self.subTest(wrapper=wrapper):
                self.expect(f'choose\n  {wrapper}\n    read a written time\n      "1970-01-01"\n'
                            '  --- on success\n  format a time\n    "%Y"\n  --- on error\n  nothing\n',
                            b"1970\n")
        self.expect(f'choose\n  {BLOCK}\n    match a pattern\n      whole\n      "(abc)"\n'
                    '      "abc"\n  --- on success\n  hand back a result\n    last.1\n'
                    '  --- on error\n  nothing\n', b"abc\n")

    def test_h21_labels_and_multiword_terms(self):
        self.expect('search text\n  from "ALERT"\n  "A"\n  name a value\n    note\n'
                    '    label "[{}] {{}} the matching line"\nhand back a result\n  note\n',
                    b"[ALERT] {} the matching line\n")
        self.expect(STDIN + 'count\n  "count of red fox lines"\n', b"1\n",
                    data=b"red\nfox\nred fox\n")
        self.expect(STDIN + 'count\n  "count of red fox, sky blue, and cat lines"\n', b"2\n",
                    data=b"red\ncat\nsky blue\nblue\n")

    def test_h22_dynamic_numbers(self):
        n = "math as n\n  1\n  1\n  add\n"
        self.expect(n + 'take a field\n  from "a b"\n  spaces\n  n\n', b"b\n")
        self.expect(n + 'sort lines\n  from "1 2"\n  smallest first\n  spaces\n  n\n', b"1 2\n")
        self.expect('name a value\n  jobs\n  1\ndo several at once\n  jobs\n  repeat\n    "a"\n'
                    '    count\n', b"1\n")
        self.expect('name a value\n  n\n  0\nchoose\n  take a field\n    from "a b"\n'
                    '    spaces\n    n\n  --- on success\n  nothing\n  --- on error\n'
                    '  hand back a result\n    "caught"\n', b"caught\n",
                    b"take a field could not use positive number\n")

    def test_h23_delimiters(self):
        for d in ['"spaces"', "d"]:
            self.expect('name a value\n  d\n  "spaces"\ntake a field\n  from "leftspacesright"\n'
                        f'  {d}\n  2\n', b"right\n")
        for op, body in [('split and join lines', '"abc"\n    ---\n    e'),
                         ('take a field', 'from "abc"\n    e\n    1'),
                         ('sort lines', 'from "abc"\n    smallest first\n    e\n    1')]:
            with self.subTest(op=op):
                self.expect(f'name a value\n  e\n  ""\nchoose\n  {op}\n    {body}\n'
                            '  --- on success\n  nothing\n  --- on error\n  hand back a result\n    "caught"\n',
                            b"caught\n", f"{op} could not use delimiter\n".encode())

    def test_h24_time_and_size_spans(self):
        self.expect('change a time\n  604801\n  subtract\n  "1 week"\n', b"1\n")
        (self.base / "d").mkdir()
        (self.base / "d/a").touch()
        self.expect('find files by age\n  "d"\n  newer than\n  "1 week"\n  strict walk\n', b"d/a\n")
        for kind, rel in [("age", "newer"), ("size", "larger")]:
            self.expect(f'name a value\n  a\n  "junk"\nfind files by {kind}\n  {rel} than\n  a\n',
                        stderr=f"find files by {kind} could not use span\n".encode(), rc=1)
        self.expect('name a value\n  a\n  "153722867280912931 minutes"\n'
                    'change a time\n  -100\n  add\n  a\n', rc=1,
                    stderr=b"change a time could not fit the result\n")

    def test_h25_time_sources(self):
        for literal in ["0", '"0"']:
            self.expect(f'format a time\n  from {literal}\n  "%Y"\n', b"1970\n")
        for step in ['read a written time\n  "1970-01-01"', 'change a time\n  1\n  subtract\n  "1 second"']:
            self.expect('current time\n  "America/New_York"\n' + step + '\nformat a time\n  "%H"\n', b"00\n")
        self.expect(STDIN + "read a written time\n  last\n", b"0\n", data=b"1970-01-01\n")

    def test_h26_table_result_members_and_header(self):
        for work in ['read a table\n    column\n    "name"\n    this item', 'hand back a result\n    this item']:
            (self.base / "t").write_bytes(b"name\r\n\nblue\r\n")
            self.expect('write a table as source\n  "t"\n  "red"\nrepeat\n  source\n  ' + work + '\n',
                        b"blue\nred\n")
        (self.base / "a").write_bytes(b"name,city\nAlex,NY\n")
        self.expect('read a table\n  "a"\nread a table\n  column\n  "city"\n  "Alex,Paris"\n')

    def test_h27_generated_id(self):
        row = 'save a row\n  "db"\n  "events"\n  {}\n  99\n  "tag"\n  "hello"\n'
        self.invalid(row.format('"id"'), b"id pair")
        self.expect('name a value\n  col\n  "ID"\n' + row.format("col"), rc=1,
                    stderr=b"save a row could not save the row\n")
        self.assertFalse((self.base / "db").exists())

    def test_m1_local_executable(self):
        self.expect(f'retry a step\n  1\n  {BLOCK}\n    name a value\n      exe\n      "false"\n'
                    '    run a command\n      exe\nhand back a result\n  block failed\n',
                    b"2\n", b"run a command finished with status 1 false\n", 1)

    def test_m2_repair_compiles_and_runs(self):
        diag = self.invalid('choose\n  read a file\n    "f"\n  --- on success\n'
                            '  replace text as updated\n    in place\n    "x"\n    ---\n    "y"\n'
                            '  hand back a result\n    updated\n  --- on missing\n  nothing\n', b"in place")
        (self.base / "f").write_bytes(b"x")
        self.expect("\n".join(diag.splitlines()[3:-1]) + "\n", b"y\n")
        self.assertEqual((self.base / "f").read_bytes(), b"y\n")

    def test_m4_schedule_boundaries(self):
        src = r"""
#include "companion.c"
int main(void) {
    const char *zone = "America/New_York";
    time_t now = 1762064100, tick; /* Second 01:15 on 2 November 2025. */
    long offset;
    if (offset_for(zone, now, &offset) ||
        next_from_midnight(now, 0, 1, offset, 7 * 3600, &tick) ||
        tick != 1762084800) return 1;
    if (next_clock_time(now, 0, 1, zone, 1, 30, 0, -1, &tick) ||
        tick != 1762151400) return 2;
    if (next_clock_time(now - 3600, 0, 1, zone, 1, 30, 0, -1, &tick) ||
        tick != 1762061400) return 3;
    return 0;
}
"""
        binary = self.base / "schedule"
        subprocess.run(["clang", "-w", "-I", ROOT / "compiler", "-xc", "-", "-o", binary],
                       input=src.encode(), check=True)
        subprocess.run([binary], check=True)

    def test_m5_empty_from_paths(self):
        for op in ["file name", "parent folder", "relative path"]:
            with self.subTest(op=op):
                self.invalid(op + '\n  from ""\n' + ('  "."\n' if op == "relative path" else ""),
                             b"path must be nonempty")

    def test_m6_long_numbers(self):
        n = "0" * 4300 + "1"
        self.expect(f"math\n  {n}\n  1\n  add\n", b"2\n")
        self.prepare(f"clock\n  every {n} second\n  count\n    from 1\n")
        self.expect(f'change a time\n  0\n  add\n  "{n} second"\n', b"1\n")
        self.invalid('change a time\n  0\n  add\n  "' + "9" * 4301 + ' seconds"\n', b"64-bit")

    def test_m7_duplicate_requests(self):
        binary = self.compile_to_exe('hand back a result\n  "ok"\n', cwd=self.base)
        help_bytes = subprocess.check_output([binary, "-h"])
        for args in [("-t", "--tree"), ("--about", "--about")]:
            self.assertEqual(subprocess.check_output([binary, *args]), help_bytes)
        self.assertEqual(subprocess.check_output([binary, "--", "-t", "--tree"]), b"ok\n")

    def test_m8_help_rules(self):
        for op, line in [("write a file", "as binding: not allowed"),
                         ("file name", "with from min=1, max=1"),
                         ("read JSON", "with from min=1, max=2")]:
            self.assertIn(line, subprocess.check_output([ROOT / "perform", "help", op], text=True))


    def test_do_once_completion_order_when_batch_finishes_before_poll(self):
        import signal
        helper = self.base / "emit.py"
        done_dir = self.base / "done"
        done_dir.mkdir()
        started_dir = self.base / "order_started"
        gate_dir = self.base / "order_gates"
        started_dir.mkdir()
        gate_dir.mkdir()
        helper.write_text(
            "import os, pathlib, sys, time\n"
            "idx = sys.argv[1]\n"
            "done = pathlib.Path(sys.argv[2])\n"
            "started = pathlib.Path(sys.argv[3])\n"
            "gates = pathlib.Path(sys.argv[4])\n"
            "(started / idx).write_text(str(os.getpid()))\n"
            "gate = gates / idx\n"
            "deadline = time.monotonic() + 10.0\n"
            "while not gate.exists() and time.monotonic() < deadline:\n"
            "    time.sleep(0.005)\n"
            "if not gate.exists(): sys.exit(2)\n"
            "print(idx)\n"
            "sys.stdout.flush()\n"
            "(done / idx).write_text('ok')\n",
            encoding="utf-8",
        )
        src = (
            'name a value\n  jobs\n  "0"\n'
            'name a value\n  jobs\n  "1"\n'
            'name a value\n  jobs\n  "2"\n'
            'do several at once\n  3\n  repeat\n    jobs\n'
            f'    run a command\n      "{sys.executable}"\n      "{helper}"\n'
            f'      this item\n      "{done_dir}"\n      "{started_dir}"\n      "{gate_dir}"\n'
        )
        binary = self.compile_to_exe(src, cwd=self.base)
        for _ in range(5):
            for d in (done_dir, started_dir, gate_dir):
                for f in d.iterdir():
                    f.unlink()
            proc = subprocess.Popen([str(binary)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=self.base)
            try:
                deadline = time.monotonic() + 5.0
                while len(list(started_dir.iterdir())) < 3 and time.monotonic() < deadline:
                    time.sleep(0.005)
                self.assertEqual(sorted(p.name for p in started_dir.iterdir()), ["0", "1", "2"])
                os.kill(proc.pid, signal.SIGSTOP)
                try:
                    for idx in ("2", "1", "0"):
                        (gate_dir / idx).write_text("go")
                        dl = time.monotonic() + 5.0
                        while not (done_dir / idx).exists() and time.monotonic() < dl:
                            time.sleep(0.005)
                        self.assertTrue((done_dir / idx).exists(), f"worker {idx} did not finish")
                        time.sleep(0.02)
                finally:
                    os.kill(proc.pid, signal.SIGCONT)
            except BaseException:
                proc.kill()
                raise
            out, err = proc.communicate(timeout=5)
            self.assertEqual((proc.returncode, out, err), (0, b"2\n1\n0\n", b""))

    def test_working_directory_dot_stays_in_current_dir(self):
        target = os.path.realpath("/tmp")
        self.expect(
            'working directory\n  "/tmp"\nworking directory\n  "."\n',
            f"{target}\n".encode(),
        )

    def test_h8_written_time_lf_handling(self):
        helper = self.base / "stamp.py"
        helper.write_text(
            "import sys\n"
            "data = {\n"
            "    'no_lf': b'2000-01-01',\n"
            "    'one_lf': b'2000-01-01\\n',\n"
            "    'two_lf': b'2000-01-01\\n\\n',\n"
            "    'emb_lf': b'2000-01-01\\n2000-01-02',\n"
            "}[sys.argv[1]]\n"
            "sys.stdout.buffer.write(data)\n",
            encoding="utf-8",
        )
        for mode, rc, out, err in [
            ("no_lf", 0, b"2000-01-01\n", b""),
            ("one_lf", 0, b"2000-01-01\n", b""),
            ("two_lf", 1, b"", b"read a written time could not read 2000-01-01\n"),
            ("emb_lf", 1, b"", b"read a written time could not read 2000-01-01\n2000-01-02\n"),
        ]:
            with self.subTest(mode=mode):
                src = (
                    f'run a command\n  "{sys.executable}"\n  "{helper}"\n  "{mode}"\n'
                    'name a value\n  stamp\n  last\n'
                    'read a written time\n  stamp\n'
                    'format a time\n  "%Y-%m-%d"\n'
                )
                self.expect(src, out, err, rc=rc)

    def test_once_transport_preserves_no_replay_from_exited_worker(self):
        real = shutil.which("sqlite3")
        self.assertIsNotNone(real)
        marker = self.base / "worker0_committed"
        self.helper("sqlite3", f"""import pathlib, subprocess, sys
p = subprocess.run([{real!r}, *sys.argv[1:]], stdout=subprocess.PIPE)
sys.stdout.buffer.write(p.stdout.replace(b"PERFORM_COMMIT_OK\\n", b""))
pathlib.Path({str(marker)!r}).write_text("done")
sys.exit(p.returncode)
""")
        status_file = self.base / "worker0_status"
        fault = self.base / "fault_fork.c"
        fault.write_text(f"""
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <sys/wait.h>
#include <unistd.h>
pid_t __real_fork(void);
pid_t __wrap_fork(void) {{
    static int calls = 0;
    static pid_t worker0 = -1;
    calls++;
    if (calls == 2 && worker0 > 0) {{
        int i;
        for (i = 0; i < 500; i++) {{
            if (access("{marker}", F_OK) == 0)
                break;
            usleep(10000);
        }}
        siginfo_t si;
        for (i = 0; i < 500; i++) {{
            si.si_pid = 0;
            if (waitid(P_PID, worker0, &si, WEXITED | WNOHANG | WNOWAIT) == 0 && si.si_pid == worker0) {{
                FILE *fp = fopen("{status_file}", "w");
                if (fp != NULL) {{
                    fprintf(fp, "%d %d", si.si_code, si.si_status);
                    fclose(fp);
                }}
                break;
            }}
            usleep(10000);
        }}
        errno = EAGAIN;
        return -1;
    }}
    pid_t pid = __real_fork();
    if (calls == 1 && pid > 0)
        worker0 = pid;
    return pid;
}}
""", encoding="utf-8")
        runner = self.base / "runner_fork"
        subprocess.run(["clang", "-w", Path(self._tmp_dir.name) / "plan_runner.c",
                        ROOT / "compiler/companion.c", fault, "-Wl,--wrap=fork", "-o", runner],
                       check=True)
        with sqlite3.connect(self.base / "db") as db:
            self.addCleanup(db.close)
            db.executescript("DROP TABLE IF EXISTS events; CREATE TABLE events(id INTEGER PRIMARY KEY, tag TEXT);")
            src = (
                'retry a step\n  2\n'
                '  do several at once\n    2\n    repeat\n      "w0"\n      "w1"\n'
                '      save a row\n        "db"\n        "events"\n        "tag"\n        this item\n'
            )
            self.prepare(src)
            p = subprocess.run([runner, self.plan], cwd=self.base, env=self.env,
                               capture_output=True, timeout=15)
            self.assertEqual(p.returncode, 1, p.stderr)
            self.assertIn(b"do several at once could not wait for a member", p.stderr)
            self.assertEqual(status_file.read_text(encoding="utf-8"), f"{os.CLD_EXITED} 3")
            self.assertEqual(db.execute("SELECT tag FROM events ORDER BY id").fetchall(), [("w0",)])

    def test_transport_write_failure_preserves_no_replay(self):
        real = shutil.which("sqlite3")
        self.assertIsNotNone(real)
        marker = self.base / "committed"
        self.helper("sqlite3", f"""import pathlib, subprocess, sys
p = subprocess.run([{real!r}, *sys.argv[1:]], stdout=subprocess.PIPE)
sys.stdout.buffer.write(p.stdout.replace(b"PERFORM_COMMIT_OK\\n", b""))
pathlib.Path({str(marker)!r}).write_text("done")
sys.exit(p.returncode)
""")
        hit = self.base / "fault_hit"
        exit_file = self.base / "fault_exit"
        fault = self.base / "fault_write.c"
        fault.write_text(f"""
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
ssize_t __real_write(int fd, const void *buf, size_t count);
void __real__exit(int status);
void __wrap__exit(int status) {{
    if (access("{hit}", F_OK) == 0) {{
        char buf[32];
        int n = snprintf(buf, sizeof buf, "%d", status);
        int h = open("{exit_file}", O_WRONLY | O_CREAT | O_TRUNC, 0600);
        if (h >= 0) {{
            (void)__real_write(h, buf, (size_t)n);
            close(h);
        }}
    }}
    __real__exit(status);
}}
static void record_hit(const char *tag) {{
    int h = open("{hit}", O_WRONLY | O_CREAT | O_TRUNC, 0600);
    if (h >= 0) {{
        (void)__real_write(h, tag, strlen(tag));
        close(h);
    }}
}}
ssize_t __wrap_write(int fd, const void *buf, size_t count) {{
    const char *tgt = getenv("FAULT_TARGET");
    if (tgt != NULL && access("{marker}", F_OK) == 0) {{
        if (strcmp(tgt, "note_pipe") == 0 && fd > 2 && count >= 32
            && memmem(buf, count, "save a row could not run sqlite3", 32) != NULL) {{
            record_hit("note_pipe");
            errno = EIO;
            return -1;
        }}
        if (strcmp(tgt, "stdout_pipe") == 0 && fd == 1 && count >= 4
            && memmem(buf, count, "done", 4) != NULL) {{
            record_hit("stdout_pipe");
            errno = EIO;
            return -1;
        }}
        if (strcmp(tgt, "stderr_pipe") == 0 && fd == 2 && count >= 32
            && memmem(buf, count, "save a row could not run sqlite3", 32) != NULL) {{
            record_hit("stderr_pipe");
            errno = EIO;
            return -1;
        }}
    }}
    return __real_write(fd, buf, count);
}}
""", encoding="utf-8")
        runner = self.base / "runner_write"
        subprocess.run(["clang", "-w", "-D_GNU_SOURCE", Path(self._tmp_dir.name) / "plan_runner.c",
                        ROOT / "compiler/companion.c", fault, "-Wl,--wrap=write", "-Wl,--wrap=_exit", "-o", runner],
                       check=True)
        for label in ("note_pipe", "stdout_pipe"):
            with self.subTest(path=label), sqlite3.connect(self.base / f"db_{label}") as db:
                self.addCleanup(db.close)
                for fp in (marker, hit, exit_file):
                    if fp.exists():
                        fp.unlink()
                db.executescript("DROP TABLE IF EXISTS events; CREATE TABLE events(id INTEGER PRIMARY KEY, tag TEXT);")
                insert = f'save a row\n  "db_{label}"\n  "events"\n  "tag"\n  this item\n'
                if label == "stdout_pipe":
                    # Leave an unprinted result in flow ("work", no hand back a result) so
                    # member_child's end-of-worker write_all(1, ...) hits the fault.
                    body = (
                        "choose\n"
                        + "".join("  " + s for s in insert.splitlines(True))
                        + '  --- on success\n  nothing\n  --- on error\n  replace text\n    "work"\n    ---\n    "done"\n'
                    )
                else:
                    body = insert
                src = (
                    'retry a step\n  2\n'
                    '  do several at once\n    1\n    repeat\n      "work"\n'
                    + "".join("      " + s for s in body.splitlines(True))
                )
                self.prepare(src)
                p = subprocess.run([runner, self.plan], cwd=self.base, env={**self.env, "FAULT_TARGET": label},
                                   capture_output=True, timeout=15)
                self.assertEqual(p.returncode, 1, p.stderr)
                self.assertIn(b"do several at once could not wait for a member", p.stderr)
                self.assertTrue(hit.exists(), f"{label} did not trigger fault_write")
                self.assertEqual(hit.read_text(encoding="utf-8"), label)
                self.assertEqual(exit_file.read_text(encoding="utf-8"), "126")
                self.assertEqual(db.execute("SELECT tag FROM events ORDER BY id").fetchall(), [("work",)])

        # stderr_pipe: listen handler writes caught member fail to fd 2 (write_caught_fail)
        # and must exit with AT_ONCE_TRANSPORT_NO_REPLAY (126), not 125.
        with self.subTest(path="stderr_pipe"), sqlite3.connect(self.base / "db_stderr_pipe") as db:
            self.addCleanup(db.close)
            for fp in (marker, hit, exit_file):
                if fp.exists():
                    fp.unlink()
            db.executescript("DROP TABLE IF EXISTS events; CREATE TABLE events(id INTEGER PRIMARY KEY, tag TEXT);")
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
            src = (
                f'listen for HTTP\n  {port}\n  POST\n  "/go"\n'
                '  do several at once\n    1\n    repeat\n      "work"\n'
                '      save a row\n        "db_stderr_pipe"\n        "events"\n        "tag"\n        this item\n'
            )
            self.prepare(src)
            proc = subprocess.Popen([runner, self.plan], cwd=self.base, env={**self.env, "FAULT_TARGET": "stderr_pipe"},
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            try:
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                try:
                    for _ in range(100):
                        try:
                            conn.connect()
                            break
                        except ConnectionRefusedError:
                            time.sleep(0.02)
                    conn.request("POST", "/go", body=b"x")
                    resp = conn.getresponse()
                    resp.read()
                finally:
                    conn.close()
            finally:
                proc.terminate()
                try:
                    proc.communicate(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.communicate()
            self.assertTrue(hit.exists(), "stderr_pipe did not trigger fault_write")
            self.assertEqual(hit.read_text(encoding="utf-8"), "stderr_pipe")
            self.assertEqual(exit_file.read_text(encoding="utf-8"), "126")
            self.assertEqual(db.execute("SELECT tag FROM events ORDER BY id").fetchall(), [("work",)])

        # stderr_pipe_choose: non-listen choose test failure writes to fd 2 via
        # finish_choose_test_reason and must exit with AT_ONCE_TRANSPORT_NO_REPLAY (126).
        with self.subTest(path="stderr_pipe_choose"), sqlite3.connect(self.base / "db_stderr_pipe_choose") as db:
            self.addCleanup(db.close)
            for fp in (marker, hit, exit_file):
                if fp.exists():
                    fp.unlink()
            db.executescript("DROP TABLE IF EXISTS events; CREATE TABLE events(id INTEGER PRIMARY KEY, tag TEXT);")
            body = (
                "choose\n"
                '  save a row\n'
                '    "db_stderr_pipe_choose"\n'
                '    "events"\n'
                '    "tag"\n'
                '    this item\n'
                "  --- on success\n"
                "  nothing\n"
                "  --- on error\n"
                "  nothing\n"
            )
            src = (
                'retry a step\n  1\n'
                '  do several at once\n    1\n    repeat\n      "work"\n'
                + "".join("      " + s for s in body.splitlines(True))
            )
            self.prepare(src)
            p = subprocess.run([runner, self.plan], cwd=self.base, env={**self.env, "FAULT_TARGET": "stderr_pipe"},
                               capture_output=True, timeout=15)
            self.assertEqual(p.returncode, 1, p.stderr)
            self.assertIn(b"do several at once could not wait for a member", p.stderr)
            self.assertTrue(hit.exists(), "stderr_pipe_choose did not trigger fault_write")
            self.assertEqual(hit.read_text(encoding="utf-8"), "stderr_pipe")
            self.assertEqual(exit_file.read_text(encoding="utf-8"), "126")
            self.assertEqual(db.execute("SELECT tag FROM events ORDER BY id").fetchall(), [("work",)])

        # Also verify retry a step 2 (2 attempts) does not replay when a worker hits
        # transport failure after committing (under retry a step 2 attempt 1 is quiet
        # so the worker writes its note over note_pipe, exiting 126 on EIO; db keeps 1 row).
        with self.subTest(path="note_pipe_choose_retry2"), sqlite3.connect(self.base / "db_note_pipe_choose2") as db:
            self.addCleanup(db.close)
            for fp in (marker, hit, exit_file):
                if fp.exists():
                    fp.unlink()
            db.executescript("DROP TABLE IF EXISTS events; CREATE TABLE events(id INTEGER PRIMARY KEY, tag TEXT);")
            body = (
                "choose\n"
                '  save a row\n'
                '    "db_note_pipe_choose2"\n'
                '    "events"\n'
                '    "tag"\n'
                '    this item\n'
                "  --- on success\n"
                "  nothing\n"
                "  --- on error\n"
                "  nothing\n"
            )
            src = (
                'retry a step\n  2\n'
                '  do several at once\n    1\n    repeat\n      "work"\n'
                + "".join("      " + s for s in body.splitlines(True))
            )
            self.prepare(src)
            p = subprocess.run([runner, self.plan], cwd=self.base, env={**self.env, "FAULT_TARGET": "note_pipe"},
                               capture_output=True, timeout=15)
            self.assertEqual(p.returncode, 1, p.stderr)
            self.assertIn(b"do several at once could not wait for a member", p.stderr)
            self.assertTrue(hit.exists(), "note_pipe_choose_retry2 did not trigger fault_write")
            self.assertEqual(hit.read_text(encoding="utf-8"), "note_pipe")
            self.assertEqual(exit_file.read_text(encoding="utf-8"), "126")
            self.assertEqual(db.execute("SELECT tag FROM events ORDER BY id").fetchall(), [("work",)])

    def test_signaled_worker_prevents_retry_replay(self):
        killer = self.base / "kill_parent.py"
        killer.write_text(
            "import os, signal\n"
            "os.kill(os.getppid(), signal.SIGKILL)\n",
            encoding="utf-8",
        )
        with sqlite3.connect(self.base / "db") as db:
            self.addCleanup(db.close)
            db.executescript("DROP TABLE IF EXISTS events; CREATE TABLE events(id INTEGER PRIMARY KEY, tag TEXT);")
            src = (
                'retry a step\n  2\n'
                f'  {BLOCK}\n'
                '    do several at once\n      1\n      repeat\n        "work"\n'
                '        save a row\n          "db"\n          "events"\n          "tag"\n          this item\n'
                f'        run a command\n          "{sys.executable}"\n          "{killer}"\n'
                '    fail with a short message\n      "later"\n'
            )
            self.expect(src, stderr=b"do several at once member stopped by signal 9\nlater\n", rc=1)
            self.assertEqual(db.execute("SELECT tag FROM events ORDER BY id").fetchall(), [("work",)])

    def test_perform_run_signal_handling_preserves_finished_rc(self):
        import importlib.machinery, importlib.util, signal
        loader = importlib.machinery.SourceFileLoader("perform_cli", str(ROOT / "perform"))
        spec = importlib.util.spec_from_loader("perform_cli", loader)
        pmod = importlib.util.module_from_spec(spec)
        loader.exec_module(pmod)

        # (a) Forwarding SIGTERM to a running child returns 143 and cleans temp dir.
        ready_file = self.base / "sleeper.ready"
        sleeper = self.base / "sleep.perform"
        sleeper.write_text(
            f'write a file\n  "{ready_file}"\n  "ready"\nwait\n  "10"\n',
            encoding="utf-8",
        )
        priv_tmp = self.base / "tmp_sig"
        priv_tmp.mkdir()
        sig_env = {**self.env, "TMPDIR": str(priv_tmp)}
        proc = subprocess.Popen([str(ROOT / "perform"), "run", str(sleeper)],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=self.base, env=sig_env)
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline and not ready_file.exists():
            time.sleep(0.02)
        self.assertTrue(ready_file.exists(), "child sleeper never wrote ready marker")
        os.kill(proc.pid, signal.SIGTERM)
        proc.communicate(timeout=5)
        self.assertEqual(proc.returncode, 143)
        self.assertEqual(list(priv_tmp.glob("perform-run-*")), [])

        # (b) Signal arriving right after child exit before handlers restore preserves rc=0.
        ok_listing = self.base / "ok.perform"
        ok_listing.write_text('hand back a result\n  "ok"\n', encoding="utf-8")
        real_popen = subprocess.Popen
        def fake_popen(*args, **kwargs):
            p = real_popen(*args, **kwargs)
            cmd0 = args[0][0] if args and args[0] else ""
            if str(cmd0).endswith("/ok"):
                real_wait = p.wait
                def wait_then_signal(*wa, **wk):
                    rc = real_wait(*wa, **wk)
                    os.kill(os.getpid(), signal.SIGTERM)
                    return rc
                p.wait = wait_then_signal
            return p
        orig_popen = subprocess.Popen
        subprocess.Popen = fake_popen
        try:
            rc = pmod.cmd_run([str(ok_listing)])
        finally:
            subprocess.Popen = orig_popen
        self.assertEqual(rc, 0)

        # (c) Double SIGTERM during compile phase returns 143 with no uncaught exception
        # and removes perform-run-* temp dir.
        before_c = set(Path(tempfile.gettempdir()).glob("perform-run-*"))
        def double_sig_write(*wa, **wk):
            os.kill(os.getpid(), signal.SIGTERM)
            os.kill(os.getpid(), signal.SIGTERM)
            return 0
        cmod_real = pmod.load_compile()
        saved_load_compile = pmod.load_compile
        orig_wb = cmod_real.write_binary
        cmod_real.write_binary = double_sig_write
        pmod.load_compile = lambda: cmod_real
        try:
            rc_c = pmod.cmd_run([str(ok_listing)])
        finally:
            cmod_real.write_binary = orig_wb
            pmod.load_compile = saved_load_compile
        self.assertEqual(rc_c, 143)
        self.assertEqual(set(Path(tempfile.gettempdir()).glob("perform-run-*")) - before_c, set())

        # (d) SIGTERM during shutil.rmtree cleanup is caught by _forward (still installed)
        # so cleanup completes and old handlers are restored only afterward.
        orig_rmtree = pmod.shutil.rmtree
        orig_sigterm = signal.getsignal(signal.SIGTERM)
        handler_during_rm = []
        def signaling_rmtree(path, *ra, **rk):
            if Path(path).name.startswith("perform-run-"):
                handler_during_rm.append(signal.getsignal(signal.SIGTERM))
                os.kill(os.getpid(), signal.SIGTERM)
            return orig_rmtree(path, *ra, **rk)
        pmod.shutil.rmtree = signaling_rmtree
        try:
            rc_d = pmod.cmd_run([str(ok_listing)])
        finally:
            pmod.shutil.rmtree = orig_rmtree
        self.assertEqual(rc_d, 0)
        self.assertTrue(handler_during_rm)
        self.assertNotEqual(handler_during_rm[0], orig_sigterm)
        self.assertEqual(signal.getsignal(signal.SIGTERM), orig_sigterm)

        # (e) Child preexec resets SIGTERM to SIG_DFL and preserves SIG_IGN on SIGHUP.
        seen_disps = []
        def inspecting_popen(*args, **kwargs):
            cmd0 = args[0][0] if args and args[0] else ""
            if str(cmd0).endswith("/ok") and kwargs.get("preexec_fn"):
                rfd, wfd = os.pipe()
                pid = os.fork()
                if pid == 0:
                    os.close(rfd)
                    kwargs["preexec_fn"]()
                    st = signal.getsignal(signal.SIGTERM)
                    sh = signal.getsignal(signal.SIGHUP)
                    os.write(wfd, f"{int(st)} {int(sh)}".encode())
                    os.close(wfd)
                    os._exit(0)
                os.close(wfd)
                seen_disps.append(os.read(rfd, 64).decode())
                os.close(rfd)
                os.waitpid(pid, 0)
            return real_popen(*args, **kwargs)
        orig_hup = signal.getsignal(signal.SIGHUP)
        signal.signal(signal.SIGHUP, signal.SIG_IGN)
        subprocess.Popen = inspecting_popen
        try:
            rc_e = pmod.cmd_run([str(ok_listing)])
        finally:
            subprocess.Popen = orig_popen
            signal.signal(signal.SIGHUP, orig_hup)
        self.assertEqual(rc_e, 0)
        self.assertEqual(seen_disps, [f"{int(signal.SIG_DFL)} {int(signal.SIG_IGN)}"])

    def test_morning_check_initializes_empty_sentinels(self):
        mc_src = (ROOT / "examples/programs/morning-check.perform").read_text(encoding="utf-8")
        check = subprocess.run([str(ROOT / "perform"), "check", str(ROOT / "examples/programs/morning-check.perform")],
                               capture_output=True)
        self.assertEqual((check.returncode, check.stdout, check.stderr), (0, b"", b""))
        # #9 + #11a
        self.assertIn(
            'working directory\n  "."\nname a value\n  problems\n  ""\n'
            'name a value\n  warnings\n  ""\nname a value\n  pending\n  ""\n',
            mc_src,
        )
        self.assertIn('  --- on missing\n  name a value\n    previous\n    ""\n', mc_src)
        self.assertNotIn('"empty"', mc_src)
        # #10
        self.assertIn('find files by name as ir_files\n    "/var/lib/apt/lists"\n    "*InRelease"', mc_src)
        self.assertNotIn("find files by age", mc_src)
        self.assertIn("; exit 0", mc_src)
        # #13, #14, #15
        self.assertIn('"House check needs you"', mc_src)
        self.assertIn('"House check warning"', mc_src)
        self.assertIn('"no desktop bus; notification not shown"', mc_src)
        self.assertIn('"notify-send failed"', mc_src)
        self.assertIn('"HOUSECHECK_UPDATE_EXIT=0"', mc_src)
        self.assertIn('"HOUSECHECK_UPDATE_EXIT 0"', mc_src)
        self.assertNotIn('    this item\n    "apt-get update"', mc_src)

        lines = mc_src.splitlines()
        head_end = lines.index("repeat")
        head = "\n".join(lines[lines.index("working directory"):head_end])
        tail_start = next(i for i, l in enumerate(lines) if l == "name a value" and i + 1 < len(lines) and lines[i + 1] == "  current")
        tail = "\n".join(lines[tail_start:])
        scripts_dir = self.base / "scripts"
        scripts_dir.mkdir()
        (self.base / "discovery").mkdir()
        notify_log = self.base / "notify.calls"
        notify_state_snap = self.base / "notify.state.snap"
        notify_invoked = self.base / "notify.invoked"
        self.helper(
            "notify-send",
            f"import os, pathlib, sys\n"
            f"st = pathlib.Path({str(self.base / 'discovery/morning-check.state')!r})\n"
            f"pathlib.Path({str(notify_state_snap)!r}).write_bytes(st.read_bytes() if st.exists() else b'__MISSING__')\n"
            f"pathlib.Path({str(notify_invoked)!r}).write_text(os.environ.get('FAIL_NOTIFY', '0'))\n"
            f"if os.environ.get('FAIL_NOTIFY') == '1': sys.exit(1)\n"
            f"pathlib.Path({str(notify_log)!r}).write_text('||'.join(sys.argv[1:]))\n",
        )
        self.env.setdefault("DISPLAY", ":0")
        self.env.setdefault("XDG_RUNTIME_DIR", str(self.base))
        self.env.setdefault("DBUS_SESSION_BUS_ADDRESS", "unix:path=/nonexistent")

        # Run 1 & 2 healthy -> no notification on either
        disk_sh = scripts_dir / "check-nas-disks.sh"
        disk_sh.write_text("#!/bin/sh\necho ALL GOOD\nexit 0\n", encoding="utf-8")
        disk_sh.chmod(0o755)
        for run_no in (1, 2):
            with self.subTest(mode=f"healthy_run_{run_no}"):
                self.expect(head + "\n" + tail + "\n", b"0\n")
                self.assertFalse(notify_log.exists(), f"false notification on healthy run {run_no}")
                self.assertEqual((self.base / "discovery/morning-check.state").read_bytes(), b"")

        # cmd_fail -> code 2, title "House check needs you", no leading "empty"
        for fp in (self.base / "discovery/morning-check.log", self.base / "discovery/morning-check.state", notify_log):
            if fp.exists():
                fp.unlink()
        disk_sh.write_text("#!/bin/sh\necho oops\nexit 1\n", encoding="utf-8")
        disk_sh.chmod(0o755)
        self.expect(head + "\n" + tail + "\n", b"2\n")
        log_lines = (self.base / "discovery/morning-check.log").read_text(encoding="utf-8").splitlines()
        self.assertNotIn("empty", log_lines)
        self.assertIn("2", log_lines)
        self.assertTrue(notify_log.read_text(encoding="utf-8").startswith("House check needs you||"))

        # Failing notify-send still exits 2, writes state first, and logs failure lines
        for fp in (self.base / "discovery/morning-check.log", self.base / "discovery/morning-check.state", notify_log, notify_state_snap, notify_invoked):
            if fp.exists():
                fp.unlink()
        old_fn = self.env.get("FAIL_NOTIFY")
        self.env["FAIL_NOTIFY"] = "1"
        try:
            self.expect(head + "\n" + tail + "\n", b"2\n")
        finally:
            if old_fn is None:
                self.env.pop("FAIL_NOTIFY", None)
            else:
                self.env["FAIL_NOTIFY"] = old_fn
        self.assertTrue(notify_invoked.exists() and notify_invoked.read_text(encoding="utf-8") == "1")
        fail_log = (self.base / "discovery/morning-check.log").read_text(encoding="utf-8")
        self.assertIn("no desktop bus; notification not shown", fail_log)
        self.assertIn("notify-send failed", fail_log)
        expected_st = (self.base / "discovery/morning-check.state").read_bytes()
        self.assertTrue(len(expected_st) > 0)
        self.assertEqual(notify_state_snap.read_bytes(), expected_st, "state was not written before notify-send")

        # #19: Strict argv-checking mock ssh (NO joining sys.argv[1:]!)
        apt_dir = self.base / "apt_lists"
        apt_dir.mkdir()
        (apt_dir / "sub").mkdir()
        stale_ir = apt_dir / "deb.debian.org_InRelease"
        stale_ir.write_text("stale", encoding="utf-8")
        old_ts = time.time() - 40 * 3600
        os.utime(stale_ir, (old_ts, old_ts))
        (apt_dir / "unrelated.txt").write_text("fresh", encoding="utf-8")
        (apt_dir / "sub" / "nested_InRelease").write_text("fresh", encoding="utf-8")

        ssh_calls_file = self.base / "ssh.calls"
        self.helper(
            "ssh",
            f"import sys, datetime, pathlib\n"
            f"argv = sys.argv[1:]\n"
            f"assert len(argv) == 4 and argv[0] == '-F' and argv[1] == 'ssh/config', repr(argv)\n"
            f"host, remote = argv[2], argv[3]\n"
            f"with pathlib.Path({str(ssh_calls_file)!r}).open('a', encoding='utf-8') as f:\n"
            f"    f.write(host + '\\n')\n"
            f"EXPECTED = {{\n"
            f"    'talisman-spare': 'sudo -n cat /var/backups/talisman-mirror/STAMP',\n"
            f"    'angelwatch': 'cat /mnt/main/backups/talisman-mirror/STAMP',\n"
            f"    'hammerite': \"sudo -n sh -c 'apt-get update 2>&1; echo HOUSECHECK_UPDATE_EXIT=$?; apt-get -s upgrade 2>&1'\",\n"
            f"    'viktoria': \"sh -c 'apt-get update 2>&1; echo HOUSECHECK_UPDATE_EXIT=$?; apt-get -s upgrade 2>&1'\",\n"
            f"    'gateway': \"sudo -n sh -c 'apt-get update 2>&1; echo HOUSECHECK_UPDATE_EXIT=$?; apt-get -s upgrade 2>&1'\",\n"
            f"}}\n"
            f"assert host in EXPECTED and remote == EXPECTED[host], (host, remote)\n"
            f"if host == 'talisman-spare':\n"
            f"    print((datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=30)).strftime('%Y-%m-%d %H:%M:%S'))\n"
            f"elif host == 'angelwatch':\n"
            f"    print(datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%d %H:%M:%S'))\n"
            f"elif host == 'hammerite':\n"
            f"    print('Hit:1 http://repo')\n"
            f"    print('HOUSECHECK_UPDATE_EXIT 0')\n"
            f"    print('Inst pkgA (1.0)')\n"
            f"    print('Inst pkgB (2.0)')\n"
            f"elif host == 'viktoria':\n"
            f"    print('HOUSECHECK_UPDATE_EXIT=00')\n"
            f"    print('Err:1 http://broken')\n"
            f"elif host == 'gateway':\n"
            f"    print('Hit:1 http://repo')\n"
            f"    print('HOUSECHECK_UPDATE_EXIT=0')\n",
        )
        self.helper("apt-get", "print('Inst local1 (1.0)')\n")
        full_patched = mc_src.replace('"/var/lib/apt/lists"', f'"{apt_dir}"')
        for fp in (self.base / "discovery/morning-check.log", self.base / "discovery/morning-check.state", notify_log):
            if fp.exists():
                fp.unlink()
        disk_sh.write_text("#!/bin/sh\necho ALL GOOD\nexit 0\n", encoding="utf-8")
        disk_sh.chmod(0o755)
        self.expect(full_patched, b"2\n")
        self.assertEqual(
            ssh_calls_file.read_text(encoding="utf-8").splitlines(),
            ["hammerite", "viktoria", "gateway", "talisman-spare", "angelwatch"],
        )
        state = (self.base / "discovery/morning-check.state").read_text(encoding="utf-8")
        # Exact multi-bucket equality (catches current duplication & stray blank lines!)
        state_lines = state.splitlines()
        self.assertNotIn("", state_lines, f"stray blank line in state: {state!r}")
        self.assertEqual(
            state_lines,
            [
                "viktoria: apt update failed",
                "talisman-spare: talisman mirror is stale",
                "soulforge: package lists are older than 36h, so the count may be stale",
                "hammerite: 2 packages waiting",
                "soulforge: 1 packages waiting (you install these)",
            ],
            f"unexpected multi-bucket state: {state!r}",
        )

        # Malformed marker records: OTHER_HOUSECHECK_UPDATE_EXIT=0, extra token, -0
        self.helper(
            "ssh",
            "import sys, datetime\n"
            "argv = sys.argv[1:]\n"
            "host, remote = argv[2], argv[3]\n"
            "if 'STAMP' in remote:\n"
            "    print(datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%d %H:%M:%S'))\n"
            "    sys.exit(0)\n"
            "if host == 'hammerite':\n"
            "    print('OTHER_HOUSECHECK_UPDATE_EXIT=0')\n"
            "elif host == 'viktoria':\n"
            "    print('HOUSECHECK_UPDATE_EXIT 0 unexpected')\n"
            "else:\n"
            "    print('HOUSECHECK_UPDATE_EXIT=-0')\n"
            "sys.exit(0)\n",
        )
        for fp in (self.base / "discovery/morning-check.log", self.base / "discovery/morning-check.state", notify_log):
            if fp.exists():
                fp.unlink()
        self.expect(full_patched, b"2\n")
        state_bad = (self.base / "discovery/morning-check.state").read_text(encoding="utf-8")
        self.assertIn("hammerite: apt update failed", state_bad)
        self.assertIn("viktoria: apt update failed", state_bad)
        self.assertIn("gateway: apt update failed", state_bad)

        # Fresh *InRelease clears stale warning
        now_ts = time.time()
        os.utime(stale_ir, (now_ts, now_ts))
        for fp in (self.base / "discovery/morning-check.log", self.base / "discovery/morning-check.state", notify_log):
            if fp.exists():
                fp.unlink()
        self.expect(full_patched, b"2\n")
        state2 = (self.base / "discovery/morning-check.state").read_text(encoding="utf-8")
        self.assertNotIn("package lists are older than 36h", state2)
        self.helper(
            "ssh",
            "import sys, datetime\n"
            "host = sys.argv[3]\n"
            "if host in ('talisman-spare', 'angelwatch'):\n"
            "    print(datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%d %H:%M:%S'))\n"
            "elif host == 'hammerite':\n"
            "    print('Hit:1 http://repo')\n"
            "    print('HOUSECHECK_UPDATE_EXIT=100')\n"
            "    print('Err:1 http://broken')\n"
            "else:\n"
            "    print('Hit:1 http://repo')\n"
            "    print('HOUSECHECK_UPDATE_EXIT=0')\n",
        )
        self.helper("apt-get", "print('0 upgraded')\n")
        for fp in (self.base / "discovery/morning-check.log", self.base / "discovery/morning-check.state", notify_log):
            if fp.exists():
                fp.unlink()
        self.expect(full_patched, b"1\n")
        state_warn = (self.base / "discovery/morning-check.state").read_text(encoding="utf-8")
        self.assertEqual(state_warn, "hammerite: those repositories failed\n")

        # Unknown mirror spec must fail explicitly without routing to angelwatch
        bad_mirror_src = full_patched.replace(
            '"angelwatch cat /mnt/main/backups/talisman-mirror/STAMP"',
            '"bogus-mirror cat /nope"',
            1,
        )
        # Keep the match branch literal intact; only replace the repeat list entry
        rep_target = 'repeat\n  "talisman-spare sudo -n cat /var/backups/talisman-mirror/STAMP"\n  "angelwatch cat /mnt/main/backups/talisman-mirror/STAMP"'
        rep_new = 'repeat\n  "talisman-spare sudo -n cat /var/backups/talisman-mirror/STAMP"\n  "bogus-mirror cat /nope"'
        bad_mirror_src = full_patched.replace(rep_target, rep_new, 1)
        self.assertNotEqual(bad_mirror_src, full_patched)
        ssh_calls_file.write_text("", encoding="utf-8")
        self.helper(
            "ssh",
            f"import sys, datetime\n"
            f"with open({str(ssh_calls_file)!r}, 'a') as cf: cf.write(sys.argv[3] + '\\n')\n"
            f"if 'STAMP' in sys.argv[4]:\n"
            f"    print(datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%d %H:%M:%S'))\n"
            f"    sys.exit(0)\n"
            f"print('Hit:1 http://repo')\n"
            f"print('HOUSECHECK_UPDATE_EXIT=0')\n",
        )
        for fp in (self.base / "discovery/morning-check.log", self.base / "discovery/morning-check.state", notify_log):
            if fp.exists():
                fp.unlink()
        self.expect(bad_mirror_src, b"2\n")
        self.assertNotIn("angelwatch", ssh_calls_file.read_text(encoding="utf-8").splitlines())
        self.assertEqual((self.base / "discovery/morning-check.state").read_text(encoding="utf-8"), "unknown mirror spec\n")

        # Nonzero remote ssh status + failing local apt-get emitting stderr & partial Inst
        self.helper(
            "ssh",
            "import sys, datetime\n"
            "host = sys.argv[3]\n"
            "if host in ('talisman-spare', 'angelwatch'):\n"
            "    print(datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%d %H:%M:%S'))\n"
            "    sys.exit(0)\n"
            "if host == 'hammerite':\n"
            "    print('ssh conn refused', file=sys.stderr)\n"
            "    sys.exit(255)\n"
            "print('Hit:1 http://repo')\n"
            "print('HOUSECHECK_UPDATE_EXIT=0')\n",
        )
        self.helper(
            "apt-get",
            "import sys\n"
            "print('Inst partialpkg [1.0]')\n"
            "print('E: Could not open lock file', file=sys.stderr)\n"
            "sys.exit(100)\n",
        )
        for fp in (self.base / "discovery/morning-check.log", self.base / "discovery/morning-check.state", notify_log):
            if fp.exists():
                fp.unlink()
        self.expect(full_patched, b"2\n", stderr=b"ssh conn refused\n")
        st_err = (self.base / "discovery/morning-check.state").read_text(encoding="utf-8")
        log_err = (self.base / "discovery/morning-check.log").read_text(encoding="utf-8")
        self.assertEqual(st_err.splitlines(), ["hammerite: apt check failed", "soulforge: apt check failed"])
        self.assertNotIn("packages waiting", st_err)
        self.assertIn("E: Could not open lock file", log_err)

    def test_sigterm_kills_do_once_workers_and_nested_workers(self):
        import signal
        started = self.base / "inner.started"
        committed = self.base / "inner.committed"
        src = (
            'do several at once\n'
            '  2\n'
            '  repeat\n'
            '    "outer"\n'
            '    do several at once\n'
            '      1\n'
            '      repeat\n'
            '        "inner"\n'
            '        run a command\n'
            f'          "{sys.executable}"\n'
            '          "-c"\n'
            f'          "import pathlib, time; pathlib.Path({str(started)!r}).write_text(\'ok\'); time.sleep(0.8); pathlib.Path({str(committed)!r}).write_text(\'bad\')"\n'
        )
        self.prepare(src)
        proc = subprocess.Popen([self.plan_runner, self.plan], cwd=self.base, env=self.env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline and not started.exists():
            time.sleep(0.01)
        self.assertTrue(started.exists(), "nested do_once worker did not start")
        os.kill(proc.pid, signal.SIGTERM)
        proc.communicate(timeout=5)
        self.assertEqual(proc.returncode, -signal.SIGTERM)
        time.sleep(1.0)
        self.assertFalse(committed.exists(), "nested do_once worker committed after parent SIGTERM")

    def test_worker_sigterm_does_not_kill_parent_stopped_command(self):
        parent_pid_file = self.base / "parent.bg.pid"
        helper = self.base / "bg_ign.py"
        helper.write_text(
            "import os, pathlib, signal, sys, time\n"
            "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
            "pathlib.Path(sys.argv[1]).write_text(str(os.getpid()))\n"
            "while True:\n    time.sleep(1)\n",
            encoding="utf-8",
        )
        # Start a parent stopped command, then trigger a worker that receives SIGTERM
        # (via self-kill) and check the parent stopped command is still alive afterward.
        src = (
            f'start a command and leave it running\n  "{sys.executable}"\n  "{helper}"\n  "{parent_pid_file}"\n'
            f'run a command\n  "{sys.executable}"\n  "-c"\n'
            f'  "import os, time; d=time.monotonic()+5; [time.sleep(0.01) for _ in iter(lambda: time.monotonic()<d and not os.path.exists({str(parent_pid_file)!r}), False)]"\n'
            'stop a running command\n'
            'choose\n'
            '  do several at once\n    1\n    repeat\n      "w"\n'
            f'      run a command\n        "{sys.executable}"\n        "-c"\n        "import os, signal; os.kill(os.getppid(), signal.SIGTERM)"\n'
            '  --- on success\n  nothing\n'
            '  --- on error\n  nothing\n'
            f'run a command\n  "{sys.executable}"\n  "-c"\n'
            f'  "import pathlib; p=int(pathlib.Path({str(parent_pid_file)!r}).read_text()); s=pathlib.Path(f\'/proc/{{p}}/stat\').read_text(); assert s[s.rfind(\')\')+2]!=\'Z\'; print(\'ALIVE\')"\n'
        )
        self.expect(src, b"ALIVE\n", stderr=b"do several at once member stopped by signal 15\n")

    def test_more_than_16_stopped_commands_are_all_reaped(self):
        # #17: 20 overlapping TERM-ignoring children forces heap growth past PID_LIST_INLINE == 16.
        pids_dir = self.base / "pids"
        pids_dir.mkdir()
        helper = self.base / "ignore_term.py"
        helper.write_text(
            "import os, pathlib, signal, sys, time\n"
            "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
            "pathlib.Path(sys.argv[1]).write_text(str(os.getpid()))\n"
            "while True:\n"
            "    time.sleep(1)\n",
            encoding="utf-8",
        )
        lines = []
        for i in range(20):
            pf = pids_dir / f"p{i}.pid"
            lines.append(
                f'start a command and leave it running\n'
                f'  "{sys.executable}"\n'
                f'  "{helper}"\n'
                f'  "{pf}"\n'
                f'run a command\n  "{sys.executable}"\n  "-c"\n'
                f'  "import os, time; d=time.monotonic()+5; [time.sleep(0.01) for _ in iter(lambda: time.monotonic()<d and not os.path.exists({str(pf)!r}), False)]"\n'
                f'stop a running command\n'
            )
        src = "".join(lines) + 'hand back a result\n  "done"\n'
        self.expect(src, b"done\n")
        deadline = time.monotonic() + 3.0
        pids = [int((pids_dir / f"p{i}.pid").read_text(encoding="utf-8").strip()) for i in range(20)]
        for p in pids:
            while time.monotonic() < deadline:
                try:
                    os.kill(p, 0)
                except ProcessLookupError:
                    break
                time.sleep(0.02)
            with self.assertRaises(ProcessLookupError, msg=f"TERM-ignoring stopped pid {p} survived exit"):
                os.kill(p, 0)

    def test_flow_committed_ignores_last_root_stdout_failure(self):
        rf = self.base / "rep.txt"
        rf.write_text("hello old\n", encoding="utf-8")
        src_rep = f'read a file\n  "{rf}"\nreplace text\n  in place\n  "old"\n  ---\n  "new"\n'
        jf = self.base / "out.json"
        src_json = f'name a value\n  v\n  "\"ok\""\nread JSON\n  from v\nwrite JSON\n  "{jf}"\n'
        tf = self.base / "out.csv"
        src_tbl = f'write a table\n  columns\n  "{tf}"\n  "a"\n  "b"\n'

        for label, src, target, want in [
            ("replace_in_place", src_rep, rf, b"hello new\n"),
            ("write_json", src_json, jf, b'"ok"\n'),
            ("write_table_columns", src_tbl, tf, b"a,b\n"),
        ]:
            with self.subTest(writer=label):
                self.prepare(src)
                with open("/dev/full", "wb") as full:
                    p = subprocess.run([self.plan_runner, self.plan], cwd=self.base, env=self.env,
                                       stdout=full, stderr=subprocess.PIPE, timeout=10)
                self.assertEqual(p.returncode, 0, f"{label} /dev/full rc={p.returncode} err={p.stderr}")
                self.assertEqual(target.read_bytes(), want)
                if label == "replace_in_place":
                    rf.write_text("hello old\n", encoding="utf-8")
                elif target.exists():
                    target.unlink()
                rfd, wfd = os.pipe()
                os.close(rfd)
                try:
                    p2 = subprocess.run([self.plan_runner, self.plan], cwd=self.base, env=self.env,
                                        stdout=wfd, stderr=subprocess.PIPE, timeout=10)
                finally:
                    os.close(wfd)
                self.assertEqual(p2.returncode, 0, f"{label} closed-pipe rc={p2.returncode} err={p2.stderr}")
                self.assertEqual(target.read_bytes(), want)

    def test_perform_check_rejects_non_perform_and_empty_stem(self):
        for bad in ("/dev/stdin", ".perform", "..perform", "...perform", "foo.txt"):
            with self.subTest(path=bad):
                p = subprocess.run([str(ROOT / "perform"), "check", bad], capture_output=True)
                self.assertEqual(p.returncode, 1)
                self.assertEqual(p.stderr, b"the listing path ends in .perform\n")

    def test_perform_run_sigterm_kills_blocking_compile_descendant_and_build(self):
        import signal
        # #12 & #20: private TMPDIR, -dumpmachine, wrapper exits leaving pipe-holding descendant,
        # cancel timer started AFTER ready marker.
        bin_dir = self.base / "fake_bin"
        bin_dir.mkdir()
        marker = self.base / "compiling"
        desc_pid_file = self.base / "desc.pid"
        priv_tmp = self.base / "tmp_compile"
        priv_tmp.mkdir()
        fake_clang = bin_dir / "clang"
        desc_script = self.base / "desc.py"
        desc_script.write_text(
            "import os, pathlib, signal, sys, time\n"
            "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
            "orig_ppid = int(sys.argv[3])\n"
            "d = time.monotonic() + 5.0\n"
            "while time.monotonic() < d and os.getppid() == orig_ppid:\n"
            "    time.sleep(0.01)\n"
            "pathlib.Path(sys.argv[1]).write_text(str(os.getpid()))\n"
            "pathlib.Path(sys.argv[2]).write_text('yes')\n"
            "time.sleep(30)\n",
            encoding="utf-8",
        )
        fake_clang.write_text(
            f"#!/usr/bin/env python3\n"
            f"import os, subprocess, sys\n"
            f"if '--version' in sys.argv:\n    print('clang version 19'); sys.exit(0)\n"
            f"if '-dumpmachine' in sys.argv:\n    print('x86_64-pc-linux-gnu'); sys.exit(0)\n"
            f"subprocess.Popen([sys.executable, {str(desc_script)!r}, {str(desc_pid_file)!r}, {str(marker)!r}, str(os.getpid())])\n"
            f"sys.exit(0)\n",
            encoding="utf-8",
        )
        fake_clang.chmod(0o755)
        prog = self.base / "ok.perform"
        prog.write_text('hand back a result\n  "ok"\n', encoding="utf-8")
        env = {**self.env, "PATH": f"{bin_dir}:{self.env['PATH']}", "TMPDIR": str(priv_tmp)}
        # (a) perform run
        proc = subprocess.Popen([str(ROOT / "perform"), "run", str(prog)], cwd=self.base, env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline and not marker.exists():
            time.sleep(0.02)
        self.assertTrue(marker.exists(), "mock clang descendant never started")
        t0 = time.monotonic()
        os.kill(proc.pid, signal.SIGTERM)
        proc.communicate(timeout=5)
        elapsed = time.monotonic() - t0
        self.assertEqual(proc.returncode, 143)
        self.assertLess(elapsed, 3.0)
        self.assertEqual(list(priv_tmp.glob("perform-run-*")), [])
        import pathlib
        dpid = int(desc_pid_file.read_text(encoding="utf-8").strip())
        def _alive_non_zombie(pid):
            st_p = pathlib.Path(f"/proc/{pid}/stat")
            if not st_p.exists():
                return False
            try:
                txt = st_p.read_text(encoding="utf-8")
                return txt.split(")", 1)[1].lstrip().split()[0] != "Z"
            except Exception:
                return False
        for _ in range(50):
            if not _alive_non_zombie(dpid):
                break
            time.sleep(0.02)
        self.assertFalse(_alive_non_zombie(dpid), "TERM-ignoring compile descendant survived SIGTERM escalation")

        # (b) #11 perform build cancels detached clang descendant too
        marker.unlink()
        desc_pid_file.unlink()
        proc_b = subprocess.Popen([str(ROOT / "perform"), "build", str(prog)], cwd=self.base, env=env,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline and not marker.exists():
            time.sleep(0.02)
        self.assertTrue(marker.exists(), "mock clang descendant never started for build")
        os.kill(proc_b.pid, signal.SIGTERM)
        proc_b.communicate(timeout=5)
        self.assertEqual(proc_b.returncode, 143)
        dpid2 = int(desc_pid_file.read_text(encoding="utf-8").strip())
        for _ in range(50):
            if not _alive_non_zombie(dpid2):
                break
            time.sleep(0.02)
        self.assertFalse(_alive_non_zombie(dpid2), "TERM-ignoring perform build descendant survived SIGTERM escalation")

    def test_perform_run_preserves_sig_ign_sighup(self):
        import signal
        # #20: deterministic ready/release sync during compilation!
        bin_dir = self.base / "fake_hup_bin"
        bin_dir.mkdir()
        ready = self.base / "hup.ready"
        release = self.base / "hup.release"
        real_clang = shutil.which("clang")
        self.assertIsNotNone(real_clang)
        fake_clang = bin_dir / "clang"
        fake_clang.write_text(
            f"#!/usr/bin/env python3\n"
            f"import os, pathlib, sys, time\n"
            f"if '-dumpmachine' not in sys.argv and '--version' not in sys.argv and not pathlib.Path({str(ready)!r}).exists():\n"
            f"    pathlib.Path({str(ready)!r}).write_text('1')\n"
            f"    d = time.monotonic() + 10.0\n"
            f"    while time.monotonic() < d and not pathlib.Path({str(release)!r}).exists():\n"
            f"        time.sleep(0.02)\n"
            f"os.execv({real_clang!r}, [{real_clang!r}, *sys.argv[1:]])\n",
            encoding="utf-8",
        )
        fake_clang.chmod(0o755)
        prog = self.base / "ok_hup.perform"
        prog.write_text(
            f'run a command\n  "{sys.executable}"\n  "-c"\n'
            f'  "import signal; print(int(signal.getsignal(signal.SIGHUP) == signal.SIG_IGN))"\n',
            encoding="utf-8",
        )
        env = {**self.env, "PATH": f"{bin_dir}:{self.env['PATH']}"}
        proc = subprocess.Popen(
            [str(ROOT / "perform"), "run", str(prog)],
            cwd=self.base,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            preexec_fn=lambda: signal.signal(signal.SIGHUP, signal.SIG_IGN),
        )
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline and not ready.exists():
            time.sleep(0.02)
        self.assertTrue(ready.exists(), "compile never reached ready gate")
        os.kill(proc.pid, signal.SIGHUP)
        time.sleep(0.1)
        self.assertIsNone(proc.poll(), "perform run died on ignored SIGHUP during compile")
        release.write_text("go", encoding="utf-8")
        out, err = proc.communicate(timeout=15)
        self.assertEqual(proc.returncode, 0, f"stderr={err!r}")
        self.assertEqual(out, b"1\n")

    def test_spec_check_env_override_and_missing_hint(self):
        env_bad = {**os.environ, "PERFORM_LOCKED_SPEC": str(self.base / "nope.md")}
        p = subprocess.run([sys.executable, str(ROOT / "compiler/spec_check.py")],
                           env=env_bad, capture_output=True, text=True)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("PERFORM_LOCKED_SPEC", p.stderr + p.stdout)
        self.assertIn("--spec", p.stderr + p.stdout)

    def test_sigterm_kills_term_ignoring_worker_descendant(self):
        import signal
        ready = self.base / "term_ign.ready"
        leaked = self.base / "term_ign.leaked"
        child_py = self.base / "term_ign_child.py"
        child_py.write_text(
            "import pathlib, signal, sys, time\n"
            "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
            "pathlib.Path(sys.argv[1]).write_text('ready')\n"
            "time.sleep(1.0)\n"
            "pathlib.Path(sys.argv[2]).write_text('LEAKED')\n",
            encoding="utf-8",
        )
        src = (
            'do several at once\n  1\n  repeat\n    "w"\n'
            f'    run a command\n      "{sys.executable}"\n      "{child_py}"\n      "{ready}"\n      "{leaked}"\n'
        )
        self.prepare(src)
        proc = subprocess.Popen([self.plan_runner, self.plan], cwd=self.base, env=self.env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline and not ready.exists():
            time.sleep(0.02)
        self.assertTrue(ready.exists())
        proc.send_signal(signal.SIGTERM)
        proc.communicate(timeout=5)
        self.assertEqual(proc.returncode, -signal.SIGTERM)
        time.sleep(1.3)
        self.assertFalse(leaked.exists(), "TERM-ignoring worker descendant survived parent SIGTERM")

    def test_sigquit_kills_do_once_workers(self):
        import signal
        ready = self.base / "quit.ready"
        leaked = self.base / "quit.leaked"
        child_py = self.base / "quit_child.py"
        child_py.write_text(
            "import pathlib, sys, time\n"
            "pathlib.Path(sys.argv[1]).write_text('ready')\n"
            "time.sleep(1.0)\n"
            "pathlib.Path(sys.argv[2]).write_text('LEAKED')\n",
            encoding="utf-8",
        )
        src = (
            'do several at once\n  1\n  repeat\n    "w"\n'
            f'    run a command\n      "{sys.executable}"\n      "{child_py}"\n      "{ready}"\n      "{leaked}"\n'
        )
        self.prepare(src)
        proc = subprocess.Popen([self.plan_runner, self.plan], cwd=self.base, env=self.env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline and not ready.exists():
            time.sleep(0.02)
        self.assertTrue(ready.exists())
        proc.send_signal(signal.SIGQUIT)
        proc.communicate(timeout=5)
        self.assertEqual(proc.returncode, -signal.SIGQUIT)
        time.sleep(1.2)
        self.assertFalse(leaked.exists(), "worker survived parent SIGQUIT")

    def test_worker_stop_running_command_spec_41(self):
        import pathlib
        pf = self.base / "started_41.pid"
        helper = self.base / "sleep_41.py"
        helper.write_text(
            "import os, pathlib, sys, time\n"
            "pathlib.Path(sys.argv[1]).write_text(str(os.getpid()))\n"
            "time.sleep(30)\n",
            encoding="utf-8",
        )
        src = (
            f'start a command and leave it running\n  "{sys.executable}"\n  "{helper}"\n  "{pf}"\n'
            f'run a command\n  "{sys.executable}"\n  "-c"\n'
            f'  "import os, time; d=time.monotonic()+5; [time.sleep(0.01) for _ in iter(lambda: time.monotonic()<d and not os.path.exists({str(pf)!r}), False)]"\n'
            'do several at once\n  1\n  repeat\n    "w"\n'
            '    stop a running command\n'
            'hand back a result\n  "ok"\n'
        )
        self.expect(src, b"ok\n")
        pid = int(pf.read_text(encoding="utf-8").strip())
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            sp = pathlib.Path(f"/proc/{pid}/stat")
            if not sp.exists():
                break
            try:
                st = sp.read_text(encoding="utf-8").split(")", 1)[1].lstrip().split()[0]
            except (FileNotFoundError, ProcessLookupError):
                break
            if st == "Z":
                break
            time.sleep(0.02)
        sp = pathlib.Path(f"/proc/{pid}/stat")
        try:
            alive = sp.exists() and sp.read_text(encoding="utf-8").split(")", 1)[1].lstrip().split()[0] != "Z"
        except (FileNotFoundError, ProcessLookupError):
            alive = False
        self.assertFalse(alive, "worker stop a running command did not stop parent started command")

    def test_compile_run_does_not_spawn_after_cancel(self):
        import importlib.util, signal
        spec = importlib.util.spec_from_file_location("compile_mod_r8", ROOT / "compiler/compile.py")
        cmod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cmod)
        spawned = self.base / "should_not_spawn"
        fake = self.base / "fake_cc"
        fake.write_text(f"#!/usr/bin/env python3\nimport pathlib\npathlib.Path({str(spawned)!r}).write_text('BAD')\n", encoding="utf-8")
        fake.chmod(0o755)
        cmod.clear_cancel()
        cmod._CANCEL_SIGNAL[0] = signal.SIGTERM
        try:
            r = cmod.run([str(fake)])
        finally:
            cmod.clear_cancel()
        self.assertEqual(r.returncode, 143)
        self.assertFalse(spawned.exists(), "compile.py:run() spawned child after cancellation")

    def test_build_cancel_drops_stale_binary(self):
        import signal
        bin_dir = self.base / "stale_bin"
        bin_dir.mkdir()
        marker = self.base / "stale_compiling"
        fake_clang = bin_dir / "clang"
        fake_clang.write_text(
            f"#!/usr/bin/env python3\nimport pathlib, sys, time\n"
            f"if '--version' in sys.argv:\n    print('clang version 19'); sys.exit(0)\n"
            f"if '-dumpmachine' in sys.argv:\n    print('x86_64-pc-linux-gnu'); sys.exit(0)\n"
            f"pathlib.Path({str(marker)!r}).write_text('go')\n"
            f"time.sleep(30)\n",
            encoding="utf-8",
        )
        fake_clang.chmod(0o755)
        prog = self.base / "stale_job.perform"
        prog.write_text('hand back a result\n  "ok"\n', encoding="utf-8")
        stale = self.base / "stale_job"
        stale.write_bytes(b"\x7fELFstale")
        env = {**self.env, "PATH": f"{bin_dir}:{self.env['PATH']}"}
        proc = subprocess.Popen([str(ROOT / "perform"), "build", str(prog)], cwd=self.base, env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline and not marker.exists():
            time.sleep(0.02)
        self.assertTrue(marker.exists())
        proc.send_signal(signal.SIGTERM)
        proc.communicate(timeout=5)
        self.assertEqual(proc.returncode, 143)
        self.assertFalse(stale.exists(), "stale binary survived interrupted perform build")

    def test_resize_image_flow_committed_on_stdout_failure(self):
        src_img = self.base / "in.png"
        dst_img = self.base / "out.png"
        src_img.write_bytes(b"PNG_IN")
        self.helper(
            "magick",
            "import shutil, sys\n"
            "shutil.copyfile(sys.argv[1], sys.argv[-1])\n",
        )
        src = f'resize an image\n  "{src_img}"\n  "{dst_img}"\n  10\n  10\n'
        self.prepare(src)
        with open("/dev/full", "wb") as full:
            p = subprocess.run([self.plan_runner, self.plan], cwd=self.base, env=self.env,
                               stdout=full, stderr=subprocess.PIPE, timeout=10)
        self.assertEqual(p.returncode, 0, f"resize /dev/full rc={p.returncode} err={p.stderr}")
        self.assertEqual(dst_img.read_bytes(), b"PNG_IN")
        dst_img.unlink()
        rfd, wfd = os.pipe()
        os.close(rfd)
        try:
            p2 = subprocess.run([self.plan_runner, self.plan], cwd=self.base, env=self.env,
                                stdout=wfd, stderr=subprocess.PIPE, timeout=10)
        finally:
            os.close(wfd)
        self.assertEqual(p2.returncode, 0, f"resize closed-pipe rc={p2.returncode} err={p2.stderr}")
        self.assertEqual(dst_img.read_bytes(), b"PNG_IN")

    def test_morning_check_unknown_host_does_not_route_to_gateway(self):
        mc_src = (ROOT / "examples/programs/morning-check.perform").read_text(encoding="utf-8")
        apt_dir = self.base / "apt_unk"
        apt_dir.mkdir()
        (apt_dir / "a_InRelease").write_text("ok\n", encoding="utf-8")
        (self.base / "discovery").mkdir(exist_ok=True)
        (self.base / "scripts").mkdir(exist_ok=True)
        dsh = self.base / "scripts/check-nas-disks.sh"
        dsh.write_text("#!/bin/sh\necho ok\n", encoding="utf-8"); dsh.chmod(0o755)
        calls = self.base / "ssh_unk.calls"
        self.helper(
            "ssh",
            f"import pathlib, sys, datetime\n"
            f"with pathlib.Path({str(calls)!r}).open('a') as f: f.write(sys.argv[3] + '\\n')\n"
            f"if sys.argv[3] in ('talisman-spare', 'angelwatch'):\n"
            f"    print(datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%d %H:%M:%S'))\n"
            f"else:\n"
            f"    print('Hit:1 http://repo'); print('HOUSECHECK_UPDATE_EXIT=0')\n",
        )
        self.helper("apt-get", "print('0 upgraded')\n")
        self.helper("notify-send", "import sys; sys.exit(0)\n")
        self.env.setdefault("DISPLAY", ":0")
        self.env.setdefault("XDG_RUNTIME_DIR", str(self.base))
        self.env.setdefault("DBUS_SESSION_BUS_ADDRESS", "unix:path=/nonexistent")
        patched = mc_src.replace('"/var/lib/apt/lists"', f'"{apt_dir}"').replace('"gateway sudo -n"', '"mysteryhost sudo -n"', 1)
        self.expect(patched, b"2\n")
        st = (self.base / "discovery/morning-check.state").read_text(encoding="utf-8")
        self.assertIn("unknown host spec", st)
        self.assertNotIn("gateway", calls.read_text(encoding="utf-8"))



    @staticmethod
    def _pid_alive_not_zombie(pid):
        try:
            stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
            state = stat[stat.rfind(")") + 2:stat.rfind(")") + 3]
            return state != "Z"
        except (FileNotFoundError, ProcessLookupError, OSError):
            return False

    def test_member_readonly_transport_exit_125_retries(self):
        # Read-only leaf step (read JSON) followed by note_pipe EIO MUST exit 125
        # and allow retry a step 2 to make 2 attempts.
        (self.base / "ro.json").write_text('{"k":"v"}\n', encoding="utf-8")
        tries = self.base / "ro.tries"
        hit = self.base / "ro.hit"
        exit_file = self.base / "ro.exit"
        fault = self.base / "fault_ro.c"
        runner = self.base / "runner_ro125"
        # Fail first write to stdout pipe after read JSON (read-only step exits 125 and retries).
        fault.write_text(f"""
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
ssize_t __real_write(int fd, const void *buf, size_t count);
void __real__exit(int status);
void __wrap__exit(int status) {{
    if (access("{hit}", F_OK) == 0 && access("{exit_file}", F_OK) != 0) {{
        char buf[32];
        int n = snprintf(buf, sizeof buf, "%d", status);
        int h = open("{exit_file}", O_WRONLY | O_CREAT | O_TRUNC, 0600);
        if (h >= 0) {{ (void)__real_write(h, buf, (size_t)n); close(h); }}
    }}
    __real__exit(status);
}}
ssize_t __wrap_write(int fd, const void *buf, size_t count) {{
    if (fd == 1 && access("{hit}", F_OK) != 0 && count >= 5
        && memmem(buf, count, "RO_OK", 5) != NULL) {{
        int h = open("{hit}", O_WRONLY | O_CREAT | O_TRUNC, 0600);
        if (h >= 0) {{ (void)__real_write(h, "1", 1); close(h); }}
        errno = EIO;
        return -1;
    }}
    return __real_write(fd, buf, count);
}}
""", encoding="utf-8")
        subprocess.run(["clang", "-w", "-D_GNU_SOURCE", Path(self._tmp_dir.name) / "plan_runner.c",
                        ROOT / "compiler/companion.c", fault, "-Wl,--wrap=write", "-Wl,--wrap=_exit", "-o", runner],
                       check=True)
        self.helper("ro-bump", f"""import pathlib
p = pathlib.Path({str(tries)!r})
n = int(p.read_text()) if p.exists() else 0
p.write_text(str(n + 1))
print("RO_OK")
""")
        src = (
            "retry a step\n  2\n"
            "  do several at once\n    1\n    repeat\n      \"RO_OK\"\n"
            "      read JSON\n        \"ro.json\"\n"
            "      run a command\n        \"ro-bump\"\n"
            "      replace text\n        from this item\n        \"RO_OK\"\n        ---\n        \"RO_OK\"\n"
        )
        self.prepare(src)
        p = subprocess.run([runner, self.plan], cwd=self.base, env=self.env, capture_output=True, timeout=15)
        self.assertEqual(p.returncode, 0, f"read-only member should retry after 125: rc={p.returncode} err={p.stderr!r}")
        self.assertEqual(exit_file.read_text(encoding="utf-8"), "125")
        self.assertEqual(tries.read_text(encoding="utf-8"), "2")

    def test_member_committed_exit_0_prevents_replay_on_parent_read_eio(self):
        # Worker commits append and exits cleanly (AT_ONCE_COMMITTED_OK=4);
        # wait until worker has exited with CLD_EXITED 4 before injecting parent read() EIO.
        log_path = self.base / "commit_once.log"
        hit = self.base / "pread.hit"
        wstat = self.base / "pread.wstat"
        fault = self.base / "fault_pread.c"
        fault.write_text(f"""
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>
static pid_t parent_pid;
static pid_t worker_pid;
static int target_rd = -1;
static int pipe_calls;
int __real_pipe(int pfd[2]);
int __wrap_pipe(int pfd[2]) {{
    int rc = __real_pipe(pfd);
    if (rc == 0 && worker_pid == 0) {{
        pipe_calls++;
        if (pipe_calls == 2) target_rd = pfd[0];
    }}
    return rc;
}}
pid_t __real_fork(void);
pid_t __wrap_fork(void) {{
    if (parent_pid == 0) parent_pid = getpid();
    pid_t p = __real_fork();
    if (p > 0 && worker_pid == 0 && getpid() == parent_pid) worker_pid = p;
    return p;
}}
ssize_t __real_read(int fd, void *buf, size_t count);
ssize_t __wrap_read(int fd, void *buf, size_t count) {{
    if (parent_pid != 0 && getpid() == parent_pid && worker_pid > 0 && target_rd >= 0 && fd == target_rd
        && access("{log_path}", F_OK) == 0 && access("{hit}", F_OK) != 0) {{
        siginfo_t si = {{0}};
        int i;
        for (i = 0; i < 200; i++) {{
            if (waitid(P_PID, worker_pid, &si, WEXITED | WNOHANG | WNOWAIT) == 0 && si.si_pid == worker_pid)
                break;
            struct timespec ts = {{0, 10000000}};
            nanosleep(&ts, NULL);
        }}
        if (si.si_pid == worker_pid) {{
            char b[64];
            int n = snprintf(b, sizeof b, "%d %d", si.si_code, si.si_status);
            int sf = open("{wstat}", O_WRONLY | O_CREAT | O_TRUNC, 0600);
            if (sf >= 0) {{ (void)write(sf, b, (size_t)n); close(sf); }}
            int h = open("{hit}", O_WRONLY | O_CREAT | O_TRUNC, 0600);
            if (h >= 0) close(h);
            errno = EIO;
            return -1;
        }}
    }}
    return __real_read(fd, buf, count);
}}
""", encoding="utf-8")
        runner = self.base / "runner_pread"
        subprocess.run(["clang", "-w", "-D_GNU_SOURCE", Path(self._tmp_dir.name) / "plan_runner.c",
                        ROOT / "compiler/companion.c", fault, "-Wl,--wrap=read", "-Wl,--wrap=fork", "-Wl,--wrap=pipe", "-o", runner],
                       check=True)
        src = (
            "retry a step\n  2\n"
            "  do several at once\n    1\n    repeat\n      \"work\"\n"
            f'      append\n        "{log_path}"\n        this item\n'
            '      hand back a result\n        "done"\n'
        )
        self.prepare(src)
        p = subprocess.run([runner, self.plan], cwd=self.base, env=self.env, capture_output=True, timeout=15)
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertTrue(hit.exists(), "parent read EIO fault did not trigger after worker exit")
        self.assertEqual(wstat.read_text(encoding="utf-8"), f"{os.CLD_EXITED} 4")
        self.assertEqual(log_path.read_text(encoding="utf-8").splitlines(), ["work"])

    def test_member_fatal_oom_after_commit_exits_126(self):
        # Real end-to-end member OOM via wrapped malloc AFTER j1_publish_temp commit!
        # No hardcoded member_committed=1; verifies exit 126, file written once, no retry.
        out_path = self.base / "oom_committed.txt"
        hit = self.base / "oom.hit"
        exit_file = self.base / "oom.exit"
        fault = self.base / "fault_oom.c"
        fault.write_text(f"""
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
void *__real_malloc(size_t n);
void __real__exit(int status);
void __wrap__exit(int status) {{
    if (access("{hit}", F_OK) == 0 && access("{exit_file}", F_OK) != 0) {{
        char buf[32];
        int n = snprintf(buf, sizeof buf, "%d", status);
        int h = open("{exit_file}", O_WRONLY | O_CREAT | O_TRUNC, 0600);
        if (h >= 0) {{ (void)write(h, buf, (size_t)n); close(h); }}
    }}
    __real__exit(status);
}}
void *__wrap_malloc(size_t n) {{
    if (n == 4321 && access("{out_path}", F_OK) == 0 && access("{hit}", F_OK) != 0) {{
        int h = open("{hit}", O_WRONLY | O_CREAT | O_TRUNC, 0600);
        if (h >= 0) close(h);
        return NULL;
    }}
    return __real_malloc(n);
}}
""", encoding="utf-8")
        runner = self.base / "runner_oom"
        subprocess.run(["clang", "-w", "-D_GNU_SOURCE", Path(self._tmp_dir.name) / "plan_runner.c",
                        ROOT / "compiler/companion.c", fault, "-Wl,--wrap=malloc", "-Wl,--wrap=_exit", "-o", runner],
                       check=True)
        # Allocate exactly 4321 bytes right after append commits!
        payload = "x" * 4319
        src = (
            "retry a step\n  2\n"
            "  do several at once\n    1\n    repeat\n      \"work\"\n"
            f'      append\n        "{out_path}"\n        this item\n'
            f'      hand back a result\n        "{payload}"\n'
        )
        self.prepare(src)
        p = subprocess.run([runner, self.plan], cwd=self.base, env=self.env, capture_output=True, timeout=15)
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertEqual(out_path.read_text(encoding="utf-8").splitlines(), ["work"])
        self.assertTrue(hit.exists(), "malloc(4321) OOM fault did not trigger after commit")
        self.assertEqual(exit_file.read_text(encoding="utf-8"), "126")

    def test_once_transport_parallel_kill_timing(self):
        # End-to-end do several at once: 3 TERM-ignoring members + 1 failing member.
        # Measure elapsed time from the moment the failing member exits (marker timestamp).
        ready_dir = self.base / "par_ready"
        ready_dir.mkdir(exist_ok=True)
        pids_dir = self.base / "par_pids"
        pids_dir.mkdir(exist_ok=True)
        fail_ts = self.base / "par_fail.ts"
        sleeper = self.base / "par_sleep.py"
        sleeper.write_text(
            "import os, pathlib, signal, sys, time\n"
            "idx = sys.argv[1]\n"
            "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
            f"pathlib.Path({str(pids_dir)!r}, idx).write_text(str(os.getpid()))\n"
            f"pathlib.Path({str(ready_dir)!r}, idx).write_text('ok')\n"
            "if idx == 'fail_wait':\n"
            f"    rdir = pathlib.Path({str(ready_dir)!r})\n"
            "    dl = time.monotonic() + 5.0\n"
            "    while len(list(rdir.iterdir())) < 4 and time.monotonic() < dl:\n"
            "        time.sleep(0.02)\n"
            f"    pathlib.Path({str(fail_ts)!r}).write_text(str(time.monotonic()))\n"
            "    sys.exit(0)\n"
            "time.sleep(30)\n",
            encoding="utf-8",
        )
        # Verify real batch kill finishes near single 600ms top-level grace (< 1.4s vs 3*600ms=1.8s sequential)
        self.helper("par-run", f"import subprocess, sys\nsubprocess.run([{sys.executable!r}, {str(sleeper)!r}, sys.argv[1]], check=True)\n")
        # Trigger transport failure via note_pipe write fault on 'fail' member
        par_hit = self.base / "par_fault.hit"
        fault = self.base / "fault_par.c"
        fault.write_text(f"""
#include <errno.h>
#include <fcntl.h>
#include <string.h>
#include <unistd.h>
ssize_t __real_write(int fd, const void *buf, size_t count);
ssize_t __wrap_write(int fd, const void *buf, size_t count) {{
    if (fd == 2 && count >= 8 && memmem(buf, count, "PAR_FAIL", 8) != NULL) {{
        int h = open("{par_hit}", O_WRONLY | O_CREAT | O_TRUNC, 0600);
        if (h >= 0) close(h);
        errno = EIO;
        return -1;
    }}
    return __real_write(fd, buf, count);
}}
""", encoding="utf-8")
        runner = self.base / "runner_par"
        subprocess.run(["clang", "-w", "-D_GNU_SOURCE", Path(self._tmp_dir.name) / "plan_runner.c",
                        ROOT / "compiler/companion.c", fault, "-Wl,--wrap=write", "-o", runner],
                       check=True)
        src = (
            "do several at once\n  4\n  repeat\n"
            '    "s1"\n    "s2"\n    "s3"\n    "fail"\n'
            '    choose\n'
            '      compare\n        this item\n        "fail"\n        equal\n'
            '      ---\n'
            '      run a command\n        "par-run"\n        "fail_wait"\n'
            '      fail with a short message\n        "PAR_FAIL"\n'
            '      ---\n'
            '      run a command\n        "par-run"\n        this item\n'
        )
        self.prepare(src)
        p = subprocess.run([runner, self.plan], cwd=self.base, env=self.env, capture_output=True, timeout=15)
        done_t = time.monotonic()
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertTrue(par_hit.exists(), "PAR_FAIL write EIO fault did not fire")
        self.assertTrue(fail_ts.exists(), "failing sibling never ran")
        self.assertEqual(sorted(p.name for p in ready_dir.iterdir()), ["fail_wait", "s1", "s2", "s3"])
        self.assertEqual(sorted(p.name for p in pids_dir.iterdir()), ["fail_wait", "s1", "s2", "s3"])
        elapsed = done_t - float(fail_ts.read_text(encoding="utf-8"))
        # Leaf grace is 600ms: parallel kill finishes ~0.6s (< 1.5s vs 3*0.6s=1.8s sequential)
        self.assertLess(elapsed, 1.5, f"once_transport batch kill took {elapsed:.3f}s")
        for f in pids_dir.iterdir():
            cpid = int(f.read_text(encoding="utf-8"))
            self.assertFalse(self._pid_alive_not_zombie(cpid), f"sibling {cpid} still alive")
        # Direct C batch-kill harness with 3 TERM-ignoring LEADERS proving shared grace window (0.45s <= t < 1.2s)
        batch_c = self.base / "batch_leaders.c"
        bh = self.base / "batch_leaders_bin"
        harness_src = (ROOT / "compiler/runtime/processes.inc").read_text(encoding="utf-8")
        batch_c.write_text(f'''
#define _GNU_SOURCE
#include <errno.h>
#include <signal.h>
#include <stdint.h>
#include <string.h>
#include <sys/select.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>
static volatile sig_atomic_t member_committed;
struct tracked_pid_list {{ pid_t *items; size_t len; size_t cap; }};
static void pid_list_block_sigs(sigset_t *o) {{ (void)o; }}
static void pid_list_restore_sigs(const sigset_t *o) {{ (void)o; }}
static void pid_list_remove_locked(struct tracked_pid_list *l, pid_t p) {{ (void)l; (void)p; }}
static struct tracked_pid_list worker_list;
''' + harness_src[harness_src.index("static void signal_worker_target"):harness_src.index("static void reap_stopped_command_unlocked")] + '''
static double mono(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec + ts.tv_nsec * 1e-9;
}
int main(void) {
    pid_t pids[3];
    int alive[3] = {1, 1, 1};
    int statuses[3] = {0};
    pid_t waited[3] = {0};
    int rpipes[3][2];
    for (int i = 0; i < 3; i++) {
        if (pipe(rpipes[i]) != 0) return 2;
        pid_t p = fork();
        if (p < 0) return 2;
        if (p == 0) {
            char b = 'R';
            close(rpipes[i][0]);
            if (setpgid(0, 0) != 0) _exit(2);
            if (signal(SIGTERM, SIG_IGN) == SIG_ERR) _exit(2);
            if (write(rpipes[i][1], &b, 1) != 1) _exit(2);
            close(rpipes[i][1]);
            sleep(30);
            _exit(0);
        }
        close(rpipes[i][1]);
        setpgid(p, p);
        pids[i] = p;
    }
    for (int i = 0; i < 3; i++) {
        char b = 0;
        if (read(rpipes[i][0], &b, 1) != 1 || b != 'R') return 2;
        close(rpipes[i][0]);
    }
    double t0 = mono();
    kill_and_reap_worker_batch(pids, alive, 3, statuses, waited, 600);
    double dt = mono() - t0;
    printf("%.3f\\n", dt);
    for (int i = 0; i < 3; i++) {
        if (waited[i] != pids[i] || !WIFSIGNALED(statuses[i]) || WTERMSIG(statuses[i]) != SIGKILL)
            return 1;
    }
    return (dt >= 0.45 && dt < 1.2) ? 0 : 1;
}
''', encoding="utf-8")
        subprocess.run(["clang", "-w", "-D_GNU_SOURCE", batch_c, "-o", bh], check=True)
        bp = subprocess.run([bh], capture_output=True, text=True, timeout=10)
        self.assertEqual(bp.returncode, 0, f"batch leader grace failed: stdout={bp.stdout!r} stderr={bp.stderr!r}")

    def test_build_dir_collision_and_247_stem_and_sigquit(self):
        import signal
        # 1. Directory matching binary name produces clean rc=1, NO traceback
        (self.base / "job").mkdir()
        job = self.base / "job.perform"
        job.write_text('hand back a result\n  "ok"\n', encoding="utf-8")
        p = subprocess.run([str(ROOT / "perform"), "build", str(job)], cwd=self.base, capture_output=True, text=True, timeout=30)
        self.assertEqual(p.returncode, 1)
        self.assertNotIn("Traceback", p.stderr)
        # 2. Valid 247-byte stem (255-byte listing name) builds cleanly
        stem = "a" * 247
        long_p = self.base / f"{stem}.perform"
        long_p.write_text('hand back a result\n  "ok"\n', encoding="utf-8")
        p2 = subprocess.run([str(ROOT / "perform"), "build", str(long_p)], cwd=self.base, capture_output=True, text=True, timeout=30)
        self.assertEqual(p2.returncode, 0, p2.stderr)
        self.assertTrue((self.base / stem).exists())
        # 3. SIGQUIT on perform build cancels cleanly and drops stale binary
        stale = self.base / "sq_job"
        stale.write_bytes(b"\x7fELFstale")
        sq_p = self.base / "sq_job.perform"
        sq_p.write_text('hand back a result\n  "ok"\n', encoding="utf-8")
        fake_bin = self.base / "sq_bin"
        fake_bin.mkdir()
        ready = self.base / "sq.ready"
        c_mock = fake_bin / "clang"
        c_mock.write_text(
            f"#!{sys.executable}\nimport pathlib, sys, time\n"
            "if '-dumpmachine' in sys.argv: print('x86_64-pc-linux-gnu'); sys.exit(0)\n"
            f"pathlib.Path({str(ready)!r}).write_text('ok')\ntime.sleep(30)\n",
            encoding="utf-8",
        )
        c_mock.chmod(0o755)
        env = {**os.environ, "PATH": f"{fake_bin}:{os.environ.get('PATH', '')}"}
        bp = subprocess.Popen([str(ROOT / "perform"), "build", str(sq_p)], cwd=self.base, env=env,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        dl = time.monotonic() + 5.0
        while not ready.exists() and time.monotonic() < dl:
            time.sleep(0.02)
        self.assertTrue(ready.exists())
        bp.send_signal(signal.SIGQUIT)
        bp.communicate(timeout=5)
        self.assertEqual(bp.returncode, 128 + signal.SIGQUIT)
        self.assertFalse(stale.exists(), "stale binary survived SIGQUIT")

    def test_nested_worker_cleanup_when_sigterm_ignored(self):
        import signal
        # Parent starts with SIGTERM ignored; send SIGINT -> worker must still install SIGTERM
        # handler unconditionally so inner worker is cleaned up cleanly.
        inner_done = self.base / "ign_inner_done"
        inner_ready = self.base / "ign_inner_ready"
        self.helper("ign-child", f"""import pathlib, time
pathlib.Path({str(inner_ready)!r}).write_text("ok")
time.sleep(1.5)
pathlib.Path({str(inner_done)!r}).write_text("LEAKED")
""")
        src = (
            "do several at once\n  1\n  repeat\n    \"o\"\n"
            "    do several at once\n      1\n      repeat\n        \"i\"\n"
            '        run a command\n          "ign-child"\n'
        )
        self.prepare(src)
        runner = Path(self._tmp_dir.name) / "plan_runner"
        def _ign_term():
            signal.signal(signal.SIGTERM, signal.SIG_IGN)
        proc = subprocess.Popen([str(runner), self.plan], cwd=self.base, env=self.env, preexec_fn=_ign_term,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        dl = time.monotonic() + 5.0
        while not inner_ready.exists() and time.monotonic() < dl:
            time.sleep(0.02)
        self.assertTrue(inner_ready.exists())
        proc.send_signal(signal.SIGINT)
        proc.communicate(timeout=5)
        time.sleep(1.8)
        self.assertFalse(inner_done.exists(), "inner worker leaked when parent started with SIGTERM=SIG_IGN")


    def test_compile_show_on_clang_failure_and_usage_exit_2(self):
        import importlib.util, io
        from unittest.mock import patch
        spec = importlib.util.spec_from_file_location("compile_r10", ROOT / "compiler/compile.py")
        cmod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cmod)
        # §L: missing operands exits 2
        r = subprocess.run([sys.executable, str(ROOT / "compiler/compile.py")], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2, r.stderr)
        # linux_triple() and write_binary() both emit clang diagnostics on stderr without NameError
        fail_res = subprocess.CompletedProcess(["clang"], 1, "out-diag\n", "err-diag\n")
        buf = io.StringIO()
        with patch.object(cmod, "run", return_value=fail_res), patch.object(sys, "stderr", buf):
            self.assertIsNone(cmod.linux_triple())
        self.assertIn("err-diag", buf.getvalue())
        self.assertNotIn("NameError", buf.getvalue())
        buf2 = io.StringIO()
        with patch.object(cmod, "linux_triple", return_value="x86_64-pc-linux-gnu"), \
             patch.object(cmod, "program_ir", return_value="; ir\n"), \
             patch.object(cmod, "run", return_value=fail_res), \
             patch.object(sys, "stderr", buf2):
            rc = cmod.write_binary(str(self.base / "x.perform"), self.base / "x", [], b"")
        self.assertEqual(rc, 1)
        self.assertIn("err-diag", buf2.getvalue())
        self.assertNotIn("NameError", buf2.getvalue())

    def test_compile_concurrent_stale_binary_id_protection(self):
        import importlib.util, signal
        from unittest.mock import patch
        spec = importlib.util.spec_from_file_location("compile_r11_stale", ROOT / "compiler/compile.py")
        cmod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cmod)
        listing = self.base / "race.perform"
        binary = self.base / "race"
        old_cwd = Path.cwd()
        os.chdir(self.base)
        try:
            # Case 1: prior ELF existed -> concurrent winner survives losing build drop
            binary.write_bytes(b"\x7fELFold")
            old_id = cmod._stale_binary_id(str(listing))
            self.assertIsNot(old_id, cmod._ABSENT)
            new_tmp = self.base / "race.new"
            new_tmp.write_bytes(b"\x7fELFnew-winner")
            os.replace(new_tmp, binary)
            cmod.drop_stale_binary(str(listing), expected_id=old_id)
            self.assertTrue(binary.exists(), "concurrent failed build deleted winner binary (prior ELF)")
            self.assertEqual(binary.read_bytes(), b"\x7fELFnew-winner")
            # Case 2: NO prior ELF (clean dir) -> _ABSENT MUST NOT delete concurrent winner!
            binary.unlink()
            absent_id = cmod._stale_binary_id(str(listing))
            self.assertIs(absent_id, cmod._ABSENT)
            new_tmp.write_bytes(b"\x7fELFclean-winner")
            os.replace(new_tmp, binary)
            cmod.drop_stale_binary(str(listing), expected_id=absent_id)
            self.assertTrue(binary.exists(), "concurrent failed build deleted winner binary (clean dir)")
            self.assertEqual(binary.read_bytes(), b"\x7fELFclean-winner")
            # Case 3: symlink must never be followed or deleted
            target = self.base / "real_target"
            target.write_bytes(b"\x7fELFkeep")
            binary.unlink()
            binary.symlink_to(target)
            self.assertIs(cmod._stale_binary_id(str(listing)), cmod._ABSENT)
            cmod.drop_stale_binary(str(listing))
            self.assertTrue(target.exists())
            binary.unlink()
            # Case 4: signal delivered right after os.replace commits preserves rc=0 & published binary (both prior & absent!)
            pub_bin = self.base / "pub"
            for had_prior in (False, True):
                if pub_bin.exists():
                    pub_bin.unlink()
                old_ino = None
                if had_prior:
                    pub_bin.write_bytes(b"\x7fELFold2")
                    old_ino = pub_bin.stat().st_ino
                p_list = self.base / "pub.perform"
                p_list.write_text('hand back a result\n  "ok"\n', encoding="utf-8")
                orig_replace = cmod.os.replace
                def sig_after_replace(src, dst, **kwargs):
                    orig_replace(src, dst, **kwargs)
                    os.kill(os.getpid(), signal.SIGTERM)
                orig_sig = signal.getsignal(signal.SIGTERM)
                with patch.object(cmod.os, "replace", side_effect=sig_after_replace):
                    rc = cmod.main([str(ROOT / "compiler/compile.py"), str(p_list)])
                self.assertEqual(signal.getsignal(signal.SIGTERM), orig_sig)
                self.assertEqual(rc, 0, f"post-replace SIGTERM should preserve rc=0 (had_prior={had_prior})")
                self.assertTrue(pub_bin.exists())
                if old_ino is not None:
                    self.assertNotEqual(pub_bin.stat().st_ino, old_ino, "pub binary was not replaced")
                rp = subprocess.run([str(pub_bin)], capture_output=True, timeout=5)
                self.assertEqual((rp.returncode, rp.stdout), (0, b"ok\n"))
                pub_bin.unlink()
        finally:
            os.chdir(old_cwd)

    def test_compile_run_cancel_exits_promptly_and_clears_state(self):
        import importlib.machinery, importlib.util, signal, threading
        from unittest.mock import patch
        spec = importlib.util.spec_from_file_location("compile_r11_cancel", ROOT / "compiler/compile.py")
        cmod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cmod)
        # 1. REAL running TERM-ignoring child cancelled mid-run -> SIGKILL escalation, PGID gone, state cleared
        ready = self.base / "cancel_child.ready"
        pid_f = self.base / "cancel_child.pid"
        cmod.clear_cancel()
        def trigger():
            dl = time.monotonic() + 5.0
            while not ready.exists() and time.monotonic() < dl:
                time.sleep(0.01)
            cmod.signal_active_proc(signal.SIGTERM)
        t = threading.Thread(target=trigger, daemon=True)
        t.start()
        t0 = time.monotonic()
        res = cmod.run([
            sys.executable, "-c",
            f"import os, pathlib, signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
            f"pathlib.Path({str(pid_f)!r}).write_text(str(os.getpid())); "
            f"pathlib.Path({str(ready)!r}).write_text('ok'); time.sleep(30)",
        ], cancel_grace_s=0.25)
        dt = time.monotonic() - t0
        t.join(timeout=2)
        try:
            self.assertTrue(ready.exists(), "child never started")
            self.assertEqual(res.returncode, 128 + signal.SIGTERM)
            self.assertLess(dt, 1.5, f"cancel took too long: {dt:.3f}s")
            self.assertIsNone(cmod._ACTIVE_PROC[0])
            self.assertIsNone(cmod._ACTIVE_PGID[0])
            cpid = int(pid_f.read_text(encoding="utf-8"))
            self.assertFalse(self._pid_alive_not_zombie(cpid))
        finally:
            cmod.clear_cancel()
        # 2. Live redirected-pipe TERM-ignoring descendant MUST still be killed on cancel (deterministic handshake)!
        gpid_f = self.base / "cancel_grand.pid"
        gready = self.base / "cancel_grand.ready"
        post_sig = self.base / "cancel_grand.post_sig"
        cmod.clear_cancel()
        def trigger2():
            dl = time.monotonic() + 5.0
            while not gready.exists() and time.monotonic() < dl:
                time.sleep(0.01)
            cmod.signal_active_proc(signal.SIGTERM)
            post_sig.write_text("sent", encoding="utf-8")
        t2 = threading.Thread(target=trigger2, daemon=True)
        t2.start()
        try:
            res2 = cmod.run([
                sys.executable, "-c",
                f"import os, pathlib, signal, subprocess, sys, time; "
                f"signal.signal(signal.SIGTERM, signal.SIG_IGN); "
                f"subprocess.Popen([sys.executable, '-c', "
                f"\"import os, pathlib, signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
                f"pathlib.Path({str(gpid_f)!r}).write_text(str(os.getpid())); "
                f"pathlib.Path({str(gready)!r}).write_text('ok'); time.sleep(30)\"], "
                f"stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); "
                f"dl=time.monotonic()+5.0; "
                f"[time.sleep(0.01) for _ in iter(lambda: time.monotonic()<dl and not os.path.exists({str(post_sig)!r}), False)]",
            ], cancel_grace_s=0.2)
            t2.join(timeout=2)
            self.assertTrue(gready.exists(), "grandchild never started")
            self.assertTrue(post_sig.exists(), "cancel signal was not dispatched")
            self.assertEqual(res2.returncode, 128 + signal.SIGTERM)
            gpid = int(gpid_f.read_text(encoding="utf-8"))
            self.assertFalse(self._pid_alive_not_zombie(gpid), "redirected-pipe grandchild survived cancel!")
        finally:
            if gpid_f.exists():
                try:
                    os.kill(int(gpid_f.read_text(encoding="utf-8")), signal.SIGKILL)
                except (OSError, ValueError):
                    pass
            cmod.clear_cancel()
        # 3. End-to-end compile.run() EIO kills child, discards partial capture, emits diagnostic, clears state
        import io
        real_read = cmod.os.read
        eio_hit = [0]
        def eio_after_prefix(fd, n):
            if eio_hit[0] == 1:
                eio_hit[0] = 2
                raise OSError(5, "Input/output error")
            data = real_read(fd, n)
            if eio_hit[0] == 0 and b"PREFIX" in data:
                eio_hit[0] = 1
            return data
        ebuf = io.StringIO()
        eio_pid_f = self.base / "eio_child.pid"
        cmod.clear_cancel()
        with patch.object(cmod.os, "read", side_effect=eio_after_prefix), patch.object(sys, "stderr", ebuf):
            res3 = cmod.run([
                sys.executable, "-c",
                f"import os, pathlib, sys, time; pathlib.Path({str(eio_pid_f)!r}).write_text(str(os.getpid())); sys.stdout.write('PREFIX'); sys.stdout.flush(); time.sleep(30)",
            ])
        self.assertEqual(eio_hit[0], 2, "EIO was never injected during compile.run()")
        self.assertEqual(res3.returncode, 1)
        self.assertEqual(res3.stdout, "")
        self.assertIn("cannot read output from", ebuf.getvalue())
        self.assertIsNone(cmod._ACTIVE_PROC[0])
        self.assertIsNone(cmod._ACTIVE_PGID[0])
        self.assertTrue(eio_pid_f.exists(), "EIO child never wrote PID")
        eio_pid = int(eio_pid_f.read_text(encoding="utf-8"))
        dl_eio = time.monotonic() + 2.0
        while self._pid_alive_not_zombie(eio_pid) and time.monotonic() < dl_eio:
            time.sleep(0.02)
        self.assertFalse(Path(f"/proc/{eio_pid}").exists(), f"EIO child {eio_pid} was not reaped!")
        # 4. perform cmd_run clears _CANCEL_SIGNAL[0] in finally:
        loader = importlib.machinery.SourceFileLoader("perform_cli_r11", str(ROOT / "perform"))
        pspec = importlib.util.spec_from_loader("perform_cli_r11", loader)
        pmod = importlib.util.module_from_spec(pspec)
        pspec.loader.exec_module(pmod)
        ok_p = self.base / "ok_cc.perform"
        ok_p.write_text('hand back a result\n  "ok"\n', encoding="utf-8")
        cmod_p = pmod.load_compile()
        orig_wb = cmod_p.write_binary
        def cancel_wb(*a, **k):
            cmod_p._CANCEL_SIGNAL[0] = signal.SIGTERM
            return 143
        cmod_p.write_binary = cancel_wb
        orig_lc = pmod.load_compile
        pmod.load_compile = lambda: cmod_p
        try:
            rc = pmod.cmd_run([str(ok_p)])
        finally:
            cmod_p.write_binary = orig_wb
            pmod.load_compile = orig_lc
        self.assertEqual(rc, 143)
        self.assertIsNone(cmod_p._CANCEL_SIGNAL[0])

    def test_perform_launch_oserror_clean_diagnostic(self):
        import importlib.machinery, importlib.util, io
        from unittest.mock import patch
        loader = importlib.machinery.SourceFileLoader("perform_cli_eacc", str(ROOT / "perform"))
        pspec = importlib.util.spec_from_loader("perform_cli_eacc", loader)
        pmod = importlib.util.module_from_spec(pspec)
        pspec.loader.exec_module(pmod)
        ok_p = self.base / "eacc.perform"
        ok_p.write_text('hand back a result\n  "ok"\n', encoding="utf-8")
        real_popen = pmod.subprocess.Popen
        def fail_exec(args, *a, **k):
            if args and str(args[0]).endswith("/eacc"):
                raise PermissionError(13, "Permission denied")
            return real_popen(args, *a, **k)
        rfd, wfd = os.pipe()
        old_fd2 = os.dup(2)
        os.dup2(wfd, 2)
        os.close(wfd)
        try:
            with patch.object(pmod.subprocess, "Popen", side_effect=fail_exec):
                rc = pmod.cmd_run([str(ok_p)])
        finally:
            os.dup2(old_fd2, 2)
            os.close(old_fd2)
        captured = os.read(rfd, 4096).decode("utf-8", errors="replace")
        os.close(rfd)
        self.assertEqual(rc, 1)
        self.assertIn("could not run eacc", captured)
        self.assertNotIn("Traceback", captured)

    def test_at_once_committed_member_allows_enclosing_retry(self):
        log_path = self.base / "retry_ok.log"
        src = (
            "retry a step\n  2\n"
            f"  {BLOCK}\n"
            "    do several at once\n      1\n      repeat\n        \"tick\"\n"
            f'        append\n          "{log_path}"\n          this item\n'
            '    fail with a short message\n      "later"\n'
        )
        self.expect(src, stderr=b"later\n", rc=1)
        self.assertEqual(log_path.read_text(encoding="utf-8").splitlines(), ["tick", "tick"])

    def test_top_level_stderr_write_error_does_not_claim_oom(self):
        later = self.base / "step_failed_later.txt"
        src_sf = (
            'name a value\n  items\n  "1"\n'
            'repeat\n  items\n'
            f'  {BLOCK}\n'
            '    fail with a short message\n      "boom"\n'
            f'write a file\n  "{later}"\n  "SURVIVED"\n'
        )
        bin_sf = self.compile_to_exe(src_sf, cwd=self.base)
        with open("/dev/full", "wb") as df:
            p = subprocess.run([str(bin_sf)], stdout=subprocess.PIPE, stderr=df, cwd=self.base, timeout=5)
        self.assertEqual(p.returncode, 1, f"step_failed unexpected rc on /dev/full! rc={p.returncode}")
        self.assertTrue(later.exists(), "step_failed OOM-aborted before writing later.txt!")
        self.assertEqual(later.read_text(encoding="utf-8"), "SURVIVED\n")
        src_ch = (
            'choose\n'
            '  read a file\n    "does-not-exist-r11"\n'
            '  --- on success\n  hand back a result\n    "BAD"\n'
            '  --- on error\n  hand back a result\n    "SURVIVED"\n'
        )
        bin_ch = self.compile_to_exe(src_ch, cwd=self.base)
        with open("/dev/full", "wb") as df:
            p2 = subprocess.run([str(bin_ch)], stdout=subprocess.PIPE, stderr=df, cwd=self.base, timeout=5)
        self.assertEqual(p2.returncode, 0, f"finish_choose_test_reason OOM abort on /dev/full! rc={p2.returncode}")
        self.assertEqual(p2.stdout, b"SURVIVED\n")
        log2 = self.base / "fd2_seen.log"
        hit2 = self.base / "fd2_fault.hit"
        fault = self.base / "fault_fd2.c"
        fault.write_text(f"""
#include <errno.h>
#include <fcntl.h>
#include <unistd.h>
static int failed_once;
ssize_t __real_write(int fd, const void *buf, size_t count);
ssize_t __wrap_write(int fd, const void *buf, size_t count) {{
    if (fd == 2 && !failed_once) {{
        failed_once = 1;
        int hf = open("{hit2}", O_WRONLY | O_CREAT | O_TRUNC, 0600);
        if (hf >= 0) close(hf);
        errno = ENOSPC;
        return -1;
    }}
    if (fd == 2 && failed_once) {{
        int h = open("{log2}", O_WRONLY | O_CREAT | O_APPEND, 0600);
        if (h >= 0) {{ (void)__real_write(h, buf, count); close(h); }}
    }}
    return __real_write(fd, buf, count);
}}
""", encoding="utf-8")
        runner = self.base / "runner_fd2"
        subprocess.run(["clang", "-w", "-D_GNU_SOURCE", Path(self._tmp_dir.name) / "plan_runner.c",
                        ROOT / "compiler/companion.c", fault, "-Wl,--wrap=write", "-o", runner],
                       check=True)
        self.prepare(src_sf)
        later.unlink()
        if log2.exists(): log2.unlink()
        if hit2.exists(): hit2.unlink()
        p3 = subprocess.run([runner, self.plan], cwd=self.base, env=self.env, capture_output=True, timeout=5)
        self.assertTrue(hit2.exists(), "fd2 ENOSPC fault did not fire for step_failed")
        self.assertEqual(p3.returncode, 1)
        self.assertTrue(later.exists(), "step_failed OOM-aborted under --wrap=write!")
        self.assertEqual(later.read_text(encoding="utf-8"), "SURVIVED\n")
        seen_sf = log2.read_text(encoding="utf-8") if log2.exists() else ""
        self.assertNotIn("out of memory", seen_sf)
        # Also verify finish_choose_test_reason under --wrap=write emits NO out of memory
        if log2.exists(): log2.unlink()
        if hit2.exists(): hit2.unlink()
        self.prepare(src_ch)
        p4 = subprocess.run([runner, self.plan], cwd=self.base, env=self.env, capture_output=True, timeout=5)
        self.assertTrue(hit2.exists(), "fd2 ENOSPC fault did not fire for finish_choose_test_reason")
        self.assertEqual(p4.returncode, 0)
        self.assertEqual(p4.stdout, b"SURVIVED\n")
        seen_ch = log2.read_text(encoding="utf-8") if log2.exists() else ""
        self.assertNotIn("out of memory", seen_ch)

    def test_run_fetch_eio_discards_partial_and_does_not_hang(self):
        csrc = self.base / "rf_eio.c"
        csrc.write_text("""
#define _GNU_SOURCE
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include "compiler/companion.c"
static int target_fd = -1;
static int hit = 0;
ssize_t __real_read(int fd, void *buf, size_t count);
ssize_t __wrap_read(int fd, void *buf, size_t count) {
    if (hit == 1 && fd == target_fd) {
        hit = 2;
        errno = EIO;
        return -1;
    }
    ssize_t n = __real_read(fd, buf, count);
    if (hit == 0 && n > 0 && memmem(buf, (size_t)n, "PREFIX", 6) != NULL) {
        target_fd = fd;
        hit = 1;
    }
    return n;
}
int main(void) {
    /* Child emits PREFIX then blasts >256KB continuously: if run_fetch didn't close
       out_pipe[0] before waitpid, the pipe buffer fills and waitpid hangs forever. */
    char *argv[] = {"sh", "-c", "printf PREFIX; exec yes XXXXXXXXXXXXXXXX", NULL};
    struct captured out, err;
    captured_init(&out);
    captured_init(&err);
    int code = 0;
    int rc = run_fetch(argv, -1, &out, &err, &code, 0, NULL);
    int ok = (rc == 0 && code == 1 && out.failed == 1 && out.length == 0 && err.failed == 1 && err.length == 0 && hit == 2);
    printf("rc=%d hit=%d code=%d out_failed=%d out_len=%zu err_failed=%d err_len=%zu\\n",
           rc, hit, code, out.failed, out.length, err.failed, err.length);
    free(out.data);
    free(err.data);
    return ok ? 0 : 1;
}
""", encoding="utf-8")
        binp = self.base / "rf_eio_bin"
        subprocess.run(["clang", "-w", "-D_GNU_SOURCE", "-I", str(ROOT), csrc, "-Wl,--wrap=read", "-o", binp], check=True)
        p = subprocess.run([binp], capture_output=True, text=True, timeout=5)
        self.assertEqual(p.returncode, 0, f"run_fetch EIO failed: out={p.stdout!r} err={p.stderr!r}")


    def test_compile_fifo_exec_only_elf_and_dest_lock(self):
        import fcntl, importlib.machinery, importlib.util, io, signal
        from unittest.mock import patch
        spec = importlib.util.spec_from_file_location("compile_r12_lock", ROOT / "compiler/compile.py")
        cmod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cmod)
        old_cwd = Path.cwd()
        os.chdir(self.base)
        try:
            # 1. Writer-less FIFO at output path must NOT hang initial inspection or drop_stale_binary
            ff_list = self.base / "ff.perform"
            ff_list.write_text('hand back a result\n  "ok"\n', encoding="utf-8")
            ff = self.base / "ff"
            os.mkfifo(ff)
            sid = cmod._stale_binary_id(str(ff_list))
            self.assertIs(sid, cmod._ABSENT)
            self.assertTrue(cmod.drop_stale_binary(str(ff_list), expected_id=None))
            self.assertTrue(ff.exists())
            ff.unlink()
            # 2. Unreadable execute-only (0111) stale ELF must NOT silently become _ABSENT (for non-root)
            if os.geteuid() != 0:
                eo_list = self.base / "eo.perform"
                eo_list.write_text('hand back a result\n  "ok"\n', encoding="utf-8")
                eo = self.base / "eo"
                eo.write_bytes(b"\x7fELFtest")
                eo.chmod(0o111)
                ebuf = io.StringIO()
                with patch.object(sys, "stderr", ebuf):
                    esid = cmod._stale_binary_id(str(eo_list))
                self.assertIs(esid, cmod._STALE_ERR)
                self.assertIn("cannot inspect", ebuf.getvalue())
                eo.chmod(0o600)
                eo.unlink()
            # 3. Different TMPDIR values still contend on the SAME parent-dir flock (zero /tmp lockfiles)
            d1 = self.base / "tmp1"; d1.mkdir()
            d2 = self.base / "tmp2"; d2.mkdir()
            target_b = self.base / "same_out"
            with patch.dict(os.environ, {"TMPDIR": str(d1)}):
                with cmod._DestLock(target_b, allow_cancel=False):
                    # Real child process with different TMPDIR must block on _DestLock(timeout_s=0.15)
                    probe_code = (
                        "import importlib.util, pathlib, sys; "
                        f"spec=importlib.util.spec_from_file_location('cm', {str(ROOT / 'compiler/compile.py')!r}); "
                        "m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m); "
                        f"lk=m._DestLock(pathlib.Path({str(target_b)!r}), allow_cancel=False, timeout_s=0.15); "
                        "lk.__enter__(); "
                        "timed=lk.timed_out; "
                        "lk.__exit__(None, None, None); "
                        "sys.exit(42 if timed else 0)"
                    )
                    pr = subprocess.run(
                        [sys.executable, "-c", probe_code],
                        env=dict(os.environ, TMPDIR=str(d2)),
                        capture_output=True,
                        timeout=10,
                    )
                    self.assertEqual(pr.returncode, 42, f"cross-TMPDIR _DestLock did not contend: rc={pr.returncode} err={pr.stderr!r}")
            self.assertEqual(list(d1.iterdir()), [])
            self.assertEqual(list(d2.iterdir()), [])
            # 4. Signal injected inside flock during __enter__/__exit__ is deferred until unlock and does NOT deadlock
            real_flock = fcntl.flock
            injected = [False]
            def sig_flock(fd, op):
                rc = real_flock(fd, op)
                if not injected[0] and (op & fcntl.LOCK_EX):
                    injected[0] = True
                    os.kill(os.getpid(), signal.SIGTERM)
                return rc
            orig_sig = signal.getsignal(signal.SIGTERM)
            got_sig = [None]
            def cap_sig(signum, _f):
                got_sig[0] = signum
            signal.signal(signal.SIGTERM, cap_sig)
            try:
                with patch.object(fcntl, "flock", side_effect=sig_flock):
                    with cmod._DestLock(target_b, allow_cancel=False):
                        self.assertTrue(injected[0])
                        self.assertIsNone(got_sig[0], "signal delivered while holding _DestLock!")
                self.assertEqual(got_sig[0], signal.SIGTERM)
                # Confirm lock is truly released
                pfd = os.open(str(self.base), os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
                try:
                    real_flock(pfd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    real_flock(pfd, fcntl.LOCK_UN)
                finally:
                    os.close(pfd)
                # Also test SystemExit-raising handler releases lock cleanly
                injected[0] = False
                def exit_sig(signum, _f):
                    raise SystemExit(128 + signum)
                signal.signal(signal.SIGTERM, exit_sig)
                with patch.object(fcntl, "flock", side_effect=sig_flock):
                    with self.assertRaises(SystemExit) as cm:
                        with cmod._DestLock(target_b, allow_cancel=False):
                            pass
                self.assertEqual(cm.exception.code, 128 + signal.SIGTERM)
                pfd2 = os.open(str(self.base), os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
                try:
                    real_flock(pfd2, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    real_flock(pfd2, fcntl.LOCK_UN)
                finally:
                    os.close(pfd2)
            finally:
                signal.signal(signal.SIGTERM, orig_sig)
            # 5. Queued SIGTERM while waiting on held parent-dir lock AT PUBLISH TIME cancels publish (does NOT os.replace)
            pub_t = self.base / "blkpub.perform"
            pub_t.write_text('hand back a result\n  "ok"\n', encoding="utf-8")
            reached_publish = [False]
            held_fd = os.open(str(self.base), os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
            orig_wb = cmod.write_binary
            real_dest_lock = cmod._DestLock
            def delayed_lock_wb(*args, **kwargs):
                def hook_dest_lock(*la, **lk):
                    lk_obj = real_dest_lock(*la, **lk)
                    if not reached_publish[0]:
                        reached_publish[0] = True
                        real_flock(held_fd, fcntl.LOCK_EX)
                        import threading
                        def send_sig():
                            time.sleep(0.1)
                            os.kill(os.getpid(), signal.SIGTERM)
                        threading.Thread(target=send_sig, daemon=True).start()
                    return lk_obj
                with patch.object(cmod, "_DestLock", side_effect=hook_dest_lock):
                    return orig_wb(*args, **kwargs)
            try:
                with patch.object(cmod, "write_binary", side_effect=delayed_lock_wb):
                    rc = cmod.main([str(ROOT / "compiler/compile.py"), str(pub_t)])
                self.assertTrue(reached_publish[0], "test never reached publish-time _DestLock!")
                self.assertEqual(rc, 128 + signal.SIGTERM)
                self.assertFalse((self.base / "blkpub").exists(), "published despite pending SIGTERM on publish lock wait!")
            finally:
                try:
                    real_flock(held_fd, fcntl.LOCK_UN)
                except OSError:
                    pass
                os.close(held_fd)
            # 6. perform run leaves zero extra entries in controlled TMPDIR (success, launch fail, cancel)
            rtmp = self.base / "run_tmp_inv"; rtmp.mkdir()
            ok_p = self.base / "clean_run.perform"
            ok_p.write_text('hand back a result\n  "ok"\n', encoding="utf-8")
            p_ok = subprocess.run([str(ROOT / "perform"), "run", str(ok_p)], env=dict(os.environ, TMPDIR=str(rtmp)),
                                  capture_output=True, timeout=15)
            self.assertEqual((p_ok.returncode, p_ok.stdout), (0, b"ok\n"))
            self.assertEqual(list(rtmp.iterdir()), [], f"perform run leaked temp entries: {list(rtmp.iterdir())}")
            # Launch fail on /dev/full stderr leaves zero temp entries and zero traceback
            loader = importlib.machinery.SourceFileLoader("perform_cli_r12", str(ROOT / "perform"))
            pspec = importlib.util.spec_from_loader("perform_cli_r12", loader)
            pmod = importlib.util.module_from_spec(pspec)
            pspec.loader.exec_module(pmod)
            real_popen = pmod.subprocess.Popen
            def fail_bin(args, *a, **k):
                if args and str(args[0]).endswith("/clean_run"):
                    raise PermissionError(13, "Permission denied")
                return real_popen(args, *a, **k)
            import tempfile as _tf
            saved_td = _tf.tempdir
            try:
                _tf.tempdir = None
                with open("/dev/full", "wb") as df, patch.dict(os.environ, {"TMPDIR": str(rtmp)}), \
                     patch.object(pmod.subprocess, "Popen", side_effect=fail_bin):
                    self.assertEqual(Path(_tf.gettempdir()), rtmp)
                    old_fd2 = os.dup(2)
                    os.dup2(df.fileno(), 2)
                    try:
                        rc_df = pmod.cmd_run([str(ok_p)])
                    finally:
                        os.dup2(old_fd2, 2)
                        os.close(old_fd2)
            finally:
                _tf.tempdir = saved_td
            self.assertEqual(rc_df, 1)
            self.assertEqual(list(rtmp.iterdir()), [], f"launch-fail leaked temp entries: {list(rtmp.iterdir())}")
        finally:
            os.chdir(old_cwd)

    def test_run_fetch_untimed_sigpipe_ignoring_helper_does_not_hang(self):
        import signal
        csrc = self.base / "rf_sigpipe.c"
        csrc.write_text("""
#define _GNU_SOURCE
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include "compiler/companion.c"
static int target_fd = -1;
static int hit = 0;
ssize_t __real_read(int fd, void *buf, size_t count);
ssize_t __wrap_read(int fd, void *buf, size_t count) {
    if (hit == 1 && fd == target_fd) {
        hit = 2;
        errno = EIO;
        return -1;
    }
    ssize_t n = __real_read(fd, buf, count);
    if (hit == 0 && n > 0 && memmem(buf, (size_t)n, "PREFIX", 6) != NULL) {
        target_fd = fd;
        hit = 1;
    }
    return n;
}
int main(int argc, char **argv_in) {
    const char *dpid = argv_in[1];
    char cmd[512];
    snprintf(cmd, sizeof cmd,
             "trap '' PIPE; (trap '' TERM; sleep 30) & echo $! > '%s'; printf PREFIX; sleep 0.05; printf SECOND; while :; do sleep 10; done",
             dpid);
    char *argv[] = {"sh", "-c", cmd, NULL};
    struct captured out, err;
    captured_init(&out);
    captured_init(&err);
    int code = 0;
    int rc = run_fetch(argv, -1, &out, &err, &code, 0, NULL);
    int ok = (rc == 0 && code == 1 && out.failed == 1 && out.length == 0 && err.failed == 1 && err.length == 0 && hit == 2);
    printf("rc=%d hit=%d code=%d out_failed=%d out_len=%zu err_failed=%d err_len=%zu\\n",
           rc, hit, code, out.failed, out.length, err.failed, err.length);
    free(out.data);
    free(err.data);
    return ok ? 0 : 1;
}
""", encoding="utf-8")
        dpid_f = self.base / "rf_desc.pid"
        binp = self.base / "rf_sigpipe_bin"
        subprocess.run(["clang", "-w", "-D_GNU_SOURCE", "-I", str(ROOT), csrc, "-Wl,--wrap=read", "-o", binp], check=True)
        try:
            p = subprocess.run([binp, str(dpid_f)], capture_output=True, text=True, timeout=5)
            self.assertEqual(p.returncode, 0, f"untimed SIGPIPE-ignorer hung or failed: out={p.stdout!r} err={p.stderr!r}")
            self.assertTrue(dpid_f.exists(), "helper descendant PID file missing")
            desc_pid = int(dpid_f.read_text(encoding="utf-8").strip())
            dl = time.monotonic() + 1.5
            while self._pid_alive_not_zombie(desc_pid) and time.monotonic() < dl:
                time.sleep(0.02)
            self.assertFalse(self._pid_alive_not_zombie(desc_pid), f"untimed run_fetch helper descendant {desc_pid} survived io_failed!")
        finally:
            if dpid_f.exists():
                try:
                    os.kill(int(dpid_f.read_text(encoding="utf-8").strip()), signal.SIGKILL)
                except (OSError, ValueError):
                    pass

    def test_nested_once_depth_8_no_orphan_on_sigterm(self):
        import signal
        pid_file = self.base / "d8_leaf.pid"
        chain_file = self.base / "d8_chain.pids"
        ready_file = self.base / "d8_leaf.ready"
        leaf_py = self.base / "d8_leaf.py"
        leaf_py.write_text(
            "import os, pathlib, signal, sys, time\n"
            "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
            "p = os.getpid()\n"
            "chain = [p]\n"
            "for _ in range(16):\n"
            "    s = pathlib.Path(f'/proc/{p}/stat').read_text()\n"
            "    p = int(s[s.rfind(')')+2:].split()[1])\n"
            "    chain.append(p)\n"
            "    if p <= 1:\n"
            "        break\n"
            "pathlib.Path(sys.argv[1]).write_text(','.join(map(str, chain)))\n"
            "pathlib.Path(sys.argv[2]).write_text(str(os.getpid()))\n"
            "pathlib.Path(sys.argv[3]).write_text('ok')\n"
            "time.sleep(30)\n",
            encoding="utf-8",
        )
        lines = []
        for d in range(8):
            ind = "    " * d
            lines.append(f"{ind}do several at once")
            lines.append(f"{ind}  1")
            lines.append(f"{ind}  repeat")
            lines.append(f'{ind}    "x"')
        ind = "    " * 8
        lines.append(f"{ind}run a command")
        lines.append(f'{ind}  "{sys.executable}"')
        lines.append(f'{ind}  "{leaf_py}"')
        lines.append(f'{ind}  "{chain_file}"')
        lines.append(f'{ind}  "{pid_file}"')
        lines.append(f'{ind}  "{ready_file}"')
        src = "\n".join(lines) + "\n"
        exe = self.compile_to_exe(src, cwd=self.base)
        proc = subprocess.Popen([str(exe)], cwd=self.base, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        tracked_pids = []
        try:
            dl = time.monotonic() + 10.0
            while not ready_file.exists() and time.monotonic() < dl:
                time.sleep(0.02)
            self.assertTrue(ready_file.exists(), "depth-8 leaf never started")
            leaf_pid = int(pid_file.read_text(encoding="utf-8"))
            full_chain = [int(x) for x in chain_file.read_text(encoding="utf-8").split(",") if x]
            idx_root = full_chain.index(proc.pid)
            tracked_pids = full_chain[:idx_root]
            self.assertGreaterEqual(len(tracked_pids), 9, f"expected leaf + 8 workers, got {full_chain}")
            os.kill(proc.pid, signal.SIGTERM)
            rc = proc.wait(timeout=8)
            self.assertEqual(rc, -signal.SIGTERM)
            dl2 = time.monotonic() + 1.5
            while any(self._pid_alive_not_zombie(p) for p in tracked_pids) and time.monotonic() < dl2:
                time.sleep(0.02)
            survivors = [p for p in tracked_pids if self._pid_alive_not_zombie(p)]
            self.assertEqual(survivors, [], f"depth-8 leaf/workers orphaned: {survivors}")
        finally:
            if proc.poll() is None:
                os.kill(proc.pid, signal.SIGKILL)
                proc.wait(timeout=2)
            for p in tracked_pids:
                try:
                    os.kill(p, signal.SIGKILL)
                except OSError:
                    pass


    def test_signaled_worker_drops_lines_finishes_siblings_exits_0(self):
        # §G2 (Ben's R12 decision): signaled member reports signal accurately, drops its lines,
        # lets siblings finish, and lets do several at once succeed (rc=0).
        src = (
            "do several at once\n  3\n  repeat\n"
            '    "ok1"\n    "die"\n    "ok2"\n'
            "    choose\n"
            '      compare\n        this item\n        "die"\n        equal\n'
            "      ---\n"
            '      hand back a result\n        "DROPPED_LINE"\n'
            f'      run a command\n        "{sys.executable}"\n        "-c"\n        "import os, signal; os.kill(os.getppid(), signal.SIGKILL)"\n'
            "      ---\n"
            "      hand back a result\n        this item\n"
        )
        exe = self.compile_to_exe(src, cwd=self.base)
        p = subprocess.run([str(exe)], cwd=self.base, capture_output=True, timeout=10)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(sorted(p.stdout.decode("utf-8").splitlines()), ["ok1", "ok2"])
        self.assertNotIn(b"DROPPED_LINE", p.stdout)
        self.assertEqual(p.stderr, b"do several at once member stopped by signal 9\n")
        self.assertNotIn(b"could not wait for a member", p.stderr)



    def test_r13_dest_lock_ignores_sig_ign(self):
        # Item 2: ignored SIGHUP queued in sigpending() must NOT falsely cancel _DestLock.
        code = (
            "import importlib.util, os, pathlib, signal, sys\n"
            f"spec = importlib.util.spec_from_file_location('cm', {str(ROOT / 'compiler/compile.py')!r})\n"
            "m = importlib.util.module_from_spec(spec)\n"
            "spec.loader.exec_module(m)\n"
            "signal.signal(signal.SIGHUP, signal.SIG_IGN)\n"
            "signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGHUP})\n"
            "os.kill(os.getpid(), signal.SIGHUP)\n"
            "assert signal.SIGHUP in signal.sigpending()\n"
            f"lk = m._DestLock(pathlib.Path({str(self.base / 'ign_out')!r}), allow_cancel=True)\n"
            "assert signal.SIGHUP not in lk._sigs\n"
            "with lk:\n"
            "    assert lk.cancelled_sig is None\n"
            "print('OK_IGN')\n"
        )
        p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=10)
        self.assertEqual((p.returncode, p.stdout.strip()), (0, "OK_IGN"), p.stderr)

    def test_r13_cancelled_publish_with_stale_elf_no_deadlock(self):
        # Item 1: cancelling inside write_binary while holding _DestLock with a prior ELF
        # must NOT self-deadlock and must remove the stale ELF promptly.
        import signal
        from unittest.mock import patch
        cmod = self._load_compile_mod()
        old_cwd = os.getcwd()
        os.chdir(self.base)
        try:
            listing = self.base / "cpub.perform"
            listing.write_text('hand back a result\n  "ok"\n', encoding="utf-8")
            stale = self.base / "cpub"
            stale.write_bytes(b"\x7fELFstale")
            stale_id = cmod._stale_binary_id(str(listing))
            real_dl = cmod._DestLock
            class CancelInsideLock(real_dl):
                def __enter__(self_lk):
                    ret = super().__enter__()
                    if self_lk._fd is not None:
                        cmod._CANCEL_SIGNAL[0] = signal.SIGTERM
                    return ret
            dropped_box = [False]
            cmod.clear_cancel()
            try:
                with patch.object(cmod, "_DestLock", CancelInsideLock):
                    rc = cmod.write_binary(str(listing), stale, [], listing_bytes=b"", drop_stale=True, stale_id=stale_id, stale_dropped=dropped_box)
            finally:
                cmod.clear_cancel()
            self.assertEqual(rc, 128 + signal.SIGTERM)
            self.assertTrue(dropped_box[0], "did not enter lock-held stale unlink path")
            self.assertFalse(stale.exists(), "stale ELF survived cancelled publish")
        finally:
            os.chdir(old_cwd)

    def test_r13_initial_lock_cancel_preserves_stale_id(self):
        # Item 3: SIGTERM during initial _stale_binary_id lock wait keeps the stale ELF identity
        # and removes it once the brief lock holder releases.
        import fcntl, signal, threading
        cmod = self._load_compile_mod()
        old_cwd = os.getcwd()
        os.chdir(self.base)
        try:
            listing = self.base / "init_cancel.perform"
            listing.write_text('hand back a result\n  "ok"\n', encoding="utf-8")
            stale = self.base / "init_cancel"
            stale.write_bytes(b"\x7fELFstale")
            held_fd = os.open(str(self.base), os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
            fcntl.flock(held_fd, fcntl.LOCK_EX)
            def sig_and_release():
                time.sleep(0.08)
                os.kill(os.getpid(), signal.SIGTERM)
                time.sleep(0.08)
                fcntl.flock(held_fd, fcntl.LOCK_UN)
            t = threading.Thread(target=sig_and_release, daemon=True)
            t.start()
            try:
                rc = cmod.main([str(ROOT / "compiler/compile.py"), str(listing)])
            finally:
                t.join(timeout=2)
                try:
                    fcntl.flock(held_fd, fcntl.LOCK_UN)
                except OSError:
                    pass
                os.close(held_fd)
            self.assertEqual(rc, 128 + signal.SIGTERM)
            self.assertFalse(stale.exists(), "stale ELF survived initial-lock cancel!")
        finally:
            os.chdir(old_cwd)

    def test_r13_stale_err_blocks_publish_single_diag_and_unix_socket(self):
        # Item 4: (a) 0111 ELF blocks publish, (b) 0555 dir emits single diagnostic,
        # (c) Unix domain socket returns _ABSENT/True with no ENXIO error.
        import io, socket
        from unittest.mock import patch
        cmod = self._load_compile_mod()
        old_cwd = os.getcwd()
        try:
            d_eo = self.base / "eo_dir"; d_eo.mkdir()
            os.chdir(d_eo)
            eo_list = d_eo / "eo.perform"
            eo_list.write_text('hand back a result\n  "ok"\n', encoding="utf-8")
            eo_bin = d_eo / "eo"
            eo_bin.write_bytes(b"\x7fELFold")
            eo_bin.chmod(0o111)
            ebuf = io.StringIO()
            try:
                with patch.object(sys, "stderr", ebuf):
                    rc = cmod.main([str(ROOT / "compiler/compile.py"), str(eo_list)])
                self.assertEqual(rc, 1)
                self.assertEqual(ebuf.getvalue().count("cannot inspect"), 1, ebuf.getvalue())
            finally:
                eo_bin.chmod(0o600)
                eo_bin.unlink()
            d_ro = self.base / "ro_dir"; d_ro.mkdir()
            os.chdir(d_ro)
            ro_list = d_ro / "ro.perform"
            ro_list.write_text("bad syntax here\n", encoding="utf-8")
            ro_bin = d_ro / "ro"
            ro_bin.write_bytes(b"\x7fELFstale")
            d_ro.chmod(0o555)
            ebuf2 = io.StringIO()
            try:
                with patch.object(sys, "stderr", ebuf2):
                    rc2 = cmod.main([str(ROOT / "compiler/compile.py"), str(ro_list)])
                self.assertNotEqual(rc2, 0)
                self.assertEqual(ebuf2.getvalue().count("cannot remove stale"), 1, ebuf2.getvalue())
            finally:
                d_ro.chmod(0o755)
            d_sock = self.base / "sock_dir"; d_sock.mkdir()
            os.chdir(d_sock)
            sock_list = d_sock / "sock.perform"
            sock_list.write_text('hand back a result\n  "ok"\n', encoding="utf-8")
            sock_path = d_sock / "sock"
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            try:
                s.bind(str(sock_path))
                ebuf3 = io.StringIO()
                with patch.object(sys, "stderr", ebuf3):
                    self.assertIs(cmod._stale_binary_id(str(sock_list)), cmod._ABSENT)
                    self.assertTrue(cmod.drop_stale_binary(str(sock_list), expected_id=None))
                self.assertEqual(ebuf3.getvalue(), "")
                self.assertTrue(sock_path.exists())
            finally:
                s.close()
        finally:
            os.chdir(old_cwd)

    def test_r13_dest_lock_error_narrowing(self):
        # Item 5: unrelated OSError from _main_inner must NOT be mislabeled 'cannot lock output directory'.
        import io
        from unittest.mock import patch
        cmod = self._load_compile_mod()
        listing = self.base / "narrow.perform"
        listing.write_text('hand back a result\n  "ok"\n', encoding="utf-8")
        ebuf = io.StringIO()
        with patch.object(cmod, "_main_inner", side_effect=OSError(5, "unrelated boom")), \
             patch.object(sys, "stderr", ebuf):
            with self.assertRaises(OSError) as cm:
                cmod.main([str(ROOT / "compiler/compile.py"), str(listing)])
        self.assertIn("unrelated boom", str(cm.exception))
        self.assertNotIn("cannot lock output directory", ebuf.getvalue())

    def test_r13_show_and_err_with_stderr_none(self):
        # Item 6: show() and _err() must not crash when sys.stderr is None or raises BrokenPipeError.
        from unittest.mock import patch
        cmod = self._load_compile_mod()
        res = subprocess.CompletedProcess(["clang"], 1, "out-diag\n", "err-diag\n")
        with patch.object(sys, "stderr", None):
            cmod.show(res)
            cmod._err("msg")
        class BrokenStream:
            def write(self, _s):
                raise BrokenPipeError(32, "Broken pipe")
        with patch.object(sys, "stderr", BrokenStream()):
            cmod.show(res)
            cmod._err("msg")

    def test_r13_untimed_run_fetch_sigterm_kills_descendant(self):
        # Item 7: untimed run_fetch registers active_fetch_pgid and kills helper descendants on SIGTERM.
        import signal
        csrc = self.base / "rf_term.c"
        csrc.write_text("""
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include "compiler/companion.c"
int main(int argc, char **argv_in) {
    ensure_worker_term_handler();
    char cmd[512];
    snprintf(cmd, sizeof cmd,
             "(trap '' TERM; sleep 30) & echo $! > '%s'; echo ready > '%s'; sleep 30",
             argv_in[1], argv_in[2]);
    char *argv[] = {"sh", "-c", cmd, NULL};
    struct captured out, err;
    captured_init(&out);
    captured_init(&err);
    int code = 0;
    run_fetch(argv, -1, &out, &err, &code, 0, NULL);
    return 0;
}
""", encoding="utf-8")
        dpid_f = self.base / "rft_desc.pid"
        rdy_f = self.base / "rft.ready"
        binp = self.base / "rf_term_bin"
        subprocess.run(["clang", "-w", "-D_GNU_SOURCE", "-I", str(ROOT), csrc, "-o", binp], check=True)
        p = subprocess.Popen([binp, str(dpid_f), str(rdy_f)])
        try:
            dl = time.monotonic() + 5.0
            while not rdy_f.exists() and time.monotonic() < dl:
                time.sleep(0.02)
            self.assertTrue(rdy_f.exists())
            desc_pid = int(dpid_f.read_text(encoding="utf-8").strip())
            os.kill(p.pid, signal.SIGTERM)
            rc = p.wait(timeout=5)
            self.assertEqual(rc, -signal.SIGTERM)
            dl2 = time.monotonic() + 1.5
            while self._pid_alive_not_zombie(desc_pid) and time.monotonic() < dl2:
                time.sleep(0.02)
            self.assertFalse(self._pid_alive_not_zombie(desc_pid), f"untimed descendant {desc_pid} survived SIGTERM!")
        finally:
            if p.poll() is None:
                p.kill(); p.wait(timeout=2)
            if dpid_f.exists():
                try:
                    os.kill(int(dpid_f.read_text(encoding="utf-8").strip()), signal.SIGKILL)
                except (OSError, ValueError):
                    pass

    def test_r13_raise_privileges_closed_pipe_no_sigpipe(self):
        # Item 8: raise privileges replay write_all(1/2) must NOT die with SIGPIPE.
        import signal
        self.helper(
            "pkexec",
            "import sys; sys.stdout.write('A' * 131072); sys.stdout.flush()\n",
        )
        self.helper("rp_target", "pass\n")
        src = f'raise privileges\n  "{self.base / "rp_target"}"\n'
        exe = self.compile_to_exe(src, cwd=self.base)
        p = subprocess.Popen([str(exe)], cwd=self.base, env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        p.stdout.close()
        _, err = p.communicate(timeout=10)
        self.assertNotEqual(p.returncode, -signal.SIGPIPE, "raise privileges died with SIGPIPE!")
        self.assertIn(b"raise privileges could not write the lines", err)

    def test_r13_signaled_member_in_choose_no_leak_to_retry(self):
        # Item 9: signaled member inside choose reports right away and never leaks into a later unrelated retry.
        src = (
            "choose\n"
            "  do several at once\n"
            "    1\n"
            "    repeat\n"
            '      "w"\n'
            f'      run a command\n        "{sys.executable}"\n        "-c"\n        "import os, signal; os.kill(os.getppid(), signal.SIGKILL)"\n'
            "  --- on success\n"
            "  nothing\n"
            "  --- on error\n"
            "  nothing\n"
            "retry a step\n"
            "  2\n"
            '  hand back a result\n    "CLEAN"\n'
        )
        self.expect(src, b"CLEAN\n", stderr=b"do several at once member stopped by signal 9\n")

    def test_r13_collect_done_member_kills_grandchild_on_signal(self):
        # Item 10: worker killed by SIGKILL must not leave a TERM-ignoring grandchild running.
        import signal
        gc_pid_f = self.base / "gc.pid"
        gc_rdy_f = self.base / "gc.ready"
        gc_helper = self.base / "gc_helper.py"
        gc_child = self.base / "gc_child.py"
        gc_child.write_text(
            "import os, pathlib, signal, sys, time\n"
            "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
            "pathlib.Path(sys.argv[1]).write_text(str(os.getpid()))\n"
            "pathlib.Path(sys.argv[2]).write_text('ok')\n"
            "time.sleep(30)\n",
            encoding="utf-8",
        )
        gc_helper.write_text(
            "import os, pathlib, signal, subprocess, sys, time\n"
            f"subprocess.Popen([sys.executable, {str(gc_child)!r}, {str(gc_pid_f)!r}, {str(gc_rdy_f)!r}])\n"
            f"dl = time.monotonic() + 5.0\n"
            f"while not pathlib.Path({str(gc_rdy_f)!r}).exists() and time.monotonic() < dl:\n"
            "    time.sleep(0.01)\n"
            "os.kill(os.getppid(), signal.SIGKILL)\n",
            encoding="utf-8",
        )
        src = (
            "do several at once\n  1\n  repeat\n"
            '    "w"\n'
            f'    run a command\n      "{sys.executable}"\n      "{gc_helper}"\n'
        )
        exe = self.compile_to_exe(src, cwd=self.base)
        p = subprocess.run([str(exe)], cwd=self.base, capture_output=True, timeout=10)
        try:
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(p.stderr, b"do several at once member stopped by signal 9\n")
            self.assertTrue(gc_pid_f.exists(), "grandchild never started")
            gc_pid = int(gc_pid_f.read_text(encoding="utf-8").strip())
            dl = time.monotonic() + 1.5
            while self._pid_alive_not_zombie(gc_pid) and time.monotonic() < dl:
                time.sleep(0.02)
            self.assertFalse(self._pid_alive_not_zombie(gc_pid), f"grandchild {gc_pid} survived signaled worker!")
        finally:
            if gc_pid_f.exists():
                try:
                    os.kill(int(gc_pid_f.read_text(encoding="utf-8").strip()), signal.SIGKILL)
                except (OSError, ValueError):
                    pass

    def test_r13_op23_and_eight_pump_signal_before_wait(self):
        # Item 11: poll() returning -1/EIO on op-23 run_command failed: and eight_pump must signal
        # a TERM-ignoring child before waitpid so it never hangs.
        import signal
        csrc = self.base / "cmd_poll_fail.c"
        csrc.write_text("""
#define _GNU_SOURCE
#include <errno.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include "compiler/companion.c"
static int fail_poll = 0;
int __wrap_poll(struct pollfd *fds, nfds_t nfds, int timeout) {
    (void)fds; (void)nfds; (void)timeout;
    if (fail_poll) {
        errno = EIO;
        return -1;
    }
    return 0;
}
int main(int argc, char **argv) {
    const char *p1 = argv[1];
    const char *p2 = argv[2];
    const char *mode = argv[3];
    if (strcmp(mode, "op23") == 0) {
        char cmd[512];
        snprintf(cmd, sizeof cmd, "trap '' TERM; echo $$ > '%s'; exec sleep 30 >/dev/null 2>&1", p1);
        struct result_line lines[3] = {
            {"sh", 2, 0, NULL, 0, 0},
            {"-c", 2, 0, NULL, 0, 0},
            {cmd, strlen(cmd), 0, NULL, 0, 0},
        };
        fail_poll = 1;
        int rc = run_a_command(lines, 3, 0, 0, NULL, 0);
        return rc != 0 ? 0 : 1;
    } else {
        struct eight_slot slots[8];
        memset(slots, 0, sizeof slots);
        int running = 0;
        char cmd[512];
        snprintf(cmd, sizeof cmd, "trap '' TERM; echo $$ > '%s'; exec sleep 30 >/dev/null 2>&1", p2);
        struct result_line lines[3] = {
            {"sh", 2, 0, NULL, 0, 0},
            {"-c", 2, 0, NULL, 0, 0},
            {cmd, strlen(cmd), 0, NULL, 0, 0},
        };
        if (!eight_launch(slots, "", 0, lines, 3))
            return 2;
        running = 1;
        usleep(100000);
        fail_poll = 1;
        eight_pump(slots, &running);
        return running == 0 ? 0 : 3;
    }
}
""", encoding="utf-8")
        p1 = self.base / "op23.pid"
        p2 = self.base / "eight.pid"
        binp = self.base / "cmd_poll_fail_bin"
        subprocess.run(["clang", "-w", "-D_GNU_SOURCE", "-I", str(ROOT), csrc, "-Wl,--wrap=poll", "-o", binp], check=True)
        for mode, pf in (("op23", p1), ("eight", p2)):
            try:
                p = subprocess.run([binp, str(p1), str(p2), mode], capture_output=True, text=True, timeout=5)
                self.assertEqual(p.returncode, 0, f"{mode} failed: rc={p.returncode} out={p.stdout!r} err={p.stderr!r}")
                if pf.exists():
                    cpid = int(pf.read_text(encoding="utf-8").strip())
                    self.assertFalse(self._pid_alive_not_zombie(cpid), f"{mode} child {cpid} survived!")
            finally:
                if pf.exists():
                    try:
                        os.kill(int(pf.read_text(encoding="utf-8").strip()), signal.SIGKILL)
                    except (OSError, ValueError):
                        pass


if __name__ == "__main__":
    unittest.main()
