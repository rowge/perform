from .common import expect, seed_row_json


def match_whole(folder):
        fails = 0
        cases = (
            ("lf-dot", b"abc\n", '".*"', b"abc\n"),
            ("lf-quote", b'"ops"\n', '"\\"ops\\""', b'"ops"\n'),
            ("no-lf", b"abc", '".*"', b"abc\n"),
            ("internal-lf", b"a\nb", '"a"', b""),
            ("quote-no-lf", b'"ops"', '"\\"ops\\""', b'"ops"\n'),
        )
        for name, contents, pattern, expected in cases:
            (folder / "match-whole-input.txt").write_bytes(contents)
            fails += expect(
                folder, "match-whole-" + name,
                'read a file\n  "match-whole-input.txt"\n'
                'match a pattern\n  whole\n  ' + pattern + '\n  last\n',
                expected, b"", 0,
            )
        (folder / "match-whole-input.txt").write_bytes(b'"ops"\n')
        fails += expect(
            folder, "match-quoted-search-lf",
            'read a file\n  "match-whole-input.txt"\n'
            'match a pattern\n  search\n  "\\"ops\\""\n  last\n',
            b'"ops"\n', b"", 0,
        )
        return fails


def search_json(folder):
        fails = 0
        (folder / "hello.txt").write_text("hello\n")
        # D349. The compare cannot read its file, so that test fails and
        # the missed path runs. The block does not stop. D380 writes the reason.
        fails += expect(
            folder, "nested-miss",
            """do several in order and stop at the first failure
  read a file
    "hello.txt"
  choose
    compare
      read a file
        "missing-nested.txt"
      last
      equal
    ---
    hand back a result
      "held"
    ---
    hand back a result
      "not"
hand back a result
  "after the block"
""",
            b"not\nafter the block\n",
            b"read a file could not read missing-nested.txt\n",
            0,
        )
        (folder / "lines.txt").write_text(
            "alpha one\nbeta two\nalpha three\n"
        )
        fails += expect(
            folder, "search-label",
            """read a file
  "lines.txt"
search text
  "beta"
  name a value
    found
    "found: the matching line"
hand back a result
  found
""",
            b"found: beta two\n", b"", 0,
        )
        (folder / "labels.txt").write_text(
            "alpha one\nbeta two\nbeta four\n"
        )

        fails += expect(
            folder, "label-none",
            """read a file
  "labels.txt"
search text
  "no-such-word"
  name a value
    none
    "found: the matching line"
hand back a result
  none
""",
            b"", b"", 0,
        )
        fails += expect(
            folder, "label-letters",
            """name a value
  greeting
  "hello"
read a file
  "labels.txt"
search text
  "beta"
  name a value
    shown
    greeting
hand back a result
  shown
""",
            b"greeting\ngreeting\n", b"", 0,
        )
        fails += expect(
            folder, "label-phrase",
            """read a file
  "labels.txt"
search text
  "beta"
  name a value
    words
    last
hand back a result
  words
""",
            b"the text\nthe text\n", b"", 0,
        )
        seed_row_json(folder)
        # The read JSON example. One file is one value, and the step is last.
        fails += expect(
            folder, "json-read",
            """read JSON
  "row.json"
""",
            b'{"name":"ada"}\n',
            b"",
            0,
        )
        # The value passes on. The read is not the step that writes the screen.
        fails += expect(
            folder, "json-read-then",
            """read JSON
  "row.json"
hand back a result
  last
""",
            b'{"name":"ada"}\n',
            b"",
            0,
        )
        fails += expect(
            folder, "json-read-missing",
            """read JSON
  "missing.json"
""",
            b"",
            b"read JSON could not read missing.json\n",
            1,
        )
        fails += expect(
            folder, "http-lines",
            """HTTP request
  POST
  "http://127.0.0.1:9/nope"
  "1"
  read JSON
    lines
    "missing.json"
""",
            b"", b"read JSON could not read missing.json\n", 1,
        )
        return fails


def transforms(folder):
        fails = 0
        (folder / "one.json").write_text('{"name":"ada"}\n')
        (folder / "library.json").write_text('{"library":{"name":"shows"}}\n')
        (folder / "string-field.json").write_text('{"inner":"{\\"b\\":1}"}\n')
        (folder / "bobj.json").write_text('{"b":2}\n')
        (folder / "bad.json").write_text("not json\n")
        (folder / "words.txt").write_text("a b\nc d\n")
        fails += expect(
            folder, "sort-hand",
            """read a file
  "notes.txt"
sort lines
  z to a
hand back a result
  last
""",
            b"keep this line\ngamma\nbeta\nalpha\n", b"", 0,
        )
        fails += expect(
            folder, "sort-keep",
            """read a file
  "notes.txt"
sort lines
  z to a
keep lines
  first
  "2"
hand back a result
  last
""",
            b"keep this line\ngamma\n", b"", 0,
        )
        fails += expect(
            folder, "named-hand",
            """name a value
  greeting
  "hello"
hand back a result
  greeting
""",
            b"hello\n", b"", 0,
        )
        fails += expect(
            folder, "join-hand",
            """split and join lines
  "one"
  "two"
hand back a result
  last
""",
            b"one\ntwo\n", b"", 0,
        )
        fails += expect(
            folder, "replace-hand",
            """read a file
  "notes.txt"
replace text
  "beta"
  ---
  "BETA"
hand back a result
  last
""",
            b"alpha\nBETA\nkeep this line\ngamma\n", b"", 0,
        )
        fails += expect(
            folder, "field-hand",
            """read JSON
  "one.json"
get one field
  "name"
hand back a result
  last
""",
            b"ada\n", b"", 0,
        )
        fails += expect(
            folder, "field-inner",
            """read JSON
  "library.json"
get one field
  "library"
get one field
  "name"
hand back a result
  last
""",
            b"shows\n", b"", 0,
        )
        fails += expect(
            folder, "count-hand",
            """read a file
  "notes.txt"
count
  "count of keep lines"
hand back a result
  last
""",
            b"1\n", b"", 0,
        )
        return fails


def quoting(folder):
        fails = 0
        # D317. A quoted phrase is the letters. The last step is the command.
        fails += expect(
            folder, "quoted-phrase",
            """read a file
  "notes.txt"
hand back a result
  "the text"
run a command
  "/bin/true"
""",
            b"the text\n", b"", 0,
        )
        # D317. A quoted group is one member, not the lines of the file.
        fails += expect(
            folder, "quoted-group",
            """read a file
  "notes.txt"
repeat
  "the lines"
  hand back a result
    "once"
run a command
  "/bin/true"
""",
            b"once\n", b"", 0,
        )
        # D379. Quoted "problems" is the letters, even when problems is yes.
        fails += expect(
            folder, "quoted-name",
            """name a value
  problems
  "yes"
choose
  "problems"
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "missed"
run a command
  "/bin/true"
""",
            b"missed\n", b"", 0,
        )
        # D317. Quoted the text is not the phrase, so the other path runs.
        fails += expect(
            folder, "quoted-choose",
            """read a file
  "notes.txt"
choose
  "the text"
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "letters"
run a command
  "/bin/true"
""",
            b"letters\n", b"", 0,
        )
        fails += expect(
            folder, "write-read",
            """write a file
  "out.txt"
  "hello"
read a file
  "out.txt"
hand back a result
  last
""",
            b"hello\n", b"", 0,
        )
        # The write example. The read prints the file the write just made.
        fails += expect(
            folder, "write-example",
            """write a file
  "out.txt"
  "alpha"
read a file
  "out.txt"
""",
            b"alpha\n", b"", 0,
        )
        fails += expect(
            folder, "take-field",
            """read a file
  "words.txt"
take a field
  spaces
  "2"
hand back a result
  last
""",
            b"b\nd\n", b"", 0,
        )
        return fails


def json(folder):
        fails = 0
        fails += expect(
            folder, "string-field-hand",
            """read JSON
  "string-field.json"
get one field
  "inner"
hand back a result
  last
""",
            b'{"b":1}\n', b"", 0,
        )
        fails += expect(
            folder, "string-field-next",
            """read JSON
  "string-field.json"
get one field
  "inner"
get one field
  "b"
hand back a result
  last
""",
            b"", b"get one field could not find b\n", 1,
        )
        fails += expect(
            folder, "stale-raw",
            """read JSON
  "string-field.json"
get one field
  "inner"
read a file
  "one.json"
get one field
  "name"
hand back a result
  last
""",
            b"ada\n", b"", 0,
        )
        fails += expect(
            folder, "json-stale",
            """do several in order and stop at the first failure
  read a file
    "one.json"
  run a command
    "/bin/echo"
    "nope"
  read JSON
hand back a result
  "after"
""",
            b"after\n", b"read JSON could not read \n", 1,
        )
        fails += expect(
            folder, "nested-json-path",
            """do several in order and stop at the first failure
  run a command
    "/bin/echo"
    "nope"
  choose
    compare
      read a file
        "one.json"
      "zzz"
      equal
    ---
    name a value
      keptp
    ---
    name a value
      keptq
  read JSON
hand back a result
  "after"
""",
            b"after\n", b"read JSON could not read \n", 1,
        )
        fails += expect(
            folder, "nested-raw",
            """read JSON
  "string-field.json"
get one field
  "inner"
choose
  compare
    read a file
      "one.json"
    "zzz"
    equal
  ---
  name a value
    keptp
  ---
  name a value
    keptq
get one field
  "b"
hand back a result
  last
""",
            b"", b"get one field could not find b\n", 1,
        )
        fails += expect(
            folder, "nested-block",
            """read JSON
  "string-field.json"
get one field
  "inner"
choose
  compare
    read JSON
      "bobj.json"
    "zzz"
    equal
  ---
  name a value
    keptp
  ---
  name a value
    keptq
get one field
  "b"
hand back a result
  last
""",
            b"", b"get one field could not find b\n", 1,
        )
        fails += expect(
            folder, "table-write-dir",
            """do several in order and stop at the first failure
  run a command
    "/bin/true"
  write a table
    columns
    "."
    "a"
hand back a result
  "after"
""",
            b"after\n", b"write a table could not write .\n", 1,
        )
        fails += expect(
            folder, "json-noline",
            """do several in order and stop at the first failure
  read a file
    "bad.json"
  read JSON
hand back a result
  "after"
""",
            b"after\n", b"read JSON could not read bad.json\n", 1,
        )
        return fails


def exact(folder):
        fails = 0
        # A phrase with no line break still gains one when it is joined.
        # plain.txt is "perform". The join is the last step, so the screen
        # is that block. A missing break would glue the two copies together.
        fails += expect(
            folder, "split-text-no-nl",
            """read a file
  "plain.txt"
split and join lines
  last
  last
""",
            b"perform\nperform\n",
            b"",
            0,
        )
        # The same phrase gains a line break in the file. Write keeps no
        # lines, so the screen stays empty and the file is the proof.
        fails += expect(
            folder, "write-text-no-nl",
            """read a file
  "plain.txt"
write a file
  "phrase-out.txt"
  last
""",
            b"",
            b"",
            0,
        )
        phrase_out = folder / "phrase-out.txt"
        if not phrase_out.is_file() or phrase_out.read_bytes() != b"perform\n":
            got = phrase_out.read_bytes() if phrase_out.is_file() else None
            print("FAIL write-text-no-nl file", got)
            fails += 1
        else:
            print("ok  write-text-no-nl file")
        (folder / "phrase-append.txt").write_bytes(b"start\n")
        fails += expect(
            folder, "append-text-no-nl",
            """read a file
  "plain.txt"
append
  "phrase-append.txt"
  last
""",
            b"",
            b"",
            0,
        )
        phrase_append = folder / "phrase-append.txt"
        if not phrase_append.is_file() or phrase_append.read_bytes() != b"start\nperform\n":
            got = phrase_append.read_bytes() if phrase_append.is_file() else None
            print("FAIL append-text-no-nl file", got)
            fails += 1
        else:
            print("ok  append-text-no-nl file")
        (folder / "nested-keep.txt").write_text("alpha\n")
        (folder / "direct-keep.txt").write_text("alpha\n")
        # D381. A read nested inside a finished parent does not write the file.
        fails += expect(
            folder, "replace-nested",
            """choose
  "yes"
  ---
  read a file
    "nested-keep.txt"
  ---
  nothing
replace text
  "alpha"
  ---
  "BETA"
""",
            b"BETA\n",
            b"",
            0,
        )
        nested_kept = (folder / "nested-keep.txt").read_bytes()
        if nested_kept != b"alpha\n":
            print("FAIL replace-nested file", nested_kept)
            fails += 1
        else:
            print("ok  replace-nested file")
        # The read is still the live file source, so the file changes.
        fails += expect(
            folder, "replace-direct",
            """read a file
  "direct-keep.txt"
replace text
  "alpha"
  ---
  "BETA"
""",
            b"BETA\n",
            b"",
            0,
        )
        direct_kept = (folder / "direct-keep.txt").read_bytes()
        if direct_kept != b"BETA\n":
            print("FAIL replace-direct file", direct_kept)
            fails += 1
        else:
            print("ok  replace-direct file")
        # D79. A fourth pair is still a switch. The value is not the phrase's letters.
        fails += expect(
            folder, "four-pairs",
            """program arguments
  "--aa --bb --cc --dd"
  value as aa
  value as bb
  value as cc
  value as dd
hand back a result
  dd
""",
            b"hi\n",
            b"",
            0,
            args=("--dd", "hi"),
        )
        return fails


def writes(folder):
        fails = 0
        # The write JSON example. The file is out.json.
        fails += expect(
            folder, "json-write",
            """read JSON
  "row.json"
write JSON
  "out.json"
read a file
  "out.json"
""",
            b'{"name":"ada"}\n',
            b"",
            0,
        )
        json_out = folder / "out.json"
        if not json_out.is_file() or json_out.read_bytes() != b'{"name":"ada"}\n':
            got = json_out.read_bytes() if json_out.is_file() else None
            print("FAIL json-write file", got)
            fails += 1
        else:
            print("ok  json-write file")
        # The write is not last. The file is still written. The screen is the later hand back.
        fails += expect(
            folder, "json-write-then",
            """read JSON
  "row.json"
write JSON
  "json-out.txt"
hand back a result
  "after"
""",
            b"after\n",
            b"",
            0,
        )
        json_later = folder / "json-out.txt"
        if not json_later.is_file() or json_later.read_bytes() != b'{"name":"ada"}\n':
            got = json_later.read_bytes() if json_later.is_file() else None
            print("FAIL json-write-then file", got)
            fails += 1
        else:
            print("ok  json-write-then file")
        fails += expect(
            folder, "json-write-bad",
            """read JSON
  "row.json"
write JSON
  "nodir/x.json"
""",
            b"",
            b"write JSON could not write nodir/x.json\n",
            1,
        )
        return fails


def compact(folder):
        fails = 0
        (folder / "compact.json").write_bytes(b'{"a":1}')
        fails += expect(
            folder, "json-no-newline",
            """read JSON
  "compact.json"
""",
            b'{"a":1}\n',
            b"",
            0,
        )
        return fails
