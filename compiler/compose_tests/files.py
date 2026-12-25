import os
import shutil
import subprocess
import tarfile
import tempfile
import time
from pathlib import Path

import compile as compiler  # noqa: E402

from .common import ROOT, compile_one, expect, missing_tool, note_skip, run_one, was_skipped, write_listing


def other_owner_writable_dir():
    """A writable folder owned by another user, or None."""
    for path in ("/tmp", "/var/tmp"):
        try:
            info = os.stat(path)
        except OSError:
            continue
        if not os.path.isdir(path):
            continue
        if info.st_uid == os.getuid():
            continue
        if os.access(path, os.W_OK | os.X_OK):
            return path
    return None


def prove_unzip_other_owner(folder):
    """Unzip into an existing folder owned by another user.

    GNU cp -a temp/. dest tries to set dest's own times. That fails
    with EPERM when dest is owned by someone else, even though the
    files themselves were copied. Unzip must still exit 0 and write
    the files, including a subdirectory and a hidden name.
    """
    tool = missing_tool("tar")
    if tool is not None:
        note_skip("unzip-other-owner", tool)
        return 0
    dest = other_owner_writable_dir()
    if dest is None:
        note_skip("unzip-other-owner", "other-owner directory")
        return 0
    token = f"perform-unzip-other-{os.getpid()}-{time.time_ns()}"
    src = folder / "unzip-other-src"
    archive = folder / f"{token}.tgz"
    file_name = f"{token}.txt"
    dir_name = f"{token}-dir"
    hidden_name = f".{token}"
    link_name = f"{token}-link"
    planted = [
        Path(dest) / file_name,
        Path(dest) / dir_name,
        Path(dest) / hidden_name,
        Path(dest) / link_name,
    ]
    try:
        src.mkdir()
        (src / file_name).write_bytes(b"one\n")
        (src / dir_name).mkdir()
        (src / dir_name / "nested.txt").write_bytes(b"two\n")
        (src / hidden_name).write_bytes(b"dot\n")
        os.symlink(file_name, src / link_name)
        packed = subprocess.run(
            ["tar", "-czf", str(archive), "-C", str(src), "."],
            capture_output=True,
        )
        if packed.returncode != 0:
            print("FAIL unzip-other-owner pack", packed.stderr)
            return 1
        path = write_listing(
            folder,
            "unzip-other-owner",
            f"""zip and unzip
  unzip
  "{dest}"
  "{archive}"
""",
        )
        built = compile_one(folder, path)
        if built is None or built.returncode != 0:
            print("FAIL unzip-other-owner compile")
            return 1
        ran = run_one(folder / "unzip-other-owner")
        if ran is None:
            print("FAIL unzip-other-owner timed out")
            return 1
        unpacked = Path(dest) / file_name
        nested = Path(dest) / dir_name / "nested.txt"
        hidden = Path(dest) / hidden_name
        link = Path(dest) / link_name
        got_file = unpacked.read_bytes() if unpacked.is_file() else None
        got_nested = nested.read_bytes() if nested.is_file() else None
        got_hidden = hidden.read_bytes() if hidden.is_file() else None
        link_ok = link.is_symlink() and os.readlink(link) == file_name
        ok = (
            ran.returncode == 0
            and ran.stdout == b""
            and ran.stderr == b""
            and got_file == b"one\n"
            and got_nested == b"two\n"
            and got_hidden == b"dot\n"
            and link_ok
        )
        print(
            ("ok " if ok else "FAIL "),
            "unzip-other-owner",
            ran.returncode,
            ran.stdout,
            ran.stderr,
            got_file,
            got_nested,
            got_hidden,
            link_ok,
        )
        return 0 if ok else 1
    finally:
        for item in planted:
            if item.is_symlink() or item.is_file():
                item.unlink()
            elif item.is_dir():
                shutil.rmtree(item)


def prove_unzip_plain_file(folder):
    """Unzip onto an existing plain file must fail and leave the file.

    mkdir returns EEXIST for a plain file as well as a folder. The
    destination has to be a folder before any entry is copied, including
    when the archive is empty.
    """
    tool = missing_tool("tar")
    if tool is not None:
        note_skip("unzip-plain-file", tool)
        note_skip("unzip-plain-file-empty", tool)
        return 0
    fails = 0
    packed_src = folder / "unzip-plain-src"
    packed_src.mkdir()
    (packed_src / "one.txt").write_bytes(b"one\n")
    (packed_src / "two.txt").write_bytes(b"two\n")
    archive = folder / "unzip-plain.tgz"
    packed = subprocess.run(
        ["tar", "-czf", str(archive), "-C", str(packed_src), "."],
        capture_output=True,
    )
    empty_src = folder / "unzip-plain-empty-src"
    empty_src.mkdir()
    empty_archive = folder / "unzip-plain-empty.tgz"
    empty_packed = subprocess.run(
        ["tar", "-czf", str(empty_archive), "-C", str(empty_src), "."],
        capture_output=True,
    )
    if packed.returncode != 0 or empty_packed.returncode != 0:
        print("FAIL unzip-plain-file pack")
        return 1
    cases = (
        ("unzip-plain-file", "plain-target.txt", archive),
        ("unzip-plain-file-empty", "plain-empty-target.txt", empty_archive),
    )
    for name, target_name, pack_path in cases:
        target = folder / target_name
        target.write_bytes(b"KEEP ME\n")
        fails += expect(
            folder,
            name,
            f"""zip and unzip
  unzip
  "{target_name}"
  "{pack_path.name}"
""",
            b"",
            b"zip and unzip could not unpack the archive\n",
            1,
            needs="tar",
        )
        if was_skipped(name):
            note_skip(name + " bytes", "tar")
            continue
        got = target.read_bytes() if target.is_file() else None
        if got != b"KEEP ME\n":
            print("FAIL", name, "bytes", got)
            fails += 1
        else:
            print("ok ", name, "bytes")
    return fails


def listing(folder):
        fails = 0
        listed = folder / "listed"
        listed.mkdir()
        (listed / "b").write_bytes(b"")
        (listed / "a").write_bytes(b"")
        # The list example. The step is last, so it writes the names.
        fails += expect(
            folder, "list-example",
            """list a directory
  "listed"
""",
            b"a\nb\n",
            b"",
            0,
        )
        (listed / ".dot").write_bytes(b"")
        # Created in an order that is not byte order and not its reverse.
        # 10 comes before 9. .dot comes before .z.
        for name in ("B", "_x", ".z", "10", "9", "é"):
            (listed / name).write_bytes(b"")
        fails += expect(
            folder, "list-two",
            """list a directory
  "listed"
hand back a result
  last
""",
            b".dot\n.z\n10\n9\nB\n_x\na\nb\n\xc3\xa9\n",
            b"",
            0,
        )
        # The names from the list are the members. Each pass hands its name back.
        fails += expect(
            folder, "list-repeat",
            """list a directory
  "listed"
repeat
  last
  hand back a result
    last
""",
            b".dot\n.z\n10\n9\nB\n_x\na\nb\n\xc3\xa9\n",
            b"",
            0,
        )
        fails += expect(
            folder, "list-missing",
            """list a directory
  "missing-dir"
""",
            b"",
            b"list a directory could not read missing-dir\n",
            1,
        )
        # A stored one-line path keeps a trailing line break in the file.
        # The path steps must use the line, not a name that ends in '\n'.
        (folder / "nl-data").mkdir()
        (folder / "nl-data" / "note").write_bytes(b"note\n")
        (folder / "nl-dir.txt").write_bytes(b"nl-data\n")
        (folder / "nl-src.txt").write_bytes(b"copied\n")
        (folder / "nl-dest.txt").write_bytes(b"nl-copied.txt\n")
        fails += expect(
            folder, "list-stored-newline",
            """read a file
  "nl-dir.txt"
name a value
  dest
list a directory
  dest
""",
            b"note\n",
            b"",
            0,
        )
        fails += expect(
            folder, "copy-stored-newline",
            """read a file
  "nl-dest.txt"
name a value
  target
move, copy, or delete
  copy
  "nl-src.txt"
  target
""",
            b"",
            b"",
            0,
        )
        if (folder / "nl-copied.txt").read_bytes() != b"copied\n":
            print("FAIL copy-stored-newline file")
            fails += 1
        else:
            print("ok  copy-stored-newline file")
        newline_names = [name for name in os.listdir(folder) if name.endswith("\n")]
        if newline_names:
            print("FAIL stored-path newline names", newline_names)
            fails += 1
        else:
            print("ok  stored-path newline names")
        return fails


def hash_config(folder):
        fails = 0
        (folder / "note.txt").write_bytes(b"alpha\nkeep this\n")
        # The hash example. The step is last and writes the digest.
        fails += expect(
            folder, "hash-example",
            """hash
  "note.txt"
""",
            b"cbecc2a0d5c676198b78710da423f3b85c8418e02ed4dd927c70b7a42e53e91b\n",
            b"",
            0,
        )
        fails += expect(
            folder, "hash-note",
            """hash
  "note.txt"
hand back a result
  last
""",
            b"cbecc2a0d5c676198b78710da423f3b85c8418e02ed4dd927c70b7a42e53e91b\n",
            b"",
            0,
        )
        fails += expect(
            folder, "hash-missing",
            """hash
  "nope.txt"
""",
            b"",
            b"hash could not read nope.txt\n",
            1,
        )
        # The config example. The file holds color: blue.
        (folder / "app.yaml").write_bytes(b"color: blue\n")
        fails += expect(
            folder, "config-example",
            """read a config file
  "app.yaml"
  "color"
""",
            b"blue\n",
            b"",
            0,
        )
        # The value is handed back. The config step itself writes nothing.
        fails += expect(
            folder, "config-value",
            """read a config file
  "app.yaml"
  "color"
hand back a result
  last
""",
            b"blue\n",
            b"",
            0,
        )
        fails += expect(
            folder, "config-missing",
            """read a config file
  "missing.yaml"
  "color"
""",
            b"",
            b"read a config file could not read missing.yaml\n",
            1,
        )
        return fails


def find_copy_archive(folder):
        fails = 0
        # Find files by name. found holds five files. The pattern
        # keeps auth.txt. Each other file fails one age, size, or
        # permission test, and only that one.
        # aged.txt is two days old, holds a letter, and is mode 644.
        # empty.txt is new, empty, and mode 644.
        # quiet.txt is new, holds a letter, and is mode 600.
        # auth.txt and other.txt are new, hold a letter, and are mode 644.
        found = folder / "found"
        found.mkdir()
        auth = found / "auth.txt"
        other = found / "other.txt"
        aged_file = found / "aged.txt"
        empty = found / "empty.txt"
        quiet = found / "quiet.txt"
        auth.write_bytes(b"a\n")
        other.write_bytes(b"b\n")
        aged_file.write_bytes(b"a\n")
        empty.write_bytes(b"")
        quiet.write_bytes(b"a\n")
        for path in (auth, other, aged_file, empty, quiet):
            path.chmod(0o644)
        quiet.chmod(0o600)
        aged_at = time.time() - 2 * 24 * 60 * 60
        os.utime(aged_file, (aged_at, aged_at))
        fails += expect(
            folder, "find-name-example",
            """find files by name
  "found"
  "*auth*"
""",
            b"found/auth.txt\n",
            b"",
            0,
        )
        # The find is not last. The screen is the kept paths.
        fails += expect(
            folder, "find-name-kept",
            """find files by name
  "found"
  "*auth*"
hand back a result
  last
""",
            b"found/auth.txt\n",
            b"",
            0,
        )
        # The paths from the find are the members. Each pass hands its path back.
        fails += expect(
            folder, "find-repeat",
            """find files by name
  "found"
  "*.txt"
repeat
  last
  hand back a result
    last
""",
            b"found/aged.txt\nfound/auth.txt\nfound/empty.txt\n"
            b"found/other.txt\nfound/quiet.txt\n",
            b"",
            0,
        )
        fails += expect(
            folder, "find-name-missing",
            """find files by name
  "missing-found"
  "*auth*"
""",
            b"",
            b"find files by name could not read missing-found\n",
            1,
        )
        # Copy the spec file, then read the copy. note.txt is already
        # alpha, a line break, keep this, and a line break.
        fails += expect(
            folder, "copy-example",
            """move, copy, or delete
  copy
  "note.txt"
  "copied.txt"
read a file
  "copied.txt"
""",
            b"alpha\nkeep this\n",
            b"",
            0,
        )
        copied = folder / "copied.txt"
        note = folder / "note.txt"
        if (
            not copied.is_file()
            or copied.read_bytes() != b"alpha\nkeep this\n"
            or not note.is_file()
            or note.read_bytes() != b"alpha\nkeep this\n"
        ):
            print(
                "FAIL copy-example file",
                copied.read_bytes() if copied.is_file() else None,
                note.read_bytes() if note.is_file() else None,
            )
            fails += 1
        else:
            print("ok  copy-example file")
        # The copy is not last. The screen is only the later hand back.
        fails += expect(
            folder, "copy-quiet",
            """move, copy, or delete
  copy
  "note.txt"
  "copied-quiet.txt"
hand back a result
  "kept"
""",
            b"kept\n",
            b"",
            0,
        )
        quiet = folder / "copied-quiet.txt"
        if not quiet.is_file() or quiet.read_bytes() != b"alpha\nkeep this\n":
            got = quiet.read_bytes() if quiet.is_file() else None
            print("FAIL copy-quiet file", got)
            fails += 1
        else:
            print("ok  copy-quiet file")
        fails += expect(
            folder, "copy-missing",
            """move, copy, or delete
  copy
  "missing-note.txt"
  "missing-copy.txt"
""",
            b"",
            b"move, copy, or delete could not copy missing-note.txt\n",
            1,
        )
        # Zip the spec folder. The archive is checked after the run.
        pack = folder / "pack"
        pack.mkdir()
        (pack / "one.txt").write_bytes(b"one\n")
        (folder / "packed").mkdir()
        (folder / "opened").mkdir()
        fails += expect(
            folder, "zip-example",
            """zip and unzip
  zip
  "pack"
  "pack.tgz"
zip and unzip
  unzip
  "opened"
  "pack.tgz"
read a file
  "opened/one.txt"
""",
            b"one\n",
            b"",
            0,
            needs="tar",
        )
        archive = folder / "pack.tgz"
        packed_bytes = None
        if archive.is_file():
            try:
                with tarfile.open(archive, "r:gz") as tar:
                    for member in tar.getmembers():
                        name = member.name
                        while name.startswith("./"):
                            name = name[2:]
                        if name == "one.txt" and member.isfile():
                            extracted = tar.extractfile(member)
                            packed_bytes = extracted.read() if extracted else None
                            break
            except tarfile.TarError:
                packed_bytes = None
        if was_skipped("zip-example"):
            note_skip("zip-example archive", "tar")
            note_skip("zip-example file", "tar")
        else:
            if packed_bytes != b"one\n":
                print("FAIL zip-example archive", packed_bytes)
                fails += 1
            else:
                print("ok  zip-example archive")
            opened_file = folder / "opened" / "one.txt"
            if not opened_file.is_file() or opened_file.read_bytes() != b"one\n":
                got = opened_file.read_bytes() if opened_file.is_file() else None
                print("FAIL zip-example file", got)
                fails += 1
            else:
                print("ok  zip-example file")
        # Unzip into a folder that is already there, then read the file.
        fails += expect(
            folder, "zip-unpack",
            """zip and unzip
  unzip
  "packed"
  "pack.tgz"
read a file
  "packed/one.txt"
""",
            b"one\n",
            b"",
            0,
            needs="tar",
        )
        if was_skipped("zip-unpack"):
            note_skip("zip-unpack file", "tar")
        else:
            unpacked = folder / "packed" / "one.txt"
            if not unpacked.is_file() or unpacked.read_bytes() != b"one\n":
                got = unpacked.read_bytes() if unpacked.is_file() else None
                print("FAIL zip-unpack file", got)
                fails += 1
            else:
                print("ok  zip-unpack file")
        fails += prove_unzip_other_owner(folder)
        fails += prove_unzip_plain_file(folder)
        fails += expect(
            folder, "zip-missing",
            """zip and unzip
  zip
  "missing-pack"
  "missing-pack.tgz"
""",
            b"",
            b"zip and unzip could not pack the folder\n",
            1,
            needs="tar",
        )
        # Age leaves out aged.txt only. Size leaves out empty.txt only.
        # Permission leaves out quiet.txt only. A filter that checked
        # the wrong property would keep a different set.
        fails += expect(
            folder, "age-example",
            """find files by age
  "found"
  newer than
  "1 day"
""",
            b"found/auth.txt\nfound/empty.txt\nfound/other.txt\n"
            b"found/quiet.txt\n",
            b"",
            0,
        )
        fails += expect(
            folder, "age-kept",
            """find files by age
  "found"
  newer than
  "1 day"
hand back a result
  last
""",
            b"found/auth.txt\nfound/empty.txt\nfound/other.txt\n"
            b"found/quiet.txt\n",
            b"",
            0,
        )
        fails += expect(
            folder, "age-missing",
            """find files by age
  "missing-found"
  newer than
  "1 day"
""",
            b"",
            b"find files by age could not read missing-found\n",
            1,
        )
        fails += expect(
            folder, "size-example",
            """find files by size
  "found"
  larger than
  "0 bytes"
""",
            b"found/aged.txt\nfound/auth.txt\nfound/other.txt\n"
            b"found/quiet.txt\n",
            b"",
            0,
        )
        fails += expect(
            folder, "size-kept",
            """find files by size
  "found"
  larger than
  "0 bytes"
hand back a result
  last
""",
            b"found/aged.txt\nfound/auth.txt\nfound/other.txt\n"
            b"found/quiet.txt\n",
            b"",
            0,
        )
        fails += expect(
            folder, "size-missing",
            """find files by size
  "missing-found"
  larger than
  "0 bytes"
""",
            b"",
            b"find files by size could not read missing-found\n",
            1,
        )
        fails += expect(
            folder, "perm-example",
            """find files by permission
  "found"
  others can read
""",
            b"found/aged.txt\nfound/auth.txt\nfound/empty.txt\n"
            b"found/other.txt\n",
            b"",
            0,
        )
        fails += expect(
            folder, "perm-kept",
            """find files by permission
  "found"
  others can read
hand back a result
  last
""",
            b"found/aged.txt\nfound/auth.txt\nfound/empty.txt\n"
            b"found/other.txt\n",
            b"",
            0,
        )
        fails += expect(
            folder, "perm-missing",
            """find files by permission
  "missing-found"
  others can read
""",
            b"",
            b"find files by permission could not read missing-found\n",
            1,
        )
        return fails


def multi(folder):
        fails = 0
        (folder / "f").write_bytes(b"literal\n")
        (folder / "a").write_bytes(b"wrong\n")
        (folder / "b").write_bytes(b"wrong\n")
        fails += expect(
            folder, "read-many-lines",
            """name a value
  f
  "a"
name a value
  f
  "b"
read a file
  f
""",
            b"literal\n",
            b"",
            0,
        )
        fails += expect(
            folder, "time-many-lines",
            """name a value
  zone
  "UTC"
name a value
  zone
  "Europe/Paris"
current time
  zone
""",
            b"",
            b"current time could not read the zone zone\n",
            1,
        )
        (folder / "sub").mkdir(exist_ok=True)
        (folder / "other").mkdir(exist_ok=True)
        fails += expect(
            folder, "workdir-many-lines",
            """name a value
  dir
  "sub"
name a value
  dir
  "other"
working directory
  dir
""",
            b"",
            b"working directory could not change to dir\n",
            1,
        )
        (folder / "d").mkdir(exist_ok=True)
        fails += expect(
            folder, "write-many-lines",
            """name a value
  p
  "d/a.txt"
name a value
  p
  "d/b.txt"
write a file
  p
  "x"
read a file
  p
""",
            b"x\n",
            b"",
            0,
        )
        fails += expect(
            folder, "append-many-lines",
            """name a value
  q
  "d/a.txt"
name a value
  q
  "d/b.txt"
append
  q
  "y"
read a file
  q
""",
            b"y\n",
            b"",
            0,
        )
        fails += expect(
            folder, "find-folder-many-lines",
            """name a value
  look
  "sub"
name a value
  look
  "other"
find files by name
  look
  "*"
""",
            b"",
            b"find files by name could not read look\n",
            1,
        )
        (folder / "pat").write_bytes(b"here\n")
        (folder / "alpha").write_bytes(b"no\n")
        fails += expect(
            folder, "find-name-many-lines",
            """name a value
  pat
  "*a*"
name a value
  pat
  "*b*"
find files by name
  pat
""",
            b"pat\n",
            b"",
            0,
        )
        return fails


def workdir(folder):
        fails = 0
        (folder / "sub").mkdir(exist_ok=True)
        (folder / "sub" / "in-sub.txt").write_bytes(b"sub\n")
        fails += expect(
            folder, "workdir-start",
            """working directory
  "sub"
working directory
  "."
read a file
  "in-sub.txt"
""",
            b"sub\n",
            b"",
            0,
        )
        return fails


def protection(folder):
        fails = 0
        # CP-3 spec rulings. Each listing is one of those cases.
        (folder / "note.txt").write_bytes(b"alpha\nkeep this\n")
        (folder / "copied.txt").write_bytes(b"old\n")
        fails += expect(
            folder, "copy-onto-existing",
            """do several in order and stop at the first failure
  move, copy, or delete
    copy
    "note.txt"
    "copied.txt"
read a file
  "copied.txt"
""",
            b"old\n",
            b"move, copy, or delete could not replace copied.txt\n",
            1,
        )
        if (folder / "copied.txt").read_bytes() != b"old\n":
            print("FAIL copy-onto-existing file")
            fails += 1
        else:
            print("ok  copy-onto-existing file")
        (folder / "ro.txt").write_bytes(b"keep this\n")
        (folder / "ro.txt").chmod(0o444)
        fails += expect(
            folder, "replace-read-only",
            """read a file
  "ro.txt"
replace text
  "keep"
  ---
  "KEEP"
""",
            b"",
            b"replace text could not write the file ro.txt\n",
            1,
        )
        if (folder / "ro.txt").read_bytes() != b"keep this\n":
            print("FAIL replace-read-only file")
            fails += 1
        else:
            print("ok  replace-read-only file")
        (folder / "ro.txt").chmod(0o644)
        fails += prove_move_noreplace(folder)
        return fails


def _compile_plain(folder, listing, binary):
    triple = compiler.linux_triple()
    if triple is None:
        return False
    status, steps = compiler.tree_lines(str(listing))
    if status != 0 or steps is None:
        return False
    ir_path = folder / (binary.name + ".ll")
    ir_obj = folder / (binary.name + ".o")
    c_obj = folder / "companion-move.o"
    ir_path.write_text(
        compiler.program_ir(triple, listing.read_bytes(), steps)
    )
    clang = subprocess.run(
        ["clang", "-c", str(ir_path), "-o", str(ir_obj)],
        capture_output=True,
    )
    gcc_c = subprocess.run(
        ["gcc", "-c", str(ROOT / "compiler" / "companion.c"), "-o", str(c_obj)],
        capture_output=True,
    )
    gcc_l = subprocess.run(
        ["gcc", str(ir_obj), str(c_obj), "-o", str(binary)],
        capture_output=True,
    )
    return clang.returncode == 0 and gcc_c.returncode == 0 and gcc_l.returncode == 0


def prove_move_noreplace(folder):
    """A destination that appears just before rename must not be replaced."""
    fails = 0
    listing = folder / "move-race.perform"
    listing.write_text(
        """move, copy, or delete
  move
  "move_src"
  "move_dest"
"""
    )
    with tempfile.TemporaryDirectory(prefix="perform-move-") as raw:
        work = Path(raw)
        plain = work / "moving_plain"
        wrapped = work / "moving_wrap"
        wrap_c = work / "on_move.c"
        wrap_o = work / "on_move.o"
        if not _compile_plain(work, listing, plain):
            print("FAIL compile move-noreplace")
            return 1
        wrap_c.write_text(
            "#define _GNU_SOURCE\n"
            "#include <fcntl.h>\n"
            "#include <unistd.h>\n"
            "#include <stdio.h>\n"
            "#include <string.h>\n"
            "static void plant(const char *b){\n"
            "    if (!strcmp(b,\"move_dest\")){\n"
            "        int fd=open(b,O_WRONLY|O_CREAT|O_EXCL,0600);\n"
            "        if(fd<0) return;\n"
            "        write(fd,\"other writer\\n\",13);\n"
            "        close(fd);\n"
            "    }\n"
            "}\n"
            "int __real_renameat2(int, const char *, int, const char *, unsigned);\n"
            "int __wrap_renameat2(int a, const char *b, int c, const char *d, unsigned e){\n"
            "    plant(d); return __real_renameat2(a,b,c,d,e);\n"
            "}\n"
        )
        built = subprocess.run(
            ["gcc", "-c", str(wrap_c), "-o", str(wrap_o)],
            capture_output=True,
        )
        ir_obj = work / "moving_plain.o"
        c_obj = work / "companion-move.o"
        linked = subprocess.run(
            [
                "gcc", str(ir_obj), str(c_obj), str(wrap_o),
                "-Wl,--wrap=renameat2", "-o", str(wrapped),
            ],
            capture_output=True,
        )
        if built.returncode != 0 or linked.returncode != 0:
            print("FAIL compile move-noreplace wrap")
            return 1
        (work / "move_src").write_bytes(b"from\n")
        ran = subprocess.run([str(plain)], cwd=work, capture_output=True)
        if (
            ran.returncode != 0
            or (work / "move_src").exists()
            or (work / "move_dest").read_bytes() != b"from\n"
        ):
            print("FAIL move-absent", ran.returncode, ran.stderr)
            fails += 1
        else:
            print("ok  move-absent")
        (work / "move_src").write_bytes(b"from\n")
        (work / "move_dest").write_bytes(b"already\n")
        ran = subprocess.run([str(plain)], cwd=work, capture_output=True)
        if (
            ran.returncode != 1
            or ran.stderr != b"move, copy, or delete could not replace move_dest\n"
            or (work / "move_src").read_bytes() != b"from\n"
            or (work / "move_dest").read_bytes() != b"already\n"
        ):
            print("FAIL move-present", ran.returncode, ran.stderr)
            fails += 1
        else:
            print("ok  move-present")
        (work / "move_src").write_bytes(b"from\n")
        if (work / "move_dest").exists():
            (work / "move_dest").unlink()
        ran = subprocess.run([str(wrapped)], cwd=work, capture_output=True)
        if (
            ran.returncode != 1
            or ran.stderr != b"move, copy, or delete could not replace move_dest\n"
            or not (work / "move_src").exists()
            or (work / "move_src").read_bytes() != b"from\n"
            or (work / "move_dest").read_bytes() != b"other writer\n"
        ):
            print("FAIL move-race", ran.returncode, ran.stdout, ran.stderr)
            fails += 1
        else:
            print("ok  move-race")
    return fails


def unpack(folder):
        fails = 0
        packed = folder / "pack-src"
        packed.mkdir()
        (packed / "one.txt").write_bytes(b"one\n")
        subprocess.run(
            ["tar", "-czf", "pack.tgz", "-C", "pack-src", "."],
            cwd=folder,
            check=True,
        )
        fails += expect(
            folder, "unzip-missing-folder",
            """zip and unzip
  unzip
  "absent"
  "pack.tgz"
""",
            b"",
            b"",
            0,
            needs="tar",
        )
        if (folder / "absent" / "one.txt").read_bytes() != b"one\n":
            print("FAIL unzip-missing-folder file")
            fails += 1
        else:
            print("ok  unzip-missing-folder file")
        return fails
