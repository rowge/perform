#!/usr/bin/env python3
"""Check that the live docs cover every step and every old constraint.

The live docs are LANGUAGE.md, RULES.md, PLAN.md, README.md, and AGENTS.md.
The spec is LANGUAGE.md and RULES.md. DECISIONS.md and archive/ are history.
This script does not edit them.

Each Fails paragraph names the lines a step writes. A backticked failure
message must appear in the C runtime. A message that adds a path, a status
number, or a step name may match by its fixed prefix. A compiler line in
that paragraph is checked in the compiler, because no binary is written.
"""

import hashlib
import os
from collections import Counter
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIVE = ["LANGUAGE.md", "RULES.md", "PLAN.md", "README.md", "AGENTS.md"]
INTERNAL_DOCS = {"PLAN.md", "AGENTS.md"}
MOVED = [
    "TOKENS.md",
    "JOBS.md",
    "SPELLINGS.md",
    "CONSTRAINTS.md",
    "BOARD.md",
    "PHASE2.md",
    "PHASE3.md",
    "PHASE4.md",
    "PHASE5.md",
    "PHASE9.md",
]
RETIRED = "a tree the compiler already lowers stays that program"
RUNTIME = ["compiler/companion.c", "compiler/compose_runtime.c"]
COMPILER = ["compiler/compose.py", "compiler/compile.py"]
RUNTIME_INCLUDE = re.compile(r'^#include "runtime/([a-z_]+)\.inc"$')
# The checker shape is the same on every step. It is not one runtime line.
BOILERPLATE = {"line ", ": "}
INTRODUCED = re.compile(
    r"(?:writes|write|reasons are|reasons start|reason is)\s*$"
)


def continues_message(between):
    """True when this backtick keeps listing the same written line."""
    text = between.strip()
    if "." in text or "`" in text:
        return False
    core = re.sub(
        r"\b(plus the [a-z ]+|the name|the line number|and|or)\b", "", text
    )
    core = re.sub(r"[, ]", "", core)
    return core == ""


def failure_messages(language):
    """Each backticked failure line in a Fails paragraph, with its section."""
    found = []
    section = None
    for line in language.splitlines():
        head = re.match(r"^## (\d+)\. (.+)$", line)
        if head:
            section = f"{head.group(1)}. {head.group(2)}"
            continue
        if section is None or not line.startswith("**Fails.**"):
            continue
        listing = False
        pos = 0
        for match in re.finditer(r"`([^`]*)`", line):
            between = line[pos:match.start()]
            text = match.group(1)
            if INTRODUCED.search(between):
                listing = True
                if text not in BOILERPLATE:
                    found.append((section, text))
            elif listing and continues_message(between):
                if text not in BOILERPLATE:
                    found.append((section, text))
            else:
                listing = False
            pos = match.end()
    return found


LOCKED_MSG_KEYS = (
    "could not ",
    "expected a whole number",
    "is not set",
    "name is empty",
    "has an empty value",
    "already has one running",
    "finished with status",
    "was stopped by a signal",
    "found more than one row",
    "does not list ",
    "repeats ",
    "is missing a word after ",
    "does not take ",
    "requires a regular file",
    "requires separate files",
    "detected a change in ",
    "requires a relative component",
    "requires a final component",
    "requires matching path types",
    "is outside the base",
    "cannot follow a symbolic link in ",
    "cannot use a parent component",
)

SHARED_SECTIONS = {"E1", "J2", "J4"}
REQUIRED_SHARED_MESSAGES = (
    "OP could not use ROLE",
    "read a file could not read standard input",
    "find files by age could not read P",
    "find files by age could not inspect P",
    "find files by age could not represent a path",
    "sort lines expected a whole number in field K of input row R",
    "sort lines expected a whole number in input row R",
)
def _default_locked_spec():
    env_path = os.environ.get("PERFORM_LOCKED_SPEC")
    if env_path:
        return Path(env_path)
    for cand in (
        ROOT / "per47-v1-spec-LOCKED-r4.md",
        Path("/tmp/per47-v1-spec-LOCKED-r4.md"),
        Path("/tmp/per47-review/per47-v1-spec-LOCKED-r4.md"),
        Path("/tmp/per47-r5/per47-v1-spec-LOCKED-r4.md"),
    ):
        if cand.is_file():
            return cand
    return Path("/tmp/per47-review/per47-v1-spec-LOCKED-r4.md")


DEFAULT_LOCKED_SPEC = _default_locked_spec()
LOCKED_C_SHA256 = "d2cc0e8db2966248e93ed87e6c02ced8cdf6c429b0934b41249529d22a56b6b9"


def check_locked_source_grammar(spec_text):
    """Keep every normative source-layout and grammar rule in locked §C fixed."""
    match = re.search(
        r"(?ms)^## C\. Source grammar and layout\n.*?(?=^## D\.)",
        spec_text.replace("\r\n", "\n"),
    )
    if match is None or hashlib.sha256(match.group().encode()).hexdigest() != LOCKED_C_SHA256:
        return "locked spec §C source grammar and layout differs from the approved rules"
    return None


def locked_failure_messages(locked_text):
    """Extract backticked failure messages from §§E1, J2, J4 and ## 1..75 of the locked v1 spec."""
    found = []
    seen = set()
    section = None
    in_sec = False
    is_shared = False
    bt_re = re.compile(r"`([^`]+)`")
    for line in locked_text.splitlines():
        head = re.match(r"^## (\d+)\. (.+)$", line)
        if head:
            section = f"{head.group(1)}. {head.group(2)}"
            in_sec = True
            is_shared = False
            continue
        sub = re.match(r"^### ([A-Z]\d+)\. (.+)$", line)
        if sub:
            if sub.group(1) in SHARED_SECTIONS:
                section = f"{sub.group(1)}. {sub.group(2)}"
                in_sec = True
                is_shared = True
            else:
                in_sec = False
                is_shared = False
                section = None
            continue
        if line.startswith("## ") and not head:
            in_sec = False
            is_shared = False
            section = None
            continue
        if not in_sec:
            continue
        op_name = section.split(". ", 1)[1] if not is_shared else None
        prefix_mode = (
            op_name is not None
            and (
                f"Prefix each of these reasons with `{op_name}`" in line
                or f"with `{op_name}` and a space" in line
            )
        )
        # Skip illustrative prose examples (e.g. "For example, ... field 1 of input row 42").
        scan_line = line.split("For example,", 1)[0] if is_shared else line
        for match in bt_re.finditer(scan_line):
            text = match.group(1)
            if op_name is not None and text == op_name:
                continue
            if any(key in text for key in LOCKED_MSG_KEYS):
                if prefix_mode and not text.startswith(op_name + " "):
                    msg = f"{op_name} {text}"
                else:
                    msg = text
                key = (section, msg)
                if key not in seen:
                    seen.add(key)
                    found.append(key)
    return found


def locked_message_is_written(message, runtime, compiler, names):
    """Match a locked-spec failure message template (with P/N/R/K/V/A/C/W placeholders)."""
    if message == "OP could not use ROLE":
        return "could not use " in runtime
    if message == "sort lines expected a whole number in field K of input row R":
        return "sort lines expected a whole number in field %lld of input row %zu" in runtime
    if message == "sort lines expected a whole number in input row R":
        return "sort lines expected a whole number in input row %zu" in runtime
    norm = re.sub(r" (?:P|N|R|K|V|A|C|W)$", " ", message)
    if message_is_written(norm, runtime, compiler, names):
        return True
    if message_is_written(message, runtime, compiler, names):
        return True
    parts = [p for p in re.split(r" (?:P|N|R|K|V|A|C|W) ", message) if p]
    if len(parts) >= 2 and all(p in runtime for p in parts):
        return True
    if (
        message == "run a command finished with status N C"
        and "run a command finished with status %s " in runtime
    ):
        return True
    if (
        message == "stop a running command could not stop the running command"
        and "stop a running command could not stop " in runtime
        and '"the running command"' in runtime
    ):
        return True
    return False


def read_sources(names):
    return "".join(
        (ROOT / name).read_text(encoding="utf-8") for name in names
    )


def read_runtime():
    """Read companion.c, expanding runtime includes in place, then compose_runtime.c."""
    companion = (ROOT / "compiler" / "companion.c").read_text(encoding="utf-8")
    pieces = []
    seen = set()
    runtime_dir = ROOT / "compiler" / "runtime"
    for line in companion.splitlines(keepends=True):
        match = RUNTIME_INCLUDE.match(line.rstrip("\n"))
        if match is None:
            pieces.append(line)
            continue
        name = match.group(1)
        if name in seen:
            raise SystemExit(f"duplicate runtime include: {name}.inc")
        seen.add(name)
        path = runtime_dir / f"{name}.inc"
        if not path.is_file():
            raise SystemExit(f"missing runtime include: {path}")
        pieces.append(path.read_text(encoding="utf-8"))
    pieces.append((ROOT / "compiler" / "compose_runtime.c").read_text(encoding="utf-8"))
    return "".join(pieces)


def message_is_written(message, runtime, compiler, names):
    """True when the runtime or the compiler writes this documented line.

    An exact string matches as written. A dynamic line matches by the
    fixed prefix the code writes, plus the piece the code fills in:
    the status number N, the step name after "could not run", or the
    step name inside the compiler's "cannot lower" line.
    """
    if message in runtime or message in compiler:
        return True
    stripped = message.strip()
    if stripped.endswith(" N"):
        prefix = stripped[: -len("N")]
        if prefix.endswith("status ") and (
            prefix in runtime or prefix in compiler
        ):
            return True
    for name in names:
        if stripped.endswith(f"could not run {name}"):
            prefix = stripped[: -len(name)]
            if prefix.endswith("could not run ") and prefix in runtime:
                return True
        marker = f"cannot lower {name}. "
        if marker not in stripped:
            continue
        at = stripped.find(marker)
        prefix = stripped[: at + len("cannot lower ")]
        rest = stripped[at + len(marker) :]
        if prefix in compiler and rest in compiler:
            return True
    return False


def main():
    problems = []
    reader_dir = str(ROOT / "reader")
    if reader_dir not in sys.path:
        sys.path.insert(0, reader_dir)
    import registry as _registry
    import check as _check

    front_end_only = False
    strict_mode = False
    locked_spec = DEFAULT_LOCKED_SPEC
    args = sys.argv[1:]
    idx = 0
    while idx < len(args):
        arg = args[idx]
        if arg == "--front-end":
            front_end_only = True
        elif arg == "--strict":
            strict_mode = True
        elif arg == "--spec":
            if idx + 1 >= len(args):
                print("SPEC CHECK FAILED\n--spec requires a file path")
                return 1
            idx += 1
            locked_spec = Path(args[idx])
        elif arg.startswith("--spec="):
            locked_spec = Path(arg.split("=", 1)[1])
        else:
            print(f"SPEC CHECK FAILED\nunknown argument: {arg}")
            return 1
        idx += 1

    language = (ROOT / "LANGUAGE.md").read_text(encoding="utf-8")
    # LANGUAGE.md's 75-row ID table is checked independently by test_c.py
    # (test_language_inventory_matches_headings_and_dispatch); compare
    # reader/registry.py against the locked spec file here.
    table = {op.id: op.name for op in _registry.OPERATIONS}
    locked_text = None
    if not locked_spec.is_file() and locked_spec != DEFAULT_LOCKED_SPEC:
        problems.append(
            f"locked spec file not found: {locked_spec} "
            "(pass --spec <path> or set PERFORM_LOCKED_SPEC=<path>)"
        )
    elif not locked_spec.is_file():
        # The default locked spec is internal. Compare against it only when it is present.
        locked_text = None
    else:
        locked_text = locked_spec.read_text(encoding="utf-8")
        grammar_problem = check_locked_source_grammar(locked_text)
        if grammar_problem:
            problems.append(grammar_problem)
        spec_table = {}
        in_ops = False
        for line in locked_text.splitlines():
            if line.startswith("| 1 | choose |"):
                in_ops = True
            if in_ops:
                if not line.startswith("|"):
                    break
                cells = [cell.strip() for cell in line.strip("|").split("|")]
                if len(cells) >= 2 and cells[0].isdigit():
                    spec_table[int(cells[0])] = cells[1].strip("`")
        if not spec_table:
            problems.append(f"no operation table extracted from locked spec: {locked_spec}")
        elif spec_table != table:
            missing = sorted(set(spec_table) - set(table))
            extra = sorted(set(table) - set(spec_table))
            drifted = sorted(n for n in set(spec_table) & set(table) if spec_table[n] != table[n])
            problems.append(
                f"reader/registry.py differs from locked spec table: "
                f"missing {missing}, extra {extra}, drifted {drifted}"
            )
    expected_ids = list(range(1, 76))
    if sorted(table) != expected_ids:
        problems.append(f"operation table is {sorted(table)}, expected 1 through 75")
    heading_pairs = [(int(num), name) for num, name in re.findall(r"^## (\d+)\. (.+)$", language, re.M)]
    heads = dict(heading_pairs)
    head_counts = Counter(num for num, _ in heading_pairs)
    for number in expected_ids:
        if head_counts[number] > 1:
            problems.append(f"LANGUAGE.md duplicate numbered section {number}: {head_counts[number]} headings")
    if locked_text is not None:
        locked_heads = Counter(int(num) for num, _ in re.findall(r"^## (\d+)\.\s+(.+)$", locked_text, re.M))
        for number in expected_ids:
            if not locked_heads[number]:
                problems.append(f"locked spec missing numbered section {number}: {heads.get(number, table.get(number))}")
            elif locked_heads[number] > 1:
                problems.append(f"locked spec duplicate numbered section {number}: {locked_heads[number]} headings")
    if sorted(heads) != expected_ids:
        problems.append(f"section headings are {sorted(heads)}, expected 1 through 75")
    for number in expected_ids:
        if number not in heads:
            problems.append(f"missing section for token {number}")
        elif heads[number] != table.get(number):
            problems.append(
                f"section {number} is {heads.get(number)!r}, "
                f"table says {table.get(number)!r}"
            )

    archive_path = ROOT / "archive" / "CONSTRAINTS.md"
    archive = archive_path.read_text(encoding="utf-8") if archive_path.is_file() else ""
    mapped = {}
    for line in archive.splitlines():
        match = re.match(r"^\| (C\d+) \| (.+) \|$", line)
        if match:
            mapped[match.group(1)] = match.group(2).strip()
    bullets = set(re.findall(r"^- \*\*(C\d+)\.\*\* ", archive, re.M))
    if archive_path.is_file() and set(mapped) != bullets:
        problems.append(
            "table "
            + ", ".join(sorted(set(mapped) - bullets, key=lambda s: int(s[1:])))
            + " vs bullets "
            + ", ".join(sorted(bullets - set(mapped), key=lambda s: int(s[1:])))
        )
    if "C81" in mapped or "C81" in bullets:
        problems.append("C81 is a gap and must not be mapped")

    def headings(name):
        return {
            line[3:].strip()
            for line in (ROOT / name).read_text(encoding="utf-8").splitlines()
            if line.startswith("## ")
        }

    known = {
        "LANGUAGE.md": headings("LANGUAGE.md") | {"the opening"},
        "RULES.md": headings("RULES.md"),
        "PLAN.md": headings("PLAN.md") if (ROOT / "PLAN.md").is_file() else set(),
    }
    retired = 0
    legacy_headings = "## The vocabulary" in (ROOT / "LANGUAGE.md").read_text(encoding="utf-8")
    for number, where in sorted(mapped.items(), key=lambda item: int(item[0][1:])):
        if not where:
            problems.append(f"{number} maps nowhere")
        elif where == "retired with V1":
            retired += 1
        elif not any(name in where for name in ("LANGUAGE.md", "RULES.md", "PLAN.md")):
            problems.append(f"{number} does not name a spec file: {where}")
        elif legacy_headings:
            file_name, rest = where.split(", ", 1)
            section = rest.split(". The ", 1)[0].strip()
            if file_name not in known or section not in known[file_name]:
                problems.append(f"{number} points at {file_name}, {section}")

    phrase = dict(_check.PHRASE_STEPS)
    if phrase != table:
        missing = sorted(set(table) - set(phrase))
        extra = sorted(set(phrase) - set(table))
        drifted = sorted(n for n in set(table) & set(phrase) if table[n] != phrase[n])
        problems.append(
            "PHRASE_STEPS differs from the token table: "
            f"missing {missing}, extra {extra}, drifted {drifted}"
        )

    # Check composer and C runtime dispatch sets (no placeholder dispatch allowed).
    import ast as _ast
    compose_dispatch = set()
    compose_tree = _ast.parse((ROOT / "compiler" / "compose.py").read_text(encoding="utf-8"))
    for stmt in compose_tree.body:
        if isinstance(stmt, _ast.Assign) and any(
            isinstance(t, _ast.Name) and t.id in ("LEAVES", "CONTAINERS") for t in stmt.targets
        ):
            val = _ast.literal_eval(stmt.value)
            compose_dispatch.update(val)
    c_src = (ROOT / "compiler" / "compose_runtime.c").read_text(encoding="utf-8")
    rs_start = c_src.find("static void run_step_inner(")
    rs_end = c_src.find("\nstatic ", rs_start + 10) if rs_start != -1 else -1
    rs_body = c_src[rs_start:rs_end] if rs_start != -1 and rs_end != -1 else ""
    sw_start = rs_body.find("switch (step->token)")
    c_dispatch = {
        int(m) for m in re.findall(r"^    case (\d+):", rs_body[sw_start:], re.M)
    } if sw_start != -1 else set()
    if not front_end_only:
        if sorted(compose_dispatch) != expected_ids:
            missing = sorted(set(expected_ids) - compose_dispatch)
            extra = sorted(compose_dispatch - set(expected_ids))
            problems.append(
                f"compiler/compose.py dispatch differs from 1..75: missing {missing}, extra {extra}"
            )
        if sorted(c_dispatch) != expected_ids:
            missing = sorted(set(expected_ids) - c_dispatch)
            extra = sorted(c_dispatch - set(expected_ids))
            problems.append(
                f"compiler/compose_runtime.c dispatch differs from 1..75: missing {missing}, extra {extra}"
            )
    else:
        extra_compose = sorted(compose_dispatch - set(expected_ids))
        extra_c = sorted(c_dispatch - set(expected_ids))
        if extra_compose:
            problems.append(f"compiler/compose.py has unknown IDs: {extra_compose}")
        if extra_c:
            problems.append(f"compiler/compose_runtime.c has unknown IDs: {extra_c}")

    decisions_path = ROOT / "DECISIONS.md"
    if decisions_path.is_file():
        decisions = decisions_path.read_text(encoding="utf-8")
        have = set(re.findall(r"^### D(\d+)\.", decisions, re.M))
        for name in LIVE:
            if name in INTERNAL_DOCS and not (ROOT / name).is_file():
                continue
            text = (ROOT / name).read_text(encoding="utf-8")
            for num in sorted(set(re.findall(r"\bD(\d+)\b", text)), key=int):
                if num not in have:
                    problems.append(f"{name} cites D{num}, which has no decision")

    for name in LIVE:
        if name in INTERNAL_DOCS and not (ROOT / name).is_file():
            continue
        text = (ROOT / name).read_text(encoding="utf-8")
        if RETIRED in text.lower():
            problems.append(f"{name} states the retired exact-tree rule")
        for moved in MOVED:
            for match in re.finditer(re.escape(moved), text):
                start = match.start()
                prefix = text[max(0, start - len("archive/")) : start]
                if prefix != "archive/":
                    problems.append(f"{name} points at {moved}")

    runtime = read_runtime()
    compiler = read_sources(COMPILER)
    names = list(table.values())
    documented = failure_messages(language)
    use_locked_msgs = False
    if not documented and locked_text is not None:
        documented = locked_failure_messages(locked_text)
        use_locked_msgs = True
    if not documented and (locked_text is not None or locked_spec.is_file() or locked_spec != DEFAULT_LOCKED_SPEC):
        problems.append("no failure messages extracted from spec (expected > 0)")
    checker = locked_message_is_written if use_locked_msgs else message_is_written
    if use_locked_msgs:
        doc_msgs = {msg for _, msg in documented}
        for req in REQUIRED_SHARED_MESSAGES:
            if req not in doc_msgs:
                problems.append(
                    f"locked spec extraction missing required shared message `{req}`"
                )
    for section, message in documented:
        sec_head = section.split(".", 1)[0]
        if front_end_only and sec_head.isdigit() and int(sec_head) >= 70:
            continue
        if checker(message, runtime, compiler, names):
            continue
        problems.append(
            f"{section} documents `{message}`, which the program does not write"
        )
    if strict_mode and not use_locked_msgs and not legacy_headings:
        problems.append("--strict requires locked spec failure message verification")

    if problems:
        print("SPEC CHECK FAILED")
        for problem in problems:
            print(problem)
        return 1
    print(
        f"SPEC CHECK OK sections {len(heads)} "
        f"constraints {len(mapped)} retired {retired} "
        f"live {len(mapped) - retired} "
        f"messages {len(documented)}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
