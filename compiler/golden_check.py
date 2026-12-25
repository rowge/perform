#!/usr/bin/env python3
"""Compare this compiler with output saved from commit 2eccd27.

The saved files live in compiler/golden/data/. That folder is the
output from that commit. D351 says it is not edited. A result a later
decision changes is recorded under compiler/golden/intended/, with a
why note that names the decision. An intended record supersedes the
saved result. Count historical matches separately. A run of
--refresh builds the saved files from that commit. A run of --check,
which compose_check.py --golden calls, compiles the same pages with
this compiler and compares the bytes. Pages that delete, move, rename,
send mail, listen, raise privileges, watch, or run a clock are
compiled and not run. A page whose bytes change every run is compiled
and not run. A program that exits 0 with empty output, where the saved
output was not empty, is a regression unless that result is recorded
under intended.

Refresh, from a container that can see the old tree read-only at /old
and a writable directory at /out:

  python3 compiler/golden_check.py --refresh --old /old --files /src --out /out

Check, from the clang container with this repo at /src:

  python3 compiler/compose_check.py --golden
"""

import os
import shutil
import signal
import stat
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
_READER = ROOT / "reader"
if str(_READER) not in sys.path:
    sys.path.insert(0, str(_READER))
from check import ClassificationError, classify_checked_tree, classify_source_text  # noqa: E402
from read import ReadError  # noqa: E402
from registry import BY_ID, DANGEROUS_IDS, UNSTABLE_IDS  # noqa: E402
GOLDEN = HERE / "golden"
SAMPLE = 150
RUN_TIMEOUT = 20
COMPILE_TIMEOUT = 120

# Derived directly from reader/registry.py (Stage C C4: no legend scanning).
DANGEROUS = tuple(BY_ID[oid].name for oid in sorted(DANGEROUS_IDS))
UNSTABLE = tuple(BY_ID[oid].name for oid in sorted(UNSTABLE_IDS))

# These pages search a folder whose ages and modes are set on every run.
# perm-here has no folder line, so it runs with that folder as its working directory.
FIXED_FIND = "compiler/checks/fixed-find"
FIXED_PAGES = {
    "examples/use-cases/find-files-by-age.perform",
    "examples/use-cases/find-files-by-permission.perform",
    "examples/use-cases/find-files-by-size.perform",
    "compiler/checks/perm-here.perform",
}
# Frozen-identity mappings (survive renames or public omission).
FROZEN_FIXED_PAGES = frozenset(FIXED_PAGES)
def _load_frozen_exclusions():
    manifest = GOLDEN / "manifest.txt"
    out = {}
    if manifest.is_file():
        for line in manifest.read_text(encoding="utf-8").splitlines():
            parts = line.split("\t", 1)
            if len(parts) == 2 and parts[0] == "compile":
                out[parts[1].strip()] = "frozen compile-only"
    return out


FROZEN_EXCLUSIONS = _load_frozen_exclusions()


def is_fixed_page(rel, identity=None, frozen_fixed_pages=None):
    """Key FIXED_PAGES by frozen identity first, then path."""
    table = FROZEN_FIXED_PAGES if frozen_fixed_pages is None else frozen_fixed_pages
    if identity is not None and identity in table:
        return True
    return rel in FIXED_PAGES


def page_class(rel, text, identity=None, frozen_exclusions=None, tree=None):
    """run, or a short reason the page is compiled and not run.

    Uses recursive inspection of parsed operation IDs and checked forms.
    Keys exclusions by frozen identity first so renames or public omission
    cannot turn a prohibited page into 'run'. Fails closed on any parse,
    check, metadata, unknown-ID, or classification error.
    """
    if not isinstance(rel, str) or not rel:
        return "unclassified: missing path metadata"
    excl_map = FROZEN_EXCLUSIONS if frozen_exclusions is None else frozen_exclusions
    if identity is not None and identity in excl_map:
        return excl_map[identity]
    if rel in excl_map:
        return excl_map[rel]
    parts = Path(rel).parts
    if "rename" in parts or Path(rel).stem == "rename":
        return "rename"
    if identity is not None:
        id_parts = Path(str(identity)).parts
        if "rename" in id_parts or Path(str(identity)).stem == "rename":
            return "rename"
    try:
        if tree is not None:
            info = classify_checked_tree(tree)
        else:
            if not isinstance(text, str) or not text.strip():
                return "unclassified: missing listing text"
            info = classify_source_text(text, source_name=rel)
    except (ReadError, ClassificationError) as err:
        return f"unclassified: {err}"
    except Exception as err:
        return f"unclassified: {type(err).__name__}: {err}"
    if info["dangerous"]:
        return info["dangerous"][0]
    if info["unstable"]:
        return info["unstable"][0]
    return "run"


def even_sample(paths, count):
    if len(paths) <= count:
        return list(paths)
    picked = []
    for index in range(count):
        picked.append(paths[(index * len(paths)) // count])
    return picked


def choose_pages(root):
    """Every example page, plus 150 safe phase 5 listings."""
    missing_fixed = sorted(rel for rel in FIXED_PAGES if not (root / rel).is_file())
    if missing_fixed:
        raise SystemExit(f"missing required FIXED_PAGES fixture(s): {missing_fixed}")
    examples = sorted((root / "examples").rglob("*.perform"))
    checks = sorted((root / "compiler" / "checks").rglob("*.perform"))
    pages = []
    safe_checks = []
    for path in examples:
        rel = path.relative_to(root).as_posix()
        kind = page_class(rel, path.read_text(encoding="utf-8", errors="replace"), identity=rel)
        pages.append((rel, kind))
    for path in checks:
        rel = path.relative_to(root).as_posix()
        kind = page_class(rel, path.read_text(encoding="utf-8", errors="replace"), identity=rel)
        if kind == "run":
            safe_checks.append(rel)
    for rel in even_sample(safe_checks, SAMPLE):
        pages.append((rel, "run"))
    return pages


def page_id(rel):
    return rel.replace("/", "__")


# Longer checkout prefixes first, so /home/.../perform/compiler is not
# rewritten as a leftover /perform/compiler fragment.
FIXTURE_COMPILER_PREFIXES = (
    "/home/rowge/grok/perform/compiler",
    "/var/home/rowge/grok/perform/compiler",
    "/perform/compiler",
)


def resolve_fixture_paths(work):
    """Point hardcoded fixture paths at this disposable tree.

    The rewritten paths stay absolute, so a listing that changes
    directory still finds the files. compiler/golden/data stays frozen.
    """
    work = Path(work)
    base = str((work / "compiler").resolve())
    checks = work / "compiler" / "checks"
    if not checks.is_dir():
        return
    for path in sorted(checks.glob("*.perform")):
        text = path.read_text(encoding="utf-8")
        updated = text
        for prefix in FIXTURE_COMPILER_PREFIXES:
            updated = updated.replace(prefix, base)
        if updated != text:
            path.write_text(updated, encoding="utf-8")


def copy_tree(src, dst):
    """Copy the tree the programs read. Skip git metadata and saved output."""
    src = Path(src)

    def ignore(directory, names):
        skip = set()
        if ".git" in names:
            skip.add(".git")
        if Path(directory) == src / "compiler" and "golden" in names:
            skip.add("golden")
        return skip

    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst, symlinks=True, ignore=ignore)


def stamp_fixed_find(work):
    """Give the fixed folder known ages, sizes, and modes.

    Git does not store ages or these modes. The check sets them on the
    work copy, so the four pages do not read the live tree or the host logs.
    """
    folder = Path(work) / FIXED_FIND
    folder.mkdir(parents=True, exist_ok=True)
    now = time.time()
    files = (
        ("fresh.txt", b"fresh\n", 3600, 0o644),
        ("old.log", b"x" * (21 * 1024), 10 * 86400, 0o644),
        ("open.tmp", b"open\n", 10 * 86400, 0o666),
        ("secret.bin", b"secret\n", 10 * 86400, 0o600),
    )
    for name, data, age, mode in files:
        path = folder / name
        path.write_bytes(data)
        os.chmod(path, mode)
        when = now - age
        os.utime(path, (when, when))
    for child in folder.iterdir():
        if child.name not in {name for name, _, _, _ in files}:
            if child.is_file() or child.is_symlink():
                child.unlink()


def file_mark(path):
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode):
        return ("link", os.readlink(path))
    return ("file", info.st_size, info.st_mtime_ns)


def put_file(src, dest):
    if dest.is_symlink() or dest.exists():
        dest.unlink()
    if src.is_symlink():
        dest.symlink_to(os.readlink(src))
        return
    shutil.copy2(src, dest)


def hide_saved(dirpath, root, names):
    """Saved output is not part of the tree the programs read."""
    if Path(dirpath) == Path(root) / "compiler" and "golden" in names:
        names.remove("golden")


def restore(work, pristine):
    """Put the work tree back, so one page cannot change the next."""
    kept = {}
    for dirpath, dirnames, filenames in os.walk(pristine):
        dirnames[:] = [name for name in dirnames if name != ".git"]
        hide_saved(dirpath, pristine, dirnames)
        for name in filenames:
            path = Path(dirpath) / name
            rel = path.relative_to(pristine).as_posix()
            kept[rel] = file_mark(path)
    seen = set()
    for dirpath, dirnames, filenames in os.walk(work):
        dirnames[:] = [name for name in dirnames if name != ".git"]
        hide_saved(dirpath, work, dirnames)
        for name in filenames:
            path = Path(dirpath) / name
            rel = path.relative_to(work).as_posix()
            seen.add(rel)
            old = kept.get(rel)
            if old is None:
                path.unlink()
            elif file_mark(path) != old:
                put_file(pristine / rel, path)
    for rel in kept:
        if rel in seen:
            continue
        dest = work / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        put_file(pristine / rel, dest)


def run_captured(argv, cwd, timeout):
    proc = subprocess.Popen(
        argv,
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate()
        return 124, b"", b"timeout\n", True
    return proc.returncode, out, err, False


def take_aside(binary):
    """Move a file that already has the binary's name, then put it back later."""
    if not binary.exists() and not binary.is_symlink():
        return None
    aside = Path("/tmp") / ("golden-aside-" + binary.name)
    if aside.is_dir() and not aside.is_symlink():
        shutil.rmtree(aside)
    elif aside.exists() or aside.is_symlink():
        aside.unlink()
    binary.rename(aside)
    return aside


def put_aside(binary, aside):
    if binary.is_dir() and not binary.is_symlink():
        shutil.rmtree(binary)
    elif binary.exists() or binary.is_symlink():
        binary.unlink()
    if aside is not None:
        aside.rename(binary)


def compile_page(compiler, work, rel):
    listing = work / rel
    stem = Path(rel).name[: -len(".perform")]
    binary = work / stem
    aside = take_aside(binary)
    code, out, err, timed = run_captured(
        [sys.executable, str(compiler), str(listing)],
        work,
        COMPILE_TIMEOUT,
    )
    if timed or code != 0 or not binary.is_file():
        put_aside(binary, aside)
        if timed:
            code = 124
        elif code == 0:
            code = 1
        return None, out, err, timed, code, None
    return binary, out, err, False, 0, aside


def execute(compiler, work, pristine, rel, kind):
    """Return stdout, stderr, exit, and whether the run timed out."""
    resolve_fixture_paths(work)
    binary, out, err, timed, code, aside = compile_page(compiler, work, rel)
    if binary is None:
        restore(work, pristine)
        return out, err, code, timed, "compile"
    if kind != "run":
        put_aside(binary, aside)
        restore(work, pristine)
        return out, err, 0, False, "compile"
    # Stage C C4: require BOTH manifest permission AND positive safety classification before launch.
    listing_path = Path(work) / rel
    try:
        listing_text = listing_path.read_text(encoding="utf-8")
    except OSError as exc:
        put_aside(binary, aside)
        restore(work, pristine)
        return b"", f"unclassified: {exc}\n".encode("utf-8"), 1, False, "compile"
    checked_class = page_class(rel, listing_text, identity=rel)
    if checked_class != "run":
        put_aside(binary, aside)
        restore(work, pristine)
        return out, f"blocked by detector: {checked_class}\n".encode("utf-8"), 0, False, "compile"
    cwd = work
    if is_fixed_page(rel):
        stamp_fixed_find(work)
        if rel == "compiler/checks/perm-here.perform":
            cwd = str(Path(work) / FIXED_FIND)
    code, run_out, run_err, run_timed = run_captured(
        [str(binary)], cwd, RUN_TIMEOUT
    )
    put_aside(binary, aside)
    restore(work, pristine)
    return run_out, run_err, code, run_timed, "run"


def slot(folder, rel):
    path = folder / page_id(rel)
    path.mkdir(parents=True, exist_ok=True)
    return path


def write_result(folder, rel, out, err, code, timed, produced):
    path = slot(folder, rel)
    (path / "stdout").write_bytes(out)
    (path / "stderr").write_bytes(err)
    (path / "exit").write_text(str(code) + "\n", encoding="utf-8")
    (path / "timeout").write_text("yes\n" if timed else "no\n", encoding="utf-8")
    (path / "produced").write_text(produced + "\n", encoding="utf-8")


def read_result(folder, rel):
    path = folder / page_id(rel)
    if not path.is_dir():
        return None
    return {
        "stdout": (path / "stdout").read_bytes(),
        "stderr": (path / "stderr").read_bytes(),
        "exit": int((path / "exit").read_text(encoding="utf-8").strip()),
        "timeout": (path / "timeout").read_text(encoding="utf-8").strip() == "yes",
        "produced": (path / "produced").read_text(encoding="utf-8").strip(),
    }


def preview(data):
    shown = data[:180]
    text = shown.decode("utf-8", errors="replace").replace("\n", "\\n")
    if len(data) > 180:
        text += "..."
    return text


def refresh(old, files, out_dir):
    compiler = Path(old) / "compiler" / "compile.py"
    files = Path(files)
    if not compiler.is_file():
        print("missing", compiler)
        return 1
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    for child in out_dir.iterdir():
        if child.is_dir() and not child.is_symlink():
            shutil.rmtree(child)
        else:
            child.unlink()
    data = out_dir / "data"
    data.mkdir(parents=True)
    pages = choose_pages(files)
    work = Path("/tmp/golden-work")
    copy_tree(files, work)
    runs = 0
    compiles = 0
    lines = []
    skip_lines = []
    for rel, kind in pages:
        if kind == "run":
            runs += 1
        else:
            compiles += 1
            skip_lines.append(rel + "\t" + kind)
        out, err, code, timed, produced = execute(
            compiler, work, files, rel, "run" if kind == "run" else "compile"
        )
        write_result(data, rel, out, err, code, timed, produced)
        lines.append(("run" if kind == "run" else "compile") + "\t" + rel)
        print(produced, rel, "exit", code, "out", len(out), "err", len(err))
    (out_dir / "manifest.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (out_dir / "skips.txt").write_text(
        "\n".join(skip_lines) + ("\n" if skip_lines else ""),
        encoding="utf-8",
    )
    print("pages", len(pages), "ran", runs, "compiled only", compiles)
    shutil.rmtree(work, ignore_errors=True)
    return 0


def load_manifest():
    path = GOLDEN / "manifest.txt"
    if not path.is_file():
        print("missing", path)
        return None
    pages = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        kind, rel = line.split("\t", 1)
        pages.append((rel, kind))
    return pages


def lost_output(golden, got):
    """Exit 0 and empty output, where the saved output was not empty."""
    if got["timeout"] or got["produced"] != "run":
        return False
    if got["exit"] != 0 or got["stdout"] != b"":
        return False
    if golden["produced"] != "run" or golden["timeout"]:
        return False
    return golden["stdout"] != b""


def check():
    pages = load_manifest()
    if pages is None:
        return 1
    compiler = HERE / "compile.py"
    work = Path("/tmp/golden-work")
    copy_tree(ROOT, work)
    same = 0
    intended = 0
    regressions = []
    lost = []
    for rel, kind in pages:
        out, err, code, timed, produced = execute(
            compiler, work, ROOT, rel, kind
        )
        got = {
            "stdout": out,
            "stderr": err,
            "exit": code,
            "timeout": timed,
            "produced": produced,
        }
        golden = read_result(GOLDEN / "data", rel)
        allowed = read_result(GOLDEN / "intended", rel)
        if got == golden:
            same += 1
        expected = allowed if allowed is not None else golden
        if expected is None:
            regressions.append(rel)
            print("DIFF missing golden", rel)
            continue
        if got == expected:
            if allowed is not None:
                intended += 1
            continue
        if lost_output(expected, got):
            lost.append(rel)
            print(
                "LOST", rel,
                "saved out", len(expected["stdout"]),
                preview(expected["stdout"]),
            )
            continue
        regressions.append(rel)
        print(
            "DIFF", rel,
            "saved", expected["produced"], expected["exit"],
            "out", len(expected["stdout"]), "err", len(expected["stderr"]),
            "now", got["produced"], got["exit"],
            "out", len(got["stdout"]), "err", len(got["stderr"]),
        )
        print("  saved out", preview(expected["stdout"]))
        print("  now out  ", preview(got["stdout"]))
        print("  saved err", preview(expected["stderr"]))
        print("  now err  ", preview(got["stderr"]))
    shutil.rmtree(work, ignore_errors=True)
    print(
        "compared", len(pages),
        "same", same,
        "intended", intended,
        "regressions", len(regressions),
        "lost", len(lost),
    )
    print("REGRESSIONS", len(regressions) + len(lost))
    return 1 if regressions or lost else 0


def main(argv):
    if not argv:
        argv = sys.argv[1:]
    if argv[:1] == ["--refresh"] and "--old" in argv and "--files" in argv and "--out" in argv:
        old = argv[argv.index("--old") + 1]
        files = argv[argv.index("--files") + 1]
        out = argv[argv.index("--out") + 1]
        return refresh(old, files, out)
    if argv[:1] == ["--check"]:
        return check()
    print("usage: golden_check.py --check")
    print("       golden_check.py --refresh --old <compiler tree> --files <file tree> --out <dir>")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
