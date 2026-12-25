#!/usr/bin/env python3
"""Focused Stage C unit tests (Round 4 Class-A v1 spec).

Independent of legacy corpus discovery. Zero golden/CP-3 suite launches.
Covers C1 (registry, 75 signatures, grammar, spelling, sublanguages),
C2 (every-path flow, joins, repeat fixed points, choice partitions, H/M/X/E),
C3 (§H2 live-file transfers, §H3 exact repair, stderr-only line N: CLI), and
C4 (recursive checked-tree detectors, traps, frozen identity, fail-closed).
"""

import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[3]
READER_DIR = str(ROOT / "reader")
COMPILER_DIR = str(ROOT / "compiler")
for d in (READER_DIR, COMPILER_DIR):
    if d not in sys.path:
        sys.path.insert(0, d)

import check  # noqa: E402
import cp3_check  # noqa: E402
import golden_check  # noqa: E402
import read  # noqa: E402
import registry  # noqa: E402


def parse_and_check(src):
    raw = src.encode("utf-8") if isinstance(src, str) else src
    bundle = read.parse_source_bytes(raw)
    nodes = check.check_bundle(bundle)
    return bundle, nodes


class TestC1RegistryAndGrammar(unittest.TestCase):
    def test_registry_75_exact_and_phrase_steps_aligned(self):
        self.assertEqual(len(registry.OPERATIONS), 75)
        self.assertEqual([op.id for op in registry.OPERATIONS], list(range(1, 76)))
        self.assertEqual(len({op.name for op in registry.OPERATIONS}), 75)
        self.assertEqual(check.PHRASE_STEPS, {op.id: op.name for op in registry.OPERATIONS})
        self.assertEqual(
            registry.FROM_PERMITTED,
            frozenset({13, 14, 16, 17, 18, 26, 37, 61, 62, 63, 64, 67, 73, 74, 75}),
        )

    def test_language_inventory_matches_headings_and_dispatch(self):
        import compose

        path = ROOT / "LANGUAGE.md"
        text = path.read_text(encoding="utf-8")
        table = text.split("| ID | Operation |", 1)[1].split("\n\n", 1)[0]
        rows = [(int(n), name) for n, name in re.findall(r"^\| (\d+) \| (.+?) \|", table, re.M)]
        headings = [(int(n), name) for n, name in re.findall(r"^## (\d+)\. (.+)$", text, re.M)]
        self.assertEqual(rows, [(op.id, op.name) for op in registry.OPERATIONS])
        self.assertEqual(rows, headings)
        self.assertEqual(rows, list(read.load_tokens(path).items()))
        self.assertEqual([n for n, _ in rows], sorted(compose.LEAVES | compose.CONTAINERS))

    def test_spec_check_front_end_passes_and_strict_flags_pending_dispatch(self):
        fe = subprocess.run(
            [sys.executable, str(ROOT / "compiler" / "spec_check.py"), "--front-end"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(fe.returncode, 0, fe.stdout + fe.stderr)
        self.assertIn("SPEC CHECK OK sections 75", fe.stdout)
        strict = subprocess.run(
            [sys.executable, str(ROOT / "compiler" / "spec_check.py")],
            capture_output=True,
            text=True,
        )
        self.assertEqual(strict.returncode, 0, strict.stdout + strict.stderr)
        self.assertIn("SPEC CHECK OK sections 75", strict.stdout)

    def test_all_75_operations_valid_signatures(self):
        samples = [
            # 1 choose (Form A/B tested in C2)
            'choose\n  "yes"\n  ---\n  hand back a result\n    "a"\n  ---\n  nothing\n',
            # 2 repeat
            'repeat\n  "a"\n  "b"\n  hand back a result\n    this item\n',
            # 3 stop (inside repeat)
            'repeat\n  "a"\n  stop\n',
            # 4 name a value (2-line & 1-line)
            'name a value\n  x\n  "1"\n',
            'hand back a result\n  "1"\nname a value\n  x\n',
            # 5 compare
            'compare\n  "a"\n  "b"\n  equal\n',
            # 6 hand back a result
            'hand back a result\n  "hi"\n  "bye"\n',
            # 7 read a file (path & stdin)
            'read a file\n  "a.txt"\n',
            'read a file\n  standard input\n',
            # 8 write a file (lines & exact bytes)
            'write a file\n  "a.txt"\n  "hello"\n',
            'write a file\n  "a.txt"\n',
            'write a file\n  exact bytes\n  "a.txt"\n  "hello"\n',
            # 9 append
            'append\n  "a.txt"\n  "line"\n',
            # 10 list a directory
            'list a directory\n  "."\n',
            # 11 find files by name
            'find files by name\n  "*.txt"\n',
            'find files by name\n  "."\n  "*.txt"\n',
            # 12 move, copy, or delete
            'move, copy, or delete\n  delete\n  "a"\n',
            'move, copy, or delete\n  move\n  "a"\n  "b"\n',
            'move, copy, or delete\n  copy\n  "a"\n  "b"\n',
            'watch a path\n  1\n  "."\n  repeat\n    last\n    move, copy, or delete as destination\n      copy\n      this item\n      the folder\n      "dir"\n',
            # 13 search text (with & without from, with naming child)
            'read a file as doc\n  "a.txt"\nsearch text\n  from doc\n  "err"\n  name a value\n    hits\n    label "Found: {}"\n',
            # 14 replace text (pure & from & in place)
            'read a file as doc\n  "a.txt"\nreplace text\n  from doc\n  "a"\n  ---\n  "b"\n',
            'read a file\n  "a.txt"\nreplace text\n  in place\n  "a"\n  ---\n',
            # 15 split and join lines
            'split and join lines\n  "a,b"\n  ","\n',
            'split and join lines\n  "a"\n  "b"\n  ---\n  ","\n',
            # 16 read JSON
            'read JSON\n  "a.json"\n',
            'read JSON\n  lines\n  "a.jsonl"\n',
            'read a file as j\n  "a.json"\nread JSON\n  from j\n  lines\n',
            # 17 write JSON
            'read JSON\n  "a.json"\nwrite JSON\n  "b.json"\n',
            'read JSON as j\n  "a.json"\nwrite JSON\n  from j\n  lines\n  "b.jsonl"\n',
            # 18 get one field
            'read JSON as j\n  "a.json"\nget one field\n  from j\n  "name"\n',
            # 19 current time
            'current time\n',
            'current time\n  "UTC"\n',
            # 20 wait
            'wait\n  1\n',
            # 21 how long something took
            'how long something took\n  wait\n    1\n',
            # 22 HTTP request
            'hand back a result\n  "{}"\nHTTP request\n  GET\n  "http://example.com"\n  10\n  "Accept"\n  "application/json"\n  read JSON\n',
            # 23 run a command + 24 environment
            'run a command\n  "echo"\n  "hi"\n  environment\n    PATH\n    MARK="blue"\n    hash=1\n',
            # 25 working directory
            'working directory\n  "."\n',
            # 26 count
            'count\n  "count of Hit, Get, and Ign lines"\n',
            'read a file as log\n  "a.log"\ncount\n  from log\n',
            # 27 new user id
            'name a value\n  users\n  ""\nnew user id\n  "Ada"\n  "Lovelace"\n  users\n',
            # 28 fail with a short message
            'fail with a short message\n  "boom"\n',
            # 29 retry a step
            'retry a step\n  2\n  read a file\n    "a.txt"\n',
            # 30 do several at once
            'do several at once\n  2\n  repeat\n    "a"\n    "b"\n    hand back a result\n      this item\n',
            # 31 do several in order
            'do several in order and stop at the first failure\n  hand back a result\n    "a"\n',
            # 32 watch a path (with move as destination!)
            'watch a path\n  1\n  "."\n  repeat\n    last\n    move, copy, or delete as destination\n      move\n      this item\n      "out"\n',
            # 33 match a pattern
            'match a pattern as m\n  search\n  "([0-9]+)"\n  "id=42"\nhand back a result\n  m.1\n',
            # 34 read a table
            'read a table as rows\n  "t.csv"\nread a table\n  column\n  "name"\n  "a,b"\n',
            # 35 write a table
            'write a table\n  columns\n  "t.csv"\n  "a"\n  "b"\n',
            'write a table\n  "t.csv"\n  "a,b"\n',
            # 36 read a config file
            'read a config file\n  "app.cfg"\n  "port"\n',
            # 37 format a time
            'current time as now\nformat a time\n  from now\n  "%Y-%m-%d"\n',
            # 38 listen for HTTP
            'listen for HTTP\n  8080\n  GET\n  "/health"\n  hand back a result\n    "ok"\n',
            # 39 download to a file
            'download to a file\n  "http://example.com/a"\n  "a"\n  10\n',
            # 40 start + 41 stop
            'start a command and leave it running\n  "sleep"\n  "1"\n  environment\n    FLAG=1\nstop a running command\n',
            # 42 save a row
            'save a row\n  "db.sqlite"\n  "items"\n  "name"\n  "a"\n',
            # 43 find a row
            'find a row\n  "db.sqlite"\n  "items"\n  "name"\n  "a"\n',
            # 44 change a row
            'change a row\n  "db.sqlite"\n  "items"\n  "id"\n  "1"\n  "name"\n  "b"\n',
            # 45 delete a row
            'delete a row\n  "db.sqlite"\n  "items"\n  "id"\n  "1"\n',
            # 46 random number
            'random number\n  10\n',
            # 47 math
            'math\n  1\n  2\n  add\n',
            # 48 hash
            'hash\n  "a.txt"\n',
            # 49 compare a secret
            'name a value\n  a\n  "s1"\nname a value\n  b\n  "s2"\ncompare a secret\n  a\n  b\n',
            # 50 random token
            'random token\n  16\n  "abcdef"\n',
            # 51 send mail
            'name a value\n  pw\n  "secret"\nsend mail\n  "smtp://x"\n  "a@b"\n  "c@d"\n  "sub"\n  pw\n  ---\n  "body"\n',
            # 52 read the text of a web page
            'read the text of a web page\n  "http://example.com"\n  10\n',
            # 53 zip and unzip
            'zip and unzip\n  zip\n  "src"\n  "out.tar"\n',
            # 54 read the text of a PDF
            'read the text of a PDF\n  "a.pdf"\n  1\n  2\n',
            # 55 resize an image
            'resize an image\n  "a.png"\n  "b.png"\n  100\n  100\n',
            # 56 raise privileges
            'raise privileges\n  "id"\n',
            # 57 program arguments (raw & switch)
            'program arguments\n',
            'program arguments\n  "-c --color"\n  value as color\n  "-d --dance"\n  yes or no as dance\n',
            # 58 find files by age (with strict walk)
            'find files by age\n  "."\n  older than\n  "30 days"\n  strict walk\n',
            # 59 find files by size
            'find files by size\n  larger than\n  "0 bytes"\n',
            # 60 find files by permission
            'find files by permission\n  owner can run\n',
            # 61 sort lines
            'hand back a result as lines_in\n  "2"\nsort lines\n  from lines_in\n  smallest first\n  spaces\n  1\n',
            # 62 drop repeated lines
            'hand back a result\n  "a"\ndrop repeated lines\n',
            # 63 take a field
            'hand back a result\n  "a,b"\ntake a field\n  ","\n  1\n',
            # 64 keep lines (structural last!)
            'hand back a result\n  "a"\nkeep lines\n  last\n  5\n',
            # 65 read a written time
            'read a written time\n  "2024-02-29 12:30:00"\n',
            # 66 change a time
            'change a time\n  current time\n  add\n  "1 day"\n',
            # 67 count each group
            'hand back a result\n  "a"\ncount each group\n',
            # 68 watch a page
            'watch a page\n  5\n  "http://example.com"\n  hand back a result\n    last\n',
            # 69 clock
            'clock\n  every day at 07:00\n  "UTC"\n  hand back a result\n    "tick"\n',
            'clock\n  every Monday at 07:00\n  hand back a result\n    "tick"\n',
            'clock\n  every 5 minutes\n  hand back a result\n    "tick"\n',
            # 70 file exists
            'file exists\n  "a.txt"\n',
            # 71 same file contents
            'same file contents\n  "a.txt"\n  "b.txt"\n  second may be missing\n  require separate files\n',
            # 72 join path
            'join path\n  "backups/"\n  "photos/image.jpg"\n',
            # 73 file name
            'hand back a result as p\n  "a/b.txt"\nfile name\n  from p\n',
            # 74 parent folder
            'hand back a result as p\n  "a/b.txt"\nparent folder\n  from p\n',
            # 75 relative path
            'hand back a result as p\n  "a/b/c"\nrelative path\n  from p\n  "a"\n',
        ]
        for idx, s in enumerate(samples):
            with self.subTest(sample=idx, head=s.splitlines()[0]):
                parse_and_check(s)

    def test_prefix_pair_longest_match(self):
        _, nodes = parse_and_check('start a command and leave it running\n  "sleep"\n  "1"\nstop a running command\n')
        self.assertEqual([n["op_id"] for n in nodes], [40, 41])
        _, nodes = parse_and_check('name a value\n  a\n  "1"\nname a value\n  b\n  "2"\ncompare a secret\n  a\n  b\n')
        self.assertEqual(nodes[-1]["op_id"], 49)
        _, nodes = parse_and_check('hand back a result\n  "x"\ncount each group\n')
        self.assertEqual(nodes[-1]["op_id"], 67)

    def test_indentation_encoding_and_comments(self):
        # Exact §C 3-line message
        with self.assertRaises(read.ReadError) as ctx:
            read.parse_source_bytes(b'\n\n\n\n\n\nread a file\n   "x"\n')
        self.assertEqual(
            str(ctx.exception),
            'line 8: This input is indented 3 spaces.\nIt belongs under "read a file" on line 7.\nUse 2 spaces.',
        )
        # Indented root
        with self.assertRaises(read.ReadError) as ctx:
            read.parse_source_bytes(b'  read a file\n    "x"\n')
        self.assertIn("Use 0 spaces.", str(ctx.exception))
        # Tab indent
        with self.assertRaises(read.ReadError):
            read.parse_source_bytes(b'read a file\n\t"x"\n')
        # Trailing space on significant line
        with self.assertRaises(read.ReadError):
            read.parse_source_bytes(b'read a file \n  "x"\n')
        # CRLF and no EOF newline accepted
        parse_and_check(b'# comment\r\nread a file\r\n  "x"')
        # NUL, stray CR, invalid UTF-8 rejected
        with self.assertRaises(read.ReadError):
            read.parse_source_bytes(b'read a file\n  "x\x00"\n')
        with self.assertRaises(read.ReadError):
            read.parse_source_bytes(b'read a file\r  "x"\n')
        with self.assertRaises(read.ReadError):
            read.parse_source_bytes(b'read a file\n  "\xff"\n')
        # Inline comment rejected
        with self.assertRaises(read.ReadError):
            parse_and_check('hand back a result\n  "a" # inline\n')
        # Leaf with children rejected
        with self.assertRaises(read.ReadError):
            read.parse_source_bytes(b'read a file\n  "x"\n    "y"\n')
        # Separator with children rejected
        with self.assertRaises(read.ReadError):
            read.parse_source_bytes(b'choose\n  "yes"\n  ---\n    hand back a result\n      "a"\n  ---\n  nothing\n')

    def test_numbers_quotes_reserved_and_contextual(self):
        # Valid numbers
        parse_and_check('hand back a result\n  00\n  -3\n  42\n  1.25\n')
        # Invalid numbers
        for bad in ("+3", "3.", ".5", "1.2.3"):
            with self.subTest(bad=bad):
                with self.assertRaises(read.ReadError):
                    parse_and_check(f'hand back a result\n  {bad}\n')
        # Quote decoding (§C2)
        self.assertEqual(read.unescape_quoted(r'a\"b\\c\nd"e'), 'a"b\\\\c\\nd"e')
        self.assertEqual(read.unescape_quoted(r'\\"'), r'\"')
        # Contextual identifiers allowed; reserved rejected
        parse_and_check('name a value\n  equal\n  "1"\nname a value\n  move\n  "2"\nname a value\n  GET\n  "3"\nname a value\n  download\n  "4"\n')
        for r in ("as", "from", "last", "nothing", "spaces", "lines", "column", "columns", "first", "label", "count", "hash", "clock"):
            with self.subTest(reserved=r):
                with self.assertRaises(read.ReadError):
                    parse_and_check(f'read a file as {r}\n  "a"\n')
        # Quoted reserved spellings are data
        parse_and_check('hand back a result\n  "nothing"\n  "standard input"\n  "in place"\n  "---"\n  "last"\n  "hash"\n')
        # Double space in this item rejected
        with self.assertRaises(read.ReadError):
            parse_and_check('repeat\n  "a"\n  hand back a result\n    this  item\n')

    def test_dotted_literals_and_invalid_capture_numbers(self):
        for prefix in ("read a file\n  ", "count\n  from "):
            for filename in ("app.log", "contacts.csv", "board.txt", "app.log.old"):
                with self.subTest(prefix=prefix, filename=filename):
                    with self.assertRaises(read.ReadError) as err:
                        parse_and_check(prefix + filename)
                    self.assertIn(f'Quote "{filename}" for literal text', str(err.exception))
                    self.assertNotIn("capture", str(err.exception))
                    parse_and_check(prefix + f'"{filename}"')
            for capture in ("m.4", "last.9", "hit.01"):
                with self.assertRaisesRegex(read.ReadError, "is not a valid capture"):
                    parse_and_check(prefix + capture)

    def test_quoted_declarations_and_structural_restrictions(self):
        # Quoted declaration in ordinary name a value
        with self.assertRaises(read.ReadError):
            parse_and_check('name a value\n  "x"\n  "1"\n')
        # Quoted declaration in search text naming child
        with self.assertRaises(read.ReadError):
            parse_and_check('hand back a result\n  "a"\nsearch text\n  "a"\n  name a value\n    "hits"\n')
        # Bound repeat in op 30 rejected
        with self.assertRaises(read.ReadError):
            parse_and_check('do several at once\n  2\n  repeat as r\n    "a"\n    hand back a result\n      this item\n')
        # Root environment fails signature checking
        with self.assertRaises(read.ReadError) as ctx:
            parse_and_check('environment\n  PATH\n')
        self.assertTrue(str(ctx.exception).startswith("line 1:"))
        # Bare one-word op name inside environment rejected
        with self.assertRaises(read.ReadError):
            parse_and_check('run a command\n  "echo"\n  environment\n    hash\n')
        # Empty RHS env assignment rejected
        with self.assertRaises(read.ReadError):
            parse_and_check('run a command\n  "echo"\n  environment\n    MARK=\n')
        # Negative cases on new ops 70-75
        with self.assertRaises(read.ReadError):
            parse_and_check('same file contents\n  "a"\n  "b"\n  require separate files\n  second may be missing\n')
        with self.assertRaises(read.ReadError):
            parse_and_check('file name\n  "a/b"\n')
        with self.assertRaises(read.ReadError):
            parse_and_check('repeat\n  "a/b"\n  file name\n    this item\n')
        with self.assertRaisesRegex(read.ReadError, 'Use "from this item".*automatic input is last, which earlier repeat work may replace'):
            parse_and_check('repeat\n  "a/b"\n  parent folder\n    this item\n')
        with self.assertRaises(read.ReadError):
            parse_and_check('join path\n  from last\n  "a"\n')
        # read JSON invalid combos
        with self.assertRaises(read.ReadError):
            parse_and_check('hand back a result as j\n  "{}"\nread JSON\n  from j\n  "a.json"\n')
        with self.assertRaises(read.ReadError):
            parse_and_check('hand back a result as j\n  "{}"\nread JSON\n  lines\n  from j\n')
        # replace text both from and in place rejected in either order
        with self.assertRaises(read.ReadError):
            parse_and_check('read a file as f\n  "a"\nreplace text\n  from f\n  in place\n  "x"\n  ---\n  "y"\n')
        with self.assertRaises(read.ReadError):
            parse_and_check('read a file as f\n  "a"\nreplace text\n  in place\n  from f\n  "x"\n  ---\n  "y"\n')
        # move, copy, or delete as outside watch or on delete rejected
        with self.assertRaises(read.ReadError):
            parse_and_check('move, copy, or delete as d\n  move\n  "a"\n  "b"\n')
        with self.assertRaises(read.ReadError):
            parse_and_check('watch a path\n  1\n  "."\n  move, copy, or delete as d\n    delete\n    this item\n')
        # stop a running command without start rejected (C-079 style)
        with self.assertRaises(read.ReadError):
            parse_and_check('stop a running command\n')
        # captured operand root with as rejected
        with self.assertRaises(read.ReadError):
            parse_and_check('compare\n  hand back a result as x\n    "a"\n  "a"\n  equal\n')
        # program arguments switch form rejects reserved switch & as
        with self.assertRaises(read.ReadError):
            parse_and_check('program arguments\n  "--help"\n  yes or no as h\n')
        with self.assertRaises(read.ReadError):
            parse_and_check('program arguments as args\n  "-c"\n  value as color\n')

    def test_literal_sublanguages(self):
        # §I1 count filter
        self.assertEqual(check.parse_count_filter("count of Hit, Get, and Ign lines", 1), ["Hit", "Get", "Ign"])
        for bad in ('count', 'count of ', 'count of Hit, ', 'count of Hit and ', 'count of , Get', 'count of a,b'):
            with self.subTest(bad_count=bad):
                with self.assertRaises(read.ReadError):
                    check.parse_count_filter(bad, 1)
        # Unquoted count filter rejected
        with self.assertRaises(read.ReadError):
            parse_and_check('count\n  count of Hit\n')
        # Unfiltered count requires input
        with self.assertRaises(read.ReadError):
            parse_and_check('count\n')
        # §I2 POSIX extended regex: accept a**, reject (?:x)
        self.assertTrue(check.posix_extended_ok("a**"))
        self.assertTrue(check.posix_extended_ok("[0-9]+"))
        self.assertFalse(check.posix_extended_ok("(?:x)"))
        with self.assertRaises(read.ReadError):
            parse_and_check('match a pattern\n  search\n  "(?:x)"\n  "abc"\n')
        # §I2 schedules
        for bad in ('every monday at 07:00', 'every day at 07:00:05', 'every 0 minutes', 'every day at 24:00'):
            with self.subTest(bad_sched=bad):
                with self.assertRaises(read.ReadError):
                    parse_and_check(f'clock\n  {bad}\n  hand back a result\n    "tick"\n')
        # §I2 span overflow / zero
        with self.assertRaises(read.ReadError):
            parse_and_check('change a time\n  current time\n  add\n  "0 days"\n')
        with self.assertRaises(read.ReadError):
            parse_and_check('find files by age\n  older than\n  "99999999999999999999 weeks"\n')
        # §I3 search label escapes
        self.assertEqual(
            check.validate_search_label("{{}} -> {}", 1),
            [("lit", "{"), ("lit", "}"), ("lit", " "), ("lit", "-"), ("lit", ">"), ("lit", " "), ("match",)],
        )
        # 2-child search store without label uses INCOMING env (not search result)
        parse_and_check(
            'name a value\n  x\n  "seed"\n'
            'hand back a result\n  "abc"\n'
            'search text\n  "a"\n  name a value\n    x\n    "note"\n'
        )
        # Capture on non-match fails
        with self.assertRaises(read.ReadError):
            parse_and_check('hand back a result as t\n  "abc"\nhand back a result\n  t.1\n')


class TestC2FlowAndPartitions(unittest.TestCase):
    def test_plain_b_test_vs_rejecting_step_test_with_e(self):
        # Plain Form B: v defined on H and M survives even though E omits v!
        plain_ok = (
            'choose\n'
            '  "no"\n'
            '  ---\n'
            '  name a value\n'
            '    v\n'
            '    "h"\n'
            '  ---\n'
            '  name a value\n'
            '    v\n'
            '    "m"\n'
            '  --- on error\n'
            '  hand back a result\n'
            '    "e"\n'
            'hand back a result\n'
            '  v\n'
        )
        _, nodes = parse_and_check(plain_ok)
        # Coalesced slot: both H and M branch declarations share one canonical slot!
        h_slot = nodes[0]["children"][2]["children"][0]["slot"]
        m_slot = nodes[0]["children"][4]["children"][0]["slot"]
        self.assertEqual(h_slot, m_slot)

        # Plain Form B: invalid E STILL fails internally!
        plain_bad_e = (
            'choose\n'
            '  "no"\n'
            '  ---\n'
            '  hand back a result\n'
            '    "h"\n'
            '  ---\n'
            '  hand back a result\n'
            '    "m"\n'
            '  --- on error\n'
            '  hand back a result\n'
            '    does_not_exist\n'
        )
        with self.assertRaises(read.ReadError):
            parse_and_check(plain_bad_e)

        # Rejecting step Form B: v defined on H and M, continuing E omits v -> v UNAVAILABLE!
        step_bad = (
            'choose\n'
            '  read a file\n'
            '    "f.txt"\n'
            '  ---\n'
            '  name a value\n'
            '    v\n'
            '    "h"\n'
            '  ---\n'
            '  name a value\n'
            '    v\n'
            '    "m"\n'
            '  --- on error\n'
            '  hand back a result\n'
            '    "e"\n'
            'hand back a result\n'
            '  v\n'
        )
        with self.assertRaises(read.ReadError):
            parse_and_check(step_bad)

    def test_test_exports_on_false_and_rejection_edges(self):
        # With on error E: contents IS available in M (false success only), NOT in E!
        with_e_ok = (
            'choose\n'
            '  read a file as contents\n'
            '    "f.txt"\n'
            '  ---\n'
            '  hand back a result\n'
            '    contents\n'
            '  ---\n'
            '  hand back a result\n'
            '    contents\n'
            '  --- on error\n'
            '  hand back a result\n'
            '    "err"\n'
        )
        parse_and_check(with_e_ok)

        with_e_bad = with_e_ok.replace('"err"', 'contents')
        with self.assertRaises(read.ReadError):
            parse_and_check(with_e_bad)

        # Without on error E: rejection reaches M, so contents is NOT available in M!
        without_e_bad = (
            'choose\n'
            '  read a file as contents\n'
            '    "f.txt"\n'
            '  ---\n'
            '  hand back a result\n'
            '    contents\n'
            '  ---\n'
            '  hand back a result\n'
            '    contents\n'
        )
        with self.assertRaises(read.ReadError):
            parse_and_check(without_e_bad)

    def test_compare_last_preservation_in_b_vs_a(self):
        # Direct compare in B preserves incoming last even when absent on entry fails!
        b_ok = (
            'hand back a result\n'
            '  "keep"\n'
            'choose\n'
            '  compare\n'
            '    "1"\n'
            '    "2"\n'
            '    equal\n'
            '  ---\n'
            '  hand back a result\n'
            '    last\n'
            '  ---\n'
            '  hand back a result\n'
            '    last\n'
        )
        parse_and_check(b_ok)
        # In Form B with no prior last, compare does NOT provide last in H!
        b_no_last = (
            'choose\n'
            '  compare\n'
            '    "1"\n'
            '    "2"\n'
            '    equal\n'
            '  ---\n'
            '  hand back a result\n'
            '    last\n'
            '  ---\n'
            '  nothing\n'
        )
        with self.assertRaises(read.ReadError):
            parse_and_check(b_no_last)
        # In Form A with no prior last, compare DOES provide its predicate in S!
        a_ok = (
            'choose\n'
            '  compare\n'
            '    "1"\n'
            '    "2"\n'
            '    equal\n'
            '  --- on success\n'
            '  hand back a result\n'
            '    last\n'
            '  --- on error\n'
            '  nothing\n'
        )
        parse_and_check(a_ok)

    def test_on_missing_restricted_to_direct_path_read(self):
        with self.assertRaises(read.ReadError):
            parse_and_check(
                'choose\n'
                '  read a file\n'
                '    standard input\n'
                '  --- on success\n'
                '  nothing\n'
                '  --- on missing\n'
                '  nothing\n'
            )
        with self.assertRaises(read.ReadError):
            parse_and_check(
                'choose\n'
                '  file exists\n'
                '    "a"\n'
                '  --- on success\n'
                '  nothing\n'
                '  --- on missing\n'
                '  nothing\n'
            )

    def test_c154_secret_unavailable_diagnostic(self):
        src = (
            'name a value\n'
            '  known\n'
            '  "abc"\n'
            'choose\n'
            '  "no"\n'
            '  ---\n'
            '  name a value\n'
            '    hidden\n'
            '    "secret_val"\n'
            '  ---\n'
            '  nothing\n'
            'compare a secret\n'
            '  known\n'
            '  hidden\n'
        )
        with self.assertRaises(read.ReadError) as ctx:
            parse_and_check(src)
        msg = str(ctx.exception)
        self.assertEqual(msg, "line 14: A required stored name is unavailable on some paths. Define it on every path.")
        self.assertNotIn("x", msg)
        self.assertNotIn("secret_val", msg)
        self.assertNotIn("hidden", msg)

    def test_repeat_zero_pass_and_parallel_outer_update_rejected(self):
        # Local name declared in repeat does NOT survive zero passes
        with self.assertRaises(read.ReadError):
            parse_and_check(
                'repeat\n'
                '  "a"\n'
                '  name a value\n'
                '    local_v\n'
                '    this item\n'
                'hand back a result\n'
                '  local_v\n'
            )
        # Parallel repeat cannot update outer name
        with self.assertRaises(read.ReadError):
            parse_and_check(
                'name a value\n'
                '  acc\n'
                '  ""\n'
                'do several at once\n'
                '  2\n'
                '  repeat\n'
                '    "a"\n'
                '    name a value\n'
                '      acc\n'
                '      this item\n'
            )
        # this item rejected outside repeat and in repeat's own value lines
        with self.assertRaises(read.ReadError):
            parse_and_check('repeat\n  this item\n  hand back a result\n    "a"\n')


class TestC3LiveFileAndDiagnostics(unittest.TestCase):
    def test_h2_transfers(self):
        # One-line name a value preserves live file
        parse_and_check(
            'read a file\n  "a.txt"\n'
            'name a value\n  saved\n'
            'replace text\n  in place\n  "x"\n  ---\n  "y"\n'
        )
        # Preserving test (compare/search/count) carries live file into selected path
        parse_and_check(
            'read a file\n  "a.txt"\n'
            'choose\n'
            '  count\n'
            '    "count of a"\n'
            '  ---\n'
            '  replace text\n'
            '    in place\n'
            '    "a"\n'
            '    ---\n'
            '    "b"\n'
            '  ---\n'
            '  nothing\n'
        )
        # Pure replacement clears live file
        with self.assertRaises(read.ReadError) as ctx:
            parse_and_check(
                'read a file\n  "a.txt"\n'
                'replace text\n  "a"\n  ---\n  "b"\n'
                'replace text\n  in place\n  "b"\n  ---\n  "c"\n'
            )
        self.assertIn("in place needs a live file on every path.", str(ctx.exception))
        # Retry child does not inherit live file
        with self.assertRaises(read.ReadError):
            parse_and_check(
                'read a file\n  "a.txt"\n'
                'retry a step\n  replace text\n    in place\n    "a"\n    ---\n    "b"\n'
            )

    def test_h3_exact_repair_and_name_collision_avoidance(self):
        # Exact config case
        src = (
            'choose\n'
            '  read a file\n'
            '    "config.txt"\n'
            '  --- on success\n'
            '  replace text\n'
            '    in place\n'
            '    "debug=true"\n'
            '    ---\n'
            '    "debug=false"\n'
            '  --- on missing\n'
            '  hand back a result\n'
            '    "No config file"\n'
        )
        with self.assertRaises(read.ReadError) as ctx:
            parse_and_check(src)
        self.assertEqual(
            str(ctx.exception),
            'line 6: in place cannot edit a file read by a choose test.\n'
            'A choose test does not leave a file open for editing.\n'
            'Save the contents, replace the text, then write the result.\n'
            'choose\n'
            '  read a file as contents\n'
            '    "config.txt"\n'
            '  --- on success\n'
            '  replace text\n'
            '    from contents\n'
            '    "debug=true"\n'
            '    ---\n'
            '    "debug=false"\n'
            '  write a file\n'
            '    "config.txt"\n'
            '    last\n'
            '  --- on missing\n'
            '  hand back a result\n'
            '    "No config file"\n'
            'Alternatively, read "config.txt" inside the success path directly above replace text and keep in place.',
        )

        # When both contents and contents2 are taken -> chooses contents3!
        coll = (
            'name a value\n  contents\n  "1"\n'
            'name a value\n  contents2\n  "2"\n'
            'choose\n'
            '  read a file\n'
            '    "app.ini"\n'
            '  --- on success\n'
            '  replace text\n'
            '    in place\n'
            '    "a"\n'
            '    ---\n'
            '    "b"\n'
            '  --- on missing\n'
            '  nothing\n'
        )
        with self.assertRaises(read.ReadError) as ctx:
            parse_and_check(coll)
        self.assertIn("read a file as contents3", str(ctx.exception))
        self.assertIn("from contents3", str(ctx.exception))

        # Reuses existing binding on read test
        reused = (
            'choose\n'
            '  read a file as cfg\n'
            '    "app.ini"\n'
            '  --- on success\n'
            '  replace text\n'
            '    in place\n'
            '    "a"\n'
            '    ---\n'
            '    "b"\n'
            '  --- on missing\n'
            '  nothing\n'
        )
        with self.assertRaises(read.ReadError) as ctx:
            parse_and_check(reused)
        self.assertIn("read a file as cfg", str(ctx.exception))
        self.assertIn("from cfg", str(ctx.exception))

        # Unstable path (last) falls back to safe config example
        unstable = (
            'hand back a result\n  "app.ini"\n'
            'choose\n'
            '  read a file\n'
            '    last\n'
            '  --- on success\n'
            '  replace text\n'
            '    in place\n'
            '    "a"\n'
            '    ---\n'
            '    "b"\n'
            '  --- on missing\n'
            '  nothing\n'
        )
        with self.assertRaises(read.ReadError) as ctx:
            parse_and_check(unstable)
        self.assertIn('"config.txt"', str(ctx.exception))
        self.assertIn("Save the path to a name", str(ctx.exception))

    def test_cli_stderr_only_empty_stdout_exit_1_no_binary(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "bad.perform"
            p.write_text('environment\n  PATH\n', encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, str(ROOT / "reader" / "check.py"), str(p)],
                cwd=td,
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(proc.stdout, "")
            self.assertTrue(proc.stderr.startswith("line 1:"))
            self.assertFalse((Path(td) / "bad").exists())

            # Multiline §H3 repair on stderr only
            p2 = Path(td) / "h3.perform"
            p2.write_text(
                'choose\n  read a file\n    "config.txt"\n  --- on success\n'
                '  replace text\n    in place\n    "a"\n    ---\n    "b"\n'
                '  --- on missing\n  nothing\n',
                encoding="utf-8",
            )
            proc2 = subprocess.run(
                [sys.executable, str(ROOT / "reader" / "check.py"), str(p2)],
                cwd=td,
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc2.returncode, 1)
            self.assertEqual(proc2.stdout, "")
            self.assertEqual(proc2.stderr.count("line 6:"), 1)
            self.assertIn("Alternatively, read", proc2.stderr)
            self.assertFalse((Path(td) / "h3").exists())


class TestC4DetectorsAndGuards(unittest.TestCase):
    def test_detectors_with_launch_sentinel(self):
        # Launch sentinel: fail immediately if anything attempts to execute a program!
        with mock.patch.object(subprocess, "run", side_effect=AssertionError("NO LAUNCH ALLOWED")):
            with mock.patch.object(subprocess, "Popen", side_effect=AssertionError("NO LAUNCH ALLOWED")):
                # Trap 1: no legend, nested unreachable save a row as rowId -> sqlite3!
                nested_db = (
                    'choose\n'
                    '  "no"\n'
                    '  ---\n'
                    '  hand back a result\n'
                    '    "ok"\n'
                    '  ---\n'
                    '  save a row as rowId\n'
                    '    "db.sqlite"\n'
                    '    "t"\n'
                    '    "k"\n'
                    '    "v"\n'
                )
                self.assertIn("sqlite3", cp3_check.needed_tools({"id": "T1", "listing": nested_db}, {}))
                self.assertEqual(golden_check.page_class("examples/t1.perform", nested_db), "run")

                # Trap 2: quantity 42 adds NO op 42, NO tool, NO exclusion!
                qty_42 = 'hand back a result\n  42\n'
                self.assertEqual(cp3_check.needed_tools({"id": "T2", "listing": qty_42}, {}), [])
                self.assertEqual(golden_check.page_class("examples/t2.perform", qty_42), "run")

                # Quoted names / comments resembling headers add NONE!
                decoy = (
                    '# move, copy, or delete\n'
                    'hand back a result\n'
                    '  "save a row"\n'
                    '  "move, copy, or delete"\n'
                    '  "42"\n'
                )
                self.assertEqual(cp3_check.needed_tools({"id": "T3", "listing": decoy}, {}), [])
                self.assertEqual(golden_check.page_class("examples/t3.perform", decoy), "run")

                # Watched move, copy, or delete as destination STILL carries move exclusion!
                watched_move = (
                    'watch a path\n'
                    '  1\n'
                    '  "."\n'
                    '  repeat\n'
                    '    last\n'
                    '    move, copy, or delete as destination\n'
                    '      move\n'
                    '      this item\n'
                    '      "dst"\n'
                )
                cls = golden_check.page_class("examples/t4.perform", watched_move)
                self.assertEqual(cls, "move, copy, or delete")

                # Trap 3: renamed path / public omission keeps frozen exclusion & FIXED_PAGES!
                frozen_excl = {"examples/use-cases/secret-move.perform": "move, copy, or delete"}
                self.assertEqual(
                    golden_check.page_class(
                        "public/renamed-safe.perform",
                        qty_42,
                        identity="examples/use-cases/secret-move.perform",
                        frozen_exclusions=frozen_excl,
                    ),
                    "move, copy, or delete",
                )
                self.assertEqual(len(golden_check.FIXED_PAGES), 4)
                for fp in golden_check.FIXED_PAGES:
                    self.assertTrue(golden_check.is_fixed_page("renamed/copy.perform", identity=fp))

                # Fail closed on missing metadata, unknown op ID, malformed tree, parse failure!
                self.assertTrue(golden_check.page_class("examples/bad.perform", "").startswith("unclassified:"))
                self.assertTrue(golden_check.page_class("examples/bad.perform", "bad syntax here\n").startswith("unclassified:"))
                self.assertTrue(
                    golden_check.page_class(
                        "examples/bad.perform",
                        "",
                        tree=[{"kind": "step", "op_id": 999, "children": []}],
                    ).startswith("unclassified:")
                )
                with self.assertRaises(check.ClassificationError):
                    cp3_check.needed_tools({"id": "BAD1", "listing": ""}, {})
                with self.assertRaises(check.ClassificationError):
                    cp3_check.needed_tools({"id": "BAD2"}, {})
                with self.assertRaises(check.ClassificationError):
                    cp3_check.needed_tools(
                        {"id": "BAD3", "listing": qty_42},
                        {},
                        tree=[{"kind": "step", "op_id": 999, "children": []}],
                    )
                # Negative test returns []
                self.assertEqual(
                    cp3_check.needed_tools({"id": "NEG1", "compile": "error", "listing": "not valid"}, {}),
                    [],
                )



class TestC5Round1Regressions(unittest.TestCase):
    """Targeted positive + negative regressions for all 13 Round 1 review fixes."""

    def test_r1_01_h3_identifier_path_stability_and_form_b_reparse(self):
        stable = (
            'name a value\n  cfg\n  "config.txt"\n'
            'choose\n'
            '  read a file\n    cfg\n'
            '  --- on success\n'
            '  replace text\n    in place\n    "debug=true"\n    ---\n    "debug=false"\n'
            '  --- on missing\n'
            '  hand back a result\n    "No config file"\n'
        )
        with self.assertRaises(read.ReadError) as ctx:
            parse_and_check(stable)
        msg = str(ctx.exception)
        self.assertIn("read a file as contents\n    cfg", msg)
        self.assertIn("write a file\n    cfg\n    last", msg)
        repair_lines = msg.splitlines()[3:-1]
        parse_and_check('name a value\n  cfg\n  "config.txt"\n' + "\n".join(repair_lines) + "\n")

        unstable_id = (
            'name a value\n  cfg\n  "config.txt"\n'
            'choose\n'
            '  read a file\n    cfg\n'
            '  --- on success\n'
            '  name a value\n    cfg\n'
            '  replace text\n    in place\n    "a"\n    ---\n    "b"\n'
            '  --- on missing\n'
            '  nothing\n'
        )
        with self.assertRaises(read.ReadError) as ctx:
            parse_and_check(unstable_id)
        self.assertIn("Save the path to a name", str(ctx.exception))
        self.assertIn('"config.txt"', str(ctx.exception))

        protected_id = (
            'name a value\n  cfg\n  "config.txt"\n'
            'compare a secret\n  cfg\n  cfg\n'
            'choose\n'
            '  read a file\n    cfg\n'
            '  --- on success\n'
            '  replace text\n    in place\n    "a"\n    ---\n    "b"\n'
            '  --- on missing\n'
            '  nothing\n'
        )
        with self.assertRaises(read.ReadError) as ctx:
            parse_and_check(protected_id)
        self.assertIn('"config.txt"', str(ctx.exception))

        form_b = (
            'choose\n'
            '  read a file\n    "config.txt"\n'
            '  ---\n'
            '  replace text\n    in place\n    "a"\n    ---\n    "b"\n'
            '  ---\n'
            '  nothing\n'
        )
        with self.assertRaises(read.ReadError) as ctx:
            parse_and_check(form_b)
        msg_b = str(ctx.exception)
        self.assertNotIn("--- on success", msg_b)
        self.assertIn("that path", msg_b)
        parse_and_check("\n".join(msg_b.splitlines()[3:-1]) + "\n")

        form_a_err = (
            'choose\n'
            '  read a file\n    "config.txt"\n'
            '  --- on success\n'
            '  replace text\n    in place\n    "a"\n    ---\n    "b"\n'
            '  --- on error\n'
            '  nothing\n'
        )
        with self.assertRaises(read.ReadError) as ctx:
            parse_and_check(form_a_err)
        msg_ae = str(ctx.exception)
        self.assertIn("--- on error", msg_ae)
        parse_and_check("\n".join(msg_ae.splitlines()[3:-1]) + "\n")

    def test_r1_02_repeat_watch_listen_last_and_this_item(self):
        parse_and_check('repeat\n  "a.txt"\n  file name\n')
        parse_and_check('repeat\n  "hello"\n  search text\n    "h"\n')
        parse_and_check('repeat\n  "a"\n  hand back a result\n    last\n')

        parse_and_check(
            'watch a path\n  1\n  "."\n'
            '  repeat\n    last\n'
            '    move, copy, or delete as destination\n      copy\n      this item\n      the folder\n      "dst"\n'
            '    write a file\n      "log.txt"\n      "ok"\n'
        )

        parse_and_check('watch a path\n  1\n  "."\n  hand back a result\n    last\n')
        with self.assertRaises(read.ReadError):
            parse_and_check(
                'watch a path\n  1\n  "."\n'
                '  move, copy, or delete as destination\n    copy\n    last\n    the folder\n    "dst"\n'
            )
        with self.assertRaises(read.ReadError) as ctx:
            parse_and_check('watch a path\n  1\n  "."\n  hand back a result\n    this item\n')
        self.assertIn("this item", str(ctx.exception))

        parse_and_check('listen for HTTP\n  8080\n  POST\n  "/e"\n  hand back a result\n    last\n')
        with self.assertRaises(read.ReadError):
            parse_and_check('listen for HTTP\n  8080\n  POST\n  "/e"\n  hand back a result\n    this item\n')

    def test_r1_03_retry_and_in_order_drop_local_names(self):
        with self.assertRaises(read.ReadError):
            parse_and_check('retry a step\n  read a file as secret\n    "a.txt"\nhand back a result\n  secret\n')
        parse_and_check('retry a step as body\n  read a file\n    "a.txt"\nhand back a result\n  body\n')

        with self.assertRaises(read.ReadError):
            parse_and_check(
                'do several in order and stop at the first failure\n'
                '  read a file as local_x\n    "a.txt"\n'
                'hand back a result\n  local_x\n'
            )
        parse_and_check(
            'name a value\n  outer_v\n  "init"\n'
            'do several in order and stop at the first failure\n'
            '  name a value\n    outer_v\n    "next"\n'
            'hand back a result\n  outer_v\n'
        )

    def test_r1_04_h2_live_file_leaks_closed(self):
        with self.assertRaises(read.ReadError):
            parse_and_check(
                'choose\n  "yes"\n  ---\n  read a file\n    "a.txt"\n  ---\n  read a file\n    "a.txt"\n'
                'replace text\n  in place\n  "x"\n  ---\n  "y"\n'
            )
        with self.assertRaises(read.ReadError):
            parse_and_check(
                'read a file\n  "a.txt"\n'
                'how long something took\n'
                '  replace text\n    in place\n    "x"\n    ---\n    "y"\n'
            )
        with self.assertRaises(read.ReadError):
            parse_and_check(
                'read a file\n  "a.txt"\n'
                'do several in order and stop at the first failure\n'
                '  replace text\n    in place\n    "x"\n    ---\n    "y"\n'
            )
        parse_and_check(
            'do several in order and stop at the first failure\n'
            '  read a file\n    "a.txt"\n'
            '  replace text\n    in place\n    "x"\n    ---\n    "y"\n'
        )

    def test_r1_05_stop_g3_block_rules_and_j2_stdin(self):
        with self.assertRaises(read.ReadError):
            parse_and_check('stop\n')
        with self.assertRaises(read.ReadError):
            parse_and_check('repeat\n  "a"\n  hand back a result\n    this item\nstop\n')
        parse_and_check('repeat\n  "a"\n  stop\n')

        with self.assertRaises(read.ReadError):
            parse_and_check(
                'do several in order and stop at the first failure\n'
                '  fail with a short message\n    "boom"\n'
                '  hand back a result\n    "unreachable"\n'
            )
        with self.assertRaises(read.ReadError):
            parse_and_check(
                'do several in order and stop at the first failure\n'
                '  run a command\n    "true"\n'
                '  choose\n    command status\n    ---\n    nothing\n    ---\n    nothing\n'
            )
        with self.assertRaises(read.ReadError):
            parse_and_check(
                'do several in order and stop at the first failure\n'
                '  run a command\n    "true"\n'
                '  choose\n    compare\n      command status\n      0\n      equal\n'
                '    ---\n    nothing\n    ---\n    nothing\n'
            )
        parse_and_check(
            'do several in order and stop at the first failure\n'
            '  run a command\n    "true"\n'
            'choose\n  command status\n  ---\n  nothing\n  ---\n  nothing\n'
        )

        j2_cases = [
            'do several at once\n  2\n  repeat\n    "a"\n    read a file\n      standard input\n',
            'watch a path\n  1\n  "."\n  read a file\n    standard input\n',
            'listen for HTTP\n  8080\n  GET\n  "/"\n  read a file\n    standard input\n',
            'clock\n  every 5 minutes\n  read a file\n    standard input\n',
        ]
        for bad in j2_cases:
            with self.subTest(bad=bad.splitlines()[0]):
                with self.assertRaises(read.ReadError) as ctx:
                    parse_and_check(bad)
                self.assertIn("Read standard input before this operation and save it with as.", str(ctx.exception))

    def test_r1_06_op28_fail_as_choose_test(self):
        self.assertTrue(registry.BY_ID[28].testable)
        parse_and_check(
            'choose\n  fail with a short message\n    "x"\n  ---\n  nothing\n  ---\n  nothing\n'
        )
        parse_and_check(
            'choose\n  fail with a short message\n    "x"\n  --- on success\n  nothing\n  --- on error\n  nothing\n'
        )

    def test_r1_07_http_trailing_read_json_uses_incoming_snapshot(self):
        with self.assertRaises(read.ReadError) as ctx:
            parse_and_check('HTTP request\n  POST\n  "http://example.com"\n  10\n  read JSON\n')
        self.assertIn("read JSON", str(ctx.exception))
        parse_and_check('hand back a result\n  "{}"\nHTTP request\n  POST\n  "http://example.com"\n  10\n  read JSON\n')

    def test_r1_08_four_child_move_copy_requires_watch_and_path_member(self):
        with self.assertRaises(read.ReadError):
            parse_and_check('move, copy, or delete\n  copy\n  "a"\n  the folder\n  "dir"\n')
        with self.assertRaises(read.ReadError):
            parse_and_check('watch a path\n  1\n  "."\n  move, copy, or delete\n    copy\n    "a"\n    the folder\n    "dir"\n')
        parse_and_check(
            'watch a path\n  1\n  "."\n'
            '  repeat\n    last\n'
            '    move, copy, or delete as destination\n      move\n      this item\n      the folder\n      "dir"\n'
        )

    def test_r1_09_single_letter_long_switch_accepted(self):
        parse_and_check('program arguments\n  "--a"\n  yes or no as flag\n')
        for bad in ('"--1"', '"---a"', '"--help"', '"--tree"', '"--about"'):
            with self.subTest(bad=bad):
                with self.assertRaises(read.ReadError):
                    parse_and_check(f'program arguments\n  {bad}\n  yes or no as flag\n')

    def test_r1_10_environment_bare_reserved_ascii_identifiers(self):
        parse_and_check('run a command\n  "env"\n  environment\n    first\n    last\n    PATH\n    MARK="ok"\n')
        with self.assertRaises(read.ReadError):
            parse_and_check('run a command\n  "env"\n  environment\n    count\n')

    def test_r1_11_format_a_time_eligibility_across_reaching_kinds(self):
        parse_and_check('current time as now\nformat a time\n  from now\n  "%Y-%m-%d"\n')
        parse_and_check('format a time\n  from 1700000000\n  "%Y-%m-%d"\n')
        with self.assertRaises(read.ReadError):
            parse_and_check('hand back a result\n  "a"\ncount\nformat a time\n  "%Y"\n')
        with self.assertRaises(read.ReadError):
            parse_and_check('format a time\n  from "2026-01-01"\n  "%Y"\n')
        with self.assertRaises(read.ReadError):
            parse_and_check(
                'choose\n  "yes"\n  ---\n  current time\n  ---\n  count\n    "count of a"\n'
                'format a time\n  "%Y"\n'
            )

    def test_r1_12_golden_frozen_exclusions_and_execute_sentinel(self):
        self.assertEqual(len(golden_check.FROZEN_EXCLUSIONS), 16)
        self.assertEqual(golden_check.FROZEN_EXCLUSIONS, golden_check._load_frozen_exclusions())
        excl_id = next(iter(golden_check.FROZEN_EXCLUSIONS))
        self.assertEqual(
            golden_check.page_class("renamed/safe.perform", 'hand back a result\n  "hi"\n', identity=excl_id),
            "frozen compile-only",
        )

        with tempfile.TemporaryDirectory() as td:
            work = Path(td) / "work"
            pristine = Path(td) / "pristine"
            work.mkdir()
            pristine.mkdir()
            (work / "bad.perform").write_text('listen for HTTP\n  8080\n  GET\n  "/"\n  hand back a result\n    "ok"\n', encoding="utf-8")
            (work / "unparseable.perform").write_text('not valid syntax\n', encoding="utf-8")
            (work / "safe.perform").write_text('hand back a result\n  "ok"\n', encoding="utf-8")
            fake_bin = work / "fake_bin"
            fake_bin.write_text("", encoding="utf-8")

            with mock.patch.object(golden_check, "compile_page", return_value=(fake_bin, b"", b"", False, 0, None)), \
                 mock.patch.object(golden_check, "resolve_fixture_paths"), \
                 mock.patch.object(golden_check, "put_aside"), \
                 mock.patch.object(golden_check, "restore"), \
                 mock.patch.object(subprocess, "run", side_effect=AssertionError("NO LAUNCH ALLOWED")):
                _, err1, _, _, mode1 = golden_check.execute("cc", str(work), str(pristine), "bad.perform", "run")
                self.assertEqual(mode1, "compile")
                self.assertIn(b"blocked by detector:", err1)

                _, err2, _, _, mode2 = golden_check.execute("cc", str(work), str(pristine), "unparseable.perform", "run")
                self.assertEqual(mode2, "compile")
                self.assertIn(b"unclassified:", err2)

                _, _, _, _, mode3 = golden_check.execute("cc", str(work), str(pristine), "safe.perform", "compile")
                self.assertEqual(mode3, "compile")

    def test_r1_13_language_md_71_reasons_74_75_dots_and_stage_c_note(self):
        lang = (ROOT / "LANGUAGE.md").read_text(encoding="utf-8")
        sec74 = lang.split("## 74. parent folder", 1)[1].split("## 75. relative path", 1)[0]
        sec75 = lang.split("## 75. relative path", 1)[1].split("## L.", 1)[0]
        dot_ok = "`.`"
        dot_bad = "`. `"
        self.assertIn(f"gives {dot_ok} and LF", sec74)
        self.assertNotIn(dot_bad, sec74)
        self.assertIn(f"A normalized {dot_ok} base", sec75)
        self.assertIn(f"Equality returns {dot_ok} and LF", sec75)
        self.assertNotIn(dot_bad, sec75)

        sec71 = lang.split("## 71. same file contents", 1)[1].split("## 72. join path", 1)[0]
        fails71 = sec71.split("**Fails.**", 1)[1] if "**Fails.**" in sec71 else sec71
        reasons71 = [
            "same file contents could not use the first path",
            "same file contents could not use the second path",
            "same file contents cannot follow a symbolic link in ",
            "same file contents could not find ",
            "same file contents could not inspect ",
            "same file contents requires a regular file ",
            "same file contents could not read ",
            "same file contents requires separate files",
            "same file contents detected a change in ",
        ]
        for r in reasons71:
            self.assertIn(r, fails71)

        # Stage F replaced pre-Stage-F notes with public v1 prose.


class TestC6Round2Regressions(unittest.TestCase):
    """Targeted positive + negative regressions for all Round 2 review fixes."""

    def test_r2_01_format_a_time_all_eligible_sources_and_empty_seed(self):
        # All eligible producers accepted directly and via unchanged bindings
        parse_and_check('read a file\n  "t.txt"\nformat a time\n  "%Y"\n')
        parse_and_check('read a file as t\n  "t.txt"\nformat a time\n  from t\n  "%Y"\n')
        parse_and_check('math\n  1700000000\n  0\n  add\nformat a time\n  "%Y"\n')
        parse_and_check('hand back a result\n  "1700000000"\nformat a time\n  "%Y"\n')
        parse_and_check('current time\nformat a time\n  "%Y"\n')
        parse_and_check('read a written time\n  "2026-01-01"\nformat a time\n  "%Y"\n')
        parse_and_check('change a time\n  current time\n  add\n  "1 day"\nformat a time\n  "%Y"\n')
        parse_and_check('format a time\n  from 1700000000\n  "%Y"\n')
        # Empty seed taking first nonempty contribution's time eligibility
        parse_and_check(
            'name a value\n  t\n  ""\n'
            'current time as now\n'
            'name a value\n  t\n  now\n'
            'format a time\n  from t\n  "%Y"\n'
        )
        # Ineligible: combining two nonempty values, count, format a time, merge with count, direct quoted from
        with self.assertRaises(read.ReadError):
            parse_and_check('format a time\n  "%Y"\n')
        with self.assertRaises(read.ReadError):
            parse_and_check('read a file\n  "a.txt"\nformat a time\n  "%Y"\nformat a time\n  "%Y"\n')
        with self.assertRaises(read.ReadError):
            parse_and_check(
                'choose\n  "yes"\n  ---\n  read a file\n    "t.txt"\n  ---\n  format a time\n    from 1700000000\n    "%Y"\n'
                'format a time\n  "%Y"\n'
            )
        with self.assertRaises(read.ReadError):
            parse_and_check(
                'current time as a\n'
                'name a value\n  t\n  a\n'
                'name a value\n  t\n  "1"\n'
                'format a time\n  from t\n  "%Y"\n'
            )

    def test_r2_02_repeat_preserves_match_and_time_kinds(self):
        # Match capture preserved across repeat pass (both last.1 and saved item.1)
        parse_and_check(
            'match a pattern as m\n  search\n  "([0-9]+)"\n  "id=42"\n'
            'repeat\n  m\n  hand back a result\n    last.1\n'
        )
        parse_and_check(
            'match a pattern as m\n  search\n  "([0-9]+)"\n  "id=42"\n'
            'repeat\n  m\n  name a value\n    item\n  hand back a result\n    item.1\n'
        )
        # Time eligibility preserved across repeat pass
        parse_and_check(
            'current time\n'
            'repeat\n  last\n  format a time\n    "%Y"\n'
        )
        # Mixed match + plain text inside repeat must reject .1
        with self.assertRaises(read.ReadError):
            parse_and_check(
                'match a pattern as m\n  search\n  "([0-9]+)"\n  "id=42"\n'
                'repeat\n  m\n  "plain"\n  hand back a result\n    last.1\n'
            )

    def test_r2_03_four_child_move_copy_rejects_watch_batch_outside_repeat(self):
        # Watch batch last directly without repeat -> rejected
        with self.assertRaises(read.ReadError):
            parse_and_check(
                'watch a path\n  1\n  "."\n'
                '  move, copy, or delete\n    copy\n    last\n    the folder\n    "dir"\n'
            )
        # Saved batch name outside repeat -> rejected
        with self.assertRaises(read.ReadError):
            parse_and_check(
                'watch a path\n  1\n  "."\n'
                '  name a value\n    batch\n'
                '  move, copy, or delete\n    copy\n    batch\n    the folder\n    "dst"\n'
            )
        # Repeating over saved batch name -> accepted!
        parse_and_check(
            'watch a path\n  1\n  "."\n'
            '  name a value\n    batch\n'
            '  repeat\n    batch\n'
            '    move, copy, or delete as destination\n      copy\n      this item\n      the folder\n      "dst"\n'
        )

    def test_r2_04_contained_block_stop_exhausted_retry_and_op28_choose_merge(self):
        # Block stop continues so caller names after it are reachable
        parse_and_check(
            'do several in order and stop at the first failure\n'
            '  fail with a short message\n    "x"\n'
            'name a value\n  y\n  "1"\n'
            'hand back a result\n  y\n'
        )
        # Block stop with as binding publishes defined empty result
        parse_and_check(
            'do several in order and stop at the first failure as b\n'
            '  fail with a short message\n    "x"\n'
            'hand back a result\n  b\n'
        )
        # Choose branch with stopped block MUST be merged -> v unavailable on H path
        with self.assertRaises(read.ReadError):
            parse_and_check(
                'choose\n  "yes"\n  ---\n'
                '  do several in order and stop at the first failure\n    fail with a short message\n      "x"\n'
                '  ---\n  name a value\n    v\n    "1"\n'
                'hand back a result\n  v\n'
            )
        # Block with match a pattern might stop -> last is not guaranteed match
        with self.assertRaises(read.ReadError):
            parse_and_check(
                'do several in order and stop at the first failure\n'
                '  read a file\n    "a.txt"\n'
                '  match a pattern\n    search\n    "(a)"\n    "abc"\n'
                'hand back a result\n  last.1\n'
            )
        # Exhausted retry continues
        parse_and_check(
            'retry a step\n  fail with a short message\n    "x"\n'
            'name a value\n  y\n  "1"\n'
            'hand back a result\n  y\n'
        )
        with self.assertRaises(read.ReadError):
            parse_and_check(
                'choose\n  "yes"\n  ---\n'
                '  retry a step\n    fail with a short message\n      "x"\n'
                '  ---\n  name a value\n    v\n    "1"\n'
                'hand back a result\n  v\n'
            )
        # op 28 as choose test omits unreachable success/held branch from merge
        parse_and_check(
            'choose\n  fail with a short message\n    "x"\n'
            '  --- on success\n  write a file\n    "a"\n'
            '  --- on error\n  hand back a result\n    "ok"\n'
            'hand back a result\n  last\n'
        )
        parse_and_check(
            'choose\n  fail with a short message\n    "x"\n'
            '  ---\n  write a file\n    "a"\n'
            '  ---\n  hand back a result\n    "ok"\n'
            'hand back a result\n  last\n'
        )

    def test_r2_05_repeat_early_stop_exit_merged(self):
        with self.assertRaises(read.ReadError):
            parse_and_check(
                'match a pattern as m\n  search\n  "(a)"\n  "a"\n'
                'repeat\n  "x"\n'
                '  name a value\n    m\n    "plain"\n'
                '  stop\n'
                'hand back a result\n  m.1\n'
            )

    def test_r2_06_j2_stdin_banned_inside_operands(self):
        cases = [
            'clock\n  every 5 minutes\n  compare\n    read a file\n      standard input\n    "x"\n    equal\n',
            'watch a path\n  1\n  "."\n  math\n    read a file\n      standard input\n    1\n    add\n',
            'listen for HTTP\n  8080\n  GET\n  "/"\n  compare\n    read a file\n      standard input\n    "x"\n    equal\n',
            'do several at once\n  2\n  repeat\n    "a"\n    compare\n      read a file\n        standard input\n      "x"\n      equal\n',
        ]
        for bad in cases:
            with self.subTest(bad=bad.splitlines()[0]):
                with self.assertRaises(read.ReadError) as ctx:
                    parse_and_check(bad)
                self.assertIn("Read standard input before this operation and save it with as.", str(ctx.exception))

    def test_r2_07_g3_nested_status_choice_and_raise_privileges(self):
        # Nested choice under retry after direct run a command -> rejected
        with self.assertRaises(read.ReadError):
            parse_and_check(
                'do several in order and stop at the first failure\n'
                '  run a command\n    "true"\n'
                '  retry a step\n    choose\n      command status\n      ---\n      nothing\n      ---\n      nothing\n'
            )
        # Nested choice checking block failed under how long something took -> rejected
        with self.assertRaises(read.ReadError):
            parse_and_check(
                'do several in order and stop at the first failure\n'
                '  run a command\n    "true"\n'
                '  how long something took\n    choose\n      block failed\n      ---\n      nothing\n      ---\n      nothing\n'
            )
        # Direct raise privileges (op 56) followed by same-block command status choice -> rejected
        with self.assertRaises(read.ReadError):
            parse_and_check(
                'do several in order and stop at the first failure\n'
                '  raise privileges\n    "id"\n'
                '  choose\n    command status\n    ---\n    nothing\n    ---\n    nothing\n'
            )
        # Positive: timed command is NOT a direct block child, so later choice IS allowed
        parse_and_check(
            'do several in order and stop at the first failure\n'
            '  how long something took\n    run a command\n      "true"\n'
            '  choose\n    command status\n    ---\n    nothing\n    ---\n    nothing\n'
        )

    def test_r2_08_form_b_m_branch_h3_safe_repair_only(self):
        form_b_m = (
            'choose\n'
            '  read a file\n    "config.txt"\n'
            '  ---\n'
            '  nothing\n'
            '  ---\n'
            '  replace text\n    in place\n    "a"\n    ---\n    "b"\n'
        )
        with self.assertRaises(read.ReadError) as ctx:
            parse_and_check(form_b_m)
        msg = str(ctx.exception)
        self.assertIn("debug=true", msg)
        self.assertIn("No config file", msg)
        self.assertNotIn("nothing", msg)
        self.assertIn('"config.txt"', msg)

    def test_r2_09_wait_literal_decimal_validation(self):
        parse_and_check('wait\n  0.25\n')
        parse_and_check('wait\n  "1.5"\n')
        for bad in ('0', '0.0', '"0.0"', '"-1"', '"nope"', '"inf"', '"nan"', '"99999999999999999999"'):
            with self.subTest(bad=bad):
                with self.assertRaises(read.ReadError):
                    parse_and_check(f'wait\n  {bad}\n')

    def test_r2_10_listen_http_port_range_and_route_slash(self):
        parse_and_check('listen for HTTP\n  1\n  GET\n  "/"\n  hand back a result\n    "ok"\n')
        parse_and_check('listen for HTTP\n  65535\n  GET\n  "/health"\n  hand back a result\n    "ok"\n')
        for bad_port in ('0', '65536', '"65536"'):
            with self.subTest(port=bad_port):
                with self.assertRaises(read.ReadError):
                    parse_and_check(f'listen for HTTP\n  {bad_port}\n  GET\n  "/"\n  hand back a result\n    "ok"\n')
        with self.assertRaises(read.ReadError):
            parse_and_check('listen for HTTP\n  8080\n  GET\n  "health"\n  hand back a result\n    "ok"\n')

    def test_r2_11_stop_inside_event_handler_boundary_rejected(self):
        for ev in (
            'repeat\n  "a"\n  watch a path\n    1\n    "."\n    stop\n',
            'repeat\n  "a"\n  listen for HTTP\n    8080\n    GET\n    "/"\n    stop\n',
            'repeat\n  "a"\n  watch a page\n    1\n    "http://example.com"\n    stop\n',
            'repeat\n  "a"\n  clock\n    every 5 minutes\n    stop\n',
        ):
            with self.subTest(ev=ev.splitlines()[2].strip()):
                with self.assertRaises(read.ReadError):
                    parse_and_check(ev)

class TestC7Round3Regressions(unittest.TestCase):
    def test_r3_01_unreachable_merge_keeps_names_and_no_stop_exit(self):
        # Claude D1: block whose child choice fails on every branch keeps outer names
        parse_and_check(
            'name a value\n  n\n  "1"\n'
            'do several in order and stop at the first failure\n'
            '  choose\n    "yes"\n    ---\n'
            '    fail with a short message\n      "a"\n'
            '    ---\n'
            '    fail with a short message\n      "b"\n'
            'hand back a result\n  n\n'
        )
        # Unreachable stop after fail must not poison outer repeat exit names
        parse_and_check(
            'name a value\n  x\n  "1"\n'
            'repeat\n  "a"\n'
            '  fail with a short message\n    "boom"\n'
            '  stop\n'
            'hand back a result\n  x\n'
        )

    def test_r3_02_op31_block_stop_merges_outer_names_and_earlier_rejection(self):
        # Claude D2 Reproducer A: earlier read can reject before stop -> post-block append runs -> m.1 rejected
        with self.assertRaises(read.ReadError):
            parse_and_check(
                'match a pattern as m\n  search\n  "(a)"\n  "a"\n'
                'repeat\n  "x"\n'
                '  do several in order and stop at the first failure\n'
                '    read a file\n      "f.txt"\n'
                '    stop\n'
                '  name a value\n    m\n    "plain"\n'
                'hand back a result\n  m.1\n'
            )
        # Claude D2 Reproducer B / Grok3 #1: block may stop before replacing plain m with match -> m.1 rejected
        with self.assertRaises(read.ReadError):
            parse_and_check(
                'name a value\n  m\n  "plain"\n'
                'do several in order and stop at the first failure\n'
                '  match a pattern\n    search\n    "(a)"\n    "a"\n'
                '  name a value\n    m\n'
                'hand back a result\n  m.1\n'
            )
        # Also reject when block may stop after read before replacing plain m with match
        with self.assertRaises(read.ReadError):
            parse_and_check(
                'name a value\n  m\n  "plain"\n'
                'do several in order and stop at the first failure\n'
                '  read a file\n    "a.txt"\n'
                '  match a pattern\n    search\n    "(a)"\n    "a"\n'
                '  name a value\n    m\n'
                'hand back a result\n  m.1\n'
            )

    def test_r3_03_retry_exhaustion_merged_into_result_and_outer_names(self):
        # Claude D3 / Grok3 #1: retried match may exhaust to empty text -> last.1 rejected
        with self.assertRaises(read.ReadError):
            parse_and_check(
                'retry a step\n'
                '  match a pattern\n    search\n    "(a)"\n    "abc"\n'
                'hand back a result\n  last.1\n'
            )
        # Retried block replacing outer plain m with match may exhaust -> m.1 rejected
        with self.assertRaises(read.ReadError):
            parse_and_check(
                'name a value\n  m\n  "plain"\n'
                'retry a step\n'
                '  do several in order and stop at the first failure\n'
                '    read a file\n      "a.txt"\n'
                '    match a pattern\n      search\n      "(a)"\n      "a"\n'
                '    name a value\n      m\n'
                'hand back a result\n  m.1\n'
            )
        # Retried read a file may exhaust -> time_ok cleared
        with self.assertRaises(read.ReadError):
            parse_and_check(
                'retry a step\n'
                '  read a file\n    "epoch.txt"\n'
                'format a time\n  "%Y"\n'
            )

    def test_r3_04_always_failing_block_or_retry_as_choose_test(self):
        # Grok1 #1 / Grok2 #1: Form A with always-stopping block omits S, keeps E binding
        parse_and_check(
            'choose\n'
            '  do several in order and stop at the first failure\n'
            '    fail with a short message\n      "x"\n'
            '  --- on success\n  nothing\n'
            '  --- on error\n  name a value\n    onlye\n    "1"\n'
            'hand back a result\n  onlye\n'
        )
        # Form A with always-exhausted retry omits S, keeps E result
        parse_and_check(
            'choose\n'
            '  retry a step\n    fail with a short message\n      "x"\n'
            '  --- on success\n  write a file\n    "a"\n'
            '  --- on error\n  hand back a result\n    "ok"\n'
            'hand back a result\n  last\n'
        )
        # Form B without E with always-exhausted retry routes pre-test state to M
        parse_and_check(
            'hand back a result\n  "keep"\n'
            'choose\n'
            '  retry a step\n    fail with a short message\n      "x"\n'
            '  ---\n  write a file\n    "h"\n'
            '  ---\n  nothing\n'
            'hand back a result\n  last\n'
        )
        # Form B with E and always-exhausted retry omits H and M, keeps E result
        parse_and_check(
            'choose\n'
            '  retry a step\n    fail with a short message\n      "x"\n'
            '  ---\n  write a file\n    "a"\n'
            '  ---\n  hand back a result\n    "ok"\n'
            'hand back a result\n  last\n'
        )
        # Form B with E and always-exhausted retry with explicit --- on error
        parse_and_check(
            'choose\n'
            '  retry a step\n    fail with a short message\n      "x"\n'
            '  ---\n  write a file\n    "a"\n'
            '  ---\n  write a file\n    "b"\n'
            '  --- on error\n  hand back a result\n    "ok"\n'
            'hand back a result\n  last\n'
        )
        # Retry of always-stopping block is also always-exhausted
        parse_and_check(
            'choose\n'
            '  retry a step\n'
            '    do several in order and stop at the first failure\n'
            '      fail with a short message\n        "x"\n'
            '  --- on success\n  write a file\n    "a"\n'
            '  --- on error\n  hand back a result\n    "ok"\n'
            'hand back a result\n  last\n'
        )

    def test_r3_05_wait_literal_strict_decimal_no_hang(self):
        # Claude D4: exponents, underscores, whitespace rejected cleanly without int() hang
        for bad in ('"1e999999999"', '"1_000"', '" 1 "', '"1 "', '"1e2"'):
            with self.subTest(bad=bad):
                with self.assertRaises(read.ReadError) as ctx:
                    parse_and_check(f'wait\n  {bad}\n')
                self.assertIn("line 2:", str(ctx.exception))

    def test_r3_06_as_binding_in_unreachable_code_accepted(self):
        # Claude D5: structurally valid "as" after stop is accepted
        parse_and_check(
            'repeat\n  "a"\n  stop\n'
            '  read a file as x\n    "f.txt"\n'
        )

    def test_r3_07_watch_page_resets_last_time_ok(self):
        # Grok1 #2: new page in watch a page is NOT time_ok even after current time
        with self.assertRaises(read.ReadError):
            parse_and_check(
                'current time\n'
                'watch a page\n  1\n  "http://example.com"\n'
                '  format a time\n    "%Y"\n'
            )
        # Saved eligible time still works via from now
        parse_and_check(
            'current time as now\n'
            'watch a page\n  1\n  "http://example.com"\n'
            '  format a time\n    from now\n    "%Y"\n'
        )

    def test_r3_08_how_long_propagates_child_fail_and_stop(self):
        # Grok3 #2: child fail or stop prevents completing/binding how long something took
        with self.assertRaises(read.ReadError):
            parse_and_check(
                'how long something took as t\n'
                '  fail with a short message\n    "x"\n'
                'hand back a result\n  t\n'
            )
        with self.assertRaises(read.ReadError):
            parse_and_check(
                'repeat\n  "a"\n'
                '  how long something took as t\n    stop\n'
            )

    def test_r3_09_compare_choose_with_on_error_omits_unreachable_e(self):
        # Grok3 #3: plain compare cannot reject -> E is omitted from merge
        parse_and_check(
            'choose\n'
            '  compare\n    "a"\n    "a"\n    equal\n'
            '  --- on success\n  name a value\n    v\n    "1"\n'
            '  --- on error\n  nothing\n'
            'hand back a result\n  v\n'
        )
        parse_and_check(
            'choose\n'
            '  compare\n    "a"\n    "b"\n    equal\n'
            '  ---\n  name a value\n    v\n    "1"\n'
            '  ---\n  name a value\n    v\n    "2"\n'
            '  --- on error\n  nothing\n'
            'hand back a result\n  v\n'
        )
        # When compare wraps a rejecting operand step, E IS reachable so v is NOT guaranteed
        with self.assertRaises(read.ReadError):
            parse_and_check(
                'choose\n'
                '  compare\n'
                '    read a file\n      "a.txt"\n'
                '    "a"\n    equal\n'
                '  --- on success\n  name a value\n    v\n    "1"\n'
                '  --- on error\n  nothing\n'
                'hand back a result\n  v\n'
            )

    def test_r3_10_listen_http_numeric_route_and_pdf_page_order(self):
        # Grok1 #3 / Grok2 #3 / Grok3 #6: numeric route literals do not start with /
        for bad_route in ('8080', '1', '1.5'):
            with self.subTest(route=bad_route):
                with self.assertRaises(read.ReadError):
                    parse_and_check(
                        f'listen for HTTP\n  8080\n  GET\n  {bad_route}\n'
                        '  hand back a result\n    "ok"\n'
                    )
        # Grok1 #4 / Grok2 #4 / Grok3 #7: reversed literal PDF page bounds rejected
        for p1, p2 in (('5', '2'), ('"2"', '"1"')):
            with self.subTest(p1=p1, p2=p2):
                with self.assertRaises(read.ReadError):
                    parse_and_check(f'read the text of a PDF\n  "a.pdf"\n  {p1}\n  {p2}\n')
        parse_and_check('read the text of a PDF\n  "a.pdf"\n  2\n  5\n')
        parse_and_check('read the text of a PDF\n  "a.pdf"\n  3\n  3\n')

    def test_r3_11_math_change_time_whole_literals_and_format_quoted_epoch(self):
        # Grok2 #2 / Grok3 #4: invalid fixed whole-number literals rejected
        for bad in (
            'math\n  "hello"\n  1\n  add\n',
            'math\n  1.5\n  1\n  add\n',
            'math\n  "1.5"\n  1\n  add\n',
            'math\n  9223372036854775808\n  0\n  add\n',
            'change a time\n  "hello"\n  add\n  "1 day"\n',
            'change a time\n  "1.5"\n  add\n  "1 day"\n',
        ):
            with self.subTest(src=bad.replace("\n", " / ")):
                with self.assertRaises(read.ReadError):
                    parse_and_check(bad)
        # Stored name remains allowed at compile time
        parse_and_check('name a value\n  x\n  "hello"\nmath\n  x\n  1\n  add\n')
        # Grok3 #5: quoted whole-number literal accepted in format a time from
        parse_and_check('format a time\n  from "1700000000"\n  "%Y"\n')
        with self.assertRaises(read.ReadError):
            parse_and_check('format a time\n  from "2026-01-01"\n  "%Y"\n')

class TestC8Round4Regressions(unittest.TestCase):
    def test_r4_01_noncontinuing_operand_propagates_to_parent(self):
        # Grok1 #1 Reproducer A: compare/math/change a time wrapping non-continuing operand cannot bind as
        for src in (
            'compare as c\n  how long something took\n    fail with a short message\n      "x"\n  "1"\n  equal\nhand back a result\n  c\n',
            'math as n\n  how long something took\n    fail with a short message\n      "x"\n  1\n  add\nhand back a result\n  n\n',
            'change a time as t\n  how long something took\n    fail with a short message\n      "x"\n  add\n  "1 day"\nhand back a result\n  t\n',
        ):
            with self.subTest(op=src.splitlines()[0]):
                with self.assertRaises(read.ReadError):
                    parse_and_check(src)
        # Grok1 #1 Reproducer B: choose Form A/B omits unreachable S/H when compare operand never continues
        parse_and_check(
            'choose\n'
            '  compare\n'
            '    how long something took\n      fail with a short message\n        "x"\n'
            '    "1"\n    equal\n'
            '  --- on success\n  nothing\n'
            '  --- on error\n  name a value\n    onlye\n    "1"\n'
            'hand back a result\n  onlye\n'
        )
        parse_and_check(
            'choose\n'
            '  compare\n'
            '    how long something took\n      fail with a short message\n        "x"\n'
            '    "1"\n    equal\n'
            '  ---\n  nothing\n'
            '  ---\n  name a value\n    onlym\n    "1"\n'
            'hand back a result\n  onlym\n'
        )

    def test_r4_02_wrappers_and_raw_program_arguments_not_rejectable(self):
        # Grok2 #1: retry/block/how long around plain compare, and raw program arguments, omit unreachable E
        for test_expr in (
            '  retry a step\n    compare\n      "a"\n      "b"\n      equal\n',
            '  do several in order and stop at the first failure\n    compare\n      "a"\n      "a"\n      equal\n',
            '  how long something took\n    compare\n      "a"\n      "a"\n      equal\n',
            '  program arguments\n',
        ):
            with self.subTest(test_expr=test_expr.strip().splitlines()[0]):
                parse_and_check(
                    'choose\n' + test_expr +
                    '  --- on success\n  name a value\n    v\n    "1"\n'
                    '  --- on error\n  nothing\n'
                    'hand back a result\n  v\n'
                )
        # Switch form of program arguments IS rejectable, so E stays reachable
        with self.assertRaises(read.ReadError):
            parse_and_check(
                'choose\n'
                '  program arguments\n    "-v"\n'
                '  --- on success\n  name a value\n    v\n    "1"\n'
                '  --- on error\n  nothing\n'
                'hand back a result\n  v\n'
            )

    def test_r4_03_retry_stop_nonfinishing_target_that_can_reject_exhausts(self):
        # Claude D1: retried watch a path can fail setup -> exhausts -> caller continues without k
        with self.assertRaises(read.ReadError):
            parse_and_check(
                'choose\n'
                '  "yes"\n'
                '  ---\n'
                '  retry a step\n'
                '    watch a path\n      1\n      "in"\n      hand back a result\n        "x"\n'
                '  ---\n'
                '  name a value\n    k\n    "v"\n'
                'hand back a result\n  k\n'
            )

    def test_r4_04_how_long_clears_stopped_block_catcher_must_fail(self):
        # Claude D2: how long over stopped block finishes normally -> S runs -> onlye not defined
        with self.assertRaises(read.ReadError):
            parse_and_check(
                'choose\n'
                '  how long something took\n'
                '    do several in order and stop at the first failure\n'
                '      fail with a short message\n        "x"\n'
                '  --- on success\n  nothing\n'
                '  --- on error\n  name a value\n    onlye\n    "1"\n'
                'hand back a result\n  onlye\n'
            )

    def test_r4_05_unreachable_sequential_names_and_dead_last(self):
        # Claude D3: name declared in unreachable code stays visible to next unreachable step
        parse_and_check(
            'repeat\n  "a"\n  stop\n'
            '  read a file as x\n    "f.txt"\n'
            '  hand back a result\n    x\n'
        )

    def test_r4_06_search_store_clears_time_ok_and_as_duplicate_rejected(self):
        # Claude D4: replacing t via search text store clears time_ok
        with self.assertRaises(read.ReadError):
            parse_and_check(
                'current time as t\n'
                'hand back a result\n  "abc"\n'
                'search text\n  "a"\n  name a value\n    t\n'
                'format a time\n  from t\n  "%Y"\n'
            )
        # Claude D5: header as name duplicating child search store is rejected
        with self.assertRaises(read.ReadError):
            parse_and_check(
                'hand back a result\n  "abc"\n'
                'search text as hits\n  "a"\n  name a value\n    hits\n'
            )

    def test_r4_07_written_time_impossible_calendar_dates_deferred_to_runtime(self):
        # Claude D6 / Grok2 #2: well-formed shape compiles; impossible dates are runtime errors
        parse_and_check('read a written time\n  "2023-02-30"\n')
        parse_and_check('read a written time\n  "2024-02-30"\n')
        parse_and_check('read a written time\n  "2024-01-01 24:00"\n')
        with self.assertRaises(read.ReadError):
            parse_and_check('read a written time\n  "2024-2-01"\n')

    def test_r4_08_random_token_and_split_join_literals(self):
        # Claude D7 / Grok1 #2,#3 / Grok2 #6 / Grok3 #3,#4
        parse_and_check('random token\n  1048576\n  "abc"\n')
        # §15 / §E1: no-dash form is join; "" supplies a legal blank line.
        t_join = parse_and_check('split and join lines\n  "ab"\n  ""\n')
        self.assertEqual(t_join[1][0]["form"], "join")
        for bad in (
            'random token\n  1048577\n  "abc"\n',
            'random token\n  "1048577"\n  "abc"\n',
            'random token\n  2000000\n  "ab"\n',
            'random token\n  4\n  ""\n',
            'split and join lines\n  "a"\n  ---\n  ""\n',
        ):
            with self.subTest(src=bad.replace("\n", " / ")):
                with self.assertRaises(read.ReadError):
                    parse_and_check(bad)

    def test_r4_09_config_key_resize_paths_and_numeric_spans(self):
        # Grok2 #3, #4, #5 / Grok3 #1
        for bad in (
            'read a config file\n  "app.cfg"\n  1.5\n',
            'resize an image\n  1\n  1\n  10\n  10\n',
            'resize an image\n  "1"\n  1\n  10\n  10\n',
            'find files by age\n  older than\n  30\n',
            'find files by size\n  larger than\n  10\n',
            'change a time\n  1\n  add\n  1\n',
        ):
            with self.subTest(src=bad.replace("\n", " / ")):
                with self.assertRaises(read.ReadError):
                    parse_and_check(bad)

    def test_r4_10_join_path_and_relative_path_literal_j3_checks(self):
        # Grok2 #7 / Grok3 #2
        for bad in (
            'join path\n  "a"\n  "../b"\n',
            'join path\n  "a/.."\n  "b"\n',
            'join path\n  "base"\n  "/abs"\n',
            'relative path\n  from "../a/b"\n  "a"\n',
            'relative path\n  from "a/b"\n  "a/../a"\n',
            'relative path\n  from "/a/b"\n  "a"\n',
            'relative path\n  from "c/d"\n  "a/b"\n',
        ):
            with self.subTest(src=bad.replace("\n", " / ")):
                with self.assertRaises(read.ReadError):
                    parse_and_check(bad)
        parse_and_check('join path\n  "a"\n  "b"\n')
        parse_and_check('relative path\n  from "a/b"\n  "a"\n')
        parse_and_check('relative path\n  from "/a/b"\n  "/"\n')

    def test_r4_11_classifier_conflicts_and_golden_missing_fixed_pages(self):
        # Claude D8: conflicting op_id/number/name/form raise ClassificationError
        with self.assertRaises(check.ClassificationError):
            check.classify_checked_tree([{"kind": "step", "op_id": 46, "number": 12, "name": "move, copy, or delete", "children": []}])
        with self.assertRaises(check.ClassificationError):
            check.classify_checked_tree([{"kind": "step", "op_id": 46, "name": "move, copy, or delete", "children": []}])
        with self.assertRaises(check.ClassificationError):
            check.classify_checked_tree([{"kind": "step", "op_id": 46, "form": "bogus", "children": []}])
        # Grok3 #5: missing FIXED_PAGES fixtures stop golden_check.choose_pages
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "examples").mkdir(parents=True)
            (root / "examples" / "ok.perform").write_text('hand back a result\n  "hi"\n', encoding="utf-8")
            with self.assertRaises(SystemExit):
                golden_check.choose_pages(root)



class TestC9Round5Regressions(unittest.TestCase):
    def test_r5_01_split_join_forms_and_blank_line_join(self):
        # Claude D1: no-dash is join ("" blank line allowed); dash is split (empty delimiter rejected)
        t_join = parse_and_check('split and join lines\n  "ab"\n  ""\n')
        self.assertEqual(t_join[1][0]["form"], "join")
        t_split = parse_and_check('split and join lines\n  "a,b"\n  ---\n  ","\n')
        self.assertEqual(t_split[1][0]["form"], "split")
        with self.assertRaises(read.ReadError):
            parse_and_check('split and join lines\n  "a"\n  ---\n  ""\n')

    def test_r5_02_nested_inorder_block_contains_its_own_stop(self):
        # Claude D2: inner op 31 contains its stop, so outer op 31 continues to success path
        with self.assertRaises(read.ReadError):
            parse_and_check(
                'choose\n'
                '  do several in order and stop at the first failure\n'
                '    do several in order and stop at the first failure\n'
                '      fail with a short message\n        "x"\n'
                '    hand back a result\n      "ok"\n'
                '  --- on success\n  nothing\n'
                '  --- on error\n  name a value\n    onlye\n    "1"\n'
                'hand back a result\n  onlye\n'
            )
        # Single nested stopped block as last child also does not mark outer block failing
        parse_and_check(
            'choose\n'
            '  do several in order and stop at the first failure\n'
            '    do several in order and stop at the first failure\n'
            '      fail with a short message\n        "x"\n'
            '  --- on success\n  name a value\n    v\n    "1"\n'
            '  --- on error\n  nothing\n'
            'hand back a result\n  v\n'
        )

    def test_r5_03_retry_with_dynamic_count_can_reject(self):
        # Claude D3: dynamic retry count can fail validation, so E stays reachable
        with self.assertRaises(read.ReadError):
            parse_and_check(
                'name a value\n  n\n  "abc"\n'
                'choose\n'
                '  retry a step\n    n\n    compare\n      "a"\n      "b"\n      equal\n'
                '  --- on success\n  name a value\n    v\n    "1"\n'
                '  --- on error\n  nothing\n'
                'hand back a result\n  v\n'
            )

    def test_r5_04_how_long_contains_retry_exhaustion_and_block_stop(self):
        # Claude D4: how long over retry/block of read a file finishes normally -> E unreachable -> v defined
        for inner in (
            '    retry a step\n      read a file\n        "f.txt"\n',
            '    do several in order and stop at the first failure\n      read a file\n        "f.txt"\n',
        ):
            with self.subTest(inner=inner.strip().splitlines()[0]):
                parse_and_check(
                    'choose\n'
                    '  how long something took\n' + inner +
                    '  --- on success\n  name a value\n    v\n    "1"\n'
                    '  --- on error\n  nothing\n'
                    'hand back a result\n  v\n'
                )

    def test_r5_05_unreachable_sequential_names_inside_inorder_block(self):
        # Claude D5: unreachable steps inside op 31 see names declared by prior unreachable step
        for lead in (
            '    stop\n',
            '    watch a path\n      1\n      "."\n      hand back a result\n        "x"\n',
        ):
            with self.subTest(lead=lead.strip().splitlines()[0]):
                parse_and_check(
                    'repeat\n  "a"\n'
                    '  do several in order and stop at the first failure\n' + lead +
                    '    read a file as x\n      "f.txt"\n'
                    '    hand back a result\n      x\n'
                )

    def test_r5_06_choose_rejects_wrapped_stop_or_nonfinishing_test(self):
        # Grok1 D1: wrappers around stop/watch cannot supply a choose test outcome
        for src in (
            'repeat\n  "a"\n  choose\n    how long something took\n      stop\n    --- on success\n    name a value\n      onlys\n      "1"\n    --- on error\n    nothing\n  hand back a result\n    onlys\n',
            'repeat\n  "a"\n  choose\n    retry a step\n      stop\n    --- on success\n    nothing\n    --- on error\n    nothing\n',
            'repeat\n  "a"\n  choose\n    do several in order and stop at the first failure\n      stop\n    --- on success\n    nothing\n    --- on error\n    nothing\n',
            'choose as r\n  how long something took\n    watch a path\n      1\n      "."\n      hand back a result\n        "x"\n  --- on success\n  hand back a result\n    "a"\n  --- on error\n  hand back a result\n    "b"\nhand back a result\n  r\n',
            'repeat\n  "a"\n  choose\n    compare\n      how long something took\n        stop\n      "1"\n      equal\n    --- on success\n    nothing\n    --- on error\n    nothing\n',
        ):
            with self.subTest(head=src.splitlines()[2] if len(src.splitlines()) > 2 else src):
                with self.assertRaises(read.ReadError):
                    parse_and_check(src)

    def test_r5_07_written_time_rejects_unquoted_numeric_literals(self):
        # Grok1 D2 / Grok2 D3: unquoted numbers cannot match §I2 written time shape
        for bad in ("20230230", "2023", "2024", "-1", "020230230"):
            with self.subTest(lit=bad):
                with self.assertRaises(read.ReadError):
                    parse_and_check(f"read a written time\n  {bad}\n")

    def test_r5_08_nonrejectable_choose_repeat_and_nested_wrappers(self):
        # Grok2 D1: non-rejecting choose/repeat and nested retry/block omit unreachable E
        for test_expr in (
            '  choose\n    compare\n      "a"\n      "a"\n      equal\n    ---\n    nothing\n    ---\n    nothing\n',
            '  repeat\n    "a"\n    compare\n      "a"\n      "a"\n      equal\n',
            '  choose\n    read a file\n      "a.txt"\n    --- on success\n    nothing\n    --- on error\n    nothing\n',
            '  choose\n    read a file\n      "a.txt"\n    ---\n    nothing\n    ---\n    nothing\n    --- on error\n    nothing\n',
            '  retry a step\n    do several in order and stop at the first failure\n      compare\n        "a"\n        "a"\n        equal\n',
            '  retry a step\n    retry a step\n      compare\n        "a"\n        "a"\n        equal\n',
            '  do several in order and stop at the first failure\n    retry a step\n      compare\n        "a"\n        "a"\n        equal\n',
        ):
            with self.subTest(head=test_expr.strip().splitlines()[0]):
                parse_and_check(
                    'choose\n' + test_expr +
                    '  --- on success\n  name a value\n    v\n    "1"\n'
                    '  --- on error\n  nothing\n'
                    'hand back a result\n  v\n'
                )
        # Rejecting repeat body and rejecting retry/block stay rejectable
        for test_expr in (
            '  repeat\n    "a"\n    read a file\n      "a.txt"\n',
            '  retry a step\n    do several in order and stop at the first failure\n      read a file\n        "a.txt"\n',
            '  do several in order and stop at the first failure\n    retry a step\n      read a file\n        "a.txt"\n',
        ):
            with self.subTest(neg=test_expr.strip().splitlines()[0]):
                with self.assertRaises(read.ReadError):
                    parse_and_check(
                        'choose\n' + test_expr +
                        '  --- on success\n  name a value\n    v\n    "1"\n'
                        '  --- on error\n  nothing\n'
                        'hand back a result\n  v\n'
                    )

    def test_r5_09_search_value_store_preserves_time_ok_and_empty_seed(self):
        # Grok2 D2 / Grok3 D1: search value store mirrors ordinary name a value create/empty-seed rules
        parse_and_check(
            'current time\n'
            'search text\n  "1"\n  name a value\n    t\n    last\n'
            'format a time\n  from t\n  "%Y"\n'
        )
        parse_and_check(
            'current time as now\n'
            'hand back a result\n  "abc"\n'
            'search text\n  "a"\n  name a value\n    t\n    now\n'
            'format a time\n  from t\n  "%Y"\n'
        )
        parse_and_check(
            'hand back a result\n  "abc"\n'
            'search text\n  "a"\n  name a value\n    t\n    ""\n'
            'current time\n'
            'name a value\n  t\n  last\n'
            'format a time\n  from t\n  "%Y"\n'
        )
        parse_and_check(
            'current time as now\n'
            'name a value\n  t\n  ""\n'
            'hand back a result\n  "abc"\n'
            'search text\n  "a"\n  name a value\n    t\n    now\n'
            'format a time\n  from t\n  "%Y"\n'
        )
        # Non-empty append still clears time_ok
        with self.assertRaises(read.ReadError):
            parse_and_check(
                'current time as now\n'
                'hand back a result\n  "abc"\n'
                'search text\n  "a"\n  name a value\n    now\n    "extra"\n'
                'format a time\n  from now\n  "%Y"\n'
            )


class TestC10Round6Regressions(unittest.TestCase):
    def test_r6_01_operand_parent_clears_continuing_catcher_flags(self):
        # Claude D1 Repro A / Grok2 D1 Repro A & B: compare wrapping continuing retry/block omits E
        for inner_op in (
            '    retry a step\n      read a file\n        "f.txt"\n',
            '    do several in order and stop at the first failure\n      fail with a short message\n        "x"\n',
            '    do several in order and stop at the first failure\n      read a file\n        "f.txt"\n',
        ):
            src = (
                'choose\n  compare\n' + inner_op + '    "1"\n    equal\n'
                '  --- on success\n  name a value\n    v\n    "1"\n'
                '  --- on error\n  nothing\n'
                'hand back a result\n  v\n'
            )
            with self.subTest(parent="compare", inner=inner_op.strip().splitlines()[0]):
                parse_and_check(src)
            dedented = '\n'.join(ln[2:] for ln in inner_op.splitlines()) + '\n'
            for p_src in (
                'math\n' + dedented + '  1\n  add\n',
                'change a time\n' + dedented + '  add\n  "1 day"\n',
            ):
                bundle = read.parse_source_bytes(p_src.encode("utf-8"))
                chk = check.Checker(bundle)
                out = chk.check_step(bundle["nodes"][0], check.FlowState())
                self.assertTrue(out.continues)
                self.assertFalse(out.catcher_may_fail)
                self.assertFalse(out.catcher_must_fail)
        # Bare rejecting operand still keeps E reachable
        with self.assertRaises(read.ReadError):
            parse_and_check(
                'choose\n  compare\n    read a file\n      "f.txt"\n    "1"\n    equal\n'
                '  --- on success\n  name a value\n    v\n    "1"\n'
                '  --- on error\n  nothing\n'
                'hand back a result\n  v\n'
            )

    def test_r6_02_choose_and_repeat_do_not_leak_contained_catcher_flags(self):
        # Claude D1 B,C / Grok1 D1 A,B / Grok3 D1 A,B: contained retry/block flags do not escape choose/repeat
        for test_expr in (
            '  repeat\n    "a"\n    retry a step\n      read a file\n        "f.txt"\n',
            '  repeat\n    "a"\n    do several in order and stop at the first failure\n      fail with a short message\n        "x"\n',
            '  repeat\n    "a"\n    do several in order and stop at the first failure\n      read a file\n        "f.txt"\n',
            '  choose\n    retry a step\n      read a file\n        "f.txt"\n    --- on success\n    nothing\n    --- on error\n    nothing\n',
            '  choose\n    compare\n      "a"\n      "a"\n      equal\n    --- on success\n    do several in order and stop at the first failure\n      fail with a short message\n        "x"\n    --- on error\n    nothing\n',
            '  retry a step\n    choose\n      "yes"\n      ---\n      do several in order and stop at the first failure\n        fail with a short message\n          "x"\n      ---\n      nothing\n',
            '  choose\n    "yes"\n    ---\n    retry a step\n      read a file\n        "f.txt"\n    compare\n      "a"\n      "a"\n      equal\n    ---\n    nothing\n',
        ):
            with self.subTest(head=test_expr.strip().splitlines()[0]):
                parse_and_check(
                    'choose\n' + test_expr +
                    '  --- on success\n  name a value\n    v\n    "1"\n'
                    '  --- on error\n  nothing\n'
                    'hand back a result\n  v\n'
                )
        # Direct stopped block / exhausted retry as choose test still keeps E reachable
        for test_expr in (
            '  retry a step\n    read a file\n      "f.txt"\n',
            '  do several in order and stop at the first failure\n    fail with a short message\n      "x"\n',
            '  repeat\n    "a"\n    read a file\n      "f.txt"\n',
        ):
            with self.subTest(neg=test_expr.strip().splitlines()[0]):
                with self.assertRaises(read.ReadError):
                    parse_and_check(
                        'choose\n' + test_expr +
                        '  --- on success\n  name a value\n    v\n    "1"\n'
                        '  --- on error\n  nothing\n'
                        'hand back a result\n  v\n'
                    )


if __name__ == "__main__":
    unittest.main()
