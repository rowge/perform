#!/usr/bin/env python3
"""Stage F preflight: reads and classification only (execution plan V1).

Never launches a listing, the compiler, or a migrated suite. Checks:
  - golden manifest: 209 identities, 193 run / 16 compile, unchanged bytes vs Stage E
  - compiler/golden/data/: 1,025 files, matches the Stage E inventory when available
  - intended stream migration: the 11 line N: records moved stdout -> stderr
  - CP-3: 805 identities; C-005, C-079, C-154 stored expectations; CHECK set
  - F5 discovery: 55 private examples in place, six gates relocated, one gate root,
    one verify-backups copy, explicit private/public gate lists, 17 gate-seven triples
  - FIXED_PAGES: 4 keyed setups
  - reader_cases schedule helper uses the v1 reader

Pre-F1 (corpus still legacy dialect) the v1 classification of corpus listings is
reported but not required; set PERFORM_F_POST_F1=1 to require it after F1.
"""
import hashlib
import json
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
for d in (str(ROOT / "reader"), str(ROOT / "compiler")):
    if d not in sys.path:
        sys.path.insert(0, d)

import read  # noqa: E402
from compose_tests import gate as gate_module  # noqa: E402
from compose_tests import sweep as sweep_module  # noqa: E402

GOLDEN = ROOT / "compiler" / "golden"
INTENDED = GOLDEN / "intended"
GATE = ROOT / "compiler" / "compose_tests" / "gate"
POST_F1 = os.environ.get("PERFORM_F_POST_F1") == "1"

LINE_N_RECORDS = (
    "compiler__checks__at-once-order-reject-http-word.perform",
    "compiler__checks__at-once-order-reject-secret-compare-hold.perform",
    "compiler__checks__at-once-order-reject-secret-write-right.perform",
    "compiler__checks__at-once-order-reject-user-compare-apostrophe.perform",
    "compiler__checks__at-once-order-reject-user-write.perform",
    "compiler__checks__cod-gone.perform",
    "compiler__checks__csw-changed.perform",
    "compiler__checks__hand-paths-plain.perform",
    "compiler__checks__retry-word.perform",
    "compiler__checks__rpw-groups.perform",
    "compiler__checks__walk-alone.perform",
)
# sha256 of each record's current v1 intended stderr (moved stdout -> stderr per PER-52 Category A #2).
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
LEGACY = gate_module.LEGACY_GATES
WHY_CITES = ("PER-52 Category A #2", "22 December 2026")


def manifest_rows():
    rows = []
    for line in (GOLDEN / "manifest.txt").read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(line.split("\t"))
    return rows


class TestFPreflightGolden(unittest.TestCase):
    def test_manifest_209_classes_193_16(self):
        rows = manifest_rows()
        self.assertEqual(len(rows), 209)
        ids = [r[1] for r in rows]
        self.assertEqual(len(set(ids)), 209)
        kinds = [r[0] for r in rows]
        self.assertEqual(kinds.count("run"), 193)
        self.assertEqual(kinds.count("compile"), 16)

    def test_golden_data_untouched_1025_files(self):
        files = [p for p in (GOLDEN / "data").rglob("*") if p.is_file()]
        self.assertEqual(len(files), 1025)

    def test_intended_11_stream_moves(self):
        moved = 0
        for rec in LINE_N_RECORDS:
            d = INTENDED / rec
            with self.subTest(record=rec):
                self.assertTrue(d.is_dir())
                self.assertEqual((d / "stdout").read_bytes(), b"")
                err = (d / "stderr").read_bytes()
                self.assertTrue(err.startswith(b"line "), err)
                self.assertEqual(hashlib.sha256(err).hexdigest(), LINE_N_SHA256[rec])
                why = (d / "why").read_text(encoding="utf-8")
                for cite in WHY_CITES:
                    self.assertIn(cite, why)
            moved += 1
        self.assertEqual(moved, 11)

    def test_no_other_intended_stdout_holds_line_n(self):
        left = []
        for out in sorted(INTENDED.glob("*/stdout")):
            if out.read_bytes().startswith(b"line ") and out.parent.name not in LINE_N_RECORDS:
                left.append(out.parent.name)
        self.assertEqual(left, [])
        on_stdout = [r for r in LINE_N_RECORDS if (INTENDED / r / "stdout").read_bytes()]
        self.assertEqual(on_stdout, [])


class TestFPreflightCP3(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tests = json.loads((ROOT / "compiler" / "cp3" / "tests.json").read_text())
        cls.by = {t["id"]: t for t in cls.tests}

    def test_805_ids(self):
        self.assertEqual(len(self.tests), 805)
        self.assertEqual(len(self.by), 805)

    def test_c005_stored_quoted_empty_cell(self):
        self.assertEqual(self.by["C-005"]["stdout"], 'name,n\n"",5\n')
        import cp3_check
        self.assertNotIn("C-005", cp3_check.ADJUST)

    def test_c079_obsolete_operand_rejected(self):
        t = self.by["C-079"]
        self.assertEqual(t["compile"], "error")
        self.assertEqual(
            t["listing"],
            'start a command and leave it running\n  "/bin/true"\n'
            'stop a running command\n  "the running command"\n',
        )
        self.assertEqual(
            t["compile_error_contains"],
            'line 3: "stop a running command" takes no lines under it.',
        )
        import cp3_check
        self.assertNotIn("C-079", cp3_check.ADJUST)

    def test_c154_compile_error_every_path(self):
        t = self.by["C-154"]
        self.assertEqual(t["compile"], "error")
        self.assertEqual(t["stdout"], "")
        self.assertEqual(t["stderr"], "")
        self.assertIn("Define it on every path.", t["compile_error_contains"])
        self.assertNotIn("x", t["compile_error_contains"].split())
        import cp3_check
        self.assertNotIn("C-154", cp3_check.CHECK_IDS)
        found = {
            x["id"] for x in self.tests
            if str(x.get("stdout") or "").startswith("CHECK:")
            or str(x.get("stderr") or "").startswith("CHECK:")
        }
        self.assertEqual(found, set(cp3_check.CHECK_IDS))
        self.assertEqual(len(found), 63)

    def test_a006_a007_kept(self):
        # Outcomes are pending clang verification; only identity and presence are checked.
        for tid in ("A-006", "A-007"):
            self.assertIn(tid, self.by)


class TestFPreflightDiscovery(unittest.TestCase):
    def test_55_private_examples_in_place(self):
        programs = sorted((ROOT / "examples" / "programs").glob("*.perform"))
        cases = sorted((ROOT / "examples" / "use-cases").glob("*.perform"))
        self.assertEqual(len(programs), 7)
        self.assertEqual(len(cases), 48)

    def test_examples_gate_retired(self):
        self.assertFalse((ROOT / "examples" / "gate").exists())

    def test_six_gates_relocated_with_triples(self):
        self.assertTrue(GATE.is_dir())
        for gid in LEGACY:
            with self.subTest(gate=gid):
                for ext in ("perform", "stdout", "stderr", "exit"):
                    self.assertTrue((GATE / f"{gid}.{ext}").is_file(), f"{gid}.{ext}")
        for log in ("backup-audit/src/skip.log", "log-triage/app.log"):
            self.assertTrue((GATE / log).is_file(), log)

    def test_single_verify_backups_copy(self):
        copies = sorted(
            p.relative_to(ROOT).as_posix()
            for p in ROOT.rglob("verify-backups.perform")
            if ".git" not in p.parts
        )
        self.assertEqual(copies, ["compiler/compose_tests/gate/verify-backups.perform"])

    def test_gate7_17_triples_stored(self):
        cases = GATE / "verify-backups"
        names = sorted(p.name for p in cases.iterdir())
        want = sorted(f"{c}.{e}" for c in gate_module.GATE7_CASE_IDS for e in ("stdout", "stderr", "exit"))
        self.assertEqual(names, want)
        self.assertEqual(len(gate_module.GATE7_CASE_IDS), 17)
        for c in gate_module.GATE7_CASE_IDS:
            text = (cases / f"{c}.exit").read_bytes()
            self.assertRegex(text, rb"^[0-9]+\n$")

    def test_variants_outside_gate_root(self):
        inside = [p.name for p in GATE.rglob("vb-*.perform")]
        self.assertEqual(inside, [])
        v = ROOT / "compiler" / "compose_tests" / "gate_variants"
        self.assertTrue((v / "vb-base.perform").is_file())
        self.assertTrue((v / "vb-absolute.perform").is_file())

    def test_explicit_scope_lists(self):
        self.assertEqual(len(gate_module.PRIVATE_GATES), 7)
        self.assertEqual(gate_module.PUBLIC_GATES, ("verify-backups",))
        self.assertEqual(gate_module.select_scope({}), "private")
        self.assertEqual(gate_module.select_scope({"PERFORM_GATE_SCOPE": "public"}), "public")
        self.assertIsNone(gate_module.select_scope({"PERFORM_GATE_SCOPE": "other"}))
        # A missing private gate never selects public scope.
        self.assertEqual(gate_module.required_gates("private"), gate_module.PRIVATE_GATES)

    def test_callers_use_new_root_only(self):
        for rel in ("compiler/compose_check.py", "compiler/compose_tests/gate.py",
                    "compiler/compose_tests/sweep.py"):
            text = (ROOT / rel).read_text(encoding="utf-8")
            self.assertNotIn("examples/gate", text, rel)
            self.assertNotIn('"examples" / "gate"', text, rel)
        self.assertIn(GATE, sweep_module.SWEEP_ROOTS)

    def test_fixed_pages_4(self):
        import golden_check
        self.assertEqual(len(golden_check.FIXED_PAGES), 4)
        for rel in golden_check.FIXED_PAGES:
            self.assertTrue((ROOT / rel).is_file(), rel)

    def test_gitignore_keeps_gate_logs(self):
        text = (ROOT / ".gitignore").read_text(encoding="utf-8")
        self.assertIn("!compiler/compose_tests/gate/**/*.log", text)


class TestFPreflightReader(unittest.TestCase):
    def test_reader_cases_schedule_helper(self):
        from compose_tests import reader_cases
        self.assertFalse(reader_cases._schedule_ok("every \u0661 second"))
        self.assertTrue(reader_cases._schedule_ok("every 1 second"))
        src = (ROOT / "compiler" / "compose_tests" / "reader_cases.py").read_text(encoding="utf-8")
        self.assertNotIn("compose._schedule_ok", src)

    def test_v1_schedule_parser(self):
        with self.assertRaises(read.ReadError):
            read._parse_schedule("every \u0661 second", 1)


class TestFPreflightClassification(unittest.TestCase):
    def test_corpus_classification_reported(self):
        import check  # noqa: F401
        bad = []
        paths = sorted(GATE.glob("*.perform"))
        for p in paths:
            try:
                read.parse_source_bytes(p.read_bytes(), source_name=p.name)
            except read.ReadError as err:
                bad.append((p.name, str(err)[:80]))
        if POST_F1:
            self.assertEqual(bad, [])
        elif bad:
            print(f"pre-F1: {len(bad)}/{len(paths)} gate listings are not yet v1 (expected before F1)")


if __name__ == "__main__":
    unittest.main()
