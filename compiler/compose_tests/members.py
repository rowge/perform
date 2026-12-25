import shutil
import subprocess
from pathlib import Path

import compile as compiler  # noqa: E402

from .common import NOTES, ROOT, expect, note_skip


def lines(folder):
        fails = 0
        fails += expect(
            folder, "repeat-lines",
            """read a file
  "notes.txt"
repeat
  last
  hand back a result
    last
""",
            b"alpha\nbeta\nkeep this line\ngamma\n", b"", 0,
        )
        fails += expect(
            folder, "repeat-the-line",
            """read a file
  "notes.txt"
repeat
  last
  hand back a result
    last
""",
            NOTES.encode(), b"", 0,
        )
        fails += expect(
            folder, "repeat-line-at-once",
            """read a file
  "notes.txt"
do several at once
  "1"
  repeat
    last
    hand back a result
      last
""",
            NOTES.encode(), b"", 0,
        )
        fails += expect(
            folder, "repeat-line-after",
            """read a file
  "notes.txt"
repeat
  last
  repeat
    "x"
    "y"
    hand back a result
      "inner"
  hand back a result
    last
""",
            (
                "inner\ninner\nalpha\n"
                "inner\ninner\nbeta\n"
                "inner\ninner\nkeep this line\n"
                "inner\ninner\ngamma\n"
            ).encode(),
            b"",
            0,
        )
        # D321. Both tries of a retry pass the member. The second try
        # is the one that used to see the first try's output.
        fails += expect(
            folder, "retry-command-line",
            """run a command
  "/bin/printf"
  "%s\\\\n"
  "alpha"
  "beta"
repeat
  last
  retry a step
    run a command
      "/bin/sh"
      "-c"
      "printf '%s\\\\n' \\"$1\\" >> retry-line-seen.txt; exit 1"
      "_"
      last
""",
            b"",
            b"run a command finished with status 1 /bin/sh\n"
            b"run a command finished with status 1 /bin/sh\n",
            1,
        )
        seen = folder / "retry-line-seen.txt"
        if not seen.is_file() or seen.read_bytes() != b"alpha\nalpha\nbeta\nbeta\n":
            print(
                "FAIL retry-command-line seen",
                seen.read_bytes() if seen.is_file() else None,
            )
            fails += 1
        else:
            print("ok  retry-command-line seen")
        # D321. A retried download names the member on the last try.
        fails += expect(
            folder, "retry-download-line",
            """run a command
  "/bin/printf"
  "%s\\\\n"
  "http://127.0.0.1:9/a"
  "http://127.0.0.1:9/b"
repeat
  last
  retry a step
    download to a file
      last
      "out.txt"
      "1"
""",
            b"",
            b"download to a file could not reach http://127.0.0.1:9/a\n"
            b"download to a file could not reach http://127.0.0.1:9/b\n",
            1,
        )
        if (folder / "out.txt").exists():
            print("FAIL retry-download-line left a file")
            fails += 1
        else:
            print("ok  retry-download-line file")
        # D321. A nested step inside compare does not drop the member.
        fails += expect(
            folder, "line-after-compare",
            """run a command
  "/bin/printf"
  "%s\\\\n"
  "alpha"
  "beta"
repeat
  last
  choose
    compare
      current time
      "never"
      equal
    ---
    hand back a result
      last
    ---
    hand back a result
      last
""",
            b"alpha\nbeta\n",
            b"",
            0,
        )
        fails += expect(
            folder, "line-control",
            """run a command
  "/bin/printf"
  "%s\\\\n"
  "alpha"
  "beta"
repeat
  last
  choose
    compare
      "now"
      "never"
      equal
    ---
    hand back a result
      last
    ---
    hand back a result
      last
""",
            b"alpha\nbeta\n",
            b"",
            0,
        )
        fails += expect(
            folder, "repeat-line-inner",
            """read a file
  "notes.txt"
repeat
  last
  repeat
    "x"
    "y"
    hand back a result
      "the line"
""",
            b"the line\n" * 8,
            b"",
            0,
        )
        fails += expect(
            folder, "repeat-line-inner-once",
            """read a file
  "notes.txt"
repeat
  last
  do several at once
    "1"
    repeat
      "x"
      "y"
      hand back a result
        "the line"
""",
            b"the line\n" * 8,
            b"",
            0,
        )
        fails += expect(
            folder, "repeat-line-other",
            """read a file
  "notes.txt"
repeat
  "a"
  "b"
  hand back a result
    "the line"
""",
            b"the line\nthe line\n", b"", 0,
        )
        fails += prove_repeat_list_sort_leaks(folder)
        return fails


def _lsan_missing():
    if shutil.which("gcc") is None:
        return "gcc"
    probe = Path("/tmp/perform-lsan-probe.c")
    exe = Path("/tmp/perform-lsan-probe")
    probe.write_text("int main(void) { return 0; }\n")
    built = subprocess.run(
        ["gcc", "-fsanitize=leak", str(probe), "-o", str(exe)],
        capture_output=True,
    )
    if built.returncode != 0:
        return "lsan"
    ran = subprocess.run([str(exe)], capture_output=True)
    if ran.returncode != 0:
        return "lsan"
    return None


def prove_repeat_list_sort_leaks(folder):
    """Repeat, list, and sort must not leak the collected lines."""
    tool = _lsan_missing()
    if tool is not None:
        note_skip("repeat-list-sort-leaks", tool)
        return 0
    work = folder / "lsan-repeat"
    work.mkdir()
    (work / "data").mkdir()
    (work / "data" / "note").write_bytes(b"note\n")
    (work / "data" / "other").write_bytes(b"other\n")
    listing = work / "leak.perform"
    listing.write_text(
        """repeat
  "the video files"
  list a directory
    "data"
  sort lines
    a to z
"""
    )
    triple = compiler.linux_triple()
    if triple is None:
        print("FAIL leak triple")
        return 1
    status, steps = compiler.tree_lines(str(listing))
    if status != 0 or steps is None:
        print("FAIL leak tree")
        return 1
    ir_path = work / "leak.ll"
    ir_obj = work / "leak.o"
    c_obj = work / "companion_lsan.o"
    binary = work / "leak_lsan"
    ir_path.write_text(compiler.program_ir(triple, listing.read_bytes(), steps))
    clang = subprocess.run(
        ["clang", "-c", str(ir_path), "-o", str(ir_obj)],
        capture_output=True,
    )
    gcc_c = subprocess.run(
        [
            "gcc", "-fsanitize=leak", "-g", "-O0",
            "-c", str(ROOT / "compiler" / "companion.c"),
            "-o", str(c_obj),
        ],
        capture_output=True,
    )
    gcc_l = subprocess.run(
        [
            "gcc", "-fsanitize=leak",
            str(ir_obj), str(c_obj), "-o", str(binary),
        ],
        capture_output=True,
    )
    if clang.returncode != 0 or gcc_c.returncode != 0 or gcc_l.returncode != 0:
        print("FAIL compile repeat-list-sort-leaks")
        return 1
    ran = subprocess.run(
        [str(binary), *[str(i) for i in range(1, 101)]],
        cwd=work,
        capture_output=True,
    )
    err = ran.stderr.decode()
    if ran.returncode != 0 or "LeakSanitizer" in err or "SUMMARY:" in err:
        print("FAIL repeat-list-sort-leaks", ran.returncode, err[-400:])
        return 1
    print("ok  repeat-list-sort-leaks")
    return 0
