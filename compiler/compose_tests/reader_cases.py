import tempfile
from pathlib import Path

import compile as compiler  # noqa: E402
from check import check_node  # noqa: E402
from read import ReadError, _parse_schedule, read_listing  # noqa: E402

from .common import (
    TOKENS,
    compile_one,
    write_listing,
)


def _schedule_ok(text):
    """True iff the v1 reader accepts text as a clock schedule."""
    try:
        _parse_schedule(text, 1)
    except ReadError:
        return False
    return True


def _expect_v1_compile_reject(folder, name, listing, stderr_exact):
    """One v1 listing the compiler rejects on stderr with exit 1 and no binary."""
    path = write_listing(folder, name, listing)
    built = compile_one(folder, path)
    binary = folder / name
    ok = (
        built is not None
        and built.returncode == 1
        and built.stdout == b""
        and built.stderr == stderr_exact
        and not binary.exists()
    )
    print(
        ("ok " if ok else "FAIL "),
        name,
        None if built is None else built.returncode,
        None if built is None else built.stdout,
        None if built is None else built.stderr,
        binary.exists(),
    )
    return 0 if ok else 1


def reader_cases():
    """Rejections that must name the line and must not crash."""
    failed = 0
    phrase_cases = (
        (
            "phrase-time",
            "current time\nhand back a result\n  the time\n",
            '"the time" is not a valid step, marker, value, or name.',
        ),
        (
            "phrase-sorted",
            "hand back a result\n  the sorted lines\n",
            '"the sorted lines" is not a valid step, marker, value, or name.',
        ),
        (
            "phrase-request",
            'read a file\n  "note.txt"\nhand back a result\n  the request text\n',
            '"the request text" is not a valid step, marker, value, or name.',
        ),
    )
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        for name, text, needle in phrase_cases:
            path = folder / f"{name}.perform"
            path.write_text(text)
            try:
                nodes = read_listing(path, TOKENS)
                check_node({"kind": "listing", "line": 0, "children": nodes})
                print("FAIL", name, "was accepted")
                failed += 1
            except ReadError as err:
                if needle in str(err) and str(err).startswith("line "):
                    print("ok ", name, err)
                else:
                    print("FAIL", name, err)
                    failed += 1
            except Exception as err:
                print("FAIL", name, "crashed", type(err).__name__, err)
                failed += 1
        word = folder / "at-once-word.perform"
        word.write_text(
            'do several at once\n  "many"\n  repeat\n    "one"\n    "two"\n'
            '    run a command\n      "/bin/true"\n'
        )
        try:
            nodes = read_listing(word, TOKENS)
            check_node({"kind": "listing", "line": 0, "children": nodes})
            print("FAIL at-once-word was accepted")
            failed += 1
        except ReadError as err:
            if '"many" must be a positive whole number.' in str(err) and str(err).startswith("line "):
                print("ok  at-once-word", err)
            else:
                print("FAIL at-once-word", err)
                failed += 1
        good = folder / "at-once-count.perform"
        good.write_text(
            'do several at once\n  "1"\n  repeat\n    "one"\n    "two"\n'
            '    run a command\n      "/bin/true"\n'
        )
        try:
            nodes = read_listing(good, TOKENS)
            check_node({"kind": "listing", "line": 0, "children": nodes})
            print("ok  at-once-count")
        except ReadError as err:
            print("FAIL at-once-count", err)
            failed += 1
        empty_name = folder / "env-empty-line.perform"
        empty_name.write_text(
            'run a command\n  "/bin/true"\n  environment\n    =blue\n'
        )
        try:
            nodes = read_listing(empty_name, TOKENS)
            check_node({"kind": "listing", "line": 0, "children": nodes})
            print("FAIL env-empty-line was accepted")
            failed += 1
        except ReadError as err:
            if (
                str(err).startswith("line ")
                and 'needs a variable name before "="' in str(err)
            ):
                print("ok  env-empty-line", err)
            else:
                print("FAIL env-empty-line", err)
                failed += 1
        except Exception as err:
            print("FAIL env-empty-line crashed", type(err).__name__, err)
            failed += 1
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        digit = folder / "digit.perform"
        digit.write_text("²\n")
        try:
            read_listing(digit, TOKENS)
            print("FAIL unicode digit was accepted")
            failed += 1
        except ReadError as err:
            if str(err).startswith("line 1:") and "is not a step" in str(err):
                print("ok  unicode-digit", err)
            else:
                print("FAIL unicode digit", err)
                failed += 1
        except Exception as err:
            print("FAIL unicode digit crashed", type(err).__name__, err)
            failed += 1
        span = folder / "span.perform"
        span.write_text(
            'change a time\n  "1"\n  add\n  "1 day"\n  "extra"\n'
        )
        try:
            nodes = read_listing(span, TOKENS)
            check_node({"kind": "listing", "line": 0, "children": nodes})
            print("FAIL change-four was accepted")
            failed += 1
        except ReadError as err:
            if str(err).startswith("line 1:") and '"change a time" needs 3 lines' in str(err):
                print("ok  change-four", err)
            else:
                print("FAIL change-four", err)
                failed += 1
        except Exception as err:
            print("FAIL change-four crashed", type(err).__name__, err)
            failed += 1
        odd = folder / "odd-span.perform"
        odd.write_text(
            'change a time\n  "1"\n  add\n  "² day"\n'
        )
        try:
            nodes = read_listing(odd, TOKENS)
            check_node({"kind": "listing", "line": 0, "children": nodes})
            print("FAIL odd-span was accepted")
            failed += 1
        except ReadError as err:
            if str(err).startswith("line ") and "unsigned ASCII digits" in str(err):
                print("ok  odd-span", err)
            else:
                print("FAIL odd-span", err)
                failed += 1
        except Exception as err:
            print("FAIL odd-span crashed", type(err).__name__, err)
            failed += 1
    if compiler.whole_number("²") is not None or compiler.retry_count("²") is not None:
        print("FAIL whole-number unicode")
        failed += 1
    else:
        print("ok  whole-number")
    if _schedule_ok("every ١ second") or not _schedule_ok("every 1 second"):
        print("FAIL schedule digits")
        failed += 1
    else:
        print("ok  schedule-digits")
    slot_rejects = (
        (
            "slot-phrase",
            'repeat\n  only\n  hand back a result\n    "kept"\n',
            'unknown name "only"',
        ),
        (
            "slot-name",
            "compare a secret\n  left\n  right\n",
            "A required stored name has not been defined.",
        ),
        (
            "slot-secret-unknown",
            'name a value\n  left\n  "same"\ncompare a secret\n  left\n  rihgt\n',
            "A required stored name has not been defined.",
        ),
        (
            "slot-mail-unknown",
            'send mail\n  "smtp.example"\n  "a@example"\n  "b@example"\n'
            '  "hello"\n  secrte\n  ---\n  "body"\n',
            "A required stored name has not been defined.",
        ),
        (
            "slot-userid-unknown",
            'new user id\n  "Jane"\n  "Doe"\n  taken\n',
            "A required stored name has not been defined.",
        ),
        (
            "slot-literal",
            'compare a secret\n  "secret"\n  "secret"\n',
            "A required stored name must be a plain visible name.",
        ),
        (
            "slot-word",
            "hand back a result\n  equal\n",
            'unknown name "equal"',
        ),
        (
            "slot-step",
            'hand back a result\n  run a command\n    "/bin/true"\n',
            'expected a value line, not a nested step "run a command".',
        ),
        (
            "slot-dash",
            'hand back a result\n  ---\n  "later"\n',
            'expected a value line, not "---".',
        ),
        (
            "slot-line",
            'read a file\n  "note.txt"\nrepeat\n  last\n'
            "  hand back a result\n    the line\n",
            '"the line" is not a valid step, marker, value, or name.',
        ),
        (
            "slot-line-inner",
            'read a file\n  "note.txt"\nsort lines\n  a to z\n'
            "repeat\n  last\n  repeat\n    last\n"
            "    hand back a result\n      the line\n",
            '"the line" is not a valid step, marker, value, or name.',
        ),
        (
            "order-status-inside",
            'do several in order and stop at the first failure\n'
            '  run a command\n    "/bin/false"\n'
            "  choose\n    compare\n      command status\n"
            '      "0"\n      equal\n'
            "    ---\n    nothing\n    ---\n    nothing\n",
            'put the choice checking "command status" after this block, not inside it.',
        ),
        (
            "order-block-inside",
            'do several in order and stop at the first failure\n'
            '  run a command\n    "/bin/false"\n'
            "  choose\n    block failed\n"
            "    ---\n    nothing\n    ---\n    nothing\n",
            'put the choice checking "block failed" after this block, not inside it.',
        ),
    )
    slot_accepts = (
        (
            "slot-phrase-quoted",
            'repeat\n  "only"\n  hand back a result\n    "kept"\n',
        ),
        (
            "slot-compare",
            'compare\n  "alpha"\n  "beta"\n  equal\n',
        ),
        (
            "slot-line-ok",
            'read a file\n  "note.txt"\nrepeat\n  last\n'
            "  hand back a result\n    this item\n",
        ),
        (
            "slot-status",
            "hand back a result\n  command status\n",
        ),
        (
            "slot-value",
            'name a value\n  arg\n  "-d"\nhand back a result\n  arg\n',
        ),
        (
            "order-status-after",
            'do several in order and stop at the first failure\n'
            '  run a command\n    "/bin/false"\n'
            '  hand back a result\n    "skipped"\n'
            "choose\n  compare\n    command status\n"
            '    "0"\n    equal\n'
            '  ---\n  hand back a result\n    "held"\n'
            '  ---\n  hand back a result\n    "other"\n',
        ),
        (
            "order-one-accept",
            'do several in order and stop at the first failure\n'
            '  run a command\n    "/bin/true"\n',
        ),
    )
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        for name, text, needle in slot_rejects:
            path = folder / f"{name}.perform"
            path.write_text(text)
            try:
                nodes = read_listing(path, TOKENS)
                check_node({"kind": "listing", "line": 0, "children": nodes})
                print("FAIL", name, "was accepted")
                failed += 1
            except ReadError as err:
                if needle in str(err) and str(err).startswith("line "):
                    print("ok ", name, err)
                else:
                    print("FAIL", name, err)
                    failed += 1
            except Exception as err:
                print("FAIL", name, "crashed", type(err).__name__, err)
                failed += 1
        for name, text in slot_accepts:
            path = folder / f"{name}.perform"
            path.write_text(text)
            try:
                nodes = read_listing(path, TOKENS)
                check_node({"kind": "listing", "line": 0, "children": nodes})
                print("ok ", name)
            except ReadError as err:
                print("FAIL", name, err)
                failed += 1
            except Exception as err:
                print("FAIL", name, "crashed", type(err).__name__, err)
                failed += 1
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        written = folder / "written-arabic.perform"
        written.write_text(
            'read a written time\n  "٢٠٢٠-٠١-٠١"\n'
            'change a time\n  last\n  add\n  "1 day"\n'
        )
        try:
            nodes = read_listing(written, TOKENS)
            check_node({"kind": "listing", "line": 0, "children": nodes})
            print("FAIL written-arabic was accepted")
            failed += 1
        except ReadError as err:
            if "is not a valid written time" in str(err) and str(err).startswith("line "):
                print("ok  written-arabic", err)
            else:
                print("FAIL written-arabic", err)
                failed += 1
        except Exception as err:
            print("FAIL written-arabic crashed", type(err).__name__, err)
            failed += 1
        clock = folder / "clock-arabic.perform"
        clock.write_text(
            'clock\n  every day at ٠٧:٠٠\n  hand back a result\n    "morning"\n'
        )
        try:
            nodes = read_listing(clock, TOKENS)
            check_node({"kind": "listing", "line": 0, "children": nodes})
            print("FAIL clock-arabic was accepted")
            failed += 1
        except ReadError as err:
            text = str(err)
            if "is not a valid schedule" in text and "every day at ٠٧:٠٠" in text:
                print("ok  clock-arabic", err)
            else:
                print("FAIL clock-arabic", err)
                failed += 1
        except Exception as err:
            print("FAIL clock-arabic crashed", type(err).__name__, err)
            failed += 1
    # The save, find, change, delete, and raise examples. Each shape is rejected
    # on stderr with exit code 1 and no binary.
    row_shapes = (
        (
            "save-shape",
            'save a row\n  "rows.db"\n',
            b'line 1: "save a row" needs database path, table name, and one or more column/value pairs.\n',
        ),
        (
            "find-shape",
            'find a row\n  "rows.db"\n',
            b'line 1: "find a row" needs 4 lines: database path, table name, column, and value.\n',
        ),
        (
            "change-shape",
            "change a row\n",
            b'line 1: "change a row" needs database path, table name, match pair, and one or more update pairs.\n',
        ),
        (
            "delete-shape",
            'delete a row\n  "rows.db"\n',
            b'line 1: "delete a row" needs 4 lines: database path, table name, column, and value.\n',
        ),
    )
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        for name, text, stderr_exact in row_shapes:
            failed += _expect_v1_compile_reject(folder, name, text, stderr_exact)
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        failed += _expect_v1_compile_reject(
            folder,
            "raise-shape",
            "raise privileges\n",
            b'line 1: "raise privileges" needs at least 1 program line.\n',
        )
    ruling_rejects = (
        (
            "user-quoted-third",
            'new user id\n  "Jane"\n  "Doe"\n  "jane.doe"\n',
            "A required stored name must be a plain visible name.",
        ),
        (
            "retry-word-count",
            'retry a step\n  "two"\n  run a command\n    "/bin/false"\n',
            '"two" must be a nonnegative whole number.',
        ),
        (
            "stop-without-start",
            "stop a running command\n",
            'line 1: "stop a running command" requires a "start a command and leave it running" step in the listing.',
        ),
        (
            "stop-with-operand",
            'stop a running command\n  "the running command"\n',
            '"stop a running command" takes no lines under it.',
        ),
        (
            "fail-then-step",
            'do several in order and stop at the first failure\n'
            '  write a file\n    "one.txt"\n    "one"\n'
            '  fail with a short message\n    "boom"\n'
            '  hand back a result\n    "skipped"\n'
            "choose\n  block failed\n"
            "  ---\n  hand back a result\n    block failed\n"
            '  ---\n  hand back a result\n    "finished"\n',
            'no direct step is allowed after "fail with a short message" in an in-order block.',
        ),
        (
            "config-dotted",
            'read a config file\n  "app.yaml"\n  "db.host"\n',
            "config keys cannot contain dots.",
        ),
        (
            "random-zero",
            'random number\n  "0"\n',
            '"0" must be a positive whole number.',
        ),
        (
            "resize-same-file",
            'resize an image\n  "in.ppm"\n  "in.ppm"\n  "8"\n  "8"\n',
            '"resize an image" source and target paths cannot be identical.',
        ),
        (
            "wait-literal-zero",
            'wait\n  "0"\n',
            "wait duration must be a finite positive decimal within signed 64-bit seconds.",
        ),
    )
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        for name, text, needle in ruling_rejects:
            path = folder / f"{name}.perform"
            path.write_text(text)
            try:
                nodes = read_listing(path, TOKENS)
                check_node({"kind": "listing", "line": 0, "children": nodes})
                print("FAIL", name, "was accepted")
                failed += 1
            except ReadError as err:
                if needle in str(err) and str(err).startswith("line "):
                    print("ok ", name, err)
                else:
                    print("FAIL", name, err)
                    failed += 1
            except Exception as err:
                print("FAIL", name, "crashed", type(err).__name__, err)
                failed += 1
        accept = folder / "wait-stored.perform"
        accept.write_text('name a value\n  d\n  "0"\nwait\n  d\n')
        try:
            nodes = read_listing(accept, TOKENS)
            check_node({"kind": "listing", "line": 0, "children": nodes})
            print("ok  wait-stored")
        except ReadError as err:
            print("FAIL wait-stored", err)
            failed += 1
        repeat_ok = folder / "repeat-stored.perform"
        repeat_ok.write_text(
            'name a value\n  fruits\n  "apple"\n'
            "repeat\n  fruits\n  hand back a result\n    this item\n"
        )
        try:
            nodes = read_listing(repeat_ok, TOKENS)
            check_node({"kind": "listing", "line": 0, "children": nodes})
            print("ok  repeat-stored")
        except ReadError as err:
            print("FAIL repeat-stored", err)
            failed += 1
    return failed
