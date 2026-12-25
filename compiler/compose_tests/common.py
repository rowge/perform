import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "reader"))

from registry import PHRASE_STEPS  # noqa: E402

TOKENS = dict(PHRASE_STEPS)

def write_listing(folder, name, text):
    path = folder / f"{name}.perform"
    path.write_text(text)
    binary = folder / name
    if binary.exists():
        binary.unlink()
    return path


def compile_one(folder, listing):
    try:
        return subprocess.run(
            [sys.executable, str(ROOT / "compiler" / "compile.py"), str(listing)],
            cwd=folder,
            capture_output=True,
            timeout=120,
        )
    except subprocess.TimeoutExpired:
        return None


def run_one(binary, timeout=15, args=(), cwd=None):
    try:
        return subprocess.run(
            [str(binary), *args],
            cwd=binary.parent if cwd is None else cwd,
            capture_output=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return None


# Each entry is the stored-run name and the tool that was missing.
# runs() clears this. The summary prints the count on its own.
TOOL_SKIPS = []


def missing_tool(needs):
    """The first named tool that is not on PATH, or None."""
    if needs is None:
        return None
    if isinstance(needs, str):
        needs = (needs,)
    for tool in needs:
        if shutil.which(tool) is None:
            return tool
    return None


def note_skip(name, tool):
    TOOL_SKIPS.append((name, tool))
    print("SKIPPED (tool missing)", name, tool)


def seed_row_json(folder):
    (folder / "row.json").write_bytes(b'{"name":"ada"}\n')


def was_skipped(name):
    return any(item[0] == name for item in TOOL_SKIPS)


def expect(folder, name, listing, stdout, stderr, code, timeout=15, args=(), needs=None, spec=None):
    # spec names the LANGUAGE.md example, as in "14.0". example_sync
    # reads it from this call. One run must not change the notes the
    # next run reads.
    del spec
    tool = missing_tool(needs)
    if tool is not None:
        note_skip(name, tool)
        return 0
    notes = folder / "notes.txt"
    if notes.is_file():
        notes.write_text(NOTES)
    path = write_listing(folder, name, listing)
    built = compile_one(folder, path)
    if built is None:
        print("FAIL compile timeout", name)
        return 1
    if built.returncode != 0:
        print("FAIL compile", name)
        out = built.stdout.decode()[-400:]
        err = built.stderr.decode()[-400:]
        if out:
            print(out)
        if err:
            print(err)
        return 1
    ran = run_one(folder / name, timeout, args)
    if ran is None:
        print("FAIL run timeout", name)
        return 1
    ok = ran.returncode == code and ran.stdout == stdout and ran.stderr == stderr
    shown_out = ran.stdout if len(ran.stdout) <= 80 else ran.stdout[:80]
    shown_err = ran.stderr if len(ran.stderr) <= 80 else ran.stderr[:80]
    print(("ok " if ok else "FAIL "), name, ran.returncode, shown_out, shown_err)
    if not ok:
        print("  expected", code, stdout[:80], stderr[:80])
        return 1
    return 0


def expect_timing(folder, name, listing, kind, spec, timeout=10):
    """Run a listing whose screen is a whole number of seconds.

    kind "digits" accepts any whole number. kind "at_least" accepts a
    number that is at least 1. spec names the LANGUAGE.md example, as
    in "19.0". Standard error is empty and the process exits 0.
    """
    if kind not in ("digits", "at_least") or not isinstance(spec, str) or spec == "":
        print("FAIL", name, "timing spec", spec, kind)
        return 1
    path = write_listing(folder, name, listing)
    built = compile_one(folder, path)
    ran = None
    if built is not None and built.returncode == 0:
        ran = run_one(folder / name, timeout=timeout)
    digits = b""
    if ran is not None and ran.stdout.endswith(b"\n"):
        digits = ran.stdout[:-1]
    ok = (
        ran is not None
        and ran.returncode == 0
        and ran.stderr == b""
        and digits.isdigit()
        and (kind == "digits" or int(digits) >= 1)
    )
    print(
        ("ok " if ok else "FAIL "),
        name,
        None if ran is None else ran.returncode,
        None if ran is None else ran.stdout,
        None if ran is None else ran.stderr,
    )
    if not ok and built is not None and built.returncode != 0:
        out = built.stdout.decode()[-400:]
        err = built.stderr.decode()[-400:]
        if out:
            print(out)
        if err:
            print(err)
    return 0 if ok else 1


def expect_compiles(folder, name, listing, spec):
    """The compiler accepts this listing and writes a binary.

    spec names the LANGUAGE.md example, as in "listing.0".
    """
    if not isinstance(spec, str) or spec == "":
        print("FAIL", name, "missing spec")
        return 1
    path = write_listing(folder, name, listing)
    built = compile_one(folder, path)
    binary = folder / name
    ok = (
        built is not None
        and built.returncode == 0
        and built.stdout == b""
        and built.stderr == b""
        and binary.is_file()
    )
    print(
        ("ok " if ok else "FAIL "),
        name,
        None if built is None else built.returncode,
        None if built is None else built.stdout,
        None if built is None else built.stderr,
        binary.is_file(),
    )
    return 0 if ok else 1


def tie_example(spec, listing, stdout, stderr, code, compile_only=False, kind="exact"):
    """Name the LANGUAGE.md example a custom run checks.

    spec is the section and the example index, as in "68.0". The
    listing and the bytes are that example. A timing run and a
    file-content run use the same kind of tag. The caller checks the
    bytes, or the file those bytes name.
    """
    if (
        not isinstance(spec, str)
        or spec == ""
        or not isinstance(listing, str)
        or kind not in ("exact", "digits", "at_least", "compiles")
    ):
        raise RuntimeError("example tie needs a spec, a listing, and a kind")
    del compile_only
    return stdout, stderr, code


NOTES = """alpha
beta
keep this line
gamma
"""


def hello_pdf():
    """One page whose text is Hello. pdftotext reads that word."""
    stream = b"BT /F1 24 Tf 72 72 Td (Hello) Tj ET\n"
    parts = (
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 144] "
        b"/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"endstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    )
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for index, body in enumerate(parts, 1):
        offsets.append(len(out))
        out += f"{index} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(parts) + 1}\n".encode()
    out += b"0000000000 65535 f \n"
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(parts) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref}\n%%EOF\n"
    ).encode()
    return bytes(out)

LISTING_READ = """read a file
  "notes.txt"
hand back a result
  last
"""

LISTING_SEARCH = """read a file
  "notes.txt"
search text
  "keep this line"
hand back a result
  last
"""

def compile_rejected(work, listing, name):
    path = write_listing(work, name, listing)
    built = compile_one(work, path)
    return (
        built is not None
        and built.returncode != 0
        and not (work / name).exists()
    ), built


def expect_compiler_reject(folder, name, listing, stdout, spec=None):
    """One spec example the compiler rejects before it writes a binary.

    spec names the LANGUAGE.md example, as in "56.0". example_sync
    reads it from this call.
    """
    del spec
    path = write_listing(folder, name, listing)
    built = compile_one(folder, path)
    binary = folder / name
    ok = (
        built is not None
        and built.returncode == 1
        and built.stdout == stdout
        and built.stderr == b""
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


def running_sleep30():
    """Process ids whose command is exactly sleep 30."""
    try:
        listed = subprocess.run(
            ["ps", "-eo", "pid,args"],
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return set()
    found = set()
    for line in listed.stdout.splitlines():
        line = line.strip()
        pid, _, args = line.partition(" ")
        if pid.isdigit() and args.strip() == "sleep 30":
            found.add(int(pid))
    return found


