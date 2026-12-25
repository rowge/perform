#!/usr/bin/env python3
"""Seeded property check for flow, CSV, time, and fail-loud.

Standalone gate beside the stored suites. It generates small programs,
compiles each distinct listing once, and compares exact bytes except
where a how-long case uses the whole-number elapsed predicate.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
COMPILE = ROOT / "compiler" / "compile.py"
FAMILIES = ("csv", "flow", "time", "loud")
# Linux refuses to exec a file while any process holds it open for writing.
# A child started by another thread inherits this thread's open copy
# descriptor until that child execs, so copying a binary and starting any
# child process must not overlap.
EXEC_GATE = threading.Lock()


TOKEN_NAMES = {
    1: "choose",
    2: "repeat",
    4: "name a value",
    5: "compare",
    6: "hand back a result",
    7: "read a file",
    8: "write a file",
    13: "search text",
    14: "replace text",
    16: "read JSON",
    17: "write JSON",
    18: "get one field",
    19: "current time",
    20: "wait",
    21: "how long something took",
    22: "HTTP request",
    23: "run a command",
    26: "count",
    28: "fail with a short message",
    29: "retry a step",
    30: "do several at once",
    31: "do several in order and stop at the first failure",
    34: "read a table",
    35: "write a table",
    36: "read a config file",
    37: "format a time",
    46: "random number",
    47: "math",
    63: "take a field",
    65: "read a written time",
    66: "change a time",
}
INT64_MAX = 9223372036854775807
INT64_MIN = -9223372036854775808
EPOCH_2024 = 1704067200
EPOCH_2020 = 1577836800


class Case:
    def __init__(
        self,
        family,
        name,
        listing,
        stdout=b"",
        stderr=b"",
        code=0,
        files=None,
        elapsed=False,
        reason=None,
        reason_count=None,
        path=None,
        check_files=None,
        legal=True,
    ):
        self.family = family
        self.name = name
        self.listing = listing if listing.endswith("\n") else listing + "\n"
        self.stdout = stdout
        self.stderr = stderr
        self.code = code
        self.files = files or {}
        self.elapsed = elapsed
        self.reason = reason
        self.reason_count = reason_count
        self.path = path
        self.check_files = check_files or {}
        self.legal = legal


def c_div(left, right):
    quotient = abs(left) // abs(right)
    if (left < 0) != (right < 0):
        return -quotient
    return quotient


def c_mod(left, right):
    return left - c_div(left, right) * right


def math_fit(value):
    return INT64_MIN <= value <= INT64_MAX


def year_of(seconds):
    return str(datetime.fromtimestamp(seconds, timezone.utc).year).encode() + b"\n"


def table_records(data):
    records = []
    start = 0
    length = len(data)
    while start < length:
        end = start
        while end < length and data[end] != 0x0A:
            end += 1
        row_end = end
        if end < length and end > start and data[end - 1] == 0x0D:
            row_end -= 1
        if row_end > start:
            records.append(data[start:row_end])
        if end == length:
            break
        start = end + 1
    return records


def table_cell(text, wanted):
    at = 0
    index = 0
    length = len(text)
    while True:
        escaped = False
        if at < length and text[at] == 0x22:
            at += 1
            start = at
            while at < length:
                if text[at] == 0x22 and at + 1 < length and text[at + 1] == 0x22:
                    escaped = True
                    at += 2
                    continue
                if text[at] == 0x22 and (at + 1 == length or text[at + 1] == 0x2C):
                    break
                at += 1
            end = at
            if at < length and text[at] == 0x22:
                at += 1
        else:
            start = at
            while at < length and text[at] != 0x2C:
                at += 1
            end = at
        if index == wanted:
            raw = text[start:end]
            if escaped:
                decoded = bytearray()
                i = 0
                while i < len(raw):
                    decoded.append(raw[i])
                    if raw[i] == 0x22 and i + 1 < len(raw) and raw[i + 1] == 0x22:
                        i += 1
                    i += 1
                return bytes(decoded), True
            return raw, True
        if at >= length or text[at] != 0x2C:
            return b"", False
        at += 1
        index += 1
        if at == length:
            if index == wanted:
                return b"", True
            return b"", False


def whole_table(data):
    records = table_records(data)
    if not records:
        return None
    return b"".join(row + b"\n" for row in records[1:])


def column_cells(data, name):
    records = table_records(data)
    if not records:
        return None
    header = records[0]
    index = 0
    found = None
    while True:
        cell, ok = table_cell(header, index)
        if not ok:
            break
        if cell == name:
            found = index
            break
        index += 1
    out = bytearray()
    for row in records[1:]:
        cell = b""
        if found is not None:
            got, ok = table_cell(row, found)
            if ok:
                cell = got
        if cell:
            out.extend(cell)
        out.extend(b"\n")
    # Empty extraction keeps a blank line per row in the column reader,
    # but a later last-root print of empty kept lines writes nothing when
    # every cell is empty. Callers that need the raw column bytes use
    # column_raw().
    return bytes(out)


def column_raw(data, name):
    records = table_records(data)
    if not records:
        return None
    header = records[0]
    index = 0
    found = None
    while True:
        cell, ok = table_cell(header, index)
        if not ok:
            break
        if cell == name:
            found = index
            break
        index += 1
    lines = []
    for row in records[1:]:
        cell = b""
        if found is not None:
            got, ok = table_cell(row, found)
            if ok:
                cell = got
        lines.append(cell)
    return lines


def csv_column_stdout(data, name):
    lines = column_raw(data, name)
    if lines is None:
        return None
    if all(cell == b"" for cell in lines):
        return b""
    return b"".join(cell + b"\n" for cell in lines)


def required_flow():
    cases = []

    def add(name, listing, stdout, stderr, code, files=None, **kwargs):
        cases.append(Case("flow", name, listing, stdout, stderr, code, files, **kwargs))

    # A block or retry may publish empty bytes. Reestablish epoch seconds
    # with math before formatting (§E1, operation 37). Stale input would
    # produce a year instead of the expected bad-operand diagnostic.
    add(
        "test-then-fail",
        """do several in order and stop at the first failure
  choose
    math
      "1704067200"
      "0"
      add
    ---
    math
      "1"
      "0"
      divide
    ---
    nothing
choose
  block failed
  ---
  math
    last
    0
    add
  format a time
    "%Y"
  ---
  nothing
""",
        b"",
        b"math could not divide by zero\nmath could not use \n",
        1,
    )
    add(
        "path-then-fail",
        """do several in order and stop at the first failure
  choose
    "yes"
    ---
    math
      "1704067200"
      "0"
      add
    math
      "1"
      "0"
      divide
    ---
    nothing
choose
  block failed
  ---
  math
    last
    0
    add
  format a time
    "%Y"
  ---
  nothing
""",
        b"",
        b"math could not divide by zero\nmath could not use \n",
        1,
    )
    add(
        "retry-raw-one",
        """math
  "0"
  "1"
  add
retry a step
  read a file
    "nonexistent"
hand back a result
  last
""",
        b"",
        b"read a file could not read nonexistent\n",
        1,
    )
    add(
        "retry-to-math",
        """math
  "1704067200"
  "0"
  add
retry a step
  read a file
    "nonexistent"
math
  last
  "0"
  add
format a time
  "%Y"
""",
        b"",
        b"read a file could not read nonexistent\nmath could not use \n",
        1,
    )
    add(
        "success-then-divide",
        """do several in order and stop at the first failure
  math
    "1"
    "0"
    add
  math
    "1"
    "0"
    divide
hand back a result
  last
""",
        b"",
        b"math could not divide by zero\n",
        1,
    )
    add(
        "echo-then-missing-read",
        """run a command
  "/bin/echo"
  "hi"
read a file
  "nonexistent"
hand back a result
  last
""",
        b"",
        b"read a file could not read nonexistent\n",
        1,
    )
    add(
        "nested-choose-failing-cmd",
        """choose
  "yes"
  ---
  hand back a result
    "first"
  run a command
    "/bin/sh"
    "-c"
    "printf kept; exit 1"
  ---
  nothing
""",
        b"first\nkept",
        b"",
        1,
    )
    add(
        "nested-choose-failing-cmd-wrap",
        """choose
  "yes"
  ---
  choose
    "yes"
    ---
    hand back a result
      "first"
    run a command
      "/bin/sh"
      "-c"
      "printf kept; exit 1"
    ---
    nothing
  ---
  nothing
""",
        b"first\nkept",
        b"",
        1,
    )
    add(
        "exhausted-false-alone",
        """retry a step
  "0"
  run a command
    "/bin/false"
""",
        b"",
        b"run a command finished with status 1 /bin/false\n",
        1,
    )
    add(
        "exhausted-false-then-text",
        """retry a step
  "0"
  run a command
    "/bin/false"
hand back a result
  last
""",
        b"",
        b"run a command finished with status 1 /bin/false\n",
        1,
    )
    add(
        "failed-retry-choose-format",
        """math
  "1704067200"
  "0"
  add
choose
  retry a step
    read a file
      "nonexistent"
  ---
  math
    last
    0
    add
  format a time
    "%Y"
  ---
  math
    last
    0
    add
  format a time
    "%Y"
""",
        b"2024\n",
        b"read a file could not read nonexistent\n",
        0,
    )
    add(
        "retry-digit-file-format",
        """retry a step
  read a file
    "digits.txt"
math
  last
  0
  add
format a time
  "%Y"
""",
        b"2024\n",
        b"",
        0,
        {"digits.txt": b"1704067200\n"},
    )
    add(
        "marker-retry",
        """retry a step
  run a command
    "/usr/bin/python3"
    "-c"
    "import pathlib; p=pathlib.Path('tries'); n=int(p.read_text()) if p.exists() else 0; n+=1; p.write_text(str(n)+chr(10)); raise SystemExit(0 if n>=2 else 1)"
read a file
  "tries"
""",
        b"2\n",
        b"",
        0,
    )
    add(
        "retry-discard-capture",
        """choose
  retry a step
    do several in order and stop at the first failure
      choose
        read a file
          "mark"
        ---
        math
          "0"
          "1"
          add
        ---
        hand back a result
          "discard"
        write a file
          "mark"
          "x"
        math
          "1"
          "0"
          divide
  ---
  hand back a result
    last
  ---
  nothing
""",
        b"1\n",
        b"",
        0,
    )
    add(
        "retry-keep-prior-hand",
        """choose
  do several in order and stop at the first failure
    hand back a result
      "1704067200"
    retry a step
      math
        "1"
        "0"
        add
  ---
  math
    last
    0
    add
  format a time
    "%Y"
  ---
  nothing
""",
        b"2024\n",
        b"",
        0,
    )
    add(
        "nested-format-operand",
        """math
  "1704067200"
  "0"
  add
math
  format a time
    "%s"
  "0"
  add
""",
        b"1704067200\n",
        b"",
        0,
    )
    add(
        "nested-operand-then-divide",
        """math
  "1704067200"
  "0"
  add
do several in order and stop at the first failure
  math
    math
      "1"
      "1"
      add
    "0"
    divide
choose
  block failed
  ---
  math
    last
    0
    add
  format a time
    "%Y"
  ---
  nothing
""",
        b"",
        b"math could not divide by zero\nmath could not use \n",
        1,
    )
    add(
        "nested-compare-operand-fail",
        """math
  "1704067200"
  "0"
  add
do several in order and stop at the first failure
  compare
    math
      "1"
      "0"
      add
    read a file
      "nonexistent"
    equal
choose
  block failed
  ---
  math
    last
    0
    add
  format a time
    "%Y"
  ---
  nothing
""",
        b"",
        b"read a file could not read nonexistent\nmath could not use \n",
        1,
    )
    add(
        "order-cmd-nostart-after-math",
        """math
  "1704067200"
  "0"
  add
do several in order and stop at the first failure
  math
    "1"
    "0"
    add
  run a command
    "/nonexistent-perform-cmd"
math
  last
  0
  add
format a time
  "%Y"
""",
        b"",
        b"run a command could not start /nonexistent-perform-cmd\nmath could not use \n",
        1,
    )
    add(
        "last-block-cmd-fail",
        """do several in order and stop at the first failure
  run a command
    "/bin/sh"
    "-c"
    "printf kept; exit 1"
""",
        b"",
        b"run a command finished with status 1 /bin/sh\n",
        1,
    )
    add(
        "last-block-hand-then-math",
        """do several in order and stop at the first failure
  hand back a result
    "first"
  math
    "1"
    "0"
    add
""",
        b"first\n1\n",
        b"",
        0,
    )
    add(
        "last-repeat-math",
        """repeat
  "a"
  "b"
  math
    "1"
    "0"
    add
""",
        b"1\n1\n",
        b"",
        0,
    )
    add(
        "last-repeat-named",
        """repeat
  "a"
  "b"
  math
    "1"
    "0"
    add
  name a value
    temp
""",
        b"",
        b"",
        0,
    )
    add(
        "last-at-once-math",
        """do several at once
  "1"
  repeat
    "a"
    math
      "1"
      "0"
      add
""",
        b"1\n",
        b"",
        0,
    )
    add(
        "retry-try2-incoming",
        """math
  "9"
  "0"
  add
retry a step
  do several in order and stop at the first failure
    hand back a result
      last
    math
      "1"
      "0"
      divide
hand back a result
  last
""",
        b"9\n9\n",
        b"math could not divide by zero\n",
        1,
    )
    add(
        "retry-cmd-last-nostart",
        """run a command
  "/bin/sh"
  "-c"
  "printf '%s\\n' '#!/bin/sh' 'printf x' 'rm -f ./cmd' 'exit 1' > cmd; chmod +x cmd"
retry a step
  run a command
    "./cmd"
hand back a result
  last
""",
        b"",
        b"run a command could not start ./cmd\n",
        1,
    )
    add(
        "repeat-retry-then-line",
        """hand back a result
  "apple"
repeat
  last
  retry a step
    "0"
    read a file
      "nonexistent"
  hand back a result
    this item
""",
        b"apple\napple\n",
        b"read a file could not read nonexistent\n",
        1,
    )
    add(
        "compare-miss-then-line",
        """hand back a result
  "apple"
repeat
  last
  compare
    "1"
    "2"
    equal
  hand back a result
    last
""",
        b"apple\n",
        b"",
        0,
    )
    add(
        "failed-compare-operand-then-line",
        """hand back a result
  "apple"
repeat
  last
  do several in order and stop at the first failure
    compare
      read a file
        "nonexistent"
      "1"
      equal
  hand back a result
    this item
""",
        b"apple\napple\n",
        b"read a file could not read nonexistent\n",
        1,
    )
    add(
        "zero-byte-false-then-line-search",
        """hand back a result
  "apple"
repeat
  last
  retry a step
    "0"
    run a command
      "/bin/false"
  search text
    "apple"
  hand back a result
    this item
""",
        b"apple\napple\n",
        b"run a command finished with status 1 /bin/false\n",
        1,
    )
    add(
        "contained-fail-the-text",
        """math
  "1"
  "0"
  add
do several in order and stop at the first failure
  math
    "1"
    "0"
    divide
hand back a result
  last
""",
        b"",
        b"math could not divide by zero\n",
        1,
    )
    add(
        "contained-fail-one-line-name",
        """math
  "1"
  "0"
  add
do several in order and stop at the first failure
  math
    "1"
    "0"
    divide
name a value
  kept
hand back a result
  kept
""",
        b"",
        b"math could not divide by zero\n",
        1,
    )
    add(
        "contained-fail-math",
        """math
  "1"
  "0"
  add
do several in order and stop at the first failure
  math
    "1"
    "0"
    divide
math
  last
  "0"
  add
""",
        b"",
        b"math could not divide by zero\nmath could not use \n",
        1,
    )
    add(
        "contained-fail-format",
        """math
  "1704067200"
  "0"
  add
do several in order and stop at the first failure
  math
    "1"
    "0"
    divide
math
  last
  0
  add
format a time
  "%Y"
""",
        b"",
        b"math could not divide by zero\nmath could not use \n",
        1,
    )
    add(
        "block-failed-handled",
        """do several in order and stop at the first failure
  read a file
    "nonexistent"
choose
  block failed
  ---
  hand back a result
    "handled"
  ---
  nothing
""",
        b"handled\n",
        b"read a file could not read nonexistent\n",
        0,
    )
    add(
        "block-failed-shadowed",
        """name a value
  saved_flag
  "yes"
do several in order and stop at the first failure
  read a file
    "nonexistent"
choose
  saved_flag
  ---
  hand back a result
    "handled"
  ---
  hand back a result
    "missed"
""",
        b"handled\n",
        b"read a file could not read nonexistent\n",
        1,
    )
    add(
        "command-status-overwritten",
        """run a command
  "/bin/false"
run a command
  "/bin/true"
choose
  command status
  ---
  hand back a result
    "handled"
  ---
  hand back a result
    "missed"
""",
        b"handled\n",
        b"",
        1,
    )
    add(
        "compare-false-then-math",
        """choose
  compare
    run a command
      "/bin/false"
    math
      "1"
      "0"
      add
    equal
  ---
  hand back a result
    "hit"
  ---
  hand back a result
    "miss"
""",
        b"miss\n",
        b"",
        1,
    )
    add(
        "compare-math-then-false",
        """choose
  compare
    math
      "1"
      "0"
      add
    run a command
      "/bin/false"
    equal
  ---
  hand back a result
    "hit"
  ---
  hand back a result
    "miss"
""",
        b"miss\n",
        b"",
        1,
    )
    add(
        "choose-yes-retry-unhandled",
        """choose
  "yes"
  ---
  retry a step
    "0"
    read a file
      "nonexistent"
  ---
  nothing
""",
        b"",
        b"read a file could not read nonexistent\n",
        1,
    )
    add(
        "choose-yes-retry-handled",
        """retry a step
  "0"
  choose
    "yes"
    ---
    retry a step
      "0"
      do several in order and stop at the first failure
        read a file
          "nonexistent"
    ---
    nothing
choose
  block failed
  ---
  hand back a result
    "handled"
  ---
  hand back a result
    "missed"
""",
        b"handled\n",
        b"read a file could not read nonexistent\n",
        0,
    )
    # §G4 restores pending failures on exhaustion. A read in the
    # discarded attempt cannot handle an earlier failure. Conversely a
    # failure local to that attempt cannot outlive its final report.
    add(
        "retry-two-read-status",
        """run a command
  "/bin/false"
retry a step
  "0"
  choose
    command status
    ---
    nothing
    ---
    run a command
      "/bin/false"
choose
  command status
  ---
  nothing
  ---
  hand back a result
    "handled"
""",
        b"handled\n",
        b"run a command finished with status 1 /bin/false\n",
        1,
    )
    add(
        "retry-literal-first-choose",
        """run a command
  "/bin/false"
retry a step
  "0"
  choose
    "yes"
    ---
    run a command
      "/bin/false"
    ---
    nothing
choose
  command status
  ---
  nothing
  ---
  hand back a result
    "handled"
""",
        b"handled\n",
        b"run a command finished with status 1 /bin/false\n",
        1,
    )
    add(
        "retry-two-false-one-handler",
        """retry a step
  "0"
  choose
    "yes"
    ---
    run a command
      "/bin/false"
    run a command
      "/usr/bin/false"
    ---
    nothing
choose
  command status
  ---
  nothing
  ---
  hand back a result
    "handled"
""",
        b"handled\n",
        b"run a command finished with status 1 /usr/bin/false\n",
        0,
    )
    add(
        "block-repeat-kept",
        """do several in order and stop at the first failure
  repeat
    "keep"
    "fail"
    choose
      compare
        this item
        "keep"
        equal
      ---
      math
        "0"
        "1"
        add
      ---
      read a file
        "nonexistent"
choose
  block failed
  ---
  hand back a result
    last
  ---
  nothing
""",
        b"1\n",
        b"read a file could not read nonexistent\n",
        0,
    )
    add(
        "block-repeat-kept-choose",
        """do several in order and stop at the first failure
  choose
    "yes"
    ---
    repeat
      "keep"
      "fail"
      choose
        compare
          this item
          "keep"
          equal
        ---
        math
          "0"
          "1"
          add
        ---
        read a file
          "nonexistent"
    ---
    nothing
choose
  block failed
  ---
  hand back a result
    last
  ---
  nothing
""",
        b"1\n",
        b"read a file could not read nonexistent\n",
        0,
    )
    add(
        "retry-repeat-kept",
        """retry a step
  "0"
  do several in order and stop at the first failure
    repeat
      "keep"
      "fail"
      choose
        compare
          this item
          "keep"
          equal
        ---
        math
          "0"
          "1"
          add
        ---
        read a file
          "nonexistent"
hand back a result
  last
""",
        b"",
        b"read a file could not read nonexistent\n",
        1,
    )
    add(
        "block-repeat-first-fail",
        """do several in order and stop at the first failure
  repeat
    "a"
    read a file
      "nonexistent"
choose
  block failed
  ---
  hand back a result
    last
  ---
  nothing
""",
        b"",
        b"read a file could not read nonexistent\n",
        0,
    )
    add(
        "zero-pass-repeat",
        """run a command
  "/bin/true"
repeat
  last
  hand back a result
    this item
hand back a result
  "after"
""",
        b"after\n",
        b"",
        0,
    )
    add(
        "retry-how-long-text",
        """retry a step
  how long something took
    read a file
      "nonexistent"
hand back a result
  last
""",
        b"",
        b"read a file could not read nonexistent\n",
        1,
    )
    add(
        "how-long-in-block",
        """do several in order and stop at the first failure
  how long something took
    read a file
      "nonexistent"
hand back a result
  last
""",
        b"",
        b"read a file could not read nonexistent\n",
        1,
        elapsed=True,
    )
    add(
        "how-long-in-choose",
        """choose
  "yes"
  ---
  how long something took
    do several in order and stop at the first failure
      read a file
        "nonexistent"
  hand back a result
    last
  ---
  nothing
""",
        b"",
        b"read a file could not read nonexistent\n",
        1,
        elapsed=True,
    )
    add(
        "retry-at-once-missing-read",
        """retry a step
  do several at once
    "1"
    repeat
      "a"
      do several in order and stop at the first failure
        read a file
          "nonexistent"
hand back a result
  "done"
""",
        b"done\n",
        b"read a file could not read nonexistent\n",
        0,
        reason=b"read a file could not read nonexistent\n",
        reason_count=1,
    )
    add(
        "block-cmd-then-replace",
        """read a file
  "a.txt"
do several in order and stop at the first failure
  run a command
    "/bin/echo"
    "banana"
  replace text
    "apple"
    ---
    "pear"
""",
        b"banana\n",
        b"",
        0,
        {"a.txt": b"apple\n"},
        check_files={"a.txt": b"apple\n"},
    )
    add(
        "block-choose-cmd-then-replace",
        """read a file
  "a.txt"
do several in order and stop at the first failure
  choose
    "yes"
    ---
    run a command
      "/bin/echo"
      "banana"
    ---
    nothing
  replace text
    "apple"
    ---
    "pear"
""",
        b"banana\n",
        b"",
        0,
        {"a.txt": b"apple\n"},
        check_files={"a.txt": b"apple\n"},
    )
    return cases


def required_csv():
    cases = []
    whole = """read a table
  "table.csv"
"""
    column = """read a table
  "table.csv"
repeat
  last
  read a table
    column
    "meal"
    this item
"""
    named = """read a table
  "table.csv"
repeat
  last
  name a value
    row
  read a table
    column
    "meal"
    row
"""

    def add(name, listing, data, stdout, stderr=b"", code=0, extra=None):
        files = {"table.csv": data}
        if extra:
            files.update(extra)
        cases.append(Case("csv", name, listing, stdout, stderr, code, files))

    quotes = b'id,meal\n1,"say ""hi"""\n'
    add("whole-quoted-spelling", whole, quotes, b'1,"say ""hi"""\n')
    add("column-decoded", column, quotes, b'say "hi"\n')
    add("missing-column", column.replace("meal", "zzz"), b"id,meal\n1,cake\n", b"")
    add("short-row", column.replace("meal", "note"), b"id,meal,note\n1,cake\n", b"")
    add("empty-cell", column, b'id,meal\n1,""\n', b"")
    add("lf", whole, b"id,meal\n1,cake\n", b"1,cake\n")
    add("crlf", whole, b"id,meal\r\n1,cake\r\n", b"1,cake\n")
    add("bare-cr", column, b"id,meal\n1,pie\r", b"pie\r\n")
    add("blank-records", whole, b"id,meal\n\n1,cake\n\n", b"1,cake\n")
    add("no-final-lf", whole, b"id,meal\n1,cake", b"1,cake\n")
    add("trailing-comma", column.replace("meal", "n"), b"name,n\nada,\n", b"")
    add("duplicate-headers", column.replace("meal", "n"), b"n,n\n1,2\n", b"1\n")
    add("quote-middle", column, b'id,meal\n1,"a"b\n', b'a"b\n')
    add("unclosed-whole", whole, b'id,meal\n1,"ada\n', b'1,"ada\n')
    add("unclosed-column", column, b'id,meal\n1,"ada\n', b"ada\n")
    add(
        "second-read-keeps-first",
        """read a table as rows
  "table.csv"
do several in order and stop at the first failure
  read a table
    "missing.csv"
hand back a result
  rows
""",
        b"name,n\nada,1\n",
        b"ada,1\n",
        b"read a table could not read missing.csv\n",
        1,
    )
    cases.append(
        Case(
            "csv",
            "round-trip",
            """write a table
  columns
  "table.csv"
  "id"
  "meal"
write a table
  "table.csv"
  "1"
  "cake"
read a table
  "table.csv"
""",
            b"1,cake\n",
            b"",
            0,
            {},
            check_files={"table.csv": b"id,meal\n1,cake\n"},
        )
    )
    # The saved row retains its own header (§G2, operation 34).
    cases.append(
        Case(
            "csv",
            "named-empty",
            named,
            b"",
            b"",
            0,
            {"table.csv": b'id,meal\n1,""\n'},
        )
    )
    return cases


def required_time():
    cases = []

    def add(name, listing, stdout, stderr, code, files=None, **kwargs):
        cases.append(Case("time", name, listing, stdout, stderr, code, files, **kwargs))

    add(
        "quoted-color-literal",
        """name a value
  color
  "blue"
hand back a result
  "color"
""",
        b"color\n",
        b"",
        0,
    )
    add(
        "math-then-format-year",
        """math
  "1704067200"
  "0"
  add
format a time
  "%Y"
""",
        year_of(EPOCH_2024),
        b"",
        0,
    )
    add(
        "neg-divide",
        """math
  "-5"
  "2"
  divide
""",
        b"-2\n",
        b"",
        0,
    )
    add(
        "neg-modulo",
        """math
  "-5"
  "2"
  modulo
""",
        b"-1\n",
        b"",
        0,
    )
    add(
        "overflow-add",
        """math
  "9223372036854775807"
  "1"
  add
""",
        b"",
        b"math could not use the result\n",
        1,
    )
    add(
        "format-after-format",
        """math
  "1704067200"
  "0"
  add
format a time
  "%Y"
format a time
  "%Y"
""",
        b"",
        b'line 7: "format a time" requires an eligible time source.\n',
        1,
        legal=False,
    )
    add(
        "format-after-count",
        """math
  "1704067200"
  "0"
  add
count
  "count of 1 lines"
format a time
  "%Y"
""",
        b"",
        b'line 7: "format a time" requires an eligible time source.\n',
        1,
        legal=False,
    )
    add(
        "format-after-name",
        """math
  "1704067200"
  "0"
  add
name a value
  kept
format a time
  "%Y"
""",
        b"2024\n",
        b"",
        0,
    )
    add(
        "format-out-of-range",
        """hand back a result
  "9223372036854775807"
format a time
  "%Y"
""",
        b"9223372036854775807\n",
        b"format a time could not format the time\n",
        1,
    )
    add(
        "format-out-of-range-empty",
        """hand back a result
  "9223372036854775807"
format a time
  ""
""",
        b"9223372036854775807\n",
        b"format a time could not format the time\n",
        1,
    )
    add(
        "quoted-yes-holds",
        """name a value
  yes
  "no"
choose
  "yes"
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "missed"
""",
        b"held\n",
        b"",
        0,
    )
    add(
        "quoted-path-not-name",
        """name a value
  note_path
  "other.txt"
read a file
  note_path
""",
        b"from-other\n",
        b"",
        0,
        {"note.txt": b"from-note\n", "other.txt": b"from-other\n"},
    )
    add(
        "quoted-span-bypasses-store",
        """name a value
  span
  "bad"
read a written time
  "2024-01-01"
change a time
  last
  add
  "1 day"
format a time
  "%Y-%m-%d"
""",
        b"2024-01-02\n",
        b"",
        0,
    )
    add(
        "phrase-stays-2020",
        """name a value
  span
  "bad"
read a written time as original
  "2020-01-01"
current time
do several in order and stop at the first failure
  change a time
    "1577836800"
    add
    span
choose
  block failed
  ---
  hand back a result
    original
  ---
  nothing
""",
        b"1577836800\n",
        b"change a time could not use bad\n",
        0,
    )
    # §E1 and operation 37 also exclude elapsed seconds, even if numeric.
    add(
        "format-after-elapsed",
        'how long something took\n  run a command\n    "/bin/false"\nformat a time\n  "%Y"\n',
        b"",
        b'line 4: "format a time" requires an eligible time source.\n',
        1,
        legal=False,
    )
    return cases


def required_loud():
    cases = []

    def add(name, listing, stdout, stderr, code, files=None, path=None):
        cases.append(Case("loud", name, listing, stdout, stderr, code, files, path=path))

    add(
        "malformed-json",
        """read JSON
  "bad.json"
""",
        b"",
        b"read JSON could not read bad.json\n",
        1,
        {"bad.json": b"{nope\n"},
    )
    add(
        "missing-json-field",
        """read JSON
  "row.json"
get one field
  "missing"
""",
        b"",
        b"get one field could not find missing\n",
        1,
        {"row.json": b'{"name":"ada"}\n'},
    )
    add(
        "missing-config-key",
        """read a config file
  "app.yaml"
  "missing"
""",
        b"",
        b"read a config file could not find missing\n",
        1,
        {"app.yaml": b"color: blue\n"},
    )
    add(
        "missing-table-file",
        """read a table
  "no-such.csv"
""",
        b"",
        b"read a table could not read no-such.csv\n",
        1,
    )
    add(
        "stored-wait-zero",
        """name a value
  pause
  "0"
wait
  pause
""",
        b"",
        b"wait could not pause for 0\n",
        1,
    )
    add(
        "stored-random-zero",
        """math
  "0"
  "0"
  add
name a value
  size
random number
  size
""",
        b"",
        b"random number could not draw 0\n",
        1,
    )
    add(
        "math-divide-zero-root",
        """math
  "1"
  "0"
  divide
""",
        b"",
        b"math could not divide by zero\n",
        1,
    )
    add(
        "take-field-past-end",
        """run a command
  "/bin/echo"
  "a b"
take a field
  spaces
  "9"
""",
        b"\n",
        b"",
        0,
    )
    add(
        "contained-missing-read",
        """do several in order and stop at the first failure
  read a file
    "nonexistent"
choose
  block failed
  ---
  hand back a result
    "handled"
  ---
  nothing
""",
        b"handled\n",
        b"read a file could not read nonexistent\n",
        0,
    )
    add(
        "change-stored-bad-span",
        """name a value
  span
  "bad"
read a written time
  "2020-01-01"
change a time
  last
  add
  span
""",
        b"",
        b"change a time could not use bad\n",
        1,
    )
    add(
        "change-nested-stored-zero-days",
        """name a value
  span
  "0 days"
read a written time
  "2020-01-01"
read a written time as initial
  "2024-01-01"
do several in order and stop at the first failure
  change a time
    initial
    add
    span
choose
  block failed
  ---
  hand back a result
    initial
  ---
  nothing
""",
        b"1704067200\n",
        b"change a time could not use 0 days\n",
        0,
    )
    add(
        "missing-column-q1",
        """read a table
  "table.csv"
repeat
  last
  read a table
    column
    "zzz"
    this item
""",
        b"",
        b"",
        0,
        {"table.csv": b"name,n\nada,1\n"},
    )
    add(
        "unclosed-csv-q2",
        """read a table
  "table.csv"
""",
        b'1,"ada\n',
        b"",
        0,
        {"table.csv": b'id,meal\n1,"ada\n'},
    )
    add(
        "http-missing-curl-then-field",
        """read JSON
  "body.json"
get one field
  "key"
do several in order and stop at the first failure
  HTTP request
    POST
    "http://127.0.0.1:9/"
    "1"
    read JSON
      "body.json"
choose
  block failed
  ---
  get one field
    "key"
  ---
  nothing
""",
        b"",
        b"HTTP request could not find curl\nget one field could not find key\n",
        1,
        {"body.json": b'{"key":"string"}\n'},
        path="/nonexistent-perform-tools",
    )
    return cases


# --- random generators and a spec interpreter for the generated subset ---


class Flow:
    def __init__(self):
        self.bytes = b""
        self.seconds = False
        self.present = False

    def copy(self):
        other = Flow()
        other.bytes = self.bytes
        other.seconds = self.seconds
        other.present = self.present
        return other

    def set_text(self, data, seconds=False):
        self.bytes = data
        self.seconds = seconds
        self.present = True

    def clear(self):
        self.bytes = b""
        self.seconds = False
        self.present = False


class Machine:
    def __init__(self, files):
        self.files = dict(files)
        self.flow = Flow()
        self.stdout = bytearray()
        self.stderr = bytearray()
        self.names = {}
        self.line = None
        self.cmd_status = None
        self.block_failed = b""
        self.pending_status = False
        self.pending_block = False
        self.pending_reject = False
        self.overwritten = 0
        self.capture = False
        self.capture_buf = bytearray()
        self.failed = False
        self.wrote = False
        self.catch_depth = 0
        self.unwinding = False
        self.terminal = False

    def write_out(self, data):
        if self.capture:
            self.capture_buf.extend(data)
        else:
            self.stdout.extend(data)
        self.wrote = True

    def fail(self, reason, reject=True):
        self.stderr.extend(reason)
        self.failed = True
        if reject:
            self.pending_reject = True
            self.unwinding = True
            if self.catch_depth == 0:
                self.terminal = True
        self.flow.clear()

    def unhandled(self):
        return (
            self.pending_status
            or self.pending_block
            or self.pending_reject
            or self.overwritten
        )

    def snapshot(self):
        return (
            self.pending_status,
            self.pending_block,
            self.pending_reject,
            self.overwritten,
            self.cmd_status,
            self.block_failed,
        )

    def restore(self, snap):
        (
            self.pending_status,
            self.pending_block,
            self.pending_reject,
            self.overwritten,
            self.cmd_status,
            self.block_failed,
        ) = snap


def truthy(data):
    if data.endswith(b"\n"):
        data = data[:-1]
    if data in (b"", b"no", b"0", b"false"):
        return False
    if data.strip(b" \t") == b"":
        return False
    return True


def as_int(data):
    if data.endswith(b"\n"):
        data = data[:-1]
    if data.startswith(b"-"):
        digits = data[1:]
        sign = -1
    else:
        digits = data
        sign = 1
    if not digits or any(ch < 48 or ch > 57 for ch in digits):
        return None
    return sign * int(digits)


def resolve_data(machine, text):
    if text in machine.names:
        return machine.names[text]
    if text == "last":
        return machine.flow.bytes
    if text == "this item" and machine.line is not None:
        return machine.line
    if text == "command status":
        if machine.cmd_status is None:
            return b""
        return str(machine.cmd_status).encode()
    if text == "block failed":
        return machine.block_failed
    return text.encode()


def emit_listing(nodes):
    lines = []

    def quoted(value):
        return '"' + value.replace('"', r'\"') + '"'

    def emit(node, indent):
        pad = "  " * indent
        kind = node[0]
        lines.append(f"{pad}{TOKEN_NAMES[kind]}")
        if kind in (5, 47):
            left, right, op = node[1], node[2], node[3]
            if isinstance(left, tuple):
                emit(left, indent + 1)
            else:
                lines.append(f"{pad}  {left}")
            if isinstance(right, tuple):
                emit(right, indent + 1)
            else:
                lines.append(f"{pad}  {right}")
            lines.append(f"{pad}  {op}")
        elif kind in (7, 17, 28, 37, 65):
            lines.append(f"{pad}  {quoted(node[1])}")
        elif kind == 23:
            for arg in node[1]:
                lines.append(f"{pad}  {quoted(arg)}")
        elif kind == 6:
            for item in node[1]:
                lines.append(f"{pad}  {item}")
        elif kind == 16:
            if node[1] is not None:
                lines.append(f"{pad}  {quoted(node[1])}")
        elif kind == 4:
            lines.append(f"{pad}  {node[1]}")
            if node[2] is not None:
                lines.append(f"{pad}  {node[2]}")
        elif kind == 31:
            for child in node[1]:
                emit(child, indent + 1)
        elif kind == 29:
            if node[1] is not None:
                lines.append(f"{pad}  {node[1]}")
            emit(node[2], indent + 1)
        elif kind == 1:
            test, yes, no = node[1], node[2], node[3]
            if isinstance(test, tuple):
                emit(test, indent + 1)
            else:
                lines.append(f"{pad}  {test}")
            lines.append(f"{pad}  ---")
            if yes == "nothing":
                lines.append(f"{pad}  nothing")
            else:
                for child in yes:
                    emit(child, indent + 1)
            lines.append(f"{pad}  ---")
            if no == "nothing":
                lines.append(f"{pad}  nothing")
            else:
                for child in no:
                    emit(child, indent + 1)
        elif kind == 2:
            for member in node[1]:
                lines.append(f"{pad}  {member}")
            for child in node[2]:
                emit(child, indent + 1)
        elif kind == 21:
            emit(node[1], indent + 1)
        elif kind == 66:
            if isinstance(node[1], tuple):
                emit(node[1], indent + 1)
            else:
                lines.append(f"{pad}  {node[1]}")
            lines.append(f"{pad}  {node[2]}")
            lines.append(f"{pad}  {node[3]}")
        else:
            raise ValueError(node)

    for node in nodes:
        emit(node, 0)
    return "\n".join(lines) + "\n"


def run_node(machine, node, capture):
    token = node[0]
    incoming = machine.flow.copy()
    machine.failed = False
    if token == 47:
        left = eval_operand(machine, node[1], incoming)
        if machine.failed:
            return
        right = eval_operand(machine, node[2], incoming)
        if machine.failed:
            return
        lv = as_int(left)
        rv = as_int(right)
        if lv is None:
            machine.fail(b"math could not use " + left.rstrip(b"\n") + b"\n")
            return
        if rv is None:
            machine.fail(b"math could not use " + right.rstrip(b"\n") + b"\n")
            return
        op = node[3]
        if op == "add":
            result = lv + rv
        elif op == "subtract":
            result = lv - rv
        elif op == "multiply":
            result = lv * rv
        elif op == "divide":
            if rv == 0:
                machine.fail(b"math could not divide by zero\n")
                return
            result = c_div(lv, rv)
        elif op == "modulo":
            if rv == 0:
                machine.fail(b"math could not divide by zero\n")
                return
            result = c_mod(lv, rv)
        else:
            result = lv
        if not math_fit(result):
            machine.fail(b"math could not use the result\n")
            return
        machine.flow.set_text(str(result).encode() + b"\n", seconds=True)
        return
    if token == 7:
        path = node[1]
        data = machine.files.get(path)
        if data is None:
            machine.fail(b"read a file could not read " + path.encode() + b"\n")
            return
        machine.flow.set_text(data, seconds=True)
        return
    if token == 23:
        argv = node[1]
        machine.overwritten += int(machine.pending_status)
        machine.pending_status = False
        if argv[0] == "/bin/echo":
            out = (" ".join(argv[1:]) + "\n").encode()
            machine.flow.set_text(out, seconds=False)
            machine.cmd_status = 0
            return
        if argv[0] in ("/bin/false", "/usr/bin/false"):
            machine.flow.set_text(b"", seconds=False)
            machine.cmd_status = 1
            machine.pending_status = True
            machine.failed = True
            return
        if argv[0] == "/bin/true":
            machine.flow.set_text(b"", seconds=False)
            machine.cmd_status = 0
            return
        if argv[0] == "/bin/sh":
            script = argv[2] if len(argv) > 2 else ""
            if "printf kept" in script:
                machine.flow.set_text(b"kept", seconds=False)
                machine.cmd_status = 1
                machine.pending_status = True
                machine.failed = True
                return
        machine.fail(b"run a command could not start " + argv[0].encode() + b"\n")
        machine.cmd_status = None
        return
    if token == 28:
        msg = node[1].encode() + b"\n"
        machine.fail(msg)
        return
    if token == 6:
        parts = []
        for item in node[1]:
            if item == "last":
                text = machine.flow.bytes
                if text and not text.endswith(b"\n"):
                    text += b"\n"
                parts.append(text)
            elif item == "this item":
                text = machine.line or b""
                if text and not text.endswith(b"\n"):
                    text += b"\n"
                parts.append(text)
            elif item.startswith('"') and item.endswith('"'):
                parts.append(item[1:-1].encode() + b"\n")
            elif item in machine.names:
                parts.append(machine.names[item])
            else:
                parts.append(item.encode() + b"\n")
        data = b"".join(parts)
        quoted_literal = (
            len(node[1]) == 1 and node[1][0].startswith('"') and node[1][0].endswith('"')
        )
        machine.flow.set_text(data, seconds=quoted_literal and as_int(data) is not None)
        if not capture:
            machine.write_out(data)
        return
    if token == 37:
        data = machine.flow.bytes
        value = as_int(data) if machine.flow.seconds else None
        if value is None or not machine.flow.seconds:
            machine.fail(b"format a time could not format the time\n")
            return
        try:
            formatted = datetime.fromtimestamp(value, timezone.utc).strftime(
                node[1] if node[1] else ""
            )
        except (OverflowError, OSError, ValueError):
            machine.fail(b"format a time could not format the time\n")
            return
        if node[1] == "":
            machine.flow.set_text(b"\n", seconds=False)
        else:
            machine.flow.set_text(formatted.encode() + b"\n", seconds=False)
        return
    if token == 16:
        raw = machine.flow.bytes if node[1] is None else machine.files.get(node[1])
        if raw is None:
            machine.fail(b"read JSON could not read " + (node[1] or "").encode() + b"\n")
            return
        try:
            json.loads(raw.decode())
        except (ValueError, UnicodeDecodeError):
            name = b"the input" if node[1] is None else node[1].encode()
            machine.fail(b"read JSON could not read " + name + b"\n")
            return
        machine.flow.set_text(raw if raw.endswith(b"\n") else raw + b"\n", seconds=False)
        return
    if token == 17:
        machine.files[node[1]] = machine.flow.bytes
        return
    if token == 4:
        if node[2] is None:
            machine.names[node[1]] = machine.flow.bytes
        else:
            value = node[2]
            stored = (value[1:-1].encode() if value.startswith('"') and value.endswith('"')
                      else resolve_data(machine, value))
            prior = machine.names.get(node[1], b"")
            join = b"\n" if prior and stored and not prior.endswith(b"\n") else b""
            machine.names[node[1]] = prior + join + stored
        return
    if token == 31:
        machine.block_failed = b""
        last_ok = incoming
        machine.overwritten += int(machine.pending_block)
        machine.catch_depth += 1
        try:
            for step_no, child in enumerate(node[1], 1):
                before = machine.snapshot()
                run_node(machine, child, capture=False)
                if machine.failed or (
                    child[0] == 23 and machine.cmd_status not in (None, 0)
                ):
                    if child[0] == 23 and machine.cmd_status not in (None, 0):
                        machine.stderr.extend(
                            b"run a command finished with status "
                            + str(machine.cmd_status).encode()
                            + b" "
                            + child[1][0].encode()
                            + b"\n"
                        )
                    machine.block_failed = str(step_no).encode()
                    machine.pending_block = True
                    machine.pending_status = before[0]
                    machine.pending_reject = before[2]
                    if not machine.flow.present:
                        machine.flow.set_text(b"")
                    machine.failed = True
                    machine.unwinding = False
                    return
                last_ok = machine.flow.copy()
            machine.flow = last_ok
            machine.pending_block = False
            machine.unwinding = False
        finally:
            machine.catch_depth -= 1
        return
    if token == 29:
        tries = 2 if node[1] is None else (1 if node[1] == 0 else node[1])
        snap = machine.snapshot()
        saved_names = machine.names.copy()
        machine.catch_depth += 1
        try:
            for attempt in range(tries):
                machine.restore(snap)
                machine.flow = incoming.copy()
                machine.names = saved_names.copy()
                machine.unwinding = False
                start = len(machine.stderr)
                run_node(machine, node[2], capture=False)
                failed_try = machine.failed or (
                    node[2][0] == 23 and machine.cmd_status not in (None, 0)
                )
                if not failed_try:
                    machine.names = {k: machine.names[k] for k in saved_names}
                    machine.unwinding = False
                    return
                if attempt != tries - 1:
                    del machine.stderr[start:]
            final_status = machine.cmd_status
            final_block = machine.block_failed
            machine.restore(snap)
            machine.names = saved_names
            if node[2][0] == 28:
                machine.flow.clear()
            else:
                machine.flow.set_text(b"")
            machine.failed = True
            if node[2][0] == 23:
                machine.overwritten += int(machine.pending_status)
                machine.cmd_status = final_status
                if final_status is not None:
                    machine.stderr.extend(
                        b"run a command finished with status "
                        + str(final_status).encode() + b" " + node[2][1][0].encode() + b"\n"
                    )
                machine.pending_status = True
            elif node[2][0] == 31:
                machine.overwritten += int(machine.pending_block)
                machine.block_failed = final_block
                machine.pending_block = True
            else:
                machine.pending_reject = True
            machine.unwinding = False
        finally:
            machine.catch_depth -= 1
        return
    if token == 1:
        snap = machine.snapshot()
        test = node[1]
        held = False
        test_flow = incoming.copy()
        if isinstance(test, tuple):
            cap_before = machine.capture
            machine.capture = True
            machine.capture_buf = bytearray()
            machine.catch_depth += 1
            try:
                run_node(machine, test, capture=True)
            finally:
                machine.catch_depth -= 1
            captured = bytes(machine.capture_buf)
            machine.capture = cap_before
            if machine.failed and not (test[0] == 23 and machine.cmd_status is not None):
                machine.restore(snap)
                held = False
                machine.flow = incoming.copy()
                machine.unwinding = False
            else:
                held = truthy(captured if captured else machine.flow.bytes)
                test_flow = machine.flow.copy()
                if test[0] == 5:
                    test_flow = incoming.copy()
        else:
            if test == "command status":
                held = machine.cmd_status == 0
                if held or machine.pending_status:
                    machine.pending_status = False
            elif test == "block failed":
                held = machine.block_failed != b""
                machine.pending_block = False
            elif test.startswith('"') and test.endswith('"'):
                held = truthy(test[1:-1].encode())
            else:
                held = truthy(resolve_data(machine, test))
        path = node[2] if held else node[3]
        machine.flow = test_flow
        machine.failed = False
        if path == "nothing":
            machine.flow.set_text(b"")
            return
        for child in path:
            run_node(machine, child, capture=False)
            if machine.unwinding:
                break
        return
    if token == 2:
        outer = machine.line
        if node[1] == ["last"]:
            members = incoming.bytes.removesuffix(b"\n").split(b"\n") if incoming.bytes else []
        else:
            members = [m.strip('"').encode() for m in node[1]]
        kept = []
        for member in members:
            machine.line = member
            machine.flow.set_text(member)
            machine.wrote = False
            for child in node[2]:
                run_node(machine, child, capture=False)
                if machine.unwinding:
                    break
            if machine.unwinding:
                break
            if machine.flow.bytes and node[2][-1][0] != 6:
                if kept and not kept[-1].endswith(b"\n"):
                    kept.append(b"\n")
                kept.append(machine.flow.bytes)
        machine.flow.set_text(b"".join(kept))
        machine.line = outer
        return
    if token == 21:
        if machine.unwinding or machine.terminal:
            return
        run_node(machine, node[1], capture=False)
        if machine.unwinding or machine.terminal:
            return
        machine.flow.set_text(b"0\n", seconds=False)
        machine.failed = False
        return
    if token == 5:
        left = eval_operand(machine, node[1], incoming)
        if machine.failed:
            return
        right = eval_operand(machine, node[2], incoming)
        if machine.failed:
            return
        lv = as_int(left)
        rv = as_int(right)
        op = node[3]
        if lv is not None and rv is not None:
            held = {
                "equal": lv == rv,
                "not equal": lv != rv,
                "less than": lv < rv,
                "greater than": lv > rv,
                "less than or equal": lv <= rv,
                "greater than or equal": lv >= rv,
            }[op]
        else:
            held = left.rstrip(b"\n") == right.rstrip(b"\n") if op == "equal" else False
        machine.flow.set_text(b"yes\n" if held else b"", seconds=False)
        return
    if token == 65:
        text = node[1]
        if text == "2020-01-01":
            machine.flow.set_text(b"1577836800\n", seconds=True)
            return
        if text == "2024-01-01":
            machine.flow.set_text(b"1704067200\n", seconds=True)
            return
        machine.fail(b"read a written time could not read " + text.encode() + b"\n")
        return
    raise ValueError(node)


def eval_operand(machine, operand, incoming):
    if isinstance(operand, tuple):
        saved = machine.flow.copy()
        run_node(machine, operand, capture=True)
        value = machine.flow.bytes
        machine.flow = saved
        return value
    if operand == "last":
        return incoming.bytes
    if operand == "this item":
        return machine.line
    if operand.startswith('"') and operand.endswith('"'):
        return operand[1:-1].encode() + b"\n"
    return operand.encode() + b"\n"


def random_flow(rng, index):
    files = {"digits.txt": b"1704067200\n", "note.txt": b"apple\n"}
    nodes = []
    prefix = rng.choice(["epoch", "one", "hand", "read"])
    if prefix == "epoch":
        nodes.append((47, '"1704067200"', '"0"', "add"))
    elif prefix == "one":
        nodes.append((47, '"1"', '"0"', "add"))
    elif prefix == "hand":
        nodes.append((6, ['"1704067200"']))
    else:
        nodes.append((7, "digits.txt"))
    leaf = rng.choice(
        [
            (47, '"2"', '"3"', "add"),
            (47, '"1"', '"0"', "divide"),
            (7, "note.txt"),
            (7, "missing.txt"),
            (23, ["/bin/echo", "hi"]),
            (23, ["/bin/false"]),
            (23, ["/bin/sh", "-c", "printf kept; exit 1"]),
            (28, "no"),
            (6, ["last"]),
            (37, "%Y"),
            (16, None),
        ]
    )
    wrap = rng.choice(["leaf", "block", "retry", "choose", "how"])
    if wrap == "leaf":
        nodes.append(leaf)
    elif wrap == "block":
        nodes.append((31, [leaf]))
    elif wrap == "retry":
        nodes.append((29, 0, leaf))
    elif wrap == "choose":
        nodes.append((1, '"yes"', [leaf], "nothing"))
    else:
        nodes.append((21, leaf))
        # A duration is not a time. Multiply by zero for a deterministic
        # epoch after successful timing, regardless of the actual duration.
        source = "0" if leaf[0] == 28 else "last"
        nodes.append((47, source, "0", "multiply"))
        nodes.append((37, "%Y"))
    # A retry of unconditional failure has no success value to read.
    tail = '"after"' if wrap == "retry" and leaf[0] == 28 else "last"
    nodes.append((6, [tail]))
    listing = emit_listing(nodes)
    stdout, stderr, code, machine = interpret_program(nodes, files)
    return Case(
        "flow",
        f"rand-flow-{index}",
        listing,
        stdout,
        stderr,
        code,
        files,
        elapsed=False,
    )


def interpret_program(nodes, files):
    """Independent spec walk for the generated subset."""
    machine = Machine(files)
    for node in nodes:
        machine.wrote = False
        run_node(machine, node, capture=False)
        if machine.terminal:
            break
    if nodes and not machine.terminal and not machine.wrote and nodes[-1][0] != 4:
        machine.stdout.extend(machine.flow.bytes)
    code = int(bool(machine.unhandled() or machine.terminal))
    return bytes(machine.stdout), bytes(machine.stderr), code, machine


def random_csv(rng, index):
    cols = rng.randint(1, 4)
    names = [f"c{i}" for i in range(cols)]
    rows = rng.randint(0, 6)
    ending = rng.choice([b"\n", b"\r\n"])
    lines = [b",".join(n.encode() for n in names)]
    for r in range(rows):
        cells = []
        for c in range(cols):
            kind = rng.choice(["plain", "empty", "comma", "quote"])
            if kind == "plain":
                cells.append(f"v{r}{c}".encode())
            elif kind == "empty":
                cells.append(b'""')
            elif kind == "comma":
                cells.append(b'"a,b"')
            else:
                cells.append(b'"say ""hi"""')
        lines.append(b",".join(cells))
    data = ending.join(lines) + (ending if rng.random() < 0.7 else b"")
    listing = """read a table
  "table.csv"
"""
    expected = whole_table(data)
    if expected is None:
        expected = b""
        code = 1
        stderr = b"read a table could not read table.csv\n"
    else:
        code = 0
        stderr = b""
    return Case(
        "csv",
        f"rand-csv-{index}",
        listing,
        expected,
        stderr,
        code,
        {"table.csv": data},
    )


def random_time(rng, index):
    seconds = rng.randint(0, 2000000000)
    listing = f"""math
  "{seconds}"
  "0"
  add
format a time
  "%Y"
"""
    return Case("time", f"rand-time-{index}", listing, year_of(seconds), b"", 0)


def random_loud(rng, index):
    kind = rng.choice(["json", "table", "div", "read", "field"])
    if kind == "json":
        return Case(
            "loud",
            f"rand-loud-{index}",
            """read JSON
  "bad.json"
""",
            b"",
            b"read JSON could not read bad.json\n",
            1,
            {"bad.json": b"not-json\n"},
        )
    if kind == "table":
        return Case(
            "loud",
            f"rand-loud-{index}",
            """read a table
  "missing.csv"
""",
            b"",
            b"read a table could not read missing.csv\n",
            1,
        )
    if kind == "div":
        return Case(
            "loud",
            f"rand-loud-{index}",
            """math
  "4"
  "0"
  divide
""",
            b"",
            b"math could not divide by zero\n",
            1,
        )
    if kind == "read":
        return Case(
            "loud",
            f"rand-loud-{index}",
            """read a file
  "missing.txt"
""",
            b"",
            b"read a file could not read missing.txt\n",
            1,
        )
    return Case(
        "loud",
        f"rand-loud-{index}",
        """read JSON
  "row.json"
get one field
  "nope"
""",
        b"",
        b"get one field could not find nope\n",
        1,
        {"row.json": b'{"ok":"yes"}\n'},
    )


def family_share(cases, family):
    base = cases // 4
    extra = cases % 4
    share = {name: base for name in FAMILIES}
    # remainder to flow
    share["flow"] += extra
    return share[family]


def build_cases(seed, cases, family, only):
    required = {
        "flow": required_flow(),
        "csv": required_csv(),
        "time": required_time(),
        "loud": required_loud(),
    }
    rng = random.Random(seed)
    # Consume the generator in family order so a filtered replay matches.
    generated = {name: [] for name in FAMILIES}
    for name in FAMILIES:
        count = family_share(cases, name)
        for index in range(count):
            if name == "flow":
                generated[name].append(random_flow(rng, index))
            elif name == "csv":
                generated[name].append(random_csv(rng, index))
            elif name == "time":
                generated[name].append(random_time(rng, index))
            else:
                generated[name].append(random_loud(rng, index))
    selected = FAMILIES if family is None else (family,)
    out = []
    for name in selected:
        family_cases = required[name] + generated[name]
        if only is not None:
            if only < 0 or only >= len(family_cases):
                raise SystemExit(f"case {only} is out of range for {name}")
            out.append((name, only, family_cases[only]))
        else:
            for index, case in enumerate(family_cases):
                out.append((name, index, case))
    return out


class Compiler:
    def __init__(self, cache_dir, timeout):
        self.cache_dir = Path(cache_dir)
        self.timeout = timeout
        self.lock = threading.Lock()
        self.binaries = {}
        self.pending = {}
        self.errors = {}

    def binary_for(self, listing):
        key = hashlib.sha256(listing.encode()).hexdigest()
        with self.lock:
            cached = self.binaries.get(key)
            if cached is not None:
                return cached, None
            pending = self.pending.get(key)
            if pending is None:
                pending = threading.Event()
                self.pending[key] = pending
                owner = True
            else:
                owner = False
        if not owner:
            pending.wait()
            with self.lock:
                cached = self.binaries.get(key)
                error = self.errors.get(key)
            if cached is not None:
                return cached, None
            return None, error or "compile failed"
        work = Path(tempfile.mkdtemp(prefix="prop-compile-", dir=self.cache_dir))
        listing_path = work / "case.perform"
        listing_path.write_text(listing)
        env = os.environ.copy()
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        try:
            built = run_child(
                [sys.executable, str(COMPILE), str(listing_path)],
                cwd=work,
                capture_output=True,
                timeout=120,
                env=env,
            )
        except subprocess.TimeoutExpired:
            with self.lock:
                self.errors[key] = "compile timeout"
                pending.set()
            return None, "compile timeout"
        binary = work / "case"
        if built.returncode != 0 or not binary.is_file():
            err = (built.stdout + built.stderr).decode(errors="replace")
            with self.lock:
                self.errors[key] = err
                pending.set()
            return None, err
        kept = self.cache_dir / key
        with EXEC_GATE:
            shutil.copy2(binary, kept)
            kept.chmod(0o755)
        with self.lock:
            self.binaries[key] = kept
            pending.set()
        return kept, None


def run_child(*args, timeout=None, **kwargs):
    """subprocess.run, but the child is started while no thread copies a binary."""
    if kwargs.pop("capture_output", False):
        kwargs["stdout"] = kwargs["stderr"] = subprocess.PIPE
    with EXEC_GATE:
        proc = subprocess.Popen(*args, **kwargs)
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.communicate()
        raise
    except BaseException:
        proc.kill()
        proc.wait()
        raise
    return subprocess.CompletedProcess(proc.args, proc.returncode, stdout, stderr)


def write_files(folder, files):
    for name, data in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


def elapsed_ok(stdout):
    if stdout.endswith(b"\n"):
        text = stdout[:-1]
    else:
        text = stdout
    if not text or any(ch < 48 or ch > 57 for ch in text):
        return False
    value = int(text)
    return 0 <= value < 30


def run_case(compiler, case, timeout):
    if not case.legal:
        with tempfile.TemporaryDirectory(prefix="prop-reject-") as tmp:
            source = Path(tmp) / "case.perform"
            source.write_text(case.listing)
            result = run_child([sys.executable, str(COMPILE), str(source)],
                                    cwd=tmp, capture_output=True, timeout=120)
            return {
                "ok": (result.returncode == case.code and result.stdout == case.stdout
                       and result.stderr == case.stderr and not source.with_suffix("").exists()),
                "compile": result.stderr.decode(errors="replace"),
                "stdout": result.stdout, "stderr": result.stderr,
                "code": result.returncode, "timeout": False,
            }
    binary, error = compiler.binary_for(case.listing)
    if binary is None:
        return {
            "ok": False,
            "compile": error,
            "stdout": b"",
            "stderr": b"",
            "code": 1,
            "timeout": False,
        }
    with tempfile.TemporaryDirectory(prefix="prop-run-") as tmp:
        work = Path(tmp)
        write_files(work, case.files)
        run_bin = work / "case"
        with EXEC_GATE:
            shutil.copy2(binary, run_bin)
            run_bin.chmod(0o755)
        env = os.environ.copy()
        env["TZ"] = "UTC"
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        if case.path is not None:
            env["PATH"] = case.path
        try:
            ran = run_child(
                [str(run_bin)],
                cwd=work,
                capture_output=True,
                timeout=timeout,
                env=env,
            )
        except OSError as exc:
            return {
                "ok": False,
                "compile": str(exc),
                "stdout": b"",
                "stderr": b"",
                "code": 1,
                "timeout": False,
            }
        except subprocess.TimeoutExpired:
            return {
                "ok": False,
                "compile": None,
                "stdout": b"",
                "stderr": b"",
                "code": 1,
                "timeout": True,
            }
        file_ok = True
        for name, expected in case.check_files.items():
            path = work / name
            got = path.read_bytes() if path.is_file() else None
            if got != expected:
                file_ok = False
        ok = file_ok and ran.returncode == case.code and ran.stderr == case.stderr
        if case.elapsed:
            ok = ok and elapsed_ok(ran.stdout)
        else:
            ok = ok and ran.stdout == case.stdout
        if case.reason is not None and case.reason_count is not None:
            ok = ok and ran.stderr.count(case.reason) == case.reason_count
        return {
            "ok": ok,
            "compile": None,
            "stdout": ran.stdout,
            "stderr": ran.stderr,
            "code": ran.returncode,
            "timeout": False,
        }


def print_failure(seed, family, index, case, result):
    print(f"seed {seed}")
    print(f"family {family}")
    print(f"case {index}")
    print(case.listing, end="" if case.listing.endswith("\n") else "\n")
    for name, data in case.files.items():
        print(f"fixture {name} {data!r}")
    print("expected stdout", case.stdout)
    print("expected stderr", case.stderr)
    print("expected exit", case.code)
    if result["compile"]:
        print("compile failed")
        print(result["compile"])
    if result["timeout"]:
        print("timeout")
    print("actual stdout", result["stdout"])
    print("actual stderr", result["stderr"])
    print("actual exit", result["code"])


def parse_args(argv):
    parser = argparse.ArgumentParser(add_help=True)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--cases", type=int, default=240)
    parser.add_argument("--family", choices=FAMILIES)
    parser.add_argument("--case", type=int)
    parser.add_argument("--timeout", type=float, default=5)
    parser.add_argument("--workers", type=int, default=8)
    return parser.parse_args(argv)


def prove_oracle_guards(compiler):
    """Finding 6. Oracle and compiled runtime must stop at a terminal rejection."""
    cases = [
        (
            "seed2-case73",
            [
                (6, ['"1704067200"']),
                (21, (47, '"1"', '"0"', "divide")),
                (47, "last", "0", "multiply"),
                (37, "%Y"),
                (6, ["last"]),
            ],
            {},
            b"1704067200\n",
            b"math could not divide by zero\n",
            1,
        ),
        (
            "seed2-case98",
            [
                (21, (28, "no")),
                (47, "0", "0", "multiply"),
                (37, "%Y"),
                (6, ["last"]),
            ],
            {},
            b"",
            b"no\n",
            1,
        ),
        (
            "choose-path-reject",
            [(1, '"yes"', [(7, "nonexistent"), (6, ['"after"'])], "nothing")],
            {},
            b"",
            b"read a file could not read nonexistent\n",
            1,
        ),
        (
            "choose-path-contained",
            [
                (31, [(1, '"yes"', [(7, "nonexistent"), (6, ['"after"'])], "nothing")]),
                (1, "block failed", [(6, ['"handled"'])], "nothing"),
            ],
            {},
            b"handled\n",
            b"read a file could not read nonexistent\n",
            0,
        ),
        (
            "repeat-unstartable",
            [
                (2, ['"a"'], [(23, ["/nonexistent-perform-cmd"]), (6, ['"after"'])]),
            ],
            {},
            b"",
            b"run a command could not start /nonexistent-perform-cmd\n",
            1,
        ),
        (
            "block-handled",
            [
                (31, [(7, "nonexistent")]),
                (1, "block failed", [(6, ['"handled"'])], "nothing"),
            ],
            {},
            b"handled\n",
            b"read a file could not read nonexistent\n",
            0,
        ),
        (
            "prior-reject-survives-block",
            [
                (29, 0, (7, "nonexistent")),
                (31, [(7, "nonexistent")]),
                (1, "block failed", [(6, ['"handled"'])], "nothing"),
            ],
            {},
            b"handled\n",
            b"read a file could not read nonexistent\nread a file could not read nonexistent\n",
            1,
        ),
        (
            "prior-status-survives-block",
            [
                (23, ["/bin/false"]),
                (31, [(7, "nonexistent")]),
                (1, "block failed", [(6, ['"handled"'])], "nothing"),
            ],
            {},
            b"handled\n",
            b"read a file could not read nonexistent\n",
            1,
        ),
        (
            "prior-retry-status-survives-block",
            [
                (29, 0, (23, ["/bin/false"])),
                (31, [(7, "nonexistent")]),
                (1, "block failed", [(6, ['"handled"'])], "nothing"),
            ],
            {},
            b"handled\n",
            b"run a command finished with status 1 /bin/false\nread a file could not read nonexistent\n",
            1,
        ),
        (
            "block-then-after",
            [(31, [(7, "nonexistent")]), (6, ['"after"'])],
            {},
            b"after\n",
            b"read a file could not read nonexistent\n",
            1,
        ),
        (
            "how-false-then-after",
            [(21, (23, ["/bin/false"])), (6, ['"after"'])],
            {},
            b"after\n",
            b"",
            1,
        ),
        (
            "how-false-then-format",
            [(21, (23, ["/bin/false"])), (47, "last", "0", "multiply"),
             (37, "%Y"), (6, ["last"])],
            {},
            b"1970\n",
            b"",
            1,
        ),
        (
            "retry-kept",
            [(29, 0, (23, ["/bin/sh", "-c", "printf kept; exit 1"]))],
            {},
            b"",
            b"run a command finished with status 1 /bin/sh\n",
            1,
        ),
    ]
    fails = 0
    for name, nodes, files, stdout, stderr, code in cases:
        got = interpret_program(nodes, files)
        if got[0] != stdout or got[1] != stderr or got[2] != code:
            print("FAIL oracle", name, got[0], got[1], got[2])
            print("  expected", stdout, stderr, code)
            fails += 1
            continue
        listing = emit_listing(nodes)
        case = Case("flow", name, listing, stdout, stderr, code, files)
        result = run_case(compiler, case, 5)
        if not result["ok"]:
            print("FAIL runtime", name, result)
            fails += 1
            continue
        print("ok ", name)
    return fails


def main(argv=None):
    args = parse_args(sys.argv[1:] if argv is None else argv)
    started = time.time()
    print(f"seed {args.seed}")
    if args.case is not None and args.family is None:
        print("--case needs --family")
        print("PROP FAILS 1")
        return 1
    jobs = build_cases(args.seed, args.cases, args.family, args.case)
    cache = Path(tempfile.mkdtemp(prefix="prop-cache-"))
    compiler = Compiler(cache, args.timeout)
    if prove_oracle_guards(compiler):
        print("PROP FAILS 1")
        shutil.rmtree(cache, ignore_errors=True)
        return 1
    results = [None] * len(jobs)

    def work(item):
        slot, (family, index, case) = item
        results[slot] = (family, index, case, run_case(compiler, case, args.timeout))

    try:
        with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
            list(pool.map(work, enumerate(jobs)))
        fails = 0
        for family, index, case, result in results:
            if not result["ok"]:
                print_failure(args.seed, family, index, case, result)
                fails = 1
                break
        elapsed = time.time() - started
        print(f"elapsed {elapsed:.3f}")
        print(f"PROP FAILS {fails}")
        return 1 if fails else 0
    finally:
        shutil.rmtree(cache, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
