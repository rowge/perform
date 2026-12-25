#!/usr/bin/env python3
"""Single implementation registry for Perform v1 (75 ops).

Keyed by internal ID (1..75) and exact canonical operation name.
IDs are internal only; source files always use the complete English names.
Shared by reader/read.py, reader/check.py, and the compiler's specification checks.
"""

from dataclasses import dataclass

SPEC_SHA256 = "d90c1393e07442840537c8fa1878dc4a021274a6d461e0bee6e79ed0d363952f"


@dataclass(frozen=True)
class OpSpec:
    id: int
    name: str
    from_ok: bool
    result: str           # "v", "a", "p", "b", "q", "x", "a/q", "v/a"
    signature: str
    min_children: int
    max_children: int | None
    testable: bool = True
    can_reject: bool = True
    dangerous: bool = False
    unstable: bool = False
    tools: tuple[str, ...] = ()
    effects: str = "pure"  # pure | read | write | exec | net | db | control | structural


NUMERIC_ORDERS: tuple[str, ...] = ("smallest first", "largest first")

OPERATIONS: tuple[OpSpec, ...] = (
    OpSpec(1, "choose", False, "b", "choice-A / choice-B", 5, None, effects="control"),
    OpSpec(2, "repeat", False, "v", "V+ S+", 2, None, effects="control"),
    OpSpec(3, "stop", False, "x", "EMPTY", 0, 0, testable=False, can_reject=False, effects="control"),
    OpSpec(4, "name a value", False, "p", "N [V]", 1, 2, effects="control"),
    OpSpec(5, "compare", False, "v", "O O relation", 3, 3, can_reject=False, effects="pure"),
    OpSpec(6, "hand back a result", False, "v", "V+", 1, None, effects="write"),
    OpSpec(7, "read a file", False, "v", "P / standard input", 1, 1, effects="read"),
    OpSpec(8, "write a file", False, "a", "P V* / exact bytes P V", 1, None, effects="write"),
    OpSpec(9, "append", False, "a", "P V+", 2, None, effects="write"),
    OpSpec(10, "list a directory", False, "v", "P", 1, 1, effects="read"),
    OpSpec(11, "find files by name", False, "v", "[P] V", 1, 2, effects="read"),
    OpSpec(12, "move, copy, or delete", False, "a/q", "delete P / (move / copy) P [the folder] P [replace]", 2, 5, dangerous=True, effects="write"),
    OpSpec(13, "search text", True, "v", "V+ [search-name]", 1, None, effects="pure"),
    OpSpec(14, "replace text", True, "v", "[in place] V+ --- V*", 2, None, effects="write"),
    OpSpec(15, "split and join lines", False, "v", "V V+ / V+ --- V", 2, None, effects="pure"),
    OpSpec(16, "read JSON", True, "v", "EMPTY / P / lines [P]", 0, 2, effects="read"),
    OpSpec(17, "write JSON", True, "v", "[lines] P", 1, 2, effects="write"),
    OpSpec(18, "get one field", True, "v", "V", 1, 1, effects="pure"),
    OpSpec(19, "current time", False, "v", "[V]", 0, 1, unstable=True, effects="read"),
    OpSpec(20, "wait", False, "a", "V", 1, 1, effects="exec"),
    OpSpec(21, "how long something took", False, "v", "S", 1, 1, effects="control"),
    OpSpec(22, "HTTP request", False, "v", "method V U pair* [read JSON step]", 3, None, tools=("curl",), effects="net"),
    OpSpec(23, "run a command", False, "v", "cmd", 1, None, effects="exec"),
    OpSpec(24, "environment", False, "x", "env-line+", 1, None, testable=False, can_reject=False, effects="structural"),
    OpSpec(25, "working directory", False, "v", "P", 1, 1, effects="write"),
    OpSpec(26, "count", True, "v", "[Q]", 0, 1, effects="pure"),
    OpSpec(27, "new user id", False, "v", "V V R", 3, 3, effects="pure"),
    OpSpec(28, "fail with a short message", False, "x", "V+", 1, None, testable=True, can_reject=True, effects="control"),
    OpSpec(29, "retry a step", False, "b", "[Z] [quiet failure] S", 1, 3, effects="control"),
    OpSpec(30, "do several at once", False, "v", "U repeat-step", 2, 2, effects="control"),
    OpSpec(31, "do several in order and stop at the first failure", False, "b", "S+", 1, None, effects="control"),
    OpSpec(32, "watch a path", False, "x", "U P S+", 3, None, testable=False, dangerous=True, effects="control"),
    OpSpec(33, "match a pattern", False, "v", "(search / whole) V V [each line]", 3, 4, effects="pure"),
    OpSpec(34, "read a table", False, "v", "P / column V V", 1, 3, effects="read"),
    OpSpec(35, "write a table", False, "v", "columns P V+ / P V+", 2, None, effects="write"),
    OpSpec(36, "read a config file", False, "v", "P V", 2, 2, effects="read"),
    OpSpec(37, "format a time", True, "v", "V", 1, 1, effects="pure"),
    OpSpec(38, "listen for HTTP", False, "x", "U route+", 4, None, testable=False, dangerous=True, effects="net"),
    OpSpec(39, "download to a file", False, "a", "V P U", 3, 3, tools=("curl",), effects="net"),
    OpSpec(40, "start a command and leave it running", False, "a", "cmd", 1, None, dangerous=True, effects="exec"),
    OpSpec(41, "stop a running command", False, "a", "EMPTY", 0, 0, effects="exec"),
    OpSpec(42, "save a row", False, "v", "P V pair+", 4, None, tools=("sqlite3",), effects="db"),
    OpSpec(43, "find a row", False, "v", "P V pair", 4, 4, tools=("sqlite3",), effects="db"),
    OpSpec(44, "change a row", False, "v", "P V pair pair+", 6, None, tools=("sqlite3",), effects="db"),
    OpSpec(45, "delete a row", False, "a", "P V pair", 4, 4, tools=("sqlite3",), effects="db"),
    OpSpec(46, "random number", False, "v", "U", 1, 1, unstable=True, effects="pure"),
    OpSpec(47, "math", False, "v", "O O arithmetic", 3, 3, effects="pure"),
    OpSpec(48, "hash", False, "v", "P", 1, 1, effects="read"),
    OpSpec(49, "compare a secret", False, "v", "R R", 2, 2, effects="pure"),
    OpSpec(50, "random token", False, "v", "U V", 2, 2, unstable=True, effects="pure"),
    OpSpec(51, "send mail", False, "a", "V V V V R --- V+", 7, None, dangerous=True, tools=("curl",), effects="net"),
    OpSpec(52, "read the text of a web page", False, "v", "V U", 2, 2, tools=("lynx",), effects="net"),
    OpSpec(53, "zip and unzip", False, "a", "(zip / unzip) P P", 3, 3, tools=("tar",), effects="write"),
    OpSpec(54, "read the text of a PDF", False, "v", "P [U U]", 1, 3, tools=("pdftotext",), effects="read"),
    OpSpec(55, "resize an image", False, "v", "P P U U", 4, 4, tools=("magick",), effects="write"),
    OpSpec(56, "raise privileges", False, "a", "V V*", 1, None, dangerous=True, effects="exec"),
    OpSpec(57, "program arguments", False, "v/a", "EMPTY / switch+", 0, None, effects="read"),
    OpSpec(58, "find files by age", False, "v", "[P] (older than / newer than) V [strict walk]", 2, 4, effects="read"),
    OpSpec(59, "find files by size", False, "v", "[P] (larger than / smaller than) V", 2, 3, effects="read"),
    OpSpec(60, "find files by permission", False, "v", "[P] permission", 1, 2, effects="read"),
    OpSpec(61, "sort lines", True, "v", f"a to z / z to a / ({' / '.join(NUMERIC_ORDERS)}) [delimiter field-number]", 1, 3, effects="pure"),
    OpSpec(62, "drop repeated lines", True, "v", "EMPTY", 0, 0, effects="pure"),
    OpSpec(63, "take a field", True, "v", "D U", 2, 2, effects="pure"),
    OpSpec(64, "keep lines", True, "v", "(first / last) Z / where field D U V / require fields D U", 2, 4, effects="pure"),
    OpSpec(65, "read a written time", False, "v", "V", 1, 1, effects="pure"),
    OpSpec(66, "change a time", False, "v", "O (add / subtract) V", 3, 3, effects="pure"),
    OpSpec(67, "count each group", True, "v", "EMPTY", 0, 0, effects="pure"),
    OpSpec(68, "watch a page", False, "x", "U V S+", 3, None, testable=False, dangerous=True, tools=("lynx",), effects="net"),
    OpSpec(69, "clock", False, "x", "schedule [V] S+", 2, None, testable=False, dangerous=True, effects="control"),
    OpSpec(70, "file exists", False, "v", "P", 1, 1, effects="read"),
    OpSpec(71, "same file contents", False, "v", "P P [second may be missing] [require separate files]", 2, 4, effects="read"),
    OpSpec(72, "join path", False, "v", "P P+", 2, None, effects="pure"),
    OpSpec(73, "file name", True, "v", "EMPTY", 0, 0, effects="pure"),
    OpSpec(74, "parent folder", True, "v", "EMPTY", 0, 0, effects="pure"),
    OpSpec(75, "relative path", True, "v", "P", 1, 1, effects="pure"),
)

BY_ID: dict[int, OpSpec] = {op.id: op for op in OPERATIONS}
BY_NAME: dict[str, OpSpec] = {op.name: op for op in OPERATIONS}
PHRASE_STEPS: dict[int, str] = {op.id: op.name for op in OPERATIONS}
OPERATIONS_BY_LONGEST_NAME: tuple[OpSpec, ...] = tuple(
    sorted(OPERATIONS, key=lambda op: (-len(op.name), op.id))
)

FROM_PERMITTED: frozenset[int] = frozenset(op.id for op in OPERATIONS if op.from_ok)
DANGEROUS_IDS: frozenset[int] = frozenset(op.id for op in OPERATIONS if op.dangerous)
UNSTABLE_IDS: frozenset[int] = frozenset(op.id for op in OPERATIONS if op.unstable)
OP_TOOLS: dict[int, tuple[str, ...]] = {op.id: op.tools for op in OPERATIONS if op.tools}

# Exact §C1 reserved-name set (21 terminals).
RESERVED_NAMES: frozenset[str] = frozenset({
    "as", "from", "last", "nothing", "spaces", "lines",
    "column", "columns", "first", "label",
    "choose", "repeat", "stop", "compare", "append",
    "environment", "count", "wait", "math", "hash", "clock",
})

# Exact §C1 separators.
SEPARATORS: frozenset[str] = frozenset({
    "---", "--- on success", "--- on missing", "--- on error",
})

# Exact §C1 word sets.
RELATIONS: tuple[str, ...] = (
    "equal",
    "not equal",
    "less than",
    "greater than",
    "less than or equal",
    "greater than or equal",
)

ARITHMETIC: tuple[str, ...] = (
    "add",
    "subtract",
    "multiply",
    "divide",
    "modulo",
    "least",
    "greatest",
)

PERMISSIONS: tuple[str, ...] = (
    "owner can read",
    "owner can write",
    "owner can run",
    "others can read",
    "others can write",
    "others can run",
)

METHODS: tuple[str, ...] = ("GET", "POST")
WEEKDAYS: tuple[str, ...] = (
    "Monday", "Tuesday", "Wednesday", "Thursday",
    "Friday", "Saturday", "Sunday",
)
INTERVAL_UNITS: tuple[str, ...] = (
    "second", "seconds", "minute", "minutes", "hour", "hours",
)
SPAN_UNITS: dict[str, int] = {
    "second": 1, "seconds": 1,
    "minute": 60, "minutes": 60,
    "hour": 3600, "hours": 3600,
    "day": 86400, "days": 86400,
    "week": 604800, "weeks": 604800,
}
SIZE_UNITS: dict[str, int] = {
    "bytes": 1,
    "KB": 1024,
    "MB": 1024 * 1024,
    "GB": 1024 * 1024 * 1024,
}

CONTROLS: frozenset[str] = frozenset({"command status", "block failed"})

FIXED_LINES: frozenset[str] = frozenset(
    set(RELATIONS)
    | set(ARITHMETIC)
    | set(PERMISSIONS)
    | set(METHODS)
    | set(NUMERIC_ORDERS)
    | {
        "a to z", "z to a", "spaces", "first", "last",
        "lines", "column", "columns", "row", "minimal quotes", "search", "whole",
        "each line", "where field", "require fields",
        "move", "copy", "delete", "the folder", "replace", "zip", "unzip",
        "older than", "newer than", "larger than", "smaller than",
        "in place", "standard input", "exact bytes", "strict walk",
        "second may be missing", "require separate files", "quiet failure",
        "type string", "type number", "type boolean", "type array",
        "type object", "type null",
        "nothing",
    }
)

# Exact §I4 reserved binary switches.
RESERVED_SWITCHES: frozenset[str] = frozenset({
    "-h", "-t", "-a", "--help", "--tree", "--about",
})

# Exact §F1/§F2 closed set of ops whose missing outcome is silent with on missing.
ON_MISSING_ALLOWED: frozenset[int] = frozenset({7})

# Exact §E2 operations whose child arguments require an actual stored name (R).
# Mapped as op_id -> tuple of 0-based child indices (when non-from).
STORED_NAME_CHILDREN: dict[int, tuple[int, ...]] = {
    27: (2,),     # new user id: V V R
    49: (0, 1),   # compare a secret: R R
    51: (4,),     # send mail: V V V V R --- V+
}

# Exact §H2 tests that preserve incoming live file state on success.
LIVE_FILE_PRESERVING_TESTS: frozenset[int] = frozenset({5, 13, 26})
