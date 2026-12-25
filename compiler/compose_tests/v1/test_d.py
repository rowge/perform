#!/usr/bin/env python3
"""Stage D verification suite: §K1-K3 handoff/P906, malformed plan rejection,
owned runtime values, repeat group rules, §G1-G4 retry/isolation/pending, §49."""

import fcntl
import hashlib
import os
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
COMPILER = ROOT / "compiler"
READER = ROOT / "reader"
if str(READER) not in sys.path:
    sys.path.insert(0, str(READER))
if str(COMPILER) not in sys.path:
    sys.path.insert(0, str(COMPILER))

import check as chk  # noqa: E402
import compose  # noqa: E402
import read as rd  # noqa: E402

ABOUT_SHA256 = "2a91c69606e98c818f23c26c46f347775b7d0bd7ee744edeb96a4c9a7858ba39"


def _u32(v):
    return struct.pack("<I", v)


def _blob(b):
    return _u32(len(b)) + b


def _step(line, col, op, form, output, kids, source=None):
    src_b = (b"\x01" + source) if source is not None else b"\x00"
    return (
        b"\x01"
        + _u32(line)
        + _u32(col)
        + bytes((op, form))
        + _u32(output)
        + src_b
        + _u32(len(kids))
        + b"".join(kids)
    )


def _op(line, col, role, tag, slot=0, cap=0, prefix=b"", payload=b""):
    return (
        b"\x02"
        + _u32(line)
        + _u32(col)
        + bytes((role, tag))
        + _u32(slot)
        + bytes((cap,))
        + _blob(prefix)
        + _blob(payload)
    )


def _sep(line, col, label):
    return b"\x03" + _u32(line) + _u32(col) + bytes((label,))


def _plan(slots, roots, magic=b"P906"):
    return (
        magic
        + _u32(len(slots))
        + b"".join(_blob(s) for s in slots)
        + _u32(len(roots))
        + b"".join(roots)
    )


PLAN_RUNNER_FLAGS = ("-O1",)


def _plan_runner_cache_dir():
    override = os.environ.get("PERFORM_PLAN_RUNNER_CACHE")
    if override:
        return Path(override)
    # Per-user, outside the repo. gettempdir() follows TMPDIR, so parallel
    # workers that each get their own TMPDIR should set
    # PERFORM_PLAN_RUNNER_CACHE to one shared folder to reuse one build.
    return Path(tempfile.gettempdir()) / f"perform-plan-runner-cache-{os.getuid()}"


def _plan_runner_key(source):
    clang = shutil.which("clang") or "clang"
    try:
        version = subprocess.run(
            [clang, "--version"], capture_output=True, text=True, timeout=60
        )
        version_text = version.stdout + version.stderr
    except (OSError, subprocess.TimeoutExpired):
        version_text = ""
    digest = hashlib.sha256()

    def add(label, data):
        digest.update(label.encode("utf-8") + b"\0" + str(len(data)).encode() + b"\0")
        digest.update(data)

    add("plan_runner.c", source.encode("utf-8"))
    add("clang", os.path.realpath(clang).encode("utf-8"))
    add("clang --version", version_text.encode("utf-8"))
    add("flags", " ".join(PLAN_RUNNER_FLAGS).encode("utf-8"))
    inputs = [COMPILER / "companion.c", COMPILER / "compose_runtime.c"]
    inputs += sorted((COMPILER / "runtime").glob("*.inc"))
    for path in inputs:
        add(str(path.relative_to(COMPILER)), path.read_bytes())
    return digest.hexdigest()


def _compile_plan_runner(command, out):
    r = subprocess.run(command + ["-o", str(out)], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"Failed to build plan_runner:\n{r.stderr}")


def _validate_plan_runner_cache_dir(cache):
    st = os.lstat(cache)
    if (not stat.S_ISDIR(st.st_mode)
            or st.st_uid != os.getuid()
            or (st.st_mode & 0o077) != 0):
        raise OSError(f"unsafe plan runner cache dir: {cache}")


def _validate_cached_plan_runner(cached):
    try:
        st = os.lstat(cached)
    except FileNotFoundError:
        return False
    if (not stat.S_ISREG(st.st_mode)
            or st.st_uid != os.getuid()
            or (st.st_mode & 0o022) != 0
            or (st.st_mode & 0o111) == 0):
        raise OSError(f"unsafe cached plan runner: {cached}")
    return True


def _build_plan_runner(harness, runner):
    """Build plan_runner at runner, reusing a cached build when inputs match."""
    source = harness.read_text(encoding="utf-8")
    command = ["clang", *PLAN_RUNNER_FLAGS, str(harness), str(COMPILER / "companion.c")]
    try:
        cache = _plan_runner_cache_dir()
        if cache.exists() or cache.is_symlink():
            _validate_plan_runner_cache_dir(cache)
        else:
            cache.mkdir(mode=0o700, parents=True, exist_ok=True)
            _validate_plan_runner_cache_dir(cache)
        key = _plan_runner_key(source)
        cached = cache / f"plan_runner-{key}"
        lock_fd = os.open(
            cache / f"plan_runner-{key}.lock",
            os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW,
            0o600,
        )
        with os.fdopen(lock_fd, "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if not _validate_cached_plan_runner(cached):
                fd, tmp_name = tempfile.mkstemp(prefix=f".plan_runner-{key}.", dir=cache)
                os.close(fd)
                try:
                    _compile_plan_runner(command, tmp_name)
                    os.chmod(tmp_name, 0o755)
                    os.replace(tmp_name, cached)
                finally:
                    if os.path.exists(tmp_name):
                        os.unlink(tmp_name)
            # Copy while holding the lock. The copy belongs to this class, so a
            # later cache change can never make a running binary busy.
            shutil.copyfile(cached, runner)
        os.chmod(runner, 0o755)
        return
    except OSError:
        pass  # cache unavailable or unsafe: build straight into the class temp folder
    _compile_plan_runner(command, runner)


class StageDTestBase(unittest.TestCase):
    plan_runner = None
    _tmp_dir = None

    @classmethod
    def setUpClass(cls):
        cls._tmp_dir = tempfile.TemporaryDirectory(prefix="per47-stage-d-")
        td = Path(cls._tmp_dir.name)
        harness = td / "plan_runner.c"
        harness.write_text(
            r"""
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>

struct result_line {
    const char *text;
    size_t length;
};

extern void compose_program(const struct result_line *lines, size_t count, int argc, char **argv);

int main(int argc, char **argv) {
    FILE *fp;
    long sz;
    char *buf;
    size_t n;
    struct result_line line;
    if (argc < 2) {
        fprintf(stderr, "usage: plan_runner <plan.bin> [args...]\n");
        return 2;
    }
    fp = fopen(argv[1], "rb");
    if (!fp) {
        fprintf(stderr, "cannot open plan\n");
        return 2;
    }
    fseek(fp, 0, SEEK_END);
    sz = ftell(fp);
    fseek(fp, 0, SEEK_SET);
    buf = malloc((size_t)(sz > 0 ? sz : 1));
    if (!buf) return 2;
    n = sz > 0 ? fread(buf, 1, (size_t)sz, fp) : 0;
    fclose(fp);
    line.text = buf;
    line.length = n;
    compose_program(&line, 1, argc - 1, argv + 1);
    free(buf);
    return 0;
}
""",
            encoding="utf-8",
        )
        runner = td / "plan_runner"
        _build_plan_runner(harness, runner)
        cls.plan_runner = runner

    @classmethod
    def tearDownClass(cls):
        if cls._tmp_dir is not None:
            cls._tmp_dir.cleanup()

    def compile_and_run(self, src, args=(), cwd=None, name="prog"):
        with tempfile.TemporaryDirectory(prefix="per47-d-run-") as td:
            td = Path(td)
            run_cwd = Path(cwd) if cwd else td
            listing = td / f"{name}.perform"
            listing.write_bytes(src.encode("utf-8") if isinstance(src, str) else src)
            comp = subprocess.run(
                [sys.executable, str(COMPILER / "compile.py"), str(listing)],
                cwd=str(run_cwd),
                capture_output=True,
                text=True,
            )
            self.assertEqual(
                comp.returncode,
                0,
                f"compile failed:\nstdout={comp.stdout!r}\nstderr={comp.stderr!r}\nsrc={src!r}",
            )
            self.assertEqual(comp.stdout, "", f"unexpected compiler stdout: {comp.stdout!r}")
            binary = run_cwd / name
            run = subprocess.run(
                [str(binary), *args],
                cwd=str(run_cwd),
                capture_output=True,
            )
            return binary, run

    def compile_to_exe(self, src, cwd=None, name="prog"):
        base = Path(cwd) if cwd else Path(tempfile.mkdtemp(prefix="per47-d-exe-"))
        src_path = base / f"{name}.perform"
        out_path = base / name
        src_path.write_text(src, encoding="utf-8")
        c = subprocess.run(
            [sys.executable, str(COMPILER / "compile.py"), str(src_path)],
            capture_output=True, cwd=str(base), text=True,
        )
        self.assertEqual(c.returncode, 0, c.stdout + c.stderr)
        return out_path

    def compile_expect_fail(self, src, name="bad", cwd=None):
        with tempfile.TemporaryDirectory(prefix="per47-d-fail-") as td:
            td = Path(td)
            run_cwd = Path(cwd) if cwd else td
            listing = td / f"{name}.perform"
            listing.write_bytes(src.encode("utf-8") if isinstance(src, str) else src)
            comp = subprocess.run(
                [sys.executable, str(COMPILER / "compile.py"), str(listing)],
                cwd=str(run_cwd),
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(comp.returncode, 0, f"expected compile error for:\n{src}")
            self.assertEqual(comp.stdout, "", f"E5 violated: error went to stdout: {comp.stdout!r}")
            self.assertFalse((run_cwd / name).exists(), "binary must not exist on failed compile")
            return comp

    def run_raw_plan(self, raw_bytes, cwd=None):
        with tempfile.TemporaryDirectory(prefix="per47-d-raw-") as td:
            p = Path(td) / "plan.bin"
            p.write_bytes(raw_bytes)
            return subprocess.run(
                [str(self.plan_runner), str(p)],
                cwd=str(cwd or td),
                capture_output=True,
            )


class TestStageD1PipelineAndAbout(StageDTestBase):
    def test_single_read_preserves_original_bytes_for_t(self):
        # CRLF endings, comment, blank line preserved verbatim in -t
        raw = b'# comment\r\n\r\nhand back a result\r\n  "hello"\r\n'
        with tempfile.TemporaryDirectory(prefix="per47-d-t-") as td:
            td = Path(td)
            listing = td / "crlf.perform"
            listing.write_bytes(raw)
            c = subprocess.run(
                [sys.executable, str(COMPILER / "compile.py"), str(listing)],
                cwd=str(td),
                capture_output=True,
                text=True,
            )
            self.assertEqual(c.returncode, 0, c.stderr)
            r = subprocess.run([str(td / "crlf"), "-t"], capture_output=True)
            self.assertEqual(r.returncode, 0)
            self.assertEqual(r.stdout, raw)

    def test_about_bytes_and_cross_preserved(self):
        _, r = self.compile_and_run('hand back a result\n  "ok"\n', args=("-a",))
        self.assertEqual(r.returncode, 0)
        self.assertEqual(len(r.stdout), 390)
        self.assertEqual(hashlib.sha256(r.stdout).hexdigest(), ABOUT_SHA256)
        self.assertTrue(r.stdout.endswith("\u271d\n".encode("utf-8")))

    def test_e5_stderr_reader_checker_and_composer(self):
        # Reader error (tab indent)
        r1 = self.compile_expect_fail('hand back a result\n\t"x"\n')
        self.assertIn("line 2:", r1.stderr)
        # Checker error (unknown name)
        r2 = self.compile_expect_fail('hand back a result\n  missing_name\n')
        self.assertIn("line 2:", r2.stderr)
        # Composer rejection on empty tree (ops 70..75 are now implemented in Stage E)
        import importlib.util as _ilu
        _spec = _ilu.spec_from_file_location("perform_compose_check", ROOT / "compiler" / "compose.py")
        _cmod = _ilu.module_from_spec(_spec)
        _spec.loader.exec_module(_cmod)
        _res, _err = _cmod.compose_steps([], {})
        self.assertIsNone(_res)
        self.assertIn("the compiler cannot lower this tree", _err)
        self.assertEqual(r1.stdout, "")
        self.assertEqual(r2.stdout, "")

    def test_op49_after_slot_join_exact_identifier_no_secret_leak(self):
        src = (
            'choose\n'
            '  "yes"\n'
            '  ---\n'
            '  name a value\n'
            '    tok\n'
            '    "line1"\n'
            '  name a value\n'
            '    tok\n'
            '    "line2"\n'
            '  ---\n'
            '  name a value\n'
            '    tok\n'
            '    "other"\n'
            'name a value\n'
            '  secret_b\n'
            '  "topsecret_value"\n'
            'compare a secret\n'
            '  tok\n'
            '  secret_b\n'
        )
        _, r = self.compile_and_run(src)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stderr, b"compare a secret could not use the stored name tok\n")
        self.assertNotIn(b"line1", r.stderr)
        self.assertNotIn(b"line2", r.stderr)
        self.assertNotIn(b"topsecret_value", r.stderr)

    def test_op49_empty_never_matches_and_equal_matches(self):
        src_empty = (
            'name a value\n  a\n  ""\n'
            'name a value\n  b\n  ""\n'
            'compare a secret\n  a\n  b\n'
        )
        _, r1 = self.compile_and_run(src_empty)
        self.assertEqual(r1.returncode, 0)
        self.assertEqual(r1.stdout, b"")

        src_eq = (
            'name a value\n  a\n  "alpha"\n'
            'name a value\n  b\n  "alpha"\n'
            'compare a secret\n  a\n  b\n'
        )
        _, r2 = self.compile_and_run(src_eq)
        self.assertEqual(r2.returncode, 0)
        self.assertEqual(r2.stdout, b"yes\n")

    def test_op49_first_bad_identifier_only(self):
        src = (
            'name a value\n  first_bad\n  "a"\n'
            'name a value\n  first_bad\n  "b"\n'
            'name a value\n  second_bad\n  "c"\n'
            'name a value\n  second_bad\n  "d"\n'
            'compare a secret\n  first_bad\n  second_bad\n'
        )
        _, r = self.compile_and_run(src)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stderr, b"compare a secret could not use the stored name first_bad\n")


class TestStageD2MalformedPlans(StageDTestBase):
    def assert_bad_plan(self, raw_bytes, msg="", check_no_file=None):
        r = self.run_raw_plan(raw_bytes)
        self.assertEqual(r.returncode, 1, f"{msg}: expected exit 1, got {r.returncode}, stderr={r.stderr!r}")
        self.assertEqual(r.stderr, b"invalid Perform plan\n", f"{msg}: wrong stderr={r.stderr!r}")
        self.assertEqual(r.stdout, b"", f"{msg}: unexpected stdout={r.stdout!r}")
        if check_no_file is not None:
            self.assertFalse(Path(check_no_file).exists(), f"{msg}: side effect file created!")

    def test_valid_minimal_plan_runs(self):
        step = _step(1, 1, 6, 0, 0, [_op(2, 3, 1, 1, payload=b"hi")])
        r = self.run_raw_plan(_plan([], [step]))
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout, b"hi\n")

    def test_rejects_old_magic_and_header_faults(self):
        step = _step(1, 1, 6, 0, 0, [_op(2, 3, 1, 1, payload=b"hi")])
        self.assert_bad_plan(_plan([], [step], magic=b"P905"), "old magic P905")
        self.assert_bad_plan(b"", "empty")
        self.assert_bad_plan(b"P906\x00\x00\x00", "truncated header")
        self.assert_bad_plan(_plan([], []), "zero rootCount")
        self.assert_bad_plan(_plan([], [step]) + b"\x00", "trailing byte")
        self.assert_bad_plan(_plan([], [step])[:-1], "truncated end")
        self.assert_bad_plan(b"P906" + _u32(0xFFFFFFFF) + _u32(1), "overflow slotCount")
        self.assert_bad_plan(b"P906" + _u32(0) + _u32(0xFFFFFFFF), "overflow rootCount")

    def test_rejects_bad_spelling_table(self):
        step = _step(1, 1, 6, 0, 0, [_op(2, 3, 1, 1, payload=b"hi")])
        for bad in (b"", b"1bad", b"a-b", b"a b", b"a\x00b"):
            self.assert_bad_plan(_plan([bad], [step]), f"bad spelling {bad!r}")

    def test_rejects_bad_tags_ops_forms_slots_captures_prefixes(self):
        # Bad record tag
        self.assert_bad_plan(b"P906" + _u32(0) + _u32(1) + b"\x09", "bad step record tag")
        # Bad op ids
        self.assert_bad_plan(_plan([], [_step(1, 1, 0, 0, 0, [])]), "op 0")
        self.assert_bad_plan(_plan([], [_step(1, 1, 76, 0, 0, [])]), "op 76")
        # Bad form values
        self.assert_bad_plan(_plan([], [_step(1, 1, 1, 5, 0, [])]), "op 1 form 5")
        self.assert_bad_plan(_plan([], [_step(1, 1, 12, 3, 0, [])]), "op 12 folder without watch bit")
        self.assert_bad_plan(_plan([], [_step(1, 1, 71, 4, 0, [])]), "op 71 form 4")
        # Zero line / col
        self.assert_bad_plan(_plan([], [_step(0, 1, 6, 0, 0, [_op(2, 3, 1, 1, payload=b"x")])]), "line 0")
        self.assert_bad_plan(_plan([], [_step(1, 0, 6, 0, 0, [_op(2, 3, 1, 1, payload=b"x")])]), "col 0")
        # Out-of-bounds output slot
        self.assert_bad_plan(_plan([b"x"], [_step(1, 1, 6, 0, 2, [_op(2, 3, 1, 1, payload=b"x")])]), "output slot OOB")
        # Slot nonzero on tag 1; zero on tag 5/9
        self.assert_bad_plan(_plan([b"x"], [_step(1, 1, 6, 0, 0, [_op(2, 3, 1, 1, slot=1, payload=b"x")])]), "slot on tag 1")
        self.assert_bad_plan(_plan([b"x"], [_step(1, 1, 6, 0, 0, [_op(2, 3, 1, 5, slot=0)])]), "slot 0 on tag 5")
        self.assert_bad_plan(_plan([b"x"], [_step(1, 1, 6, 0, 0, [_op(2, 3, 7, 9, slot=0)])]), "slot 0 on tag 9")
        # Bad capture
        self.assert_bad_plan(_plan([], [_step(1, 1, 6, 0, 0, [_op(2, 3, 1, 1, cap=1, payload=b"x")])]), "capture on tag 1")
        self.assert_bad_plan(_plan([], [_step(1, 1, 6, 0, 0, [_op(2, 3, 1, 3, cap=4)])]), "capture 4 on tag 3")
        # Prefix outside op 24
        self.assert_bad_plan(_plan([], [_step(1, 1, 6, 0, 0, [_op(2, 3, 1, 1, prefix=b"FOO", payload=b"x")])]), "prefix outside op 24")
        # Invalid prefix inside op 24
        self.assert_bad_plan(_plan([], [_step(1, 1, 24, 0, 0, [_op(2, 3, 14, 1, prefix=b"1BAD", payload=b"x")])]), "bad prefix in op 24")
        # Non-empty payload on tag 3/4/5/6/7
        for tag in (3, 4, 6, 7):
            self.assert_bad_plan(_plan([], [_step(1, 1, 6, 0, 0, [_op(2, 3, 1, tag, payload=b"x")])]), f"payload on tag {tag}")
        self.assert_bad_plan(_plan([b"a"], [_step(1, 1, 6, 0, 0, [_op(2, 3, 1, 5, slot=1, payload=b"x")])]), "payload on tag 5")
        # Empty payload on tag 8
        self.assert_bad_plan(_plan([], [_step(1, 1, 6, 0, 0, [_op(2, 3, 9, 8, payload=b"")])]), "empty tag 8")
        # Bad tag 9 mode payload
        self.assert_bad_plan(_plan([b"p"], [_step(1, 1, 57, 1, 0, [_op(2, 3, 13, 9, slot=1, payload=b"bad")])]), "bad mode payload")
        # Bad separator label
        self.assert_bad_plan(_plan([], [_step(1, 1, 1, 0, 0, [_sep(2, 3, 4)])]), "bad sep label")

    def test_rejects_bad_asymmetric_roles(self):
        # Op 5 expects 1, 1, 9
        bad5 = _step(1, 1, 5, 0, 0, [
            _op(2, 3, 1, 1, payload=b"a"),
            _op(3, 3, 1, 1, payload=b"b"),
            _op(4, 3, 1, 8, payload=b"equal"),  # wrong role 1 instead of 9
        ])
        self.assert_bad_plan(_plan([], [bad5]), "op 5 wrong role")
        # Op 33 expects 9, 18, 1
        bad33 = _step(1, 1, 33, 0, 0, [
            _op(2, 3, 9, 8, payload=b"search"),
            _op(3, 3, 1, 1, payload=b"a"),  # wrong role 1 instead of 18
            _op(4, 3, 1, 1, payload=b"abc"),
        ])
        self.assert_bad_plan(_plan([], [bad33]), "op 33 wrong role")
        # Op 34 column form expects 9, 23, 21
        bad34 = _step(1, 1, 34, 1, 0, [
            _op(2, 3, 9, 8, payload=b"column"),
            _op(3, 3, 1, 1, payload=b"c"),  # wrong role 1 instead of 23
            _op(4, 3, 21, 1, payload=b"a,b"),
        ])
        self.assert_bad_plan(_plan([], [bad34]), "op 34 wrong role")
        # Op 47 expects 3, 3, 9
        bad47 = _step(1, 1, 47, 0, 0, [
            _op(2, 3, 1, 2, payload=b"1"),  # wrong role 1 instead of 3
            _op(3, 3, 3, 2, payload=b"2"),
            _op(4, 3, 9, 8, payload=b"add"),
        ])
        self.assert_bad_plan(_plan([], [bad47]), "op 47 wrong role")

    def test_no_side_effects_before_validation_failure(self):
        with tempfile.TemporaryDirectory(prefix="per47-d-fx-") as td:
            target = Path(td) / "should-not-exist.txt"
            w = _step(1, 1, 8, 0, 0, [
                _op(2, 3, 2, 1, payload=str(target).encode("utf-8")),
                _op(3, 3, 1, 1, payload=b"boom"),
            ])
            raw = _plan([], [w]) + b"\xff"  # trailing byte invalidates plan!
            self.assert_bad_plan(raw, "trailing byte prevents prior write", check_no_file=target)


class TestStageD3ValuesAndRepeat(StageDTestBase):
    def test_asymmetric_ops_5_33_34_47(self):
        src = (
            'compare\n  10\n  2\n  greater than\n'
            'math\n  7\n  3\n  subtract\n'
            'hand back a result\n  last\n'
            'match a pattern\n  whole\n  "([a-z]+)-([0-9]+)"\n  "foo-42"\n'
            'hand back a result\n  last.1\n  last.2\n'
        )
        _, r = self.compile_and_run(src)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, b"4\nfoo\n42\n")

    def test_two_independent_matches(self):
        src = (
            'match a pattern as m1\n  whole\n  "([a-z]+)-([0-9]+)"\n  "alpha-11"\n'
            'match a pattern as m2\n  whole\n  "([a-z]+)-([0-9]+)"\n  "beta-22"\n'
            'hand back a result\n  m1.1\n  m1.2\n  m2.1\n  m2.2\n'
        )
        _, r = self.compile_and_run(src)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, b"alpha\n11\nbeta\n22\n")

    def test_alternating_csv_headers(self):
        with tempfile.TemporaryDirectory(prefix="per47-d-csv-") as td:
            td = Path(td)
            a = td / "a.csv"
            b = td / "b.csv"
            a.write_text("id,name\n1,alice\n", encoding="utf-8")
            b.write_text("city,zip\nnyc,10001\n", encoding="utf-8")
            src = (
                f'read a table as ta\n  "{a}"\n'
                f'read a table as tb\n  "{b}"\n'
                'read a table\n  column\n  "name"\n  ta\n'
                'hand back a result\n  last\n'
                'read a table\n  column\n  "city"\n  tb\n'
                'hand back a result\n  last\n'
            )
            _, r = self.compile_and_run(src, cwd=td)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn(b"alice", r.stdout)
            self.assertIn(b"nyc", r.stdout)

    def test_seconds_vs_digit_count(self):
        src_ok = (
            'current time as t\n  "UTC"\n'
            'format a time\n  from t\n  "%Y"\n'
        )
        _, r1 = self.compile_and_run(src_ok)
        self.assertEqual(r1.returncode, 0, r1.stderr)
        self.assertEqual(len(r1.stdout.strip()), 4)
        self.assertTrue(r1.stdout.strip().isdigit())

        src_bad = (
            'name a value\n  digits\n  "1700000000"\n'
            'format a time\n  from digits\n  "%Y"\n'
        )
        c2 = self.compile_expect_fail(src_bad)
        self.assertIn("eligible time source", c2.stderr)

    def test_repeat_single_ref_multiline_and_controls(self):
        # Multiline single reference walks lines
        src = (
            'name a value\n  items\n  "a"\n'
            'name a value\n  items\n  "b"\n'
            'repeat\n  items\n  hand back a result\n    this item\n'
        )
        _, r = self.compile_and_run(src)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, b"a\nb\n")

        # Empty block failed yields 0 passes
        src_zero = (
            'repeat\n  block failed\n  hand back a result\n    "SHOULD_NOT_RUN"\n'
        )
        _, r0 = self.compile_and_run(src_zero)
        self.assertEqual(r0.returncode, 0, r0.stderr)
        self.assertEqual(r0.stdout, b"")

        # command status "0" yields 1 member "0"
        src_one = (
            'run a command\n  "true"\n'
            'repeat\n  command status\n  hand back a result\n    this item\n'
        )
        _, r1 = self.compile_and_run(src_one)
        self.assertEqual(r1.returncode, 0, r1.stderr)
        self.assertEqual(r1.stdout, b"0\n")

    def test_repeat_rejects_multiline_in_multivalue_group_before_any_pass(self):
        with tempfile.TemporaryDirectory(prefix="per47-d-ml-") as td:
            marker = Path(td) / "started.txt"
            src = (
                'name a value\n  multi\n  "one"\n'
                'name a value\n  multi\n  "two"\n'
                'repeat\n'
                '  "ok"\n'
                '  multi\n'
                f'  write a file\n    "{marker}"\n    "ran"\n'
            )
            _, r = self.compile_and_run(src, cwd=td)
            self.assertEqual(r.returncode, 1)
            self.assertFalse(marker.exists(), "pass 1 ran before rejecting multiline group value!")
            self.assertEqual(r.stderr, b"repeat could not use group member 2: embedded line break\n")

    def test_repeat_restores_outer_member(self):
        src = (
            'repeat\n'
            '  "outer1"\n'
            '  "outer2"\n'
            '  repeat\n'
            '    "in1"\n'
            '    hand back a result\n'
            '      this item\n'
            '  hand back a result\n'
            '    this item\n'
        )
        _, r = self.compile_and_run(src)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, b"in1\nouter1\nin1\nouter2\n")

    def test_as_suppresses_auto_display_only(self):
        src_auto = 'hand back a result as r\n  "explicit"\n'
        _, r1 = self.compile_and_run(src_auto)
        self.assertEqual(r1.returncode, 0)
        self.assertEqual(r1.stdout, b"explicit\n")

        src_sup = 'math as sum\n  2\n  3\n  add\n'
        _, r2 = self.compile_and_run(src_sup)
        self.assertEqual(r2.returncode, 0)
        self.assertEqual(r2.stdout, b"")

    def test_env_prefix_assignment_and_strip_lf(self):
        src = (
            'name a value\n  val\n  "hello"\n'
            'run a command\n'
            '  "/bin/sh"\n'
            '  "-c"\n'
            '  "printf %s:%s \\"$LIT\\" \\"$DYN\\""\n'
            '  environment\n'
            '    LIT="world"\n'
            '    DYN=val\n'
        )
        _, r = self.compile_and_run(src)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, b"world:hello")


class TestStageD4RetryAndPending(StageDTestBase):
    def test_retry_clean_second_attempt_restores_outer_name_and_discards_diag(self):
        with tempfile.TemporaryDirectory(prefix="per47-d-r1-") as td:
            flag = Path(td) / "once.flag"
            src = (
                'name a value\n  x\n  "initial"\n'
                'retry a step\n'
                '  2\n'
                '  do several in order and stop at the first failure\n'
                '    name a value\n'
                '      x\n'
                '      "dirty"\n'
                '    choose\n'
                f'      read a file\n        "{flag}"\n'
                '      --- on success\n'
                '      nothing\n'
                '      --- on missing\n'
                '      run a command\n'
                '        "sh"\n'
                '        "-c"\n'
                f'        "echo attempt1_out; printf 1 > {flag}; exit 7"\n'
                'hand back a result\n  x\n'
            )
            _, r = self.compile_and_run(src, cwd=td)
            self.assertEqual(r.returncode, 0, f"stderr={r.stderr!r}")
            # On attempt 2, x must start as "initial", then append "dirty" (NOT "initial\ndirty\ndirty"!)
            self.assertEqual(r.stdout, b"initial\ndirty\n")
            self.assertTrue(flag.exists())
            self.assertNotIn(b"attempt1_out", r.stdout)
            self.assertEqual(r.stderr, b"")

    def test_retry_exhaustion_restores_outer_name_and_reports_once(self):
        src = (
            'name a value\n  x\n  "orig"\n'
            'retry a step\n'
            '  2\n'
            '  do several in order and stop at the first failure\n'
            '    name a value\n'
            '      x\n'
            '      "mutated"\n'
            '    fail with a short message\n'
            '      "final_reason"\n'
            'hand back a result\n  x\n'
        )
        _, r = self.compile_and_run(src)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stdout, b"orig\n")
        self.assertEqual(r.stderr.count(b"final_reason"), 1, f"stderr={r.stderr!r}")

    def test_pending_command_status_and_overwrite_orphan(self):
        # Unhandled failing command followed by success still exits 1
        src_unhandled = (
            'run a command\n  "false"\n'
            'hand back a result\n  "after"\n'
        )
        _, r1 = self.compile_and_run(src_unhandled)
        self.assertEqual(r1.returncode, 1)
        self.assertEqual(r1.stdout, b"after\n")

        # Reading command status in choose clears it and exits 0
        src_handled = (
            'run a command\n  "false"\n'
            'choose\n'
            '  command status\n'
            '  ---\n'
            '  hand back a result\n    "zero"\n'
            '  ---\n'
            '  hand back a result\n    "nonzero"\n'
        )
        _, r2 = self.compile_and_run(src_handled)
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertEqual(r2.stdout, b"nonzero\n")

        # Overwriting live failed command status orphans it; handling the 2nd does NOT clear orphan
        src_orphan = (
            'run a command\n  "false"\n'
            'run a command\n  "false"\n'
            'choose\n'
            '  command status\n'
            '  ---\n'
            '  nothing\n'
            '  ---\n'
            '  hand back a result\n    "handled2"\n'
        )
        _, r3 = self.compile_and_run(src_orphan)
        self.assertEqual(r3.returncode, 1)
        self.assertEqual(r3.stdout, b"handled2\n")

    def test_block_failed_one_based_number(self):
        src = (
            'do several in order and stop at the first failure\n'
            '  hand back a result\n    "step1"\n'
            '  run a command\n    "false"\n'
            '  hand back a result\n    "step3"\n'
            'choose\n'
            '  block failed\n'
            '  ---\n'
            '  hand back a result\n    block failed\n'
            '  ---\n'
            '  hand back a result\n    "none"\n'
        )
        _, r = self.compile_and_run(src)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, b"step1\n2\n")



class TestStageD5ExtendedCoverage(StageDTestBase):
    def test_nested_retry_rollback(self):
        # Outer retry discards inner retry's outer-name mutation on outer attempt 1 failure.
        with tempfile.TemporaryDirectory(prefix="per47-d-nested-") as td:
            outer_flag = Path(td) / "outer.flag"
            src = (
                'name a value\n  x\n  "base"\n'
                'retry a step\n'
                '  2\n'
                '  do several in order and stop at the first failure\n'
                '    retry a step\n'
                '      2\n'
                '      name a value\n'
                '        x\n'
                '        "inner_mut"\n'
                '    choose\n'
                f'      read a file\n        "{outer_flag}"\n'
                '      --- on success\n'
                '      hand back a result\n'
                '        "SECOND"\n'
                '      --- on missing\n'
                '      run a command\n'
                '        "sh"\n'
                '        "-c"\n'
                f'        "printf 1 > {outer_flag}; exit 9"\n'
                'hand back a result\n  x\n'
            )
            _, r = self.compile_and_run(src, cwd=td)
            self.assertEqual(r.returncode, 0, f"stderr={r.stderr!r}")
            # If outer attempt 1's inner mutation had leaked, x would be base/inner_mut/inner_mut.
            self.assertEqual(r.stdout, b"SECOND\nbase\ninner_mut\n")
            self.assertEqual(r.stderr, b"")

    def test_raw_json_string_resembling_object(self):
        # A JSON string whose characters look like {"a":1} must stay a plain string.
        with tempfile.TemporaryDirectory(prefix="per47-d-json-") as td:
            jp = Path(td) / "data.json"
            import json as _json
            jp.write_text(_json.dumps({"s": '{"a":1}', "obj": {"a": 2}}) + "\n", encoding="utf-8")
            src = (
                f'read JSON as j\n  "{jp}"\n'
                'get one field as s\n  from j\n  "s"\n'
                'hand back a result\n  s\n'
                'choose\n'
                '  get one field\n    from s\n    "a"\n'
                '  --- on success\n'
                '  hand back a result\n    "WRONG_PARSED_OBJ"\n'
                '  --- on error\n'
                '  hand back a result\n    "STAYED_STRING"\n'
                'get one field as real_obj\n  from j\n  "obj"\n'
                'get one field as real_a\n  from real_obj\n  "a"\n'
                'hand back a result\n  real_a\n'
            )
            _, r = self.compile_and_run(src, cwd=td)
            self.assertEqual(r.returncode, 0, f"stderr={r.stderr!r}")
            lines = r.stdout.decode("utf-8").splitlines()
            self.assertEqual(lines, ['{"a":1}', "STAYED_STRING", "2"], r.stdout)
            self.assertIn(b"could not find a", r.stderr)

    def test_direct_command_status_retry_clean_and_exhausted(self):
        # Clean retry on direct command (token 23)
        with tempfile.TemporaryDirectory(prefix="per47-d-cmd-") as td:
            flag = Path(td) / "ok.flag"
            src_ok = (
                'retry a step\n'
                '  2\n'
                '  run a command\n'
                '    "sh"\n'
                '    "-c"\n'
                f'    "test -f {flag} || (touch {flag}; echo first_out; exit 17)"\n'
                'hand back a result\n'
                '  "AFTER"\n'
            )
            _, r1 = self.compile_and_run(src_ok, cwd=td)
            self.assertEqual(r1.returncode, 0, f"stderr={r1.stderr!r}")
            self.assertEqual(r1.stdout, b"AFTER\n")
            self.assertNotIn(b"first_out", r1.stdout)
            self.assertEqual(r1.stderr, b"")

            # Exhausted retry on direct command preserves final status 42
            src_ex = (
                'retry a step\n'
                '  2\n'
                '  run a command\n'
                '    "sh"\n'
                '    "-c"\n'
                '    "echo fail_cmd >&2; exit 42"\n'
                'choose\n'
                '  command status\n'
                '  ---\n'
                '  hand back a result\n'
                '    "zero"\n'
                '  ---\n'
                '  hand back a result\n'
                '    command status\n'
            )
            _, r2 = self.compile_and_run(src_ex, cwd=td)
            self.assertEqual(r2.returncode, 0, f"stderr={r2.stderr!r}")
            self.assertEqual(r2.stdout, b"42\n")
            self.assertEqual(r2.stderr.count(b"42"), 1, r2.stderr)

    def test_no_replay_active_blocks_retry_after_first_attempt(self):
        # Verify both do_retry branches (nested step and direct command token 23)
        # stop immediately after attempt 1 when no_replay_active increases.
        with tempfile.TemporaryDirectory(prefix="per47-d-nr-") as td:
            tdp = Path(td)
            src_c = (ROOT / "compiler/compose_runtime.c").read_text(encoding="utf-8")
            self.assertIn("no_replay_active == saved_no_replay", src_c)
            self.assertIn("no_replay_active > saved_no_replay", src_c)
            comp_copy = tdp / "companion_nr.c"
            comp_src = (ROOT / "compiler/companion.c").read_text(encoding="utf-8")
            comp_copy.write_text(
                comp_src.replace('#include "compose_runtime.c"', '#include "rt_nr.c"'),
                encoding="utf-8",
            )
            rt_patched = src_c.replace(
                "adopt_child(out, run_under(try_ctx, step->token, inner, last, out));",
                "hook_attempts++; if (hook_attempts == 1) no_replay_active++; "
                "adopt_child(out, run_under(try_ctx, step->token, inner, last, out));",
                1,
            ).replace(
                "if (do_command(inner, 0) != 0) {",
                "cmd_attempts++; if (cmd_attempts == 1) no_replay_active++; "
                "if (do_command(inner, 0) != 0) {",
                1,
            )
            self.assertNotEqual(rt_patched, src_c)
            rt_patched = "static int hook_attempts = 0;\nstatic int cmd_attempts = 0;\n" + rt_patched
            (tdp / "rt_nr.c").write_text(rt_patched, encoding="utf-8")
            c_src = "\n".join([
                "#define main perform_orig_main",
                f'#include "{comp_copy}"',
                "#undef main",
                "#include <stdio.h>",
                "#include <string.h>",
                "int main(void) {",
                "    struct cnode step, cnt, inner, msg, cmd;",
                "    struct cnode kids[2], ikids[1], ckids[1];",
                "    struct step_context ctx;",
                "    struct step_result out;",
                "    memset(&step, 0, sizeof step); memset(&cnt, 0, sizeof cnt);",
                "    memset(&inner, 0, sizeof inner); memset(&msg, 0, sizeof msg);",
                "    memset(&ctx, 0, sizeof ctx); memset(&out, 0, sizeof out);",
                '    cnt.kind = 1; cnt.tag = P906_TAG_QUOTED; cnt.role = 1; cnt.text = "3"; cnt.text_len = 1;',
                '    msg.kind = 1; msg.tag = P906_TAG_QUOTED; msg.role = 1; msg.text = "uncertain"; msg.text_len = 9;',
                "    ikids[0] = msg;",
                "    inner.kind = 3; inner.token = 28; inner.nkids = 1; inner.kids = ikids;",
                "    kids[0] = cnt; kids[1] = inner;",
                "    step.kind = 3; step.token = 29; step.nkids = 2; step.kids = kids;",
                "    ctx.catch_depth = 1; ctx.report = 1;",
                "    do_retry(&step, 1, &ctx, &out);",
                '    printf("nested=%d/%d/%d/%d ", hook_attempts, out.failed, out.retry_exhausted, no_replay_active);',
                "    no_replay_active = 0;",
                "    memset(&step, 0, sizeof step); memset(&cmd, 0, sizeof cmd);",
                "    memset(&inner, 0, sizeof inner); memset(&out, 0, sizeof out);",
                '    cmd.kind = 1; cmd.tag = P906_TAG_QUOTED; cmd.role = 1; cmd.text = "exit 7"; cmd.text_len = 6;',
                "    ckids[0] = cmd;",
                "    inner.kind = 3; inner.token = 23; inner.nkids = 1; inner.kids = ckids;",
                "    kids[0] = cnt; kids[1] = inner;",
                "    step.kind = 3; step.token = 29; step.nkids = 2; step.kids = kids;",
                "    do_retry(&step, 1, &ctx, &out);",
                '    printf("cmd=%d/%d/%d/%d\\n", cmd_attempts, out.failed, out.retry_exhausted, no_replay_active);',
                "    return 0;",
                "}",
            ]) + "\n"
            harness = tdp / "nr_main.c"
            harness.write_text(c_src, encoding="utf-8")
            exe = tdp / "nr_harness"
            c = subprocess.run(
                ["clang", "-I", str(ROOT / "compiler"), "-Wno-unused-function", str(harness), "-o", str(exe)],
                capture_output=True, text=True,
            )
            self.assertEqual(c.returncode, 0, c.stderr)
            r = subprocess.run([str(exe)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(r.stdout.strip(), "nested=1/1/1/1 cmd=1/1/1/1")
            self.assertEqual(r.stderr.count("uncertain"), 1, r.stderr)

    def test_form_a_and_b_e_containment(self):
        with tempfile.TemporaryDirectory(prefix="per47-d-forms-") as td:
            empty = Path(td) / "empty.txt"
            empty.write_text("", encoding="utf-8")
            missing = Path(td) / "nope.txt"
            adir = Path(td) / "sub"
            adir.mkdir()

            # A+X: empty file takes S (not X)
            src_ax_empty = (
                'choose\n'
                f'  read a file\n    "{empty}"\n'
                '  --- on success\n'
                '  hand back a result\n    "GOT_S"\n'
                '  --- on missing\n'
                '  hand back a result\n    "GOT_X"\n'
            )
            _, r1 = self.compile_and_run(src_ax_empty, cwd=td)
            self.assertEqual(r1.returncode, 0, r1.stderr)
            self.assertEqual(r1.stdout, b"GOT_S\n")
            self.assertEqual(r1.stderr, b"")

            # A+X: ENOENT takes X silently (zero stderr)
            src_ax_miss = (
                'choose\n'
                f'  read a file\n    "{missing}"\n'
                '  --- on success\n'
                '  hand back a result\n    "GOT_S"\n'
                '  --- on missing\n'
                '  hand back a result\n    "GOT_X"\n'
            )
            _, r2 = self.compile_and_run(src_ax_miss, cwd=td)
            self.assertEqual(r2.returncode, 0, r2.stderr)
            self.assertEqual(r2.stdout, b"GOT_X\n")
            self.assertEqual(r2.stderr, b"")

            # A+X: non-ENOENT (directory / EISDIR) escapes uncovered
            src_ax_dir = (
                'choose\n'
                f'  read a file\n    "{adir}"\n'
                '  --- on success\n'
                '  hand back a result\n    "GOT_S"\n'
                '  --- on missing\n'
                '  hand back a result\n    "GOT_X"\n'
                'hand back a result\n  "AFTER"\n'
            )
            _, r3 = self.compile_and_run(src_ax_dir, cwd=td)
            self.assertNotEqual(r3.returncode, 0, r3.stdout)
            self.assertNotIn(b"GOT_X", r3.stdout)
            self.assertNotIn(b"AFTER", r3.stdout)
            self.assertEqual(r3.stderr.count(b"could not read"), 1, r3.stderr)

            # A+X+E: directory (EISDIR) skips X and routes to E with reason once
            src_axe_dir = (
                'choose\n'
                f'  read a file\n    "{adir}"\n'
                '  --- on success\n'
                '  hand back a result\n    "GOT_S"\n'
                '  --- on missing\n'
                '  hand back a result\n    "GOT_X"\n'
                '  --- on error\n'
                '  hand back a result\n    "GOT_E"\n'
                'hand back a result\n  "AFTER"\n'
            )
            _, r4 = self.compile_and_run(src_axe_dir, cwd=td)
            self.assertEqual(r4.returncode, 0, r4.stderr)
            self.assertEqual(r4.stdout, b"GOT_E\nAFTER\n")
            self.assertEqual(r4.stderr.count(b"could not read"), 1, r4.stderr)

            # A+E: ENOENT routes to E with reason once
            src_ae_miss = (
                'choose\n'
                f'  read a file\n    "{missing}"\n'
                '  --- on success\n'
                '  hand back a result\n    "GOT_S"\n'
                '  --- on error\n'
                '  hand back a result\n    "GOT_E"\n'
                'hand back a result\n  "AFTER"\n'
            )
            _, r5 = self.compile_and_run(src_ae_miss, cwd=td)
            self.assertEqual(r5.returncode, 0, r5.stderr)
            self.assertEqual(r5.stdout, b"GOT_E\nAFTER\n")
            self.assertEqual(r5.stderr.count(b"could not read"), 1, r5.stderr)

            # B+E: test rejection routes to E (not M) with reason once and continues
            src_be = (
                'choose\n'
                f'  read a file\n    "{missing}"\n'
                '  ---\n'
                '  hand back a result\n    "GOT_H"\n'
                '  ---\n'
                '  hand back a result\n    "GOT_M"\n'
                '  --- on error\n'
                '  hand back a result\n    "GOT_E"\n'
                'hand back a result\n  "AFTER"\n'
            )
            _, r6 = self.compile_and_run(src_be, cwd=td)
            self.assertEqual(r6.returncode, 0, r6.stderr)
            self.assertEqual(r6.stdout, b"GOT_E\nAFTER\n")
            self.assertEqual(r6.stderr.count(b"could not read"), 1, r6.stderr)

    def test_listener_reply_containment_and_500(self):
        import socket, time, urllib.request, urllib.error
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()
        src = (
            'listen for HTTP\n'
            f'  {port}\n'
            '  GET\n'
            '  "/ok"\n'
            '  do several in order and stop at the first failure\n'
            '    choose\n'
            '      read a file\n        "/nonexistent-per47-listener-ok"\n'
            '      --- on success\n'
            '      hand back a result\n        "nope"\n'
            '      --- on missing\n'
            '      hand back a result\n        "contained_ok"\n'
            '  GET\n'
            '  "/boom"\n'
            '  fail with a short message\n'
            '    "listener_boom"\n'
        )
        with tempfile.TemporaryDirectory(prefix="per47-d-http-") as td:
            exe = self.compile_to_exe(src, cwd=td)
            proc = subprocess.Popen(
                [str(exe)], cwd=td, stdout=subprocess.PIPE, stderr=subprocess.PIPE
            )
            try:
                deadline = time.time() + 5.0
                ok_body = None
                while time.time() < deadline:
                    try:
                        with urllib.request.urlopen(f"http://127.0.0.1:{port}/ok", timeout=1) as resp:
                            self.assertEqual(resp.status, 200)
                            ok_body = resp.read()
                            break
                    except Exception:
                        time.sleep(0.05)
                self.assertEqual(ok_body, b"contained_ok\n")
                with self.assertRaises(urllib.error.HTTPError) as cm:
                    urllib.request.urlopen(f"http://127.0.0.1:{port}/boom", timeout=2)
                self.assertEqual(cm.exception.code, 500)
                err_body = cm.exception.read()
                self.assertIn(b"listener_boom", err_body)
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=3)
                if proc.stdout:
                    proc.stdout.close()
                if proc.stderr:
                    proc.stderr.close()

    def test_repeat_alternating_csv_headers_and_lf_sep(self):
        with tempfile.TemporaryDirectory(prefix="per47-d-repcsv-") as td:
            c1 = Path(td) / "c1.csv"
            c1.write_text("id,name\n1,alice\n2,bob\n", encoding="utf-8")
            src = (
                f'read a table as t1\n  "{c1}"\n'
                'repeat\n'
                '  t1\n'
                '  read a table\n'
                '    column\n'
                '    "name"\n'
                '    this item\n'
            )
            _, r = self.compile_and_run(src, cwd=td)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(r.stdout, b"alice\nbob\n")


class TestStageD6Round1Regressions(StageDTestBase):
    def assert_bad_plan(self, raw: bytes, msg: str, check_no_file=None):
        r = self.run_raw_plan(raw)
        self.assertEqual(r.returncode, 1, f"{msg}: expected rc=1 got {r.returncode} stderr={r.stderr!r}")
        self.assertEqual(r.stderr, b"invalid Perform plan\n", f"{msg}: wrong stderr={r.stderr!r}")
        self.assertEqual(r.stdout, b"", f"{msg}: unexpected stdout={r.stdout!r}")
        if check_no_file is not None:
            self.assertFalse(Path(check_no_file).exists(), f"{msg}: side effect file created!")

    def test_malformed_choose_layout_and_reserved_slot_no_side_effects(self):
        with tempfile.TemporaryDirectory(prefix="per47-d-r1mal-") as td:
            target = Path(td) / "nope.txt"
            prior_write = _step(1, 1, 8, 0, 0, [
                _op(2, 3, 2, 1, payload=str(target).encode("utf-8")),
                _op(3, 3, 1, 1, payload=b"boom"),
            ])
            bad_choose = _step(4, 1, 1, 0, 0, [
                _op(5, 3, 1, 1, payload=b"yes"),
                _sep(6, 1, 1),
                _step(7, 3, 6, 0, 0, [_op(8, 3, 1, 1, payload=b"a")]),
                _sep(9, 1, 2),
                _step(10, 3, 6, 0, 0, [_op(11, 3, 1, 1, payload=b"b")]),
            ])
            self.assert_bad_plan(_plan([], [prior_write, bad_choose]), "bad choose seps", check_no_file=target)
            bad_e = _step(4, 1, 1, 1, 0, [
                _op(5, 3, 1, 1, payload=b"yes"),
                _sep(6, 1, 0),
                _step(7, 3, 6, 0, 0, [_op(8, 3, 1, 1, payload=b"a")]),
                _sep(9, 1, 0),
                _step(10, 3, 6, 0, 0, [_op(11, 3, 1, 1, payload=b"b")]),
            ])
            self.assert_bad_plan(_plan([], [prior_write, bad_e]), "bad choose form 1 seps", check_no_file=target)
            bad_sep = _step(1, 1, 6, 0, 0, [_op(2, 3, 1, 1, payload=b"x"), _sep(3, 3, 0)])
            self.assert_bad_plan(_plan([], [prior_write, bad_sep]), "sep under op 6", check_no_file=target)
            bad_w = _step(1, 1, 8, 1, 0, [
                _op(2, 3, 2, 1, payload=str(target).encode("utf-8")),
                _op(3, 3, 1, 1, payload=b"x"),
            ])
            self.assert_bad_plan(_plan([], [prior_write, bad_w]), "op 8 form 1 missing marker", check_no_file=target)
            bad_49 = _step(1, 1, 49, 0, 0, [
                _op(2, 3, 1, 1, payload=b"a"),
                _op(3, 3, 8, 5, slot=1),
            ])
            self.assert_bad_plan(_plan([b"s"], [prior_write, bad_49]), "op 49 quoted operand", check_no_file=target)
            ok_step = _step(1, 1, 6, 0, 0, [_op(2, 3, 1, 1, payload=b"hi")])
            for rname in (b"choose", b"repeat", b"last", b"as", b"from"):
                self.assert_bad_plan(_plan([rname], [prior_write, ok_step]), f"reserved slot {rname!r}", check_no_file=target)
            import sys
            sys.path.insert(0, str(ROOT / "compiler"))
            import compose as cmp_mod
            with self.assertRaises(cmp_mod.PlanError):
                cmp_mod._compact_slots([{"as_slot": 1}], {1: "choose"})

    def test_form_b_d379_holding_values(self):
        # Locked spec §F2: false is only empty, ASCII spaces/tabs, or exact "no", "0", "false".
        cases = [
            ('"ready"', b"HOLD\n"),
            ('"No"', b"HOLD\n"),
            ('"00"', b"HOLD\n"),
            ('"FALSE"', b"HOLD\n"),
            ('1', b"HOLD\n"),
            ('""', b"MISS\n"),
            ('"   \t "', b"MISS\n"),
            ('"no"', b"MISS\n"),
            ('"0"', b"MISS\n"),
            ('"false"', b"MISS\n"),
        ]
        for expr, want in cases:
            src = (
                "choose\n"
                f"  {expr}\n"
                "  ---\n"
                '  hand back a result\n    "HOLD"\n'
                "  ---\n"
                '  hand back a result\n    "MISS"\n'
            )
            _, r = self.compile_and_run(src)
            self.assertEqual(r.returncode, 0, f"{expr}: {r.stderr}")
            self.assertEqual(r.stdout, want, f"{expr}: got {r.stdout!r} want {want!r}")

    def test_form_a_direct_compare_publishes_and_restores_on_error(self):
        src_ok = (
            "choose\n"
            "  compare as pred\n"
            '    "a"\n'
            '    "a"\n'
            "    equal\n"
            "  ---\n"
            "  hand back a result\n    pred\n"
            "  ---\n"
            '  hand back a result\n    "BAD"\n'
        )
        _, r1 = self.compile_and_run(src_ok)
        self.assertEqual(r1.returncode, 0, r1.stderr)
        self.assertEqual(r1.stdout, b"yes\n")

        src_err = (
            'name a value\n  x\n  "outer"\n'
            "choose\n"
            "  compare\n"
            "    read a file\n"
            '      "/nonexistent-per47-cmp-err"\n'
            '    "2"\n'
            "    greater than\n"
            "  ---\n"
            '  hand back a result\n    "YES"\n'
            "  ---\n"
            '  hand back a result\n    "NO"\n'
            "  --- on error\n"
            "  hand back a result\n    x\n"
        )
        _, r2 = self.compile_and_run(src_err)
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertEqual(r2.stdout, b"outer\n")

    def test_choose_direct_step_test_preserves_raw_json_and_csv_header(self):
        with tempfile.TemporaryDirectory(prefix="per47-d-chmeta-") as td:
            jf = Path(td) / "str.json"
            jf.write_text('{"k":"{\\"a\\":1}"}', encoding="utf-8")
            src_j = (
                f'read JSON as doc\n  "{jf}"\n'
                "choose\n"
                "  get one field\n"
                "    from doc\n"
                '    "k"\n'
                "  --- on success\n"
                "  get one field\n"
                "    from last\n"
                '    "a"\n'
                "  --- on error\n"
                '  hand back a result\n    "ERR"\n'
            )
            _, rj = self.compile_and_run(src_j, cwd=td)
            self.assertEqual(rj.returncode, 1, rj.stdout)
            self.assertEqual(rj.stdout, b"")

            cf = Path(td) / "t.csv"
            cf.write_text("id,name\n1,alice\n", encoding="utf-8")
            src_c = (
                "choose\n"
                "  read a table\n"
                f'    "{cf}"\n'
                "  --- on success\n"
                "  read a table\n"
                "    column\n"
                '    "name"\n'
                "    last\n"
                "  --- on error\n"
                '  hand back a result\n    "ERR"\n'
            )
            _, rc = self.compile_and_run(src_c, cwd=td)
            self.assertEqual(rc.returncode, 0, rc.stderr)
            self.assertEqual(rc.stdout, b"alice\n")

    def test_repeat_pass_start_last_is_member_and_unprocessed_not_emitted(self):
        with tempfile.TemporaryDirectory(prefix="per47-d-repstart-") as td:
            lf = Path(td) / "items.txt"
            lf.write_text("a\nb\nc\n", encoding="utf-8")
            src_count = (
                f'read a file as items\n  "{lf}"\n'
                "repeat\n"
                "  items\n"
                "  count\n"
                '    "count of a"\n'
            )
            _, r1 = self.compile_and_run(src_count, cwd=td)
            self.assertEqual(r1.returncode, 0, r1.stderr)
            self.assertEqual(r1.stdout, b"1\n0\n0\n")

            src_pass = (
                f'read a file as items\n  "{lf}"\n'
                "repeat\n"
                "  items\n"
                "  hand back a result\n"
                "    last\n"
            )
            _, r2 = self.compile_and_run(src_pass, cwd=td)
            self.assertEqual(r2.returncode, 0, r2.stderr)
            self.assertEqual(r2.stdout, b"a\nb\nc\n")

            src_two = (
                f'read a file as items\n  "{lf}"\n'
                "repeat\n"
                "  items\n"
                "  name a value\n"
                "    tmp\n"
                "    this item\n"
            )
            _, r3 = self.compile_and_run(src_two, cwd=td)
            self.assertEqual(r3.returncode, 0, r3.stderr)
            self.assertEqual(r3.stdout, b"")

            src_one = (
                f'read a file as items\n  "{lf}"\n'
                "repeat\n"
                "  items\n"
                '  name a value\n    tmp\n    "fixed"\n'
            )
            _, r4 = self.compile_and_run(src_one, cwd=td)
            self.assertEqual(r4.returncode, 0, r4.stderr)
            self.assertEqual(r4.stdout, b"")

    def test_repeat_json_array_and_jsonl_members(self):
        with tempfile.TemporaryDirectory(prefix="per47-d-jarr-") as td:
            ja = Path(td) / "arr.json"
            ja.write_text('[{"k": 1}, {"k": 2}]', encoding="utf-8")
            src_arr = (
                f'read JSON as arr\n  "{ja}"\n'
                "repeat\n"
                "  arr\n"
                "  get one field\n"
                "    from this item\n"
                '    "k"\n'
            )
            _, r1 = self.compile_and_run(src_arr, cwd=td)
            self.assertEqual(r1.returncode, 0, r1.stderr)
            self.assertEqual(r1.stdout, b"1\n2")

            _, quiet = self.compile_and_run(src_arr.replace("  get one field\n", "  get one field as field\n"), cwd=td)
            self.assertEqual(quiet.returncode, 0, quiet.stderr)
            self.assertEqual(quiet.stdout, b"")

            jl = Path(td) / "rows.jsonl"
            jl.write_text('{"k": "a"}\n{"k": "b"}\n', encoding="utf-8")
            src_jl = (
                f'read JSON as rows\n  lines\n  "{jl}"\n'
                "repeat\n"
                "  rows\n"
                "  get one field\n"
                "    from this item\n"
                '    "k"\n'
            )
            _, r2 = self.compile_and_run(src_jl, cwd=td)
            self.assertEqual(r2.returncode, 0, r2.stderr)
            self.assertEqual(r2.stdout, b"a\nb")

    def test_parallel_inside_repeat_seeds_own_member(self):
        with tempfile.TemporaryDirectory(prefix="per47-d-par-") as td:
            ja = Path(td) / "items.json"
            ja.write_text('[{"k": "P1"}, {"k": "P2"}]', encoding="utf-8")
            src = (
                f'read JSON as items\n  "{ja}"\n'
                "repeat\n"
                '  "OUTER"\n'
                "  do several at once\n"
                "    2\n"
                "    repeat\n"
                "      items\n"
                "      get one field\n"
                "        from this item\n"
                '        "k"\n'
            )
            _, r = self.compile_and_run(src, cwd=td)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(sorted(r.stdout.decode().splitlines()), ["P1", "P2"])
            self.assertNotIn(b"OUTER", r.stdout)

    def test_block_and_pass_local_slots_cleared_and_operand_restores_slot(self):
        # 7a. New block-local slot created inside do-in-order is cleared at block exit.
        blk = _step(1, 1, 31, 0, 0, [
            _step(2, 3, 4, 0, 0, [
                _op(3, 5, 7, 9, slot=1),
                _op(4, 5, 1, 1, payload=b"blk_local"),
            ]),
        ])
        recreate = _step(5, 1, 4, 0, 0, [
            _op(6, 3, 7, 9, slot=1),
            _op(7, 3, 1, 1, payload=b"fresh"),
        ])
        emit = _step(8, 1, 6, 0, 0, [_op(9, 3, 1, 5, slot=1)])
        r_blk = self.run_raw_plan(_plan([b"loc"], [blk, recreate, emit]))
        self.assertEqual(r_blk.returncode, 0, r_blk.stderr)
        self.assertEqual(r_blk.stdout, b"fresh\n")

        # 7b. Pass-local slot in repeat is cleared after each pass.
        rep_s = _step(1, 1, 2, 0, 0, [
            _op(2, 3, 22, 1, payload=b"a"),
            _op(3, 3, 22, 1, payload=b"b"),
            _step(4, 3, 4, 0, 0, [
                _op(5, 5, 7, 9, slot=1),
                _op(6, 5, 1, 4),
            ]),
            _step(7, 3, 6, 0, 0, [_op(8, 5, 1, 5, slot=1)]),
        ])
        r_pass = self.run_raw_plan(_plan([b"ploc"], [rep_s]))
        self.assertEqual(r_pass.returncode, 0, r_pass.stderr)
        self.assertEqual(r_pass.stdout, b"a\nb\n")

        # 7c. Ordinary operand restores outer name_slots after nested step operand runs.
        init_x = _step(1, 1, 4, 0, 0, [
            _op(2, 3, 7, 9, slot=1),
            _op(3, 3, 1, 1, payload=b"outer"),
        ])
        mut_operand = _step(4, 1, 31, 0, 0, [
            _step(5, 3, 4, 0, 0, [
                _op(6, 5, 7, 9, slot=1),
                _op(7, 5, 1, 1, payload=b"mut"),
            ]),
            _step(8, 3, 6, 0, 0, [_op(9, 5, 1, 1, payload=b"val")]),
        ])
        use_op = _step(10, 1, 5, 0, 0, [
            mut_operand,
            _op(13, 3, 1, 1, payload=b"val"),
            _op(14, 3, 9, 8, payload=b"equal"),
        ])
        emit_cmp = _step(15, 1, 6, 0, 0, [_op(16, 3, 1, 3)])
        check_x = _step(11, 1, 6, 0, 0, [_op(12, 3, 1, 5, slot=1)])
        r_op = self.run_raw_plan(_plan([b"x"], [init_x, use_op, emit_cmp, check_x]))
        self.assertEqual(r_op.returncode, 0, r_op.stderr)
        self.assertEqual(r_op.stdout, b"yes\nouter\n")

    def test_repeat_multivalue_embedded_nul_rejected(self):
        with tempfile.TemporaryDirectory(prefix="per47-d-nul-") as td:
            f = Path(td) / "nul.bin"
            f.write_bytes(b"a\x00b")
            src = (
                f'read a file as raw\n  "{f}"\n'
                "repeat\n"
                '  "ok"\n'
                "  raw\n"
                "  hand back a result\n"
                "    this item\n"
            )
            _, r = self.compile_and_run(src, cwd=td)
            self.assertEqual(r.returncode, 1)
            self.assertEqual(r.stderr, b"repeat could not use group member 2: zero byte\n")

    def test_retry_exhaustion_emits_only_final_reason(self):
        src = (
            "retry a step\n"
            "  2\n"
            "  do several in order and stop at the first failure\n"
            "    name a value\n"
            "      tmp\n"
            '      "v"\n'
            "    fail with a short message\n"
            '      "boom_once"\n'
        )
        _, r = self.compile_and_run(src)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stderr.count(b"boom_once"), 1, r.stderr)

    def test_non_enoent_escape_inside_catcher(self):
        with tempfile.TemporaryDirectory(prefix="per47-d-adir-") as td:
            adir = Path(td) / "subdir"
            adir.mkdir()
            src = (
                "do several in order and stop at the first failure\n"
                "  choose\n"
                f'    read a file\n      "{adir}"\n'
                "    --- on success\n"
                '    hand back a result\n      "OK"\n'
                "    --- on missing\n"
                '    hand back a result\n      "MISS"\n'
                "  hand back a result\n"
                '    "AFTER"\n'
            )
            _, r = self.compile_and_run(src, cwd=td)
            self.assertEqual(r.returncode, 1, r.stdout)
            self.assertEqual(r.stdout, b"")
            self.assertEqual(r.stderr.count(b"could not read"), 1, r.stderr)


class TestStageD7Round2Regressions(StageDTestBase):
    def assert_bad_plan(self, raw: bytes, msg: str, check_no_file=None):
        r = self.run_raw_plan(raw)
        self.assertEqual(r.returncode, 1, f"{msg}: expected rc=1 got {r.returncode} stderr={r.stderr!r}")
        self.assertEqual(r.stderr, b"invalid Perform plan\n", f"{msg}: wrong stderr={r.stderr!r}")
        self.assertEqual(r.stdout, b"", f"{msg}: unexpected stdout={r.stdout!r}")
        if check_no_file is not None:
            self.assertFalse(Path(check_no_file).exists(), f"{msg}: side effect file created!")

    def test_replace_split_join_and_mail_validate_and_run(self):
        # Split with multiple preceding values inserts LF between them (§15)
        src_split = (
            "split and join lines\n"
            '  "a,b"\n'
            '  "c,d"\n'
            "  ---\n"
            '  ","\n'
        )
        _, rs = self.compile_and_run(src_split)
        self.assertEqual(rs.returncode, 0, rs.stderr)
        self.assertEqual(rs.stdout, b"a\nb\nc\nd\n")

        # Join without dashes
        src_join = (
            "split and join lines\n"
            '  "a"\n'
            '  "b"\n'
        )
        _, rj = self.compile_and_run(src_join)
        self.assertEqual(rj.returncode, 0, rj.stderr)
        self.assertEqual(rj.stdout, b"a\nb\n")

        # Replace text with --- separator
        src_rep = (
            'hand back a result\n  "hello world"\n'
            "replace text\n"
            '  "world"\n'
            "  ---\n"
            '  "perform"\n'
        )
        _, rr = self.compile_and_run(src_rep)
        self.assertEqual(rr.returncode, 0, rr.stderr)
        self.assertEqual(rr.stdout, b"hello world\nhello perform\n")

        # Valid send mail P906 plan passes pre-effect validation (no invalid Perform plan)
        mail = _step(1, 1, 51, 0, 0, [
            _op(2, 3, 1, 1, payload=b"smtp.example.invalid"),
            _op(3, 3, 1, 1, payload=b"587"),
            _op(4, 3, 1, 1, payload=b"from@example.invalid"),
            _op(5, 3, 1, 1, payload=b"to@example.invalid"),
            _op(6, 3, 8, 5, slot=1),
            _sep(7, 1, 0),
            _op(8, 3, 1, 1, payload=b"body"),
        ])
        pw = _step(1, 1, 4, 0, 0, [_op(2, 3, 7, 9, slot=1), _op(3, 3, 1, 1, payload=b"pw")])
        rm = self.run_raw_plan(_plan([b"pw"], [pw, mail]))
        self.assertNotEqual(rm.stderr, b"invalid Perform plan\n", f"mail rejected as invalid plan: {rm.stderr!r}")

    def test_parallel_worker_preserves_captures_zone_and_skips_unprocessed_seed(self):
        # Captures survive later match in parallel worker
        src_cap = (
            'name a value\n  s1\n  "a(b)c"\n'
            "match a pattern as m\n"
            "  search\n"
            '  "a\\((.)\\)c"\n'
            "  s1\n"
            'name a value\n  s2\n  "x(y)z"\n'
            "match a pattern as other\n"
            "  search\n"
            '  "x\\((.)\\)z"\n'
            "  s2\n"
            "do several at once\n"
            "  2\n"
            "  repeat\n"
            "    m\n"
            "    hand back a result\n"
            "      last.1\n"
        )
        _, rc = self.compile_and_run(src_cap)
        self.assertEqual(rc.returncode, 0, rc.stderr)
        self.assertEqual(rc.stdout, b"b\n")

        # Unprocessed seed in parallel worker emits nothing (§G2)
        src_unproc = (
            "do several at once\n"
            "  2\n"
            "  repeat\n"
            '    "SHOULD_NOT_EMIT"\n'
            "    name a value\n"
            "      tmp\n"
            "      this item\n"
        )
        _, ru = self.compile_and_run(src_unproc)
        self.assertEqual(ru.returncode, 0, ru.stderr)
        self.assertEqual(ru.stdout, b"")

    def test_empty_and_nul_path_in_choose_take_error_not_missing(self):
        src_empty = (
            'name a value\n  p\n  ""\n'
            "choose\n"
            "  read a file\n"
            "    p\n"
            "  --- on success\n"
            '  hand back a result\n    "OK"\n'
            "  --- on missing\n"
            '  hand back a result\n    "MISSING"\n'
            "  --- on error\n"
            '  hand back a result\n    "ERROR"\n'
        )
        _, r1 = self.compile_and_run(src_empty)
        self.assertEqual(r1.returncode, 0, r1.stderr)
        self.assertEqual(r1.stdout, b"ERROR\n")

        with tempfile.TemporaryDirectory(prefix="per47-d-nulpath-") as td:
            f = Path(td) / "nulpath.bin"
            f.write_bytes(b"/tmp/foo\x00bar")
            src_nul = (
                f'read a file as np\n  "{f}"\n'
                "choose\n"
                "  read a file\n"
                "    np\n"
                "  --- on success\n"
                '  hand back a result\n    "OK"\n'
                "  --- on missing\n"
                '  hand back a result\n    "MISSING"\n'
                "  --- on error\n"
                '  hand back a result\n    "ERROR"\n'
            )
            _, r2 = self.compile_and_run(src_nul, cwd=td)
            self.assertEqual(r2.returncode, 0, r2.stderr)
            self.assertEqual(r2.stdout, b"ERROR\n")

    def test_name_a_value_empty_append_and_empty_seed_takes_kind(self):
        # Appending empty bytes to nonempty value adds NO LF (§E2)
        src_empty = (
            'name a value\n  acc\n  "abc"\n'
            'name a value\n  acc\n  ""\n'
            "hand back a result\n  acc\n"
        )
        _, r1 = self.compile_and_run(src_empty)
        self.assertEqual(r1.returncode, 0, r1.stderr)
        self.assertEqual(r1.stdout, b"abc\n")

        # Empty seed receiving JSON string resembling object preserves raw_json kind (§E2)
        with tempfile.TemporaryDirectory(prefix="per47-d-seedkind-") as td:
            jp = Path(td) / "s.json"
            jp.write_text('{"s":"{\\"a\\":1}"}', encoding="utf-8")
            src_seed = (
                'name a value\n  acc\n  ""\n'
                f'read JSON as doc\n  "{jp}"\n'
                'get one field as v\n  from doc\n  "s"\n'
                "name a value\n  acc\n  v\n"
                "choose\n"
                "  get one field\n"
                "    from acc\n"
                '    "a"\n'
                "  --- on success\n"
                '  hand back a result\n    "WRONG_OBJ"\n'
                "  --- on error\n"
                '  hand back a result\n    "KEPT_KIND"\n'
            )
            _, r2 = self.compile_and_run(src_seed, cwd=td)
            self.assertEqual(r2.returncode, 0, r2.stderr)
            self.assertEqual(r2.stdout, b"KEPT_KIND\n")

    def test_r2_malformed_from_arity_sep_dest_and_roles(self):
        with tempfile.TemporaryDirectory(prefix="per47-d-r2mal-") as td:
            target = Path(td) / "nope.txt"
            prior_write = _step(1, 1, 8, 0, 0, [
                _op(2, 3, 2, 1, payload=str(target).encode("utf-8")),
                _op(3, 3, 1, 1, payload=b"boom"),
            ])
            # sourcePresent on op 6 (not in FROM_PERMITTED)
            bad_from = _step(4, 1, 6, 0, 0, [_op(5, 3, 1, 1, payload=b"x")], source=_op(4, 3, 1, 1, payload=b"s"))
            self.assert_bad_plan(_plan([], [prior_write, bad_from]), "from on op 6", check_no_file=target)
            # Arity violations: op 10 with 0 kids, op 7 with 2 kids
            bad_10 = _step(4, 1, 10, 0, 0, [])
            self.assert_bad_plan(_plan([], [prior_write, bad_10]), "op 10 arity 0", check_no_file=target)
            bad_7 = _step(4, 1, 7, 0, 0, [_op(5, 3, 2, 1, payload=b"a"), _op(6, 3, 2, 1, payload=b"b")])
            self.assert_bad_plan(_plan([], [prior_write, bad_7]), "op 7 arity 2", check_no_file=target)
            # Op 15 form 0 (join) with separator; form 1 (split) without separator
            bad_join = _step(4, 1, 15, 0, 0, [_op(5, 3, 1, 1, payload=b"a"), _sep(6, 1, 0), _op(7, 3, 1, 1, payload=b"b")])
            self.assert_bad_plan(_plan([], [prior_write, bad_join]), "join with sep", check_no_file=target)
            bad_split = _step(4, 1, 15, 1, 0, [_op(5, 3, 1, 1, payload=b"a"), _op(6, 3, 19, 1, payload=b",")])
            self.assert_bad_plan(_plan([], [prior_write, bad_split]), "split without sep", check_no_file=target)
            # TAG_DEST outside destination position (op 6 child 0)
            bad_dest = _step(4, 1, 6, 0, 0, [_op(5, 3, 1, 9, slot=1)])
            self.assert_bad_plan(_plan([b"d"], [prior_write, bad_dest]), "TAG_DEST in op 6", check_no_file=target)
            # Choose form 2 (on missing) with non-op-7 test
            bad_miss = _step(4, 1, 1, 2, 0, [
                _op(5, 3, 1, 1, payload=b"yes"),
                _sep(6, 1, 1),
                _step(7, 3, 6, 0, 0, [_op(8, 3, 1, 1, payload=b"a")]),
                _sep(9, 1, 2),
                _step(10, 3, 6, 0, 0, [_op(11, 3, 1, 1, payload=b"b")]),
            ])
            self.assert_bad_plan(_plan([], [prior_write, bad_miss]), "choose form 2 non-op-7", check_no_file=target)
            # Encoder role checks for op 15, 46, 50
            import sys
            sys.path.insert(0, str(ROOT / "compiler"))
            import compose as cmp_mod
            self.assertEqual(cmp_mod._child_role(46, 0, 0, {"leaf_kind": "number"}, 1), cmp_mod.ROLE_POS)
            self.assertEqual(cmp_mod._child_role(50, 0, 0, {"leaf_kind": "number"}, 2), cmp_mod.ROLE_POS)
            self.assertEqual(cmp_mod._child_role(50, 0, 1, {"leaf_kind": "quoted"}, 2), cmp_mod.ROLE_VALUE)
            self.assertEqual(cmp_mod._child_role(15, 0, 1, {"leaf_kind": "quoted"}, 2), cmp_mod.ROLE_VALUE)
            self.assertEqual(cmp_mod._child_role(15, 1, 0, {"leaf_kind": "quoted"}, 3), cmp_mod.ROLE_VALUE)
            self.assertEqual(cmp_mod._child_role(15, 1, 2, {"leaf_kind": "quoted"}, 3), cmp_mod.ROLE_DELIM)


class TestStageD8Round3Regressions(StageDTestBase):
    def assert_bad_plan(self, raw: bytes, msg: str):
        r = self.run_raw_plan(raw)
        self.assertEqual(r.returncode, 1, f"{msg}: expected rc=1 got {r.returncode} stderr={r.stderr!r}")
        self.assertEqual(r.stderr, b"invalid Perform plan\n", f"{msg}: wrong stderr={r.stderr!r}")
        self.assertEqual(r.stdout, b"", f"{msg}: unexpected stdout={r.stdout!r}")

    def test_program_arguments_raw_and_switches_end_to_end(self):
        # Switch form: odd index destination tag 9, slots published
        src_sw = (
            "program arguments\n"
            '  "-c --color"\n'
            "  value as color\n"
            '  "-d --dance"\n'
            "  yes or no as dance\n"
            "hand back a result\n"
            "  color\n"
            "hand back a result\n"
            "  dance\n"
        )
        _, r1 = self.compile_and_run(src_sw, args=("-c", "blue", "-d"))
        self.assertEqual(r1.returncode, 0, r1.stderr)
        self.assertEqual(r1.stdout, b"blue\nyes\n")

        # Raw form: no children returns application args as members
        src_raw = (
            "program arguments\n"
            "hand back a result\n"
            "  last\n"
        )
        _, r2 = self.compile_and_run(src_raw, args=("hello", "world"))
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertEqual(r2.stdout, b"hello\nworld\n")

    def test_hash_stored_path_with_trailing_lf(self):
        import hashlib as _hl
        with tempfile.TemporaryDirectory(prefix="per47-d-hash-") as td:
            f = Path(td) / "note.txt"
            f.write_bytes(b"perform\n")
            want = _hl.sha256(b"perform\n").hexdigest().encode("ascii") + b"\n"
            src = (
                f'hand back a result as p\n  "{f}"\n'
                "hash\n"
                "  p\n"
            )
            _, r = self.compile_and_run(src, cwd=td)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertTrue(r.stdout.endswith(want), f'stdout={r.stdout!r} want_suffix={want!r}')

    def test_stage_e_forms_rejected_before_linking(self):
        # Stage E implements all four forms; confirm they compile cleanly now.
        import importlib.util as _ilu
        for label, src in (
            ("stdin", "read a file\n  standard input\n"),
            ("exact bytes", 'write a file\n  exact bytes\n  "/tmp/x"\n  "y"\n'),
            ("in place", 'read a file\n  "/tmp/x"\nreplace text\n  in place\n  "a"\n  ---\n  "b"\n'),
            ("numeric sort", 'split and join lines\n  "2"\n  "1"\nsort lines\n  smallest first\n'),
        ):
            with tempfile.TemporaryDirectory(prefix="per47-d-se-") as _td:
                _p = Path(_td) / "job.perform"
                _p.write_text(src, encoding="utf-8")
                _c = subprocess.run(
                    [sys.executable, str(ROOT / "compiler" / "compile.py"), str(_p)],
                    cwd=_td, capture_output=True, text=True,
                )
                self.assertEqual(_c.returncode, 0, f"{label}: {_c.stderr!r}")
                self.assertEqual(_c.stdout, "", f"{label}: {_c.stdout!r}")

    def test_r3_malformed_op57_tag10_pairs_markers_and_roles(self):
        # Op 57: dest at even index, swapped roles, form 0 with kids, form 1 with 0 or 1 kid
        self.assert_bad_plan(_plan([b"c"], [_step(1, 1, 57, 1, 0, [
            _op(2, 3, 12, 9, slot=1, payload=b"value"),
            _op(3, 3, 13, 1, payload=b"-c"),
        ])]), "op 57 dest at even")
        self.assert_bad_plan(_plan([b"c"], [_step(1, 1, 57, 1, 0, [
            _op(2, 3, 13, 1, payload=b"-c"),
            _op(3, 3, 12, 9, slot=1, payload=b"value"),
        ])]), "op 57 swapped roles")
        self.assert_bad_plan(_plan([b"c"], [_step(1, 1, 57, 0, 0, [
            _op(2, 3, 12, 1, payload=b"-c"),
            _op(3, 3, 13, 9, slot=1, payload=b"value"),
        ])]), "op 57 form 0 with kids")
        self.assert_bad_plan(_plan([], [_step(1, 1, 57, 1, 0, [])]), "op 57 form 1 empty")
        # TAG_LABEL outside op 13
        self.assert_bad_plan(_plan([], [_step(1, 1, 6, 0, 0, [_op(2, 3, 11, 10, payload=b"lbl")])]), "TAG_LABEL in op 6")
        # Pair op 42 odd child count (5)
        self.assert_bad_plan(_plan([], [_step(1, 1, 42, 0, 0, [
            _op(2, 3, 2, 1, payload=b"p"),
            _op(3, 3, 1, 1, payload=b"v"),
            _op(4, 3, 1, 1, payload=b"k1"),
            _op(5, 3, 1, 1, payload=b"v1"),
            _op(6, 3, 1, 1, payload=b"k2"),
        ])]), "op 42 odd arity 5")
        # Exact bytes op 8 form 1 with only 1 child
        self.assert_bad_plan(_plan([], [_step(1, 1, 8, 1, 0, [_op(2, 3, 9, 8, payload=b"exact bytes")])]), "op 8 form 1 arity 1")
        # Quoted "exact bytes" with marker role rejected
        self.assert_bad_plan(_plan([], [_step(1, 1, 8, 1, 0, [
            _op(2, 3, 9, 1, payload=b"exact bytes"),
            _op(3, 3, 2, 1, payload=b"/tmp/x"),
            _op(4, 3, 1, 1, payload=b"y"),
        ])]), "op 8 form 1 quoted marker")
        # Op 34 form 0 with 3 children
        self.assert_bad_plan(_plan([], [_step(1, 1, 34, 0, 0, [
            _op(2, 3, 2, 1, payload=b"a"),
            _op(3, 3, 2, 1, payload=b"b"),
            _op(4, 3, 2, 1, payload=b"c"),
        ])]), "op 34 form 0 arity 3")
        # Encoder roles for op 48 and op 68
        import sys
        sys.path.insert(0, str(ROOT / "compiler"))
        import compose as cmp_mod
        self.assertEqual(cmp_mod._child_role(48, 0, 0, {"leaf_kind": "quoted"}, 1), cmp_mod.ROLE_PATH)
        self.assertEqual(cmp_mod._child_role(68, 0, 0, {"leaf_kind": "number"}, 3), cmp_mod.ROLE_POS)
        self.assertEqual(cmp_mod._child_role(68, 0, 1, {"leaf_kind": "quoted"}, 3), cmp_mod.ROLE_VALUE)


class TestStageD9Round4Regressions(StageDTestBase):
    def assert_bad_plan(self, raw: bytes, msg: str):
        r = self.run_raw_plan(raw)
        self.assertEqual(r.returncode, 1, f"{msg}: expected rc=1 got {r.returncode} stderr={r.stderr!r}")
        self.assertEqual(r.stderr, b"invalid Perform plan\n", f"{msg}: wrong stderr={r.stderr!r}")
        self.assertEqual(r.stdout, b"", f"{msg}: unexpected stdout={r.stdout!r}")

    def test_unfiltered_count_and_from_count(self):
        src = (
            'hand back a result\n  "a"\n  "b"\n'
            "count\n"
            "hand back a result\n  last\n"
        )
        _, r1 = self.compile_and_run(src)
        self.assertEqual(r1.returncode, 0, r1.stderr)
        self.assertTrue(r1.stdout.endswith(b"2\n"), r1.stdout)

        with tempfile.TemporaryDirectory(prefix="per47-d-cnt-") as td:
            f = Path(td) / "items.txt"
            f.write_text("x\ny\nz\n", encoding="utf-8")
            src_from = (
                f'read a file as items\n  "{f}"\n'
                "count\n"
                "  from items\n"
            )
            _, r2 = self.compile_and_run(src_from, cwd=td)
            self.assertEqual(r2.returncode, 0, r2.stderr)
            self.assertEqual(r2.stdout, b"3\n")

    def test_keep_lines_last_direction_stored_lf_and_bad_count_contained(self):
        with tempfile.TemporaryDirectory(prefix="per47-d-keep-") as td:
            f = Path(td) / "lines.txt"
            f.write_text("a\nb\nc\n", encoding="utf-8")
            src_last = (
                f'read a file\n  "{f}"\n'
                "keep lines\n"
                "  last\n"
                "  2\n"
            )
            _, r1 = self.compile_and_run(src_last, cwd=td)
            self.assertEqual(r1.returncode, 0, r1.stderr)
            self.assertEqual(r1.stdout, b"b\nc\n")

            src_stored = (
                'hand back a result as n\n  "2"\n'
                f'read a file\n  "{f}"\n'
                "keep lines\n"
                "  first\n"
                "  n\n"
            )
            _, r2 = self.compile_and_run(src_stored, cwd=td)
            self.assertEqual(r2.returncode, 0, r2.stderr)
            self.assertTrue(r2.stdout.endswith(b"a\nb\n"), r2.stdout)

            src_bad = (
                'hand back a result as bad\n  "nope"\n'
                "do several in order and stop at the first failure\n"
                f'  read a file\n    "{f}"\n'
                "  keep lines\n"
                "    first\n"
                "    bad\n"
                'hand back a result\n  "AFTER"\n'
            )
            _, r3 = self.compile_and_run(src_bad, cwd=td)
            self.assertEqual(r3.returncode, 1, r3.stderr)
            self.assertEqual(r3.stdout, b"nope\nAFTER\n")
            self.assertEqual(r3.stderr, b"keep lines could not use the count\n")

    def test_from_preserves_incoming_last_for_sibling_operands(self):
        src_rep = (
            'name a value\n  hay\n  "hello OLD world"\n'
            'hand back a result\n  "OLD"\n'
            "replace text\n"
            "  from hay\n"
            "  last\n"
            "  ---\n"
            '  "NEW"\n'
        )
        _, r1 = self.compile_and_run(src_rep)
        self.assertEqual(r1.returncode, 0, r1.stderr)
        self.assertEqual(r1.stdout, b"OLD\nhello NEW world")

        with tempfile.TemporaryDirectory(prefix="per47-d-from-") as td:
            f = Path(td) / "lines.txt"
            f.write_text("a\nb\nc\n", encoding="utf-8")
            src_keep = (
                f'read a file as data\n  "{f}"\n'
                'hand back a result\n  "2"\n'
                "keep lines\n"
                "  from data\n"
                "  first\n"
                "  last\n"
            )
            _, r2 = self.compile_and_run(src_keep, cwd=td)
            self.assertEqual(r2.returncode, 0, r2.stderr)
            self.assertTrue(r2.stdout.endswith(b"a\nb\n"), r2.stdout)

    def test_stored_lf_in_retry_replace_and_search(self):
        src_retry = (
            'hand back a result as n\n  "3"\n'
            "retry a step\n"
            "  n\n"
            '  run a command\n'
            '    "sh"\n'
            '    "-c"\n'
            '    "echo try >> tries.log; exit 1"\n'
        )
        with tempfile.TemporaryDirectory(prefix="per47-d-retlf-") as td:
            _, r1 = self.compile_and_run(src_retry, cwd=td)
            self.assertEqual(r1.returncode, 1)
            tries = (Path(td) / "tries.log").read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(tries), 3, tries)
        src_rep = (
            'hand back a result as old\n  "foo"\n'
            'hand back a result as new\n  "BAR"\n'
            'name a value\n  hay\n  "xfooy"\n'
            "replace text\n"
            "  from hay\n"
            "  old\n"
            "  ---\n"
            "  new\n"
        )
        _, r2 = self.compile_and_run(src_rep)
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertTrue(r2.stdout.endswith(b"xBARy"), r2.stdout)
        with tempfile.TemporaryDirectory(prefix="per47-d-srchlf-") as td:
            f = Path(td) / "s.txt"
            f.write_text("alpha\nbeta\ngamma\n", encoding="utf-8")
            src_srch = (
                'hand back a result as pat\n  "beta"\n'
                f'read a file as data\n  "{f}"\n'
                "search text\n"
                "  from data\n"
                "  pat\n"
            )
            _, r3 = self.compile_and_run(src_srch, cwd=td)
            self.assertEqual(r3.returncode, 0, r3.stderr)
            self.assertTrue(r3.stdout.endswith(b"beta\n"), r3.stdout)

    def test_raw_program_arguments_preserve_argv_member_boundaries(self):
        src = (
            "program arguments\n"
            "repeat\n"
            "  last\n"
            "  count\n"
        )
        _, r = self.compile_and_run(src, args=("a\nb", "single"))
        self.assertEqual(r.returncode, 0, r.stderr)
        # First argv word has embedded LF -> still 1 member (2 lines inside); second has 1 line.
        self.assertEqual(r.stdout, b"2\n1\n")

    def test_r4_malformed_op12_16_26_38_57_64(self):
        # Op 57 odd child non-TAG_DEST
        self.assert_bad_plan(_plan([b"c"], [_step(1, 1, 57, 1, 0, [
            _op(2, 3, 12, 1, payload=b"-c"),
            _op(3, 3, 13, 1, payload=b"value"),
        ])]), "op 57 odd non-dest")
        # Op 64 child 0 non-TAG_FIXED
        self.assert_bad_plan(_plan([], [_step(1, 1, 64, 0, 0, [
            _op(2, 3, 9, 1, payload=b"first"),
            _op(3, 3, 5, 1, payload=b"1"),
        ])]), "op 64 quoted direction")
        # Op 12 delete with 3 kids
        self.assert_bad_plan(_plan([], [_step(1, 1, 12, 0, 0, [
            _op(2, 3, 9, 8, payload=b"delete"),
            _op(3, 3, 2, 1, payload=b"a"),
            _op(4, 3, 2, 1, payload=b"b"),
        ])]), "op 12 delete arity 3")
        # Op 26 form 0 with 1 kid; form 1 with 0 kids
        self.assert_bad_plan(_plan([], [_step(1, 1, 26, 0, 0, [_op(2, 3, 10, 1, payload=b"x")])]), "op 26 form 0 arity 1")
        self.assert_bad_plan(_plan([], [_step(1, 1, 26, 1, 0, [])]), "op 26 form 1 arity 0")
        # Op 38 arity 5 (not 1 + 3*k)
        self.assert_bad_plan(_plan([], [_step(1, 1, 38, 0, 0, [
            _op(2, 3, 4, 1, payload=b"8080"),
            _op(3, 3, 1, 1, payload=b"GET"),
            _op(4, 3, 1, 1, payload=b"/"),
            _step(5, 3, 6, 0, 0, [_op(6, 3, 1, 1, payload=b"ok")]),
            _op(7, 3, 1, 1, payload=b"extra"),
        ])]), "op 38 arity 5")
        # Op 16 form 1 with 0 kids
        self.assert_bad_plan(_plan([], [_step(1, 1, 16, 1, 0, [])]), "op 16 form 1 arity 0")


class TestStageD10Round5Regressions(StageDTestBase):
    def assert_bad_plan(self, raw: bytes, msg: str):
        r = self.run_raw_plan(raw)
        self.assertEqual(r.returncode, 1, f"{msg}: expected rc=1 got {r.returncode} stderr={r.stderr!r}")
        self.assertEqual(r.stderr, b"invalid Perform plan\n", f"{msg}: wrong stderr={r.stderr!r}")
        self.assertEqual(r.stdout, b"", f"{msg}: unexpected stdout={r.stdout!r}")

    def test_from_preserves_capture_last_1(self):
        src = (
            "match a pattern as first_match\n"
            "  search\n"
            '  "(AAA)"\n'
            '  "xxAAAyy"\n'
            "match a pattern as second\n"
            "  search\n"
            '  "(BBB)"\n'
            '  "xxBBByy"\n'
            "replace text\n"
            "  from first_match\n"
            "  last.1\n"
            "  ---\n"
            '  "NEW"\n'
        )
        # Incoming last is second (cap1=BBB); replacing BBB in first_match ("AAA\n") leaves "AAA\n" (NOT "NEW\n").
        _, r = self.compile_and_run(src)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, b"AAA\n", r.stdout)

        src2 = (
            "name a value\n"
            "  hay\n"
            '  "preBBBpost"\n'
            "match a pattern\n"
            "  search\n"
            '  "(BBB)"\n'
            '  "xxBBByy"\n'
            "replace text\n"
            "  from hay\n"
            "  last.1\n"
            "  ---\n"
            '  "NEW"\n'
        )
        _, r2 = self.compile_and_run(src2)
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertTrue(r2.stdout.endswith(b"preNEWpost"), r2.stdout)

    def test_search_two_child_name_uses_incoming_env(self):
        src = (
            "hand back a result\n"
            '  "aaa"\n'
            '  "OLD line"\n'
            '  "bbb"\n'
            "search text\n"
            '  "OLD"\n'
            "  name a value\n"
            "    saved\n"
            "    last\n"
            "hand back a result\n"
            "  saved\n"
        )
        _, r = self.compile_and_run(src)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(r.stdout.endswith(b"aaa\nOLD line\nbbb\n"), r.stdout)

    def test_bad_dynamic_retry_count_fails_cleanly(self):
        with tempfile.TemporaryDirectory(prefix="per47-d-badret-") as td:
            src = (
                'hand back a result as n\n  "nope"\n'
                "retry a step\n"
                "  n\n"
                "  run a command\n"
                '    "sh"\n    "-c"\n    "echo try >> tries.log; exit 1"\n'
            )
            _, r = self.compile_and_run(src, cwd=td)
            self.assertEqual(r.returncode, 1)
            self.assertEqual(r.stderr, b"retry a step could not use count\n")
            self.assertFalse((Path(td) / "tries.log").exists())

    def test_r5_malformed_op16_exact_arity_and_op12_fixed_mode(self):
        # op 16 form 2 (lines, no path) must have nkids == 1
        self.assert_bad_plan(_plan([], [_step(1, 1, 16, 2, 0, [
            _op(2, 3, 9, 8, payload=b"lines"),
            _op(3, 3, 2, 1, payload=b"extra.json"),
        ])]), "op 16 form 2 arity 2")
        # op 16 form 3 (lines + path) must have nkids == 2
        self.assert_bad_plan(_plan([], [_step(1, 1, 16, 3, 0, [
            _op(2, 3, 9, 8, payload=b"lines"),
        ])]), "op 16 form 3 arity 1")
        # op 12 child 0 must be TAG_FIXED
        self.assert_bad_plan(_plan([], [_step(1, 1, 12, 0, 0, [
            _op(2, 3, 9, 1, payload=b"delete"),
            _op(3, 3, 2, 1, payload=b"a"),
        ])]), "op 12 quoted delete")

    def test_watch_batch_command_resolves_member_and_later_repeat_is_plain(self):
        with tempfile.TemporaryDirectory(prefix="per47-d-watch1-") as td:
            inbox = Path(td) / "inbox"
            inbox.mkdir()
            marker = Path(td) / "seen.txt"
            src = (
                "watch a path\n"
                "  1\n"
                f'  "{inbox}"\n'
                "  repeat\n"
                "    last\n"
                "    run a command\n"
                '      "sh"\n      "-c"\n'
                f'      "echo \"$1\" >> \"{marker}\""\n'
                '      "_"\n'
                "      this item\n"
                "  count\n"
                "  repeat\n"
                "    last\n"
                "    run a command\n"
                '      "sh"\n      "-c"\n'
                f'      "echo \"count=$1\" >> \"{marker}\""\n'
                '      "_"\n'
                "      this item\n"
            )
            exe = self.compile_to_exe(src)
            proc = subprocess.Popen([str(exe)], cwd=td, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            try:
                time.sleep(0.3)
                (inbox / "alpha.txt").write_text("hi", encoding="utf-8")
                deadline = time.time() + 6.0
                while time.time() < deadline:
                    if marker.exists():
                        txt = marker.read_text(encoding="utf-8")
                        if "count=" in txt:
                            break
                    time.sleep(0.2)
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
            self.assertTrue(marker.exists(), f"marker not written; rc={proc.returncode}")
            got = marker.read_text(encoding="utf-8").splitlines()
            self.assertIn("alpha.txt", got, got)
            self.assertTrue(any(line.startswith("count=") for line in got), got)

    def test_watch_move_with_last_and_saved_member_and_quiet_dest_in_last(self):
        with tempfile.TemporaryDirectory(prefix="per47-d-watch2-") as td:
            inbox = Path(td) / "inbox"
            done = Path(td) / "done"
            inbox.mkdir()
            done.mkdir()
            out_log = Path(td) / "dest.log"
            src = (
                "watch a path\n"
                "  1\n"
                f'  "{inbox}"\n'
                "  repeat\n"
                "    last\n"
                "    name a value\n"
                "      saved_item\n"
                "      this item\n"
                "    move, copy, or delete\n"
                "      move\n"
                "      saved_item\n"
                "      the folder\n"
                f'      "{done}"\n'
                "    run a command\n"
                '      "sh"\n      "-c"\n'
                f'      "echo \"$1\" >> \"{out_log}\""\n'
                '      "_"\n'
                "      last\n"
            )
            exe = self.compile_to_exe(src)
            proc = subprocess.Popen([str(exe)], cwd=td, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            try:
                time.sleep(0.3)
                (inbox / "clip.mp4").write_text("video", encoding="utf-8")
                deadline = time.time() + 6.0
                while time.time() < deadline:
                    if out_log.exists() and (done / "clip.mp4").exists():
                        break
                    time.sleep(0.2)
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
            self.assertTrue((done / "clip.mp4").exists(), "clip.mp4 was not moved via saved member")
            self.assertFalse((inbox / "clip.mp4").exists(), "clip.mp4 still in inbox")
            self.assertTrue(out_log.exists(), "destination not written to out_log")
            dest_line = out_log.read_text(encoding="utf-8").strip()
            self.assertEqual(dest_line, str(done / "clip.mp4"))


class TestStageD11Round6Regressions(StageDTestBase):
    def test_nested_json_array_repeat_walks_elements(self):
        with tempfile.TemporaryDirectory(prefix="per47-d-jarr-") as td:
            f = Path(td) / "arr.json"
            f.write_text("[[1,2],[3,4]]", encoding="utf-8")
            src = (
                "read JSON\n"
                f'  "{f}"\n'
                "repeat\n"
                "  last\n"
                "  repeat\n"
                "    this item\n"
                "    hand back a result\n"
                "      this item\n"
            )
            _, r = self.compile_and_run(src, cwd=td)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(r.stdout, b"1\n2\n3\n4\n", r.stdout)

    def test_watch_repeat_quiet_dest_not_in_aggregate_and_has_lf(self):
        with tempfile.TemporaryDirectory(prefix="per47-d-wquiet-") as td:
            inbox = Path(td) / "inbox"
            done = Path(td) / "done"
            agg_log = Path(td) / "agg.log"
            dest_log = Path(td) / "dest.log"
            inbox.mkdir()
            done.mkdir()
            src = (
                "watch a path\n"
                "  1\n"
                f'  "{inbox}"\n'
                "  repeat\n"
                "    last\n"
                "    move, copy, or delete as dst\n"
                "      copy\n"
                "      this item\n"
                "      the folder\n"
                f'      "{done}"\n'
                "  run a command\n"
                '    "sh"\n    "-c"\n'
                f'    "printf \"[%s]\" \"$1\" > \"{agg_log}\""\n'
                '    "_"\n'
                "    last\n"
                "  hand back a result\n"
                "    last\n"
            )
            exe = self.compile_to_exe(src)
            proc = subprocess.Popen([str(exe)], cwd=td, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            try:
                time.sleep(0.3)
                (inbox / "q.txt").write_text("hello", encoding="utf-8")
                deadline = time.time() + 6.0
                while time.time() < deadline:
                    if agg_log.exists() and (done / "q.txt").exists():
                        break
                    time.sleep(0.2)
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
            self.assertTrue((done / "q.txt").exists(), "q.txt was not copied")
            self.assertTrue(agg_log.exists(), "agg_log not written")
            self.assertEqual(agg_log.read_text(encoding="utf-8"), "[]", "quiet dest leaked into repeat aggregate")

    def test_watch_quiet_dest_as_binding_has_terminating_lf(self):
        with tempfile.TemporaryDirectory(prefix="per47-d-wlf-") as td:
            inbox = Path(td) / "inbox"
            done = Path(td) / "done"
            out_bin = Path(td) / "dest.bin"
            inbox.mkdir()
            done.mkdir()
            src = (
                "watch a path\n"
                "  1\n"
                f'  "{inbox}"\n'
                "  repeat\n"
                "    last\n"
                "    move, copy, or delete as dst\n"
                "      copy\n"
                "      this item\n"
                "      the folder\n"
                f'      "{done}"\n'
                "    write a file\n"
                f'      "{out_bin}"\n'
                "      dst\n"
            )
            exe = self.compile_to_exe(src)
            proc = subprocess.Popen([str(exe)], cwd=td, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            try:
                time.sleep(0.3)
                (inbox / "lf.txt").write_text("hello", encoding="utf-8")
                deadline = time.time() + 6.0
                while time.time() < deadline:
                    if out_bin.exists():
                        break
                    time.sleep(0.2)
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
            self.assertTrue(out_bin.exists(), "dest.bin not written")
            self.assertEqual(out_bin.read_bytes(), (str(done / "lf.txt") + "\n").encode("utf-8"))

    def test_watch_parallel_at_once_move_joins_recorded_folder(self):
        with tempfile.TemporaryDirectory(prefix="per47-d-wpar-") as td:
            inbox = Path(td) / "inbox"
            done = Path(td) / "done"
            inbox.mkdir()
            done.mkdir()
            src = (
                "watch a path\n"
                "  1\n"
                f'  "{inbox}"\n'
                "  do several at once\n"
                "    2\n"
                "    repeat\n"
                "      last\n"
                "      move, copy, or delete\n"
                "        move\n"
                "        this item\n"
                "        the folder\n"
                f'        "{done}"\n'
            )
            exe = self.compile_to_exe(src)
            proc = subprocess.Popen([str(exe)], cwd=td, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            try:
                time.sleep(0.3)
                (inbox / "par.mp4").write_text("data", encoding="utf-8")
                deadline = time.time() + 6.0
                while time.time() < deadline:
                    if (done / "par.mp4").exists():
                        break
                    time.sleep(0.2)
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
            self.assertTrue((done / "par.mp4").exists(), "parallel watch move did not move par.mp4")
            self.assertFalse((inbox / "par.mp4").exists(), "par.mp4 still in inbox")

if __name__ == "__main__":
    unittest.main()
