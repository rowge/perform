"""Private Stage F migration checks. Use disposable inputs and local stand-ins."""
import io
import os
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "compiler"))
import golden_check as golden
import prop_check
import read
import check
from compose_tests import gate

CHECKS = ROOT / "compiler/checks"
EXAMPLES = ROOT / "examples/use-cases"


class TestCorpus(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.work = Path(work.name)
        self.env = dict(os.environ, PATH=str(self.work) + os.pathsep + os.environ["PATH"])

    def helper(self, name, script):
        path = self.work / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("#!/bin/sh\n" + script + "\n")
        path.chmod(0o755)

    def run_listing(self, path, *args, expected=(0, b"", b"")):
        cmd = [ROOT / "perform", "run", path]
        if args:
            cmd.extend(["--", *args])
        r = subprocess.run(cmd, cwd=self.work, input=b"", capture_output=True,
                           env=self.env, timeout=60)
        self.assertEqual((r.returncode, r.stdout, r.stderr), expected, path)

    def test_path_targets(self):
        folder = self.work / "compiler/checks"
        folder.mkdir(parents=True)
        (folder / "read-file.txt").write_bytes(b"kept line\n")
        expected = {"compiler": None, "compiler/checks": None,
                    "compiler/checks/read-file.txt": b"kept line\n"}
        for stem in ("path-quoted", "path-many", "path-append-many", "read-held-quoted", "read-many"):
            with self.subTest(stem=stem):
                if stem.startswith("path"):
                    expected[f"compiler/checks/{stem}-out.txt"] = b"tail\n"
                    self.run_listing(CHECKS / f"{stem}.perform")
                else:
                    self.run_listing(CHECKS / f"{stem}.perform", expected=(0, b"kept line\n", b""))
                self.assertEqual({str(p.relative_to(self.work)): None if p.is_dir() else p.read_bytes()
                                  for p in self.work.rglob("*")}, expected)

    def test_video_arguments(self):
        self.helper("ffprobe", 'printf "<%s>\\n" "$1"')
        self.helper("encode this file", "touch encoded")
        self.helper("write the summary", "touch summary")
        for stem in ("probe-eight", "stop-walk"):
            self.run_listing(CHECKS / f"{stem}.perform")
        self.assertTrue((self.work / "stop-summary-mark").exists())
        self.assertFalse((self.work / "probe-eight-mark").exists())
        self.assertFalse((self.work / "stop-encode-mark").exists())
        self.run_listing(EXAMPLES / "stop.perform")
        self.assertTrue((self.work / "summary").exists())
        self.assertFalse((self.work / "encoded").exists())
        self.run_listing(EXAMPLES / "do-several-at-once.perform")
        r = subprocess.run([ROOT / "perform", "run", EXAMPLES / "do-several-at-once.perform",
                            "--", "a file.mkv", "b.mkv"], cwd=self.work, capture_output=True,
                           env=self.env, timeout=60)
        self.assertEqual((r.returncode, r.stderr), (0, b""))
        self.assertEqual(sorted(r.stdout.splitlines(keepends=True)), [b"<a file.mkv>\n", b"<b.mkv>\n"])

    def test_watch_page_event(self):
        self.helper("lynx", 'if test -e updated; then exit 1; fi\n'
                    'if test -e seen; then touch updated; echo changed; else touch seen; echo initial; fi')
        # Exercise the actual callback without contacting the example address.
        src = (EXAMPLES / "watch-a-page.perform").read_text()
        body = src[src.index("  hand back a result"):]
        path = self.work / "watch.perform"
        path.write_text('watch a page\n  1\n  "local"\n' + body)
        self.run_listing(path, expected=(1, b"changed\n", b"watch a page could not read local\n"))

    def test_approved_runtime_errors(self):
        folder = self.work / "compiler/checks"
        folder.mkdir(parents=True)
        for stem in ("at-once-order-reject-pdf-empty", "at-once-order-reject-picture-empty", "change-huge"):
            with self.subTest(stem=stem):
                path = CHECKS / f"{stem}.perform"
                rel = path.relative_to(ROOT).as_posix()
                want = (golden.read_result(golden.GOLDEN / "intended", rel)
                        or golden.read_result(golden.GOLDEN / "data", rel))
                self.assertEqual((want["produced"], want["timeout"]), ("run", False))
                self.run_listing(path, expected=(want["exit"], want["stdout"], want["stderr"]))
                self.assertEqual(list(folder.iterdir()), [])

    def test_scaffold_setup_failure(self):
        self.helper("the setup command", "echo setup-output\nexit 7")
        self.run_listing(ROOT / "examples/programs/scaffold.perform", expected=(
            1, b"", b"run a command finished with status 7 the setup command\n"
            b"the setup failed\nsetup-output\n"))

    def test_quoted_choices_and_stamps(self):
        self.helper("notify-send", "exit 0")
        self.run_listing(CHECKS / "ntf-quote.perform")
        # The executable in these fixtures is a literal relative path.
        self.helper("ssh -F ssh/config", 'printf "%s" "$1" > arg\nprintf 2000-01-01')
        self.run_listing(CHECKS / "stm-quote.perform", expected=(0, b"bad\n", b""))
        self.run_listing(CHECKS / "stm-space.perform", expected=(0, b"stale\n", b""))
        self.assertEqual((self.work / "arg").read_bytes(), b"one two")

    def test_time_without_discovery_rejects_at_runtime(self):
        for suffix in ("", "-hand", "-later", "-mid", "-three"):
            with self.subTest(suffix=suffix):
                self.run_listing(CHECKS / f"time-two{suffix}.perform", expected=(
                    1, b"", b"change a time could not use the newest file time\n"))

    def test_newest_matching_file(self):
        folder = self.work / "lists"
        folder.mkdir()
        listing = CHECKS / "nft-age.perform"
        self.run_listing(listing, expected=(0, b"none\n", b""))
        old = folder / "a.txt"
        old.touch()
        t = time.time() - 37 * 3600
        os.utime(old, (t, t))
        (folder / "ignore.csv").touch()
        self.run_listing(listing, expected=(0, b"stale\n", b""))
        (folder / "z.txt").touch()
        self.run_listing(listing, expected=(0, b"fresh\n", b""))

    def test_office_is_a_single_substring(self):
        self.run_listing(CHECKS / "count-choose-right-office.perform", expected=(0, b"yes\n", b""))
        listing = CHECKS / "count-env-choose-office.perform"
        self.env["PERFORM_COUNT_MARK"] = "count office\nonly lines"
        self.run_listing(listing, expected=(0, b"yes\n", b""))
        self.env["PERFORM_COUNT_MARK"] = "x count office lines y"
        self.run_listing(listing, expected=(1, b"", b"no\n"))

    def assert_rejected(self, path, reason):
        for cmd in ([ROOT / "perform", "check"], [ROOT / "perform", "run"],
                    [ROOT / "perform", "build"], [sys.executable, ROOT / "compiler/compile.py"]):
            with self.subTest(listing=path.name, entry=cmd[-1]):
                r = subprocess.run([*cmd, path], cwd=self.work, input=b"", capture_output=True, timeout=60)
                self.assertEqual((r.returncode, r.stdout, r.stderr), (1, b"", (reason + "\n").encode()))
                self.assertFalse((self.work / path.stem).exists())

    def test_first_diagnostics(self):
        expected = {
            "arguments-unlisted": 'line 9: unknown name "x". Quote it as "x" for literal text, or define it on every path before use.',
            "count-two-lines": 'line 3: "count" takes at most 1 quoted filter line (after optional "from").',
            "download-fraction": 'line 6: "1.5" must be a positive whole number.',
            "in-order-after-fail": 'line 9: no direct step is allowed after "fail with a short message" in an in-order block.',
            "match-group": 'line 5: "(?:x)" is not a valid POSIX extended pattern.',
            "match-odd-word": 'line 4: "match a pattern" mode must be "search" or "whole".',
            "replace-step": 'line 7: expected a new text line, not a nested step "read a file".',
            "search-other-step": 'line 6: only a trailing "name a value" step is allowed under "search text".',
        }
        for name, message in expected.items():
            self.assert_rejected(ROOT / "reader/checks" / f"{name}.perform", message)
        self.run_listing(ROOT / "reader/checks/replace-delete.perform", expected=(0, b"kept\n", b""))
        self.assertEqual(list(self.work.iterdir()), [])

    def test_literal_errors_and_missing_start(self):
        bad_path = 'line 2: a path must be nonempty and cannot contain line breaks, CR, or NUL.'
        for src, reason in (
            ('read the text of a PDF\n  ""\n', bad_path),
            ('resize an image\n  ""\n  "out"\n  40\n  40\n', bad_path),
            ('change a time\n  0\n  add\n  "9223372036854775807 days"\n',
             'line 4: "9223372036854775807 days" exceeds the 64-bit signed range.'),
            ('stop a running command\n', 'line 1: "stop a running command" requires a "start a command and leave it running" step in the listing.'),
        ):
            path = self.work / "bad.perform"
            path.write_text(src)
            self.assert_rejected(path, reason)

    def test_superseded_output_is_lost(self):
        rel = "examples/use-cases/read-a-written-time.perform"
        fields = ("stdout", "stderr", "exit", "timeout", "produced")
        for folder, status in (("data", 1), ("intended", 0)):
            record = golden.read_result(golden.GOLDEN / folder, rel)
            got = tuple(record[k] for k in fields)
            with patch.object(golden, "load_manifest", return_value=[(rel, "run")]), \
                    patch.object(golden, "copy_tree"), patch.object(golden, "shutil"), \
                    patch.object(golden, "execute", return_value=got), redirect_stdout(io.StringIO()) as log:
                self.assertEqual(golden.check(), status)
            self.assertIn(f"lost {status}", log.getvalue())

    def test_missing_private_gates_are_not_counted(self):
        with patch.object(gate, "GATE_ROOT", self.work), patch.object(gate, "run_gate7", return_value=(0, 17)), \
                redirect_stdout(io.StringIO()) as log:
            self.assertGreater(gate.gate(scope="private"), 0)
        self.assertIn("gate programs 1  comparisons 17", log.getvalue())

    def test_generated_programs_and_oracle(self):
        for _, _, case in prop_check.build_cases(2, 240, None, None):
            with self.subTest(name=case.name):
                if case.legal:
                    check.check_bundle(read.parse_source_bytes(case.listing.encode()))
                else:
                    path = self.work / "invalid.perform"
                    path.write_text(case.listing)
                    self.assert_rejected(path, case.stderr.decode().rstrip("\n"))
        (self.work / "empty").touch()
        for nodes, output in (
            ([(1, '"ready"', [(6, ['"yes"'])], "nothing")], b"yes\n"),
            ([(2, ['"one"', '"two"'], [(6, ["last"])])], b"one\ntwo\n"),
            ([(47, "1", "0", "add"), (1, (7, "empty"), "nothing", [(6, ["last"])])], b""),
        ):
            self.assertEqual(prop_check.interpret_program(nodes, {"empty": b""})[:3], (output, b"", 0))
            path = self.work / "model.perform"
            path.write_text(prop_check.emit_listing(nodes))
            self.run_listing(path, expected=(0, output, b""))


if __name__ == "__main__":
    unittest.main()
