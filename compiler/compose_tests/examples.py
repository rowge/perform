import os

from .common import expect, expect_compiler_reject, running_sleep30


def spec_example_runs(folder):
    """Run each LANGUAGE.md example that was not already a stored run.

    The listing is the example. The bytes are the output that example
    states. A stronger run stays beside it and is not this copy.
    """
    fails = 0
    fails += expect(
        folder, 'spec-1-0',
        """choose
  "yes"
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "missed"
""",
        b'held\n',
        b'',
        0,
    )
    fails += expect(
        folder, 'spec-1-1',
        """name a value
  answer
  "no"
choose
  answer
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "missed"
""",
        b'missed\n',
        b'',
        0,
    )
    fails += expect(
        folder, 'spec-4-0',
        """name a value
  color
  "blue"
hand back a result
  color
""",
        b'blue\n',
        b'',
        0,
    )
    fails += expect(
        folder, 'spec-6-0',
        """hand back a result
  "0"
""",
        b'0\n',
        b'',
        0,
    )
    (folder / "note.txt").write_bytes(b"alpha\nkeep this\n")
    fails += expect(
        folder, 'spec-7-0',
        """read a file
  "note.txt"
""",
        b'alpha\nkeep this\n',
        b'',
        0,
    )
    (folder / "extra.txt").write_bytes(b"alpha\n")
    fails += expect(
        folder, 'spec-9-0',
        """append
  "extra.txt"
  "beta"
read a file
  "extra.txt"
""",
        b'alpha\nbeta\n',
        b'',
        0,
    )
    (folder / "note.txt").write_bytes(b"alpha\nkeep this\n")
    fails += expect(
        folder, 'spec-13-0',
        """read a file
  "note.txt"
search text
  "keep"
""",
        b'keep this\n',
        b'',
        0,
    )
    (folder / "swap.txt").write_bytes(b"keep this\n")
    fails += expect(
        folder, 'spec-14-0',
        """read a file
  "swap.txt"
replace text
  "keep"
  ---
  "KEEP"
""",
        b'KEEP this\n',
        b'',
        0,
    )
    fails += expect(
        folder, 'spec-15-0',
        """split and join lines
  "a,b,c"
  ---
  ","
""",
        b'a\nb\nc\n',
        b'',
        0,
    )
    (folder / "row.json").write_bytes(b'{"name":"ada"}\n')
    fails += expect(
        folder, 'spec-18-0',
        """read JSON
  "row.json"
get one field
  "name"
""",
        b'ada',
        b'',
        0,
    )
    fails += expect(
        folder, 'spec-22-0',
        """HTTP request
  GET
  "http://127.0.0.1:9/"
  "1"
""",
        b'',
        b'HTTP request could not reach http://127.0.0.1:9/\n',
        1,
    )
    fails += expect(
        folder, 'spec-23-0',
        """run a command
  "/bin/echo"
  "one"
""",
        b'one\n',
        b'',
        0,
    )
    fails += expect_compiler_reject(
        folder, 'spec-24-0',
        """environment
  MARK
""",
        b'line 7: the compiler cannot lower environment. No binary is written.\n',
    )
    (folder / "note.txt").write_bytes(b"alpha\nkeep this\n")
    fails += expect(
        folder, 'spec-26-0',
        """read a file
  "note.txt"
count
  "count of keep lines"
""",
        b'1\n',
        b'',
        0,
    )
    fails += expect(
        folder, 'spec-28-0',
        """fail with a short message
  "no"
""",
        b'',
        b'no\n',
        1,
    )
    fails += expect(
        folder, 'spec-30-0',
        """do several at once
  "1"
  repeat
    "a"
    "b"
    compare
      "1"
      "1"
      equal
""",
        b'yes\nyes\n',
        b'',
        0,
    )
    fails += expect(
        folder, 'spec-31-0',
        """do several in order and stop at the first failure
  run a command
    "/bin/false"
  hand back a result
    "skipped"
hand back a result
  "after"
""",
        b'after\n',
        b'run a command finished with status 1 /bin/false\n',
        1,
    )
    (folder / "rows.csv").write_bytes(b"name,n\nada,1\n")
    fails += expect(
        folder, 'spec-34-0',
        """read a table
  "rows.csv"
""",
        b'ada,1\n',
        b'',
        0,
    )
    (folder / "rows.csv").write_bytes(b"name,n\nada,1\n")
    fails += expect(
        folder, 'spec-35-0',
        """write a table
  "rows.csv"
  "ada"
  "2"
read a file
  "rows.csv"
""",
        b'name,n\nada,1\nada,2\n',
        b'',
        0,
    )
    fails += expect(
        folder, 'spec-37-0',
        """read a written time
  "2020-01-31"
format a time
  "%Y-%m-%d"
""",
        b'2020-01-31\n',
        b'',
        0,
    )
    fails += expect(
        folder, 'spec-38-0',
        """listen for HTTP
  "0"
  GET
  "/health"
  hand back a result
    "ok"
""",
        b'',
        b'listen for HTTP could not listen on 0\n',
        1,
    )
    before_sleep = running_sleep30()
    fails += expect(
        folder, 'spec-40-0',
        """start a command and leave it running
  "/bin/sleep"
  "30"
stop a running command
hand back a result
  "stopped"
""",
        b'stopped\n',
        b'',
        0,
    )
    for pid in running_sleep30() - before_sleep:
        try:
            os.kill(pid, 9)
        except OSError:
            pass
    fails += expect(
        folder, 'spec-46-0',
        """random number
  "2"
compare
  last
  "2"
  less than
""",
        b'yes\n',
        b'',
        0,
    )
    fails += expect(
        folder, 'spec-47-0',
        """math
  "2"
  "3"
  add
""",
        b'5\n',
        b'',
        0,
    )
    fails += expect(
        folder, 'spec-50-0',
        """random token
  "4"
  "a"
""",
        b'aaaa\n',
        b'',
        0,
    )
    fails += expect(
        folder, 'spec-51-0',
        """name a value
  secret
  ""
send mail
  "smtp.example"
  "a@example"
  "b@example"
  "hello"
  secret
  ---
  "body"
""",
        b'',
        b'send mail could not read a password\n',
        1,
    )
    fails += expect(
        folder, 'spec-61-0',
        """split and join lines
  "b"
  "a"
sort lines
  a to z
""",
        b'a\nb\n',
        b'',
        0,
    )
    fails += expect(
        folder, 'spec-63-0',
        """run a command
  "/bin/echo"
  "a b"
take a field
  spaces
  "2"
""",
        b'b\n',
        b'',
        0,
    )
    fails += expect(
        folder, 'spec-64-0',
        """split and join lines
  "a"
  "b"
  "c"
keep lines
  first
  "2"
""",
        b'a\nb\n',
        b'',
        0,
    )
    fails += expect(
        folder, 'spec-66-0',
        """change a time
  read a written time
    "2020-01-31"
  add
  "1 day"
format a time
  "%Y-%m-%d"
""",
        b'2020-02-01\n',
        b'',
        0,
    )
    fails += expect_compiler_reject(
        folder, 'spec-69-0',
        """clock
  "sometime"
  hand back a result
    "tick"
""",
        b'line 9: "sometime" is not a schedule. The line is every day at 07:00, or every monday at 07:00, or every 5 minutes. Seconds may be written 07:00:05. The hour is 00 through 23. The minute and the second are 00 through 59. A span is 1 or more, then second, minute, or hour. Each midnight is every day at 00:00.\n',
    )
    return fails


def listings(folder):
        fails = 0
        fails += spec_example_runs(folder)
        return fails
