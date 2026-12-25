#!/usr/bin/env python3
"""Run Perform's QA suites in parallel, longest first, with isolated temp dirs.

Stdlib only. Each suite runs as its own process, exactly as it would when run
by hand, so test semantics do not change; only the scheduling changes.

  python3 compiler/run_qa.py                 spec_check --strict, then v1/*.py,
                                             prop_check.py and cp3_check.py in
                                             a parallel pool (longest first)
  python3 compiler/run_qa.py --jobs 1        same suites, one at a time
  python3 compiler/run_qa.py --with-golden   after the pool has fully finished,
                                             run compose_check.py --golden
                                             alone (never beside another suite)
  python3 compiler/run_qa.py --no-checks     only the v1/*.py files in the pool
  python3 compiler/run_qa.py --only test_d test_e --jobs 2
  python3 compiler/run_qa.py --jobs 8 --cp3-shards 4

Every pool job gets its own TMPDIR (removed afterwards unless --keep-tmp), so
suites that scan the shared temp folder (for example the perform-run-* leak
check in test_astra_r1_runtime.py) cannot see another suite's files. Each
job's output is captured to its own log, so output never interleaves; failed
logs are replayed in full at the end. The exit status is non-zero if any
suite fails.

--with-golden refuses to start when another compose_check.py --golden or
golden_check.py is already running, because golden_check.py uses the fixed
folder /tmp/golden-work.

Scheduling uses --timings FILE (default: compiler/run_qa_timings.json beside
this script, read only) for longest-first order; unknown suites start first.
--save-timings FILE writes this run's durations for the next run.

cp3_check.py is the longest job, so it runs as --cp3-shards N shards
(cp3_check.py --shard K/N; default 4 when --jobs >= 4, else 1). Each shard
gets its own TMPDIR and row; a rollup line sums PASS, FAILS and SKIPPED.

With --split-slow (default when --jobs >= 4), test_d.py and test_e.py run as
one job per unittest class (python3 -m unittest
compiler.compose_tests.v1.<module>.<Class>), so no single job holds the pool
for 90 seconds. Classes are listed by loading the module, and the pool checks
that the class jobs ran exactly as many tests as the whole file reports.

All pool jobs share one plan_runner cache folder through
PERFORM_PLAN_RUNNER_CACHE (unless already set), so the cached plan_runner
build is reused across jobs even though each job has its own TMPDIR.
"""

import argparse
import concurrent.futures
import glob
import json
import os
import py_compile
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
V1 = HERE / "compose_tests" / "v1"
DEFAULT_TIMINGS = HERE / "run_qa_timings.json"
CP3_SECONDS = 320.0  # unsharded cp3_check.py, used only for longest-first order


def ran_count(log):
    try:
        text = log.read_text(errors="replace")
    except OSError:
        return None
    found = re.findall(r"^Ran (\d+) tests?", text, re.M)
    return int(found[-1]) if found else None


def cp3_counts(log):
    try:
        text = log.read_text(errors="replace")
    except OSError:
        return None
    found = re.findall(r"^PASS (\d+) FAILS (\d+)(?: SKIPPED \(tool missing\) (\d+))?",
                       text, re.M)
    if not found:
        return None
    a, b, c = found[-1]
    return int(a), int(b), int(c or 0)


def v1_files():
    return sorted(Path(p) for p in glob.glob(str(V1 / "test_*.py")))


def unittest_classes(module):
    """Class names, in definition order, that hold tests of v1/<module>.py."""
    code = (
        "import sys, unittest\n"
        "suite = unittest.TestLoader().loadTestsFromName(sys.argv[1])\n"
        "seen = []\n"
        "def walk(s):\n"
        "    for t in s:\n"
        "        if isinstance(t, unittest.TestSuite): walk(t)\n"
        "        else:\n"
        "            cls = t.__class__\n"
        "            name = cls.__module__ + '.' + cls.__qualname__\n"
        "            if name not in seen: seen.append(name)\n"
        "walk(suite)\n"
        "print('\\n'.join(seen))\n"
    )
    dotted = f"compiler.compose_tests.v1.{module}"
    out = subprocess.run([sys.executable, "-c", code, dotted], cwd=ROOT,
                         capture_output=True, text=True,
                         env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
    names = [n for n in out.stdout.split() if n.startswith(dotted + ".")]
    if out.returncode != 0 or not names or any("_FailedTest" in n for n in names):
        return []
    return names


def pool_suites(include_checks, cp3_shards=1, split_slow=False):
    suites = []
    for p in v1_files():
        classes = unittest_classes(p.stem) if split_slow and p.stem in SPLIT_MODULES else []
        if len(classes) > 1:
            for c in classes:
                label = f"{p.name} [{c.rsplit('.', 1)[1]}]"
                suites.append((label, [sys.executable, "-m", "unittest", c]))
        else:
            suites.append((p.name, [sys.executable, "-m", "unittest", str(p.relative_to(ROOT))]))
    if include_checks:
        suites.append(("prop_check.py", [sys.executable, str(HERE / "prop_check.py")]))
        for k in range(1, cp3_shards + 1):
            if cp3_shards == 1:
                suites.append(("cp3_check.py", [sys.executable, str(HERE / "cp3_check.py")]))
            else:
                suites.append((f"cp3_check.py [{k}/{cp3_shards}]",
                               [sys.executable, str(HERE / "cp3_check.py"),
                                "--shard", f"{k}/{cp3_shards}"]))
    return suites


SPLIT_MODULES = ("test_d", "test_e")


def run_one(name, argv, log_dir, base_tmp, shared_cache=None):
    safe = "".join(ch if ch.isalnum() or ch in ".-_" else "_" for ch in name)
    tmp = tempfile.mkdtemp(prefix="qa-" + safe + "-", dir=base_tmp)
    env = dict(os.environ, TMPDIR=tmp, PYTHONDONTWRITEBYTECODE="1")
    if shared_cache and "PERFORM_PLAN_RUNNER_CACHE" not in os.environ:
        env["PERFORM_PLAN_RUNNER_CACHE"] = str(shared_cache)
    log = log_dir / (safe + ".log")
    start = time.monotonic()
    with open(log, "wb") as fh:
        try:
            rc = subprocess.run(argv, cwd=ROOT, env=env, stdout=fh,
                                stderr=subprocess.STDOUT).returncode
        except OSError as exc:
            fh.write(f"run_qa: cannot start {argv}: {exc}\n".encode())
            rc = 127
    return {"name": name, "rc": rc, "secs": time.monotonic() - start,
            "log": log, "tmp": tmp}


def summary_line(log):
    try:
        lines = [l.strip() for l in log.read_text(errors="replace").splitlines() if l.strip()]
    except OSError:
        return ""
    for l in reversed(lines):
        if l.startswith(("OK", "FAILED", "PASS ", "Ran ")) or "fails" in l.lower() \
                or l.startswith("compared"):
            return l[:90]
    return lines[-1][:90] if lines else ""


def golden_running():
    me = os.getpid()
    found = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit() or int(entry.name) == me:
            continue
        try:
            args = (entry / "cmdline").read_bytes().split(b"\0")
        except OSError:
            continue
        text = [a.decode(errors="replace") for a in args if a]
        if any(a.endswith("golden_check.py") for a in text) or (
                any(a.endswith("compose_check.py") for a in text) and "--golden" in text):
            found.append(entry.name + " " + " ".join(text))
    return found


def static_checks(spec_args, log_dir):
    results = []
    bad = []
    with tempfile.TemporaryDirectory(prefix="run-qa-pyc-") as pyc:
        for i, p in enumerate(sorted(HERE.glob("*.py")) + v1_files()):
            try:
                py_compile.compile(str(p), cfile=os.path.join(pyc, f"{i}.pyc"), doraise=True)
            except py_compile.PyCompileError as exc:
                bad.append(str(exc))
    results.append({"name": "py_compile", "rc": 1 if bad else 0, "secs": 0.0,
                    "log": None, "detail": "; ".join(bad)[:90] or "ok"})
    name = "spec_check.py --strict"
    log = log_dir / "spec_check.log"
    start = time.monotonic()
    with open(log, "wb") as fh:
        rc = subprocess.run([sys.executable, str(HERE / "spec_check.py"), "--strict", *spec_args],
                            cwd=ROOT, stdout=fh, stderr=subprocess.STDOUT,
                            env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1")).returncode
    results.append({"name": name, "rc": rc, "secs": time.monotonic() - start,
                    "log": log, "detail": summary_line(log)})
    return results


def main(argv=None):
    ap = argparse.ArgumentParser(description="Parallel Perform QA runner")
    ap.add_argument("--jobs", "-j", type=int, default=min(os.cpu_count() or 4, 8))
    ap.add_argument("--no-checks", action="store_true",
                    help="leave prop_check.py and cp3_check.py out of the pool")
    ap.add_argument("--no-static", action="store_true",
                    help="skip py_compile and spec_check.py --strict")
    ap.add_argument("--spec", help="locked spec passed to spec_check.py --strict --spec")
    ap.add_argument("--with-golden", action="store_true",
                    help="after the pool finishes, run compose_check.py --golden alone")
    ap.add_argument("--cp3-shards", type=int, default=None, metavar="N",
                    help="run cp3_check.py as N shards (default 4 if --jobs >= 4, else 1)")
    split = ap.add_mutually_exclusive_group()
    split.add_argument("--split-slow", dest="split_slow", action="store_true", default=None,
                       help="run test_d.py and test_e.py one job per unittest class "
                            "(default on if --jobs >= 4)")
    split.add_argument("--no-split-slow", dest="split_slow", action="store_false",
                       help="run test_d.py and test_e.py as whole files")
    ap.add_argument("--only", nargs="+", metavar="NAME",
                    help="run only these pool suites (file name or stem)")
    ap.add_argument("--timings", default=str(DEFAULT_TIMINGS))
    ap.add_argument("--save-timings")
    ap.add_argument("--log-dir", help="where suite logs go (default: a new temp folder)")
    ap.add_argument("--keep-tmp", action="store_true", help="keep per-suite TMPDIR folders")
    args = ap.parse_args(argv)
    if args.jobs < 1:
        ap.error("--jobs must be at least 1")
    if args.cp3_shards is None:
        args.cp3_shards = 4 if args.jobs >= 4 else 1
    if args.cp3_shards < 1:
        ap.error("--cp3-shards must be at least 1")
    if args.split_slow is None:
        args.split_slow = args.jobs >= 4

    if args.with_golden:
        busy = golden_running()
        if busy:
            print("run_qa: refusing --with-golden; a golden run is already active:\n  "
                  + "\n  ".join(busy))
            return 2

    log_dir = Path(args.log_dir) if args.log_dir else Path(tempfile.mkdtemp(prefix="run-qa-logs-"))
    log_dir.mkdir(parents=True, exist_ok=True)
    base_tmp = tempfile.mkdtemp(prefix="run-qa-tmp-")
    shared_cache = Path(base_tmp) / "plan-runner-cache"
    wall0 = time.monotonic()

    results = []
    if not args.no_static:
        spec_args = ["--spec", args.spec] if args.spec else []
        results += static_checks(spec_args, log_dir)

    suites = pool_suites(not args.no_checks, args.cp3_shards, args.split_slow)

    def suite_file(name):
        return name.split(" [", 1)[0]

    if args.only:
        want = {n[:-3] if n.endswith(".py") else n for n in args.only}
        suites = [s for s in suites if suite_file(s[0])[:-3] in want]
        missing = want - {suite_file(s[0])[:-3] for s in suites}
        if missing:
            print("run_qa: unknown suite(s): " + ", ".join(sorted(missing)))
            return 2

    hints = {}
    try:
        hints = json.loads(Path(args.timings).read_text())
    except (OSError, ValueError):
        pass
    class_counts = {}
    for n, _ in suites:
        if " [" in n and suite_file(n).startswith("test_"):
            class_counts[suite_file(n)] = class_counts.get(suite_file(n), 0) + 1

    def estimate(name):
        if name in hints:
            return float(hints[name])
        base = suite_file(name)
        if name.startswith("cp3_check.py ["):
            n = int(name.rsplit("/", 1)[1][:-1])
            return float(hints.get("cp3_check.py", CP3_SECONDS)) / n
        if base in class_counts and base in hints:
            return float(hints[base]) / class_counts[base]
        return 1e9  # unknown suites start first

    # Longest first; suites with no recorded time go first (treated as longest).
    suites.sort(key=lambda s: -estimate(s[0]))

    pool0 = time.monotonic()
    pool_results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futs = [pool.submit(run_one, n, a, log_dir, base_tmp, shared_cache) for n, a in suites]
        for f in concurrent.futures.as_completed(futs):
            pool_results.append(f.result())
    pool_secs = time.monotonic() - pool0
    order = {n: i for i, (n, _) in enumerate(suites)}
    pool_results.sort(key=lambda r: order[r["name"]])
    results += pool_results

    extra = []  # rollup rows and parity checks, printed after the pool rows
    cp3_rows = [r for r in pool_results if r["name"].startswith("cp3_check.py [")]
    if cp3_rows:
        counts = [cp3_counts(r["log"]) for r in cp3_rows]
        rc = max(r["rc"] for r in cp3_rows)
        if any(c is None for c in counts):
            rc = rc or 1
            detail = "no summary line in " + ", ".join(
                r["name"] for r, c in zip(cp3_rows, counts) if c is None)
        else:
            pa, fa, sk = (sum(c[i] for c in counts) for i in range(3))
            detail = f"PASS {pa} FAILS {fa}" + (f" SKIPPED (tool missing) {sk}" if sk else "")
            detail += f"; {pa + fa + sk} tests in {len(cp3_rows)} shards"
        extra.append({"name": f"cp3_check.py (total {len(cp3_rows)} shards)", "rc": rc,
                      "secs": max(r["secs"] for r in cp3_rows), "log": None,
                      "detail": detail, "rollup": True})

    # Parity for class-split files: the class jobs together must run exactly
    # as many tests as the whole file would.
    for module in SPLIT_MODULES:
        rows = [r for r in pool_results if r["name"].startswith(module + ".py [")]
        if not rows:
            continue
        counts = [ran_count(r["log"]) for r in rows]
        whole = subprocess.run(
            [sys.executable, "-c",
             "import sys, unittest; print(unittest.TestLoader().loadTestsFromName(sys.argv[1]).countTestCases())",
             f"compiler.compose_tests.v1.{module}"],
            cwd=ROOT, capture_output=True, text=True,
            env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1")).stdout.strip()
        got = sum(c for c in counts if c is not None)
        ok = (all(c is not None for c in counts) and whole.isdigit()
              and got == int(whole))
        extra.append({"name": f"{module}.py (class parity)", "rc": 0 if ok else 1,
                      "secs": 0.0, "log": None, "rollup": True,
                      "detail": f"{len(rows)} class jobs ran {got} tests; whole file has {whole}"})

    golden = None
    if args.with_golden:
        # Strictly sequential: every pool job has finished before this starts.
        busy = golden_running()
        if busy:
            golden = {"name": "compose_check.py --golden", "rc": 2, "secs": 0.0, "log": None,
                      "detail": "skipped: another golden run is active"}
        else:
            golden = run_one("compose_check.py --golden",
                             [sys.executable, str(HERE / "compose_check.py"), "--golden"],
                             log_dir, base_tmp, shared_cache)
        results.append(golden)

    wall = time.monotonic() - wall0
    print(f"{'suite':32s} {'result':6s} {'seconds':>8s}  summary")
    for r in results:
        detail = r.get("detail")
        if detail is None:
            detail = summary_line(r["log"]) if r["log"] else ""
        print(f"{r['name']:32s} {'PASS' if r['rc'] == 0 else 'FAIL':6s} {r['secs']:8.2f}  {detail}")
    for r in extra:
        print(f"{r['name']:32s} {'PASS' if r['rc'] == 0 else 'FAIL':6s} {r['secs']:8.2f}  {r['detail']}")
    failed = [r for r in results + extra if r["rc"] != 0]
    suite_sum = sum(r["secs"] for r in pool_results)
    print(f"pool: {len(pool_results)} suites, jobs {args.jobs}, pool wall {pool_secs:.2f}s, "
          f"sum of suite times {suite_sum:.2f}s")
    print(f"total wall {wall:.2f}s; {len(results) - sum(r['rc'] != 0 for r in results)} passed, "
          f"{sum(r['rc'] != 0 for r in results)} failed"
          + (f"; {sum(r['rc'] != 0 for r in extra)} rollup/parity check(s) failed" if extra else "")
          + f"; logs in {log_dir}")
    for r in failed:
        print(f"\n===== FAILED {r['name']} (exit {r['rc']}) =====")
        if r.get("log"):
            sys.stdout.flush()
            sys.stdout.buffer.write(r["log"].read_bytes())
            sys.stdout.flush()
        elif r.get("detail"):
            print(r["detail"])

    if args.save_timings:
        data = dict(hints)
        data.update({r["name"]: round(r["secs"], 2) for r in pool_results})
        Path(args.save_timings).write_text(json.dumps(data, indent=1, sort_keys=True) + "\n")

    if not args.keep_tmp:
        shutil.rmtree(base_tmp, ignore_errors=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
