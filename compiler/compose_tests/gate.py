"""The --gate runner. The only gate root is compiler/compose_tests/gate/.

Scope is explicit (Round 4 P2 build note 4):
  private (default): the six relocated gates plus verify-backups, 6 + 17 = 23 comparisons.
  public (PERFORM_GATE_SCOPE=public): only verify-backups, 17 comparisons.
A missing private gate or list never selects the public scope.

Required identities come from the explicit lists below, never from a glob.
Every program and every verify-backups case runs in its own fresh temporary
directory with no arguments. Expectations are read from stored files and are
never generated here.
"""
import hashlib
import os
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

from .common import ROOT, compile_one, run_one

GATE_ROOT = ROOT / "compiler" / "compose_tests" / "gate"
GATE7_CASES = GATE_ROOT / "verify-backups"
GATE7_VARIANTS = ROOT / "compiler" / "compose_tests" / "gate_variants"
GATE7_SOURCE = GATE_ROOT / "verify-backups.perform"

# Private required list: all seven identities.
PRIVATE_GATES = (
    "backup-audit",
    "config-data",
    "inventory",
    "log-triage",
    "retry-fallback",
    "weekly-report",
    "verify-backups",
)
LEGACY_GATES = PRIVATE_GATES[:6]
# Public required list: only the seventh gate.
PUBLIC_GATES = ("verify-backups",)

# The 17 section O1 cases, by the gate-fixtures-spec-r4 case IDs.
GATE7_CASE_IDS = (
    "g01-cutoff",
    "g02-main",
    "g03-subset",
    "g04-none",
    "g05-before",
    "g06-during",
    "g07-denied",
    "g08-directory",
    "g09-locked",
    "g10-skip-link",
    "g11-inspect",
    "g12-ancestor",
    "g13-equal-size",
    "g14-nested",
    "g15-lf",
    "g16-base",
    "g17-absolute",
)

FROZEN_T = 1735689600  # 2025-01-01 00:00:00 UTC, one whole epoch second
DAY = 86400
OLD = FROZEN_T - 30 * DAY - 1

OUT_MAIN = (
    b"safe-to-delete\ndownloads/a.bin\n"
    b"not backed up\ndownloads/b.bin\n"
    b"not backed up\ndownloads/east/n.txt\n"
    b"safe-to-delete\ndownloads/west/n.txt\n"
)


def required_gates(scope):
    if scope == "private":
        return PRIVATE_GATES
    if scope == "public":
        return PUBLIC_GATES
    raise ValueError(f"unknown gate scope {scope!r}")


def select_scope(environ=None):
    """Private unless PERFORM_GATE_SCOPE=public is set explicitly."""
    environ = os.environ if environ is None else environ
    scope = environ.get("PERFORM_GATE_SCOPE", "private")
    if scope not in ("private", "public"):
        return None
    return scope


def _read_triple(folder, stem):
    paths = [folder / f"{stem}.{ext}" for ext in ("stdout", "stderr", "exit")]
    missing = [p.name for p in paths if not p.is_file() or p.is_symlink()]
    if missing:
        return None, missing
    try:
        code = int(paths[2].read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None, [paths[2].name + " (not a whole number)"]
    return (paths[0].read_bytes(), paths[1].read_bytes(), code), []


def _build(listing, bin_dir, label):
    """Compile listing into bin_dir. Return the binary path, or None on failure.

    A source error must print the complete line N: diagnostic on stderr with
    empty stdout and exit 1, and must leave no binary. It is never a result.
    """
    binary = bin_dir / listing.stem
    if binary.exists():
        binary.unlink()
    built = compile_one(bin_dir, listing.resolve())
    if built is None:
        print("FAIL gate compile timeout", label)
        return None
    if built.returncode != 0:
        print("FAIL gate compile", label, "exit", built.returncode)
        if built.stdout:
            print("  compile stdout", built.stdout[-400:])
        if built.stderr:
            print("  compile stderr", built.stderr[-400:])
        if binary.exists():
            print("FAIL gate compile left a binary", label)
        return None
    if not binary.is_file():
        print("FAIL gate compile wrote no binary", label)
        return None
    return binary


def _compare(label, ran, want):
    if ran is None:
        print("FAIL gate run timeout", label)
        return 1
    want_out, want_err, code = want
    ok = ran.returncode == code and ran.stdout == want_out and ran.stderr == want_err
    print(("ok  " if ok else "FAIL"), "gate", label, ran.returncode, ran.stdout, ran.stderr)
    if not ok:
        print("  expected", code, want_out, want_err)
        return 1
    return 0


def _legacy_inputs(gid):
    folder = GATE_ROOT / gid
    if not folder.is_dir():
        return []
    return [p.relative_to(GATE_ROOT) for p in sorted(folder.rglob("*"))]


def run_legacy(gid, bin_dir):
    listing = GATE_ROOT / f"{gid}.perform"
    if not listing.is_file():
        print("FAIL gate missing", gid)
        return 1, 0
    want, missing = _read_triple(GATE_ROOT, gid)
    if want is None:
        print("FAIL gate missing expectation", gid, " ".join(missing))
        return 1, 0
    binary = _build(listing, bin_dir, gid)
    if binary is None:
        return 1, 0
    with tempfile.TemporaryDirectory(prefix=f"perform-gate-{gid}-") as raw:
        work = Path(raw) / "work"
        work.mkdir()
        src = GATE_ROOT / gid
        if src.is_dir():
            shutil.copytree(src, work / gid, symlinks=True)
        ran = run_one(binary, timeout=60, cwd=work)
        return _compare(gid, ran, want), int(ran is not None)


# ---------------------------------------------------------------- gate seven

_SHIM_DIR = None
_CLOCK_SO = None
_HOOK_SO = None

_CLOCK_C = r'''
#define _GNU_SOURCE
#include <stdlib.h>
#include <time.h>
#include <sys/time.h>
#include <dlfcn.h>
static long long frozen_sec(void) {
    const char *v = getenv("PERFORM_FREEZE_T");
    if (!v || !*v) return -1;
    return atoll(v);
}
time_t time(time_t *tloc) {
    long long s = frozen_sec();
    if (s >= 0) { if (tloc) *tloc = (time_t)s; return (time_t)s; }
    return (time_t)-1;
}
int clock_gettime(clockid_t clk, struct timespec *tp) {
    long long s = frozen_sec();
    if (clk == CLOCK_REALTIME && s >= 0 && tp) {
        tp->tv_sec = (time_t)s; tp->tv_nsec = 0; return 0;
    }
    {
        int (*real_clock_gettime)(clockid_t, struct timespec *) = dlsym(RTLD_NEXT, "clock_gettime");
        return real_clock_gettime(clk, tp);
    }
}
'''

# Test-only fault and removal hooks for g05, g06 and g11 (same method Stage E used).
_HOOK_C = r'''
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
static int lstat_hits = 0;
static int is_z(const char *p) { return p && strcmp(p, "downloads/z") == 0; }
/* The walk inspects z first. In the second case wait for the comparison
   to hold a real open descriptor, then remove its directory entry. */
static void remove_z(const char *path) {
    struct stat st;
    if (unlink(path) != 0 || stat(path, &st) == 0 || errno != ENOENT) _exit(125);
}
static int after_open(const char *path, int fd) {
    const char *mode = getenv("O1_MODE");
    if (fd >= 0 && is_z(path) && mode && strcmp(mode, "gone_during_obs") == 0)
        remove_z(path);
    return fd;
}
int openat(int dfd, const char *path, int flags, ...) {
    int (*real_openat)(int, const char *, int, ...) = dlsym(RTLD_NEXT, "openat");
    mode_t create_mode = 0;
    if (flags & O_CREAT) {
        va_list ap;
        va_start(ap, flags);
        create_mode = va_arg(ap, mode_t);
        va_end(ap);
    }
    return after_open(path, real_openat(dfd, path, flags, create_mode));
}
int open(const char *path, int flags, ...) {
    int (*real_open)(const char *, int, ...) = dlsym(RTLD_NEXT, "open");
    mode_t create_mode = 0;
    if (flags & O_CREAT) {
        va_list ap;
        va_start(ap, flags);
        create_mode = va_arg(ap, mode_t);
        va_end(ap);
    }
    return after_open(path, real_open(path, flags, create_mode));
}
/* _FORTIFY_SOURCE=2 builds call __open_2/__openat_2 instead of open/openat. */
int __open_2(const char *path, int flags) {
    int (*real_open_2)(const char *, int) = dlsym(RTLD_NEXT, "__open_2");
    return after_open(path, real_open_2(path, flags));
}
int __openat_2(int dfd, const char *path, int flags) {
    int (*real_openat_2)(int, const char *, int) = dlsym(RTLD_NEXT, "__openat_2");
    return after_open(path, real_openat_2(dfd, path, flags));
}
int lstat(const char *path, struct stat *st) {
    int (*real_lstat)(const char *, struct stat *) = dlsym(RTLD_NEXT, "lstat");
    const char *mode = getenv("O1_MODE");
    if (mode && is_z(path)) {
        lstat_hits++;
        if (strcmp(mode, "walk_inspect") == 0) { errno = EIO; return -1; }
        if (strcmp(mode, "gone_before_lookup") == 0 && lstat_hits == 2)
            remove_z(path);
    }
    return real_lstat(path, st);
}
int fstatat(int dfd, const char *path, struct stat *st, int flags) {
    int (*real_fstatat)(int, const char *, struct stat *, int) = dlsym(RTLD_NEXT, "fstatat");
    const char *mode = getenv("O1_MODE");
    if (mode && (flags & AT_SYMLINK_NOFOLLOW) && path && strcmp(path, "z") == 0 && strcmp(mode, "walk_inspect") == 0) {
        errno = EIO;
        return -1;
    }
    return real_fstatat(dfd, path, st, flags);
}
'''


def _cc():
    for name in ("clang", "cc", "gcc"):
        found = shutil.which(name)
        if found:
            return found
    return None


def _shim(kind):
    global _SHIM_DIR, _CLOCK_SO, _HOOK_SO
    cached = _CLOCK_SO if kind == "clock" else _HOOK_SO
    if cached is not None and cached.exists():
        return cached
    cc = _cc()
    if cc is None:
        return None
    if _SHIM_DIR is None:
        _SHIM_DIR = tempfile.mkdtemp(prefix="perform-gate-shim-")
    src = Path(_SHIM_DIR) / f"{kind}.c"
    so = Path(_SHIM_DIR) / f"{kind}.so"
    src.write_text(_CLOCK_C if kind == "clock" else _HOOK_C, encoding="utf-8")
    r = subprocess.run([cc, "-shared", "-fPIC", str(src), "-o", str(so), "-ldl"],
                       capture_output=True, text=True)
    if r.returncode != 0:
        print("FAIL gate shim build", kind, r.stderr[-400:])
        return None
    if kind == "clock":
        _CLOCK_SO = so
    else:
        _HOOK_SO = so
    return so


def _stamp(path, sec):
    os.utime(path, (sec, sec), follow_symlinks=False)


def _old_file(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    _stamp(path, OLD)


def _main_tree(work, names):
    (work / "backups").mkdir(exist_ok=True)
    if "a" in names:
        _old_file(work / "downloads/a.bin", b"\x00A\xff")
        (work / "backups/a.bin").write_bytes(b"\x00A\xff")
    if "b" in names:
        _old_file(work / "downloads/b.bin", b"missing")
    if "c" in names:
        _old_file(work / "downloads/c.bin", b"hard")
        os.link(work / "downloads/c.bin", work / "backups/c.bin")
    if "d" in names:
        _old_file(work / "downloads/d.bin", b"sym")
        (work / "other.bin").write_bytes(b"sym")
        (work / "backups/d.bin").symlink_to(work / "other.bin")
    if "east" in names:
        _old_file(work / "downloads/east/n.txt", b"line\n")
        (work / "backups/east").mkdir(parents=True, exist_ok=True)
        (work / "backups/east/n.txt").write_bytes(b"line")
    if "west" in names:
        _old_file(work / "downloads/west/n.txt", b"")
        (work / "backups/west").mkdir(parents=True, exist_ok=True)
        (work / "backups/west/n.txt").write_bytes(b"")


def setup_case(cid, work):
    """Create the case inputs. Return (listing path, extra env, cleanup list)."""
    listing = GATE7_SOURCE
    extra = {}
    cleanup = []
    if cid == "g01-cutoff":
        (work / "downloads").mkdir()
        (work / "backups").mkdir()
        for name, delta in (("old", -1), ("equal", 0), ("new", 1)):
            d = work / "downloads" / name
            b = work / "backups" / name
            d.write_bytes(b"same")
            b.write_bytes(b"same")
            _stamp(d, FROZEN_T - 30 * DAY + delta)
    elif cid == "g02-main":
        _main_tree(work, ("a", "b", "c", "d", "east", "west"))
    elif cid == "g03-subset":
        _main_tree(work, ("a", "b", "east", "west"))
        # Stage E used the NUL/high bytes for a.bin in main only; keep subset simple but equal.
        (work / "downloads/a.bin").write_bytes(b"\x00A")
        (work / "backups/a.bin").write_bytes(b"\x00A")
        _stamp(work / "downloads/a.bin", OLD)
    elif cid == "g04-none":
        (work / "downloads").mkdir()
    elif cid in ("g05-before", "g06-during", "g11-inspect"):
        _old_file(work / "downloads/z", b"Z")
        if cid != "g11-inspect":
            (work / "backups").mkdir()
            (work / "backups/z").write_bytes(b"Z")
        extra["O1_MODE"] = {
            "g05-before": "gone_before_lookup",
            "g06-during": "gone_during_obs",
            "g11-inspect": "walk_inspect",
        }[cid]
    elif cid == "g07-denied":
        _old_file(work / "downloads/z", b"abc")
        (work / "backups").mkdir()
        b = work / "backups/z"
        b.write_bytes(b"abc")
        os.chmod(b, 0o000)
        cleanup.append(b)
    elif cid == "g08-directory":
        _old_file(work / "downloads/z", b"abc")
        (work / "backups/z").mkdir(parents=True)
    elif cid == "g09-locked":
        d = work / "downloads/locked"
        d.mkdir(parents=True)
        os.chmod(d, 0o000)
        cleanup.append(d)
    elif cid == "g10-skip-link":
        _old_file(work / "ext", b"old")
        (work / "downloads").mkdir()
        (work / "downloads/lnk").symlink_to(work / "ext")
    elif cid == "g12-ancestor":
        _old_file(work / "downloads/east/z", b"abc")
        (work / "backups").mkdir()
        (work / "backups/east").write_bytes(b"not-a-dir")
    elif cid == "g13-equal-size":
        _old_file(work / "downloads/z", b"abc")
        (work / "backups").mkdir()
        (work / "backups/z").write_bytes(b"abd")
    elif cid == "g14-nested":
        _main_tree(work, ("east", "west"))
    elif cid == "g15-lf":
        _old_file(work / "downloads/bad\nname", b"x")
    elif cid == "g16-base":
        _old_file(work / "downloads/a", b"1")
        _old_file(work / "downloads/b", b"2")
        listing = GATE7_VARIANTS / "vb-base.perform"
    elif cid == "g17-absolute":
        _old_file(work / "downloads/a", b"1")
        _old_file(work / "downloads/b", b"2")
        listing = GATE7_VARIANTS / "vb-absolute.perform"
    else:
        raise KeyError(cid)
    return listing, extra, cleanup



def _snapshot_tree(root):
    """Snapshot paths, types, modes, mtimes, link targets, hardlinks, and bytes."""
    snap = {}
    inodes = {}

    def walk(cur, rel_prefix):
        try:
            entries = sorted(os.scandir(cur), key=lambda e: e.name)
        except PermissionError as err:
            snap[rel_prefix or "."] = ("dir_unreadable", err.errno)
            return
        for entry in entries:
            rel = f"{rel_prefix}/{entry.name}" if rel_prefix else entry.name
            st = os.lstat(entry.path)
            mode = stat.S_IMODE(st.st_mode)
            if stat.S_ISDIR(st.st_mode):
                try:
                    os.listdir(entry.path)
                    readable = True
                except PermissionError:
                    readable = False
                snap[rel] = ("dir", mode, st.st_mtime_ns, readable)
                if readable:
                    walk(entry.path, rel)
            elif stat.S_ISLNK(st.st_mode):
                snap[rel] = ("symlink", mode, st.st_mtime_ns, os.readlink(entry.path))
            elif stat.S_ISREG(st.st_mode):
                key = (st.st_dev, st.st_ino)
                hl = inodes.setdefault(key, rel)
                try:
                    digest = hashlib.sha256(Path(entry.path).read_bytes()).hexdigest()
                    body = ("sha256", digest)
                except PermissionError as err:
                    body = ("unreadable", err.errno)
                snap[rel] = ("file", mode, st.st_size, st.st_mtime_ns, hl, body)
            else:
                snap[rel] = ("other", stat.S_IFMT(st.st_mode), mode, st.st_mtime_ns)

    walk(root, "")
    return snap


def _diff_tree(before, after):
    diffs = []
    for k in sorted(set(before) | set(after)):
        if k not in before:
            diffs.append(("added", k, after[k]))
        elif k not in after:
            diffs.append(("removed", k, before[k]))
        elif before[k] != after[k]:
            diffs.append(("changed", k, before[k], after[k]))
    return diffs


def _denial_effective(path):
    if os.geteuid() == 0:
        return False
    try:
        if path.is_dir():
            os.listdir(path)
        else:
            with open(path, "rb"):
                pass
    except PermissionError:
        return True
    return False


def run_gate7(bin_dir):
    fails = 0
    completed = 0
    if not GATE7_SOURCE.is_file():
        print("FAIL gate missing verify-backups")
        return 1, 0
    present = sorted(p.name for p in GATE7_CASES.glob("*")) if GATE7_CASES.is_dir() else []
    wanted = sorted(f"{c}.{e}" for c in GATE7_CASE_IDS for e in ("stdout", "stderr", "exit"))
    if present != wanted:
        print("FAIL gate verify-backups case set differs from the 17 required cases")
        for name in sorted(set(wanted) - set(present)):
            print("  missing", name)
        for name in sorted(set(present) - set(wanted)):
            print("  unexpected", name)
        return 1, 0
    clock = _shim("clock")
    if clock is None:
        print("FAIL gate clock freeze unavailable (no C compiler for the test shim)")
        return 1, 0
    binaries = {}
    for cid in GATE7_CASE_IDS:
        want, missing = _read_triple(GATE7_CASES, cid)
        if want is None:
            print("FAIL gate missing expectation", cid, " ".join(missing))
            fails += 1
            continue
        with tempfile.TemporaryDirectory(prefix=f"perform-gate-{cid}-") as raw:
            work = Path(raw) / "work"
            work.mkdir()
            listing, extra, cleanup = setup_case(cid, work)
            if not listing.is_file():
                print("FAIL gate missing source", listing)
                fails += 1
                continue
            key = str(listing)
            if key not in binaries:
                binaries[key] = _build(listing, bin_dir, listing.stem)
            binary = binaries[key]
            if binary is None:
                fails += 1
                continue
            denied_ok = True
            for p in cleanup:
                if not _denial_effective(p):
                    denied_ok = False
            if not denied_ok:
                print("FAIL gate denial not effective (running as root?)", cid)
                fails += 1
                continue
            env = dict(os.environ)
            env["LD_PRELOAD"] = str(clock)
            env["PERFORM_FREEZE_T"] = str(FROZEN_T)
            if "O1_MODE" in extra:
                hook = _shim("hook")
                if hook is None:
                    print("FAIL gate hook unavailable", cid)
                    fails += 1
                    continue
                env["LD_PRELOAD"] = f"{hook}:{clock}"
                env["O1_MODE"] = extra["O1_MODE"]
            before_tree = _snapshot_tree(work)
            try:
                ran = run_binary(binary, work, env)
                after_tree = _snapshot_tree(work)
            finally:
                for p in cleanup:
                    os.chmod(p, 0o755 if p.is_dir() else 0o644)
            fails += _compare(f"verify-backups/{cid}", ran, want)
            if cid in ("g05-before", "g06-during"):
                # Require the fixture unlink. Only its parent's mtime may vary.
                del before_tree["downloads/z"]
                parent = after_tree.get("downloads")
                if parent and parent[0] == "dir":
                    kind, mode, _, readable = before_tree["downloads"]
                    before_tree["downloads"] = (kind, mode, parent[2], readable)
            tree_diffs = _diff_tree(before_tree, after_tree)
            if tree_diffs:
                print("FAIL gate file effects", f"verify-backups/{cid}", tree_diffs[:10])
                fails += 1
            completed += int(ran is not None)
    return fails, completed


def run_binary(binary, cwd, env):
    try:
        return subprocess.run(
            [str(binary)], cwd=cwd, env=env, capture_output=True, timeout=60
        )
    except subprocess.TimeoutExpired:
        return None


def gate(folder=None, scope=None):
    """Run --gate for one explicit scope. Return the failure count."""
    if scope is None:
        scope = select_scope()
    if scope is None:
        print("FAIL gate scope: PERFORM_GATE_SCOPE must be private or public")
        return 1
    required = required_gates(scope)
    root = GATE_ROOT if folder is None else Path(folder)
    if root.resolve() != GATE_ROOT.resolve():
        print("FAIL gate root", root, "is not", GATE_ROOT)
        return 1
    print("gate scope", scope, "required", len(required))
    if not root.is_dir():
        print("FAIL gate missing root", root)
        return 1
    fails = 0
    comparisons = 0
    programs = 0
    with tempfile.TemporaryDirectory(prefix="perform-gate-bin-") as bin_raw:
        bin_dir = Path(bin_raw)
        for gid in required:
            if gid == "verify-backups":
                failures, completed = run_gate7(bin_dir)
            else:
                failures, completed = run_legacy(gid, bin_dir)
            fails += failures
            comparisons += completed
            programs += int(completed > 0)
    expected = 23 if scope == "private" else 17
    if comparisons != expected:
        print("FAIL gate completed comparisons", comparisons, "expected", expected)
        fails += 1
    print(f"gate programs {programs}  comparisons {comparisons}  skipped 0")
    return fails
