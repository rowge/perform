#!/usr/bin/env python3
"""Phase 9 stored check.

The sweep reads every listing under examples/, compiler/checks/, and
reader/checks/. A reader or checker rejection is a passing negative
test. A listing under examples/ must be accepted. The rejected count
stays the count this check recorded. A listing the checker accepts
must lower, which means tree_lines returns a step list, and the middle
form builds. A status other than 0, or no step list at all, fails this
check. The sweep names every listing that lowers to no steps.

The runs compile a stored set and compare the exact bytes and the exit
code. That set is the three programs that used to do nothing, the
command-status cases, and other multi-step programs. Pages that delete,
move, rename, or listen are not in the run set. A clock that fails at
once, or that is stopped after one tick, is in the run set. A missing
path for watch a path exits at once and is in the run set. raise
privileges is the compiler rejection, and a command that is not a program
returns before pkexec starts. Send mail is proved without
delivering a message.
Listen routes are proved by piece 493.
The nested-fail proof talks only to 127.0.0.1 and then stops the listen.
The command-choose check runs one failing command bare and inside choose
yes under each parent that finishes. A listen is compared on the HTTP
status, the body, and standard error. Both answers are status 500.
Run the check in localhost/perform-clang-ready with no network. A host run of the
sweep is allowed. A hung compile or run counts as one failure.

Usage:
  python3 compiler/compose_check.py           sweep, then runs
  python3 compiler/compose_check.py --sweep   lowering only
  python3 compiler/compose_check.py --run     exact runs only
  python3 compiler/compose_check.py --golden  compare saved output from 2eccd27
  python3 compiler/compose_check.py --gate    run compiler/compose_tests/gate and compare
                                              each program's stdout, stderr,
                                              and exit code
  python3 compiler/compose_check.py --only <name>
      run one scheduled domain or one standalone check

--only accepts these 34 names: basic, blocks, clock, commands, consensus,
database, decisions, download, environment, examples, files, fixtures,
gauntlet, held, lines, listen, mail, members, names, pending, process,
retry, secrets, tables, text, tools, truth, users, values, watch,
reader_cases, sync, sweep, and parity. utility and flow run under values.
faults runs under gauntlet.

The golden compare is compiler/golden_check.py. The ordinary sweep does
not run it. Saved output lives in compiler/golden/.
example_sync ties each LANGUAGE.md example to its stored run. The
listing and the stated result have to match that run. A timing run,
a file-content run, or another custom run names the example with
spec, as in spec="19.0", so a neighbor cannot satisfy the tie. A
stronger run may sit beside the example.
A stored run that needs an outside tool names it. sqlite3, pdftotext,
magick, and tar are those tools. The zip step runs tar. A missing tool
is SKIPPED (tool missing). That line is not a pass and not a fail.
"""

import ast
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "compiler"))
sys.path.insert(0, str(ROOT / "reader"))

from compose_tests import common  # noqa: E402
from compose_tests.common import (  # noqa: E402
    TOKENS,
    TOOL_SKIPS,
    tie_example,
    NOTES,
    compile_rejected,
    seed_row_json,
)
from compose_tests import sweep as sweep_module  # noqa: E402
from compose_tests import sync as sync_module  # noqa: E402
from compose_tests import reader_cases as reader_cases_module  # noqa: E402
from compose_tests import listen  # noqa: E402
from compose_tests import parity  # noqa: E402
from compose_tests import process  # noqa: E402
from compose_tests import mail  # noqa: E402
from compose_tests import consensus  # noqa: E402
from compose_tests import decisions  # noqa: E402
from compose_tests import fixtures  # noqa: E402
from compose_tests import download  # noqa: E402
from compose_tests import clock  # noqa: E402
from compose_tests import held  # noqa: E402
from compose_tests import limits  # noqa: E402
from compose_tests import utility  # noqa: E402
from compose_tests import flow  # noqa: E402
from compose_tests import values  # noqa: E402
from compose_tests import pending  # noqa: E402
from compose_tests import examples  # noqa: E402
from compose_tests import faults  # noqa: E402
from compose_tests import gauntlet  # noqa: E402
from compose_tests import basic  # noqa: E402
from compose_tests import retry  # noqa: E402
from compose_tests import members  # noqa: E402
from compose_tests import blocks  # noqa: E402
from compose_tests import commands  # noqa: E402
from compose_tests import truth  # noqa: E402
from compose_tests import files  # noqa: E402
from compose_tests import database  # noqa: E402
from compose_tests import tables  # noqa: E402
from compose_tests import tools  # noqa: E402
from compose_tests import environment  # noqa: E402
from compose_tests import text  # noqa: E402
from compose_tests import names  # noqa: E402
from compose_tests import lines  # noqa: E402
from compose_tests import secrets  # noqa: E402
from compose_tests import users  # noqa: E402
from compose_tests import watch  # noqa: E402
from compose_tests import gate as gate_module  # noqa: E402
from compose_tests.sweep import sweep  # noqa: E402
from compose_tests.sync import example_sync, stored_example_runs  # noqa: E402
from compose_tests.reader_cases import reader_cases  # noqa: E402
from compose_tests.gate import gate  # noqa: E402
from compose_tests.listen import listen_nested_proof  # noqa: E402
from compose_tests.parity import command_choose_parity  # noqa: E402

SOURCE_PATHS = (
    Path(__file__).resolve(),
    Path(common.__file__).resolve(),
    Path(sweep_module.__file__).resolve(),
    Path(sync_module.__file__).resolve(),
    Path(reader_cases_module.__file__).resolve(),
    Path(gate_module.__file__).resolve(),
    Path(listen.__file__).resolve(),
    Path(parity.__file__).resolve(),
    Path(process.__file__).resolve(),
    Path(mail.__file__).resolve(),
    Path(watch.__file__).resolve(),
    Path(consensus.__file__).resolve(),
    Path(decisions.__file__).resolve(),
    Path(fixtures.__file__).resolve(),
    Path(download.__file__).resolve(),
    Path(clock.__file__).resolve(),
    Path(held.__file__).resolve(),
    Path(limits.__file__).resolve(),
    Path(utility.__file__).resolve(),
    Path(flow.__file__).resolve(),
    Path(values.__file__).resolve(),
    Path(pending.__file__).resolve(),
    Path(examples.__file__).resolve(),
    Path(faults.__file__).resolve(),
    Path(gauntlet.__file__).resolve(),
    Path(basic.__file__).resolve(),
    Path(retry.__file__).resolve(),
    Path(members.__file__).resolve(),
    Path(blocks.__file__).resolve(),
    Path(commands.__file__).resolve(),
    Path(truth.__file__).resolve(),
    Path(files.__file__).resolve(),
    Path(database.__file__).resolve(),
    Path(tables.__file__).resolve(),
    Path(tools.__file__).resolve(),
    Path(environment.__file__).resolve(),
    Path(text.__file__).resolve(),
    Path(names.__file__).resolve(),
    Path(lines.__file__).resolve(),
    Path(secrets.__file__).resolve(),
    Path(users.__file__).resolve(),
)


RUN_PARTS = (
    ("basic", basic.opening),
    ("retry", retry.first),
    ("text", text.search_json),
    ("text", text.match_whole),
    ("retry", retry.nested),
    ("basic", basic.compiler_cases),
    ("text", text.transforms),
    ("members", members.lines),
    ("text", text.quoting),
    ("blocks", blocks.containment),
    ("names", names.choose),
    ("text", text.json),
    ("names", names.output),
    ("values", values.times),
    ("values", values.switches),
    ("retry", retry.quiet),
    ("commands", commands.propagation),
    ("truth", truth.choose),
    ("text", text.exact),
    ("process", process.start_stop),
    ("mail", mail.transport),
    ("watch", watch.paths),
    ("consensus", consensus.checks),
    ("decisions", decisions.d375),
    ("download", download.errors),
    ("decisions", decisions.d379_to_381),
    ("listen", listen.allocations),
    ("fixtures", fixtures.setup),
    ("watch", watch.pages),
    ("process", process.cleanup),
    ("download", download.progress),
    ("clock", clock.ticks),
    ("held", held.order),
    ("blocks", blocks.stops),
    ("lines", lines.counts),
    ("secrets", secrets.comparison),
    ("files", files.listing),
    ("environment", environment.commands),
    ("files", files.hash_config),
    ("files", files.find_copy_archive),
    ("tools", tools.documents),
    ("text", text.writes),
    ("held", held.rejections),
    ("database", database.rows),
    ("users", users.ids),
    ("download", download.missing),
    ("tables", tables.write),
    ("users", users.taken),
    ("values", values.written),
    ("values", values.utc),
    ("files", files.multi),
    ("tables", tables.columns),
    ("files", files.workdir),
    ("text", text.compact),
    ("download", download.after),
    ("names", names.phrase),
    ("watch", watch.page_example),
    ("files", files.protection),
    ("names", names.stored),
    ("lines", lines.sort_field),
    ("blocks", blocks.failed_path),
    ("tables", tables.cells),
    ("files", files.unpack),
    ("database", database.missing),
    ("pending", pending.history),
    ("examples", examples.listings),
    ("mail", mail.headers),
    ("listen", listen.stalls),
    ("gauntlet", gauntlet.runtime),
)


import compose  # noqa: E402
from check import check_node  # noqa: E402
from read import ReadError, read_listing  # noqa: E402


def runs(domain=None):
    fails = 0
    TOOL_SKIPS.clear()
    with tempfile.TemporaryDirectory(prefix="perform-compose-") as raw:
        folder = Path(raw)
        (folder / "notes.txt").write_text(NOTES)
        (folder / "date.txt").write_text("2020-01-02\n")
        (folder / "plain.txt").write_bytes(b"perform")
        if domain == "held":
            seed_row_json(folder)
        for _domain, part in RUN_PARTS:
            if domain is None or _domain == domain:
                fails += part(folder)
    print("runs failed", fails)
    if TOOL_SKIPS:
        print("SKIPPED (tool missing)", len(TOOL_SKIPS))
    return fails


def print_tree_state():
    """Name the commit, and say whether the work tree has uncommitted changes."""
    try:
        rev = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=10,
        )
        head = rev.stdout.strip() if rev.returncode == 0 else "unknown"
    except (OSError, subprocess.TimeoutExpired):
        head = "unknown"
    try:
        dirty = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=10,
        )
        changes = "uncommitted changes" if dirty.stdout.strip() else "clean"
    except (OSError, subprocess.TimeoutExpired):
        changes = "unknown"
    print("tree", head, changes)


def main(argv):
    allowed = ("--sweep", "--run", "--golden", "--gate")
    only_names = {domain for domain, _ in RUN_PARTS} | {
        "reader_cases",
        "sync",
        "sweep",
        "parity",
    }
    only = None
    if len(argv) == 3 and argv[1] == "--only" and argv[2] in only_names:
        only = argv[2]
    elif len(argv) > 2 or (len(argv) == 2 and argv[1] not in allowed):
        print(
            "usage: python3 compiler/compose_check.py [--sweep|--run|--golden|--gate]"
        )
        return 2
    mode = argv[1] if len(argv) > 1 else "both"
    print_tree_state()
    if only is not None:
        failed = 0
        if only == "reader_cases":
            failed += reader_cases()
        elif only == "sync":
            failed += example_sync(SOURCE_PATHS)
        elif only == "sweep":
            failed += sweep()
        elif only == "parity":
            failed += command_choose_parity()
        else:
            failed += runs(only)
            if only == "listen":
                failed += listen_nested_proof()
        if TOOL_SKIPS:
            print("FAILS", failed, "SKIPPED (tool missing)", len(TOOL_SKIPS))
        else:
            print("FAILS", failed)
        return 1 if failed else 0
    if mode == "--golden":
        import golden_check
        return golden_check.main(["--check"])
    if mode == "--gate":
        failed = gate(ROOT / "compiler" / "compose_tests" / "gate")
        print("FAILS", failed)
        return 1 if failed else 0
    failed = 0
    if mode in ("both", "--sweep", "--run"):
        failed += example_sync(SOURCE_PATHS)
    if mode in ("both", "--sweep", "--run"):
        failed += reader_cases()
    if mode in ("both", "--sweep"):
        failed += sweep()
    if mode in ("both", "--run"):
        failed += runs()
        failed += listen_nested_proof()
        failed += command_choose_parity()
    if TOOL_SKIPS:
        print("FAILS", failed, "SKIPPED (tool missing)", len(TOOL_SKIPS))
    else:
        print("FAILS", failed)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
