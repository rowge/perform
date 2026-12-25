#!/usr/bin/env python3
"""Encode checked Perform v1 trees as §K2 P906 plans.

Single composition path: accepts the checked tree and canonical slot spelling
table from reader/check.py, compacts slots densely in ascending order, validates
every §K2 field and range before emitting bytes, and rejects unsupported
operations on their source line before linking.
"""

import re
import sys
from pathlib import Path

_READER = Path(__file__).resolve().parent.parent / "reader"
if str(_READER) not in sys.path:
    sys.path.insert(0, str(_READER))
from check import is_quoted, line_text  # noqa: E402
from registry import BY_ID  # noqa: E402

MAGIC = b"P906"
U32_MAX = 0xFFFFFFFF
_IDENT_RE = re.compile(rb"^[A-Za-z_][A-Za-z0-9_]*$")

# Implemented runtime dispatch sets (ops 1..75).
LEAVES = {
    3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20,
    22, 24, 25, 26, 27, 28, 33, 34, 35, 36, 37, 39, 41, 42, 43, 44, 45,
    46, 47, 48, 49, 50, 51, 52, 53, 54, 55, 56, 57, 58, 59, 60, 61,
    62, 63, 64, 65, 66, 67, 70, 71, 72, 73, 74, 75,
}
CONTAINERS = {1, 2, 21, 23, 29, 30, 31, 32, 38, 40, 68, 69}
IMPLEMENTED_OPS = LEAVES | CONTAINERS

# §K2 separator labels
SEP_LABELS = {
    "---": 0,
    "--- on success": 1,
    "--- on missing": 2,
    "--- on error": 3,
}

# §K2 operand tags
TAG_QUOTED = 1
TAG_NUMBER = 2
TAG_LAST = 3
TAG_MEMBER = 4
TAG_STORED = 5
TAG_STATUS = 6
TAG_BLOCK_FAILED = 7
TAG_FIXED = 8
TAG_DEST = 9
TAG_LABEL = 10

# §K2 roles (1..25)
ROLE_VALUE = 1
ROLE_PATH = 2
ROLE_WHOLE = 3
ROLE_POS = 4
ROLE_COUNT = 5
ROLE_DURATION = 6
ROLE_NAME = 7
ROLE_STORED_NAME = 8
ROLE_MARKER = 9
ROLE_EXPR = 10
ROLE_LABEL = 11
ROLE_SWITCH = 12
ROLE_MODE = 13
ROLE_ENV = 14
ROLE_SCHEDULE = 15
ROLE_SPAN = 16
ROLE_FORMAT = 17
ROLE_PATTERN = 18
ROLE_DELIM = 19
ROLE_JSON = 20
ROLE_ROW = 21
ROLE_GROUP = 22
ROLE_KEY = 23
ROLE_ZONE = 24
ROLE_DATE = 25

RESERVED_SLOT_NAMES = frozenset({
    "append", "as", "choose", "clock", "column", "columns", "compare",
    "count", "environment", "first", "from", "hash", "label", "last",
    "lines", "math", "nothing", "repeat", "spaces", "stop", "wait",
})


class PlanError(Exception):
    """Raised when a checked tree cannot be represented as a valid P906 plan."""


def ordinary_text(text):
    return line_text(text)


def _u8(value, label="field"):
    v = int(value)
    if v < 0 or v > 0xFF:
        raise PlanError(f"{label} out of u8 range: {v}")
    return bytes((v,))


def _u32(value, label="field"):
    v = int(value)
    if v < 0 or v > U32_MAX:
        raise PlanError(f"{label} out of u32 range: {v}")
    return v.to_bytes(4, "little")


def _blob(data, label="blob"):
    if not isinstance(data, (bytes, bytearray)):
        raise PlanError(f"{label} must be bytes")
    b = bytes(data)
    return _u32(len(b), f"{label} length") + b


def _phrase(node, tokens):
    op_id = node.get("op_id", node.get("number"))
    if tokens and op_id in tokens:
        return tokens[op_id]
    if op_id in BY_ID:
        return BY_ID[op_id].name
    return str(op_id)


def _error(node, tokens, detail=None):
    line_no = node.get("line", 1)
    phrase = _phrase(node, tokens)
    if detail:
        return f"line {line_no}: the compiler cannot lower {phrase} ({detail}). No binary is written."
    return f"line {line_no}: the compiler cannot lower {phrase}. No binary is written."


def _col(node):
    if "column" in node and node["column"] is not None:
        return int(node["column"])
    return int(node.get("indent", 0)) + 1


def _collect_slots(nodes, used):
    """Collect every canonical slot referenced anywhere in the checked tree."""
    for node in nodes:
        if not isinstance(node, dict):
            continue
        if node.get("as_slot") is not None:
            used.add(int(node["as_slot"]))
        if node.get("slot") is not None:
            used.add(int(node["slot"]))
        for key in ("source_value", "env_value"):
            sub = node.get(key)
            if isinstance(sub, dict) and sub.get("slot") is not None:
                used.add(int(sub["slot"]))
        kids = node.get("children")
        if kids:
            _collect_slots(kids, used)


def _compact_slots(nodes, slot_names):
    """Assign dense slot numbers 1..slotCount in ascending canonical order."""
    used = set()
    _collect_slots(nodes, used)
    if not used:
        return {}, []
    if slot_names is None:
        raise PlanError("missing canonical slot spelling table")
    ordered = sorted(used)
    remap = {}
    spellings = []
    for dense, orig in enumerate(ordered, 1):
        if orig not in slot_names:
            raise PlanError(f"missing spelling for slot {orig}")
        name = slot_names[orig]
        if isinstance(name, str):
            raw = name.encode("ascii", errors="strict")
        else:
            raw = bytes(name)
        if not _IDENT_RE.fullmatch(raw) or raw.decode("ascii") in RESERVED_SLOT_NAMES:
            raise PlanError(f"invalid slot identifier spelling: {name!r}")
        remap[orig] = dense
        spellings.append(raw)
    return remap, spellings


def _split_seps(children):
    """Return list of (sep_label_str, part_nodes) for a choice node."""
    parts = [[]]
    seps = []
    for ch in children:
        if ch.get("kind") == "dash":
            seps.append(ch.get("sep") or ch.get("raw") or ch.get("text"))
            parts.append([])
        else:
            parts[-1].append(ch)
    return seps, parts


def _compute_form(node, parent_op=None):
    """Compute exact §K2 form byte for step node (ops 1..75)."""
    oid = node.get("op_id", node.get("number"))
    children = node.get("children", [])
    has_from = node.get("from_child") is not None
    body = children[1:] if has_from else children

    if oid == 1:  # choose: 0=B, 1=B+E, 2=A+X, 3=A+E, 4=A+X+E
        seps, _parts = _split_seps(children)
        if seps == ["---", "---"]:
            return 0
        if seps == ["---", "---", "--- on error"]:
            return 1
        if seps == ["--- on success", "--- on missing"]:
            return 2
        if seps == ["--- on success", "--- on error"]:
            return 3
        if seps == ["--- on success", "--- on missing", "--- on error"]:
            return 4
        raise PlanError(f"invalid choose separator layout: {seps!r}")

    if oid == 4:  # name a value
        if parent_op == 13:
            sf = node.get("search_store_form")
            if sf == "matches" or len(children) == 1:
                return 2
            if sf == "label":
                return 4
            return 3
        return 0 if len(children) == 1 else 1

    if oid == 7:  # read a file: 0=file, 1=stdin
        if node.get("form") == "stdin":
            return 1
        if body and body[0].get("leaf_kind") == "fixed" and body[0].get("raw") == "standard input":
            return 1
        return 0

    if oid == 8:  # write a file: 0=lines, 1=exact
        if node.get("form") == "exact_bytes":
            return 1
        if body and body[0].get("leaf_kind") == "fixed" and body[0].get("raw") == "exact bytes":
            return 1
        return 0

    if oid == 11:  # find files by name: 0=implicit, 1=explicit
        return 1 if len(body) == 2 else 0

    if oid == 12:  # move, copy, or delete (+8 watched)
        mode_raw = body[0].get("raw") if body else ""
        replace = bool(node.get("replace"))
        if mode_raw == "delete":
            return 0
        is_folder = len(body) - int(replace) == 4
        watched = bool(node.get("in_watch")) or is_folder
        if mode_raw == "move":
            base = 3 if is_folder else 1
        elif mode_raw == "copy":
            base = 4 if is_folder else 2
        else:
            raise PlanError(f"invalid op 12 mode: {mode_raw!r}")
        if watched:
            base |= 8
        if replace:
            base |= 16
        return base

    if oid == 13:  # search text: 0=no naming child, 1=naming child
        if body and body[-1].get("kind") == "step" and body[-1].get("op_id") == 4:
            return 1
        return 0

    if oid == 14:  # replace text: 0=pure, 1=in place
        if node.get("form") == "in_place":
            return 1
        if body and body[0].get("leaf_kind") == "fixed" and body[0].get("raw") == "in place":
            return 1
        return 0

    if oid == 15:  # split and join lines: 0=join, 1=split
        if node.get("form") == "split":
            return 1
        if node.get("form") == "join":
            return 0
        return 0 if any(ch.get("kind") == "dash" for ch in body) else 1

    if oid == 16:  # read JSON: 0=bytes, 1=file, 2=lines from bytes, 3=lines from file
        f = node.get("form")
        if f in ("from_value", "implicit_value"):
            return 0
        if f == "file_value":
            return 1
        if f in ("from_lines", "implicit_lines"):
            return 2
        if f == "file_lines":
            return 3
        is_lines = bool(body and body[0].get("leaf_kind") == "fixed" and body[0].get("raw") == "lines")
        args = body[1:] if is_lines else body
        if args:
            return 3 if is_lines else 1
        return 2 if is_lines else 0

    if oid == 17:  # write JSON: 0=single, 1=lines
        if node.get("form") == "lines":
            return 1
        if body and body[0].get("leaf_kind") == "fixed" and body[0].get("raw") == "lines":
            return 1
        return 0

    if oid == 18:  # get one field: 0=unqualified, 1..6=required JSON kind
        if len(body) > 1:
            return ("string", "number", "boolean", "array", "object", "null").index(
                body[1]["raw"][5:]
            ) + 1
        return 0

    if oid in (19, 69):  # current time / clock: 0=zone omitted, 1=zone given
        if oid == 19:
            return 1 if len(body) >= 1 else 0
        # op 69: schedule + optional zone + body step(s)
        non_step = [ch for ch in body if ch.get("kind") != "step"]
        return 1 if len(non_step) >= 2 else 0

    if oid == 22:  # HTTP request: 0=GET, 1=POST, +2 nested read JSON body
        method = body[0].get("raw") if body else ""
        base = 0 if method == "GET" else (1 if method == "POST" else -1)
        if base < 0:
            raise PlanError(f"invalid HTTP method: {method!r}")
        if body and body[-1].get("kind") == "step" and body[-1].get("op_id") == 16:
            base |= 2
        return base

    if oid in (23, 40):  # run / start command: 0=no env, 1=env
        if body and body[-1].get("kind") == "step" and body[-1].get("op_id") == 24:
            return 1
        return 0

    if oid == 26:  # count: 0=all, 1=filtered
        if node.get("form") == "filtered":
            return 1
        if node.get("form") == "all_lines":
            return 0
        return 1 if len(body) >= 1 else 0

    if oid == 29:  # bit 0=count, bit 1=quiet failure
        return (1 if body and body[0].get("raw") != "quiet failure" and body[0].get("kind") != "step" else 0) | (2 if any(ch.get("raw") == "quiet failure" for ch in body) else 0)

    if oid == 33:  # match a pattern: 0=search, 1=whole
        mode = body[0].get("raw") if body else ""
        if mode == "search":
            return 2 if len(body) == 4 else 0
        if mode == "whole":
            return 3 if len(body) == 4 else 1
        raise PlanError(f"invalid match mode: {mode!r}")

    if oid == 34:  # read a table: 0=file, 1=column
        if node.get("form") == "column":
            return 1
        if body and body[0].get("leaf_kind") == "fixed" and body[0].get("raw") == "column":
            return 1
        return 0

    if oid == 35:  # write a table: 0=append, 1=columns
        form = {"rows": 0, "columns": 1, "whole": 2}.get(node.get("form"))
        if form is None:
            form = 1 if body and body[0].get("raw") == "columns" else 0
        return form | (4 if node.get("minimal_quotes") else 0)

    if oid == 53:  # zip and unzip: 0=zip, 1=unzip
        mode = body[0].get("raw") if body else ""
        if mode == "zip":
            return 0
        if mode == "unzip":
            return 1
        raise PlanError(f"invalid zip mode: {mode!r}")

    if oid == 54:  # read the text of a PDF: 0=all pages, 1=range
        return 1 if len(body) == 3 else 0

    if oid == 57:  # program arguments: 0=raw, 1=switches
        return 1 if len(body) >= 1 else 0

    if oid == 58:  # find files by age: +1 explicit dir, +2 strict walk
        strict = bool(node.get("strict_walk")) or (
            bool(body) and body[-1].get("leaf_kind") == "fixed" and body[-1].get("raw") == "strict walk"
        )
        eff_len = len(body) - (1 if strict else 0)
        return (1 if eff_len == 3 else 0) | (2 if strict else 0)

    if oid in (59, 60):  # size / permission: +1 explicit dir
        return int(len(body) == (3 if oid == 59 else 2))

    if oid == 61:  # sort lines: 0..5
        d_raw = body[0].get("raw") if body else ""
        if d_raw == "a to z":
            return 0
        if d_raw == "z to a":
            return 1
        if d_raw == "smallest first":
            return 4 if len(body) == 3 else 2
        if d_raw == "largest first":
            return 5 if len(body) == 3 else 3
        raise PlanError(f"invalid sort direction: {d_raw!r}")

    if oid == 64:  # keep lines: 0=first, 1=last
        d_raw = body[0].get("raw") if body else ""
        if d_raw == "where field":
            return 2
        if d_raw == "require fields":
            return 3
        if d_raw == "first":
            return 0
        if d_raw == "last":
            return 1
        raise PlanError(f"invalid keep direction: {d_raw!r}")

    if oid == 71:  # same file contents: +1 optional second, +2 separate files
        bits = 0
        for ch in body[2:]:
            if ch.get("raw") == "second may be missing":
                bits |= 1
            elif ch.get("raw") == "require separate files":
                bits |= 2
        return bits

    return 0


def _source_role(op_id):
    if op_id in (16, 17, 18):
        return ROLE_JSON
    if op_id in (73, 74, 75):
        return ROLE_PATH
    if op_id == 37:
        return ROLE_WHOLE
    return ROLE_VALUE


def _child_role(op_id, form, idx, leaf, total_body, parent_op=None):
    """Return exact §K2 role (1..25) for body child at 0-based index idx."""
    lk = leaf.get("leaf_kind")
    if lk == "file_mode":
        return ROLE_MODE
    if lk == "label":
        return ROLE_LABEL
    if lk == "schedule":
        return ROLE_SCHEDULE
    if lk == "switch_mode":
        return ROLE_MODE
    if lk == "env_assign":
        return ROLE_ENV

    if op_id == 1:
        if lk == "fixed" and leaf.get("raw") == "nothing":
            return ROLE_MARKER
        return ROLE_VALUE
    if op_id == 2:
        return ROLE_GROUP
    if op_id == 4:
        if idx == 0:
            return ROLE_NAME
        if parent_op == 13 and form == 4:
            return ROLE_LABEL
        return ROLE_VALUE
    if op_id == 5:
        # §K2 asymmetric: 1=value(1), 2=value(1), 3=marker(9)
        return (ROLE_VALUE, ROLE_VALUE, ROLE_MARKER)[idx]
    if op_id == 6:
        return ROLE_VALUE
    if op_id == 7:
        return ROLE_MARKER if form == 1 else ROLE_PATH
    if op_id == 8:
        if form == 1:
            if idx == 0:
                return ROLE_MARKER
            if idx == 1:
                return ROLE_PATH
            return ROLE_VALUE
        return ROLE_PATH if idx == 0 else ROLE_VALUE
    if op_id == 9:
        return ROLE_PATH if idx == 0 else ROLE_VALUE
    if op_id == 10:
        return ROLE_PATH
    if op_id == 11:
        if form == 1:
            return ROLE_PATH if idx == 0 else ROLE_PATTERN
        return ROLE_PATTERN
    if op_id == 12:
        if idx == 0:
            return ROLE_MARKER
        if (form & 16) and idx == total_body - 1:
            return ROLE_MARKER
        if idx == 2 and (form & 7) in (3, 4):
            return ROLE_MARKER
        return ROLE_PATH
    if op_id == 13:
        return ROLE_VALUE
    if op_id == 14:
        if form == 1 and idx == 0:
            return ROLE_MARKER
        return ROLE_VALUE
    if op_id == 15:
        if form == 1:
            if idx == total_body - 1:
                return ROLE_MARKER if lk == "fixed" and leaf.get("slot") is None else ROLE_DELIM
            return ROLE_VALUE
        return ROLE_VALUE
    if op_id == 16:
        if form in (2, 3) and idx == 0:
            return ROLE_MARKER
        return ROLE_PATH
    if op_id == 17:
        if form == 1 and idx == 0:
            return ROLE_MARKER
        return ROLE_PATH
    if op_id == 18:
        return ROLE_MARKER if idx == 1 else ROLE_KEY
    if op_id == 19:
        return ROLE_ZONE
    if op_id == 20:
        return ROLE_DURATION
    if op_id == 22:
        if idx == 0:
            return ROLE_MARKER
        if idx == 2:
            return ROLE_POS
        return ROLE_VALUE
    if op_id in (23, 40):
        return ROLE_VALUE
    if op_id == 24:
        return ROLE_ENV
    if op_id == 25:
        return ROLE_PATH
    if op_id == 26:
        return ROLE_EXPR
    if op_id == 27:
        return ROLE_STORED_NAME if idx == 2 else ROLE_VALUE
    if op_id == 28:
        return ROLE_VALUE
    if op_id == 29:
        return ROLE_MARKER if leaf.get("raw") == "quiet failure" else ROLE_COUNT
    if op_id == 30:
        return ROLE_POS if idx == 0 else ROLE_GROUP
    if op_id == 32:
        return ROLE_PATH if idx == 1 else (ROLE_POS if idx == 0 else ROLE_VALUE)
    if op_id == 33:
        # §K2 asymmetric: 1=marker(9), 2=pattern(18), 3=value(1)
        return ROLE_MARKER if idx == 3 else (ROLE_MARKER, ROLE_PATTERN, ROLE_VALUE)[idx]
    if op_id == 34:
        if form == 1:
            # §K2 asymmetric: 1=marker(9), 2=key(23), 3=row(21)
            return (ROLE_MARKER, ROLE_KEY, ROLE_ROW)[idx]
        return ROLE_PATH
    if op_id == 35:
        offset = 1 if form & 4 else 0
        if idx < offset:
            return ROLE_MARKER
        idx -= offset
        if form & 3 == 1:
            if idx == 0:
                return ROLE_MARKER
            if idx == 1:
                return ROLE_PATH
            return ROLE_KEY
        if form & 3 == 2:
            if idx == 0 or idx == 2:
                return ROLE_MARKER
            if idx == 1:
                return ROLE_PATH
            if leaf.get("leaf_kind") == "fixed" and leaf.get("raw") == "row":
                return ROLE_MARKER
            return ROLE_VALUE
        if idx == 0:
            return ROLE_PATH
        return ROLE_VALUE
    if op_id == 36:
        return ROLE_PATH if idx == 0 else ROLE_KEY
    if op_id == 37:
        return ROLE_FORMAT
    if op_id == 38:
        return ROLE_POS if idx == 0 else ROLE_VALUE
    if op_id == 39:
        return ROLE_PATH if idx == 1 else (ROLE_POS if idx == 2 else ROLE_VALUE)
    if op_id in (41,):
        return ROLE_VALUE
    if op_id in (42, 43, 44, 45):
        return ROLE_PATH if idx == 0 else ROLE_VALUE
    if op_id == 46:
        return ROLE_POS
    if op_id == 47:
        # §K2 asymmetric: 1=whole(3), 2=whole(3), 3=marker(9)
        return (ROLE_WHOLE, ROLE_WHOLE, ROLE_MARKER)[idx]
    if op_id == 48:
        return ROLE_PATH
    if op_id == 49:
        return ROLE_STORED_NAME
    if op_id == 50:
        return ROLE_POS if idx == 0 else ROLE_VALUE
    if op_id == 51:
        if idx == 4:
            return ROLE_STORED_NAME
        return ROLE_VALUE
    if op_id == 52:
        return ROLE_POS if idx == 1 else ROLE_VALUE
    if op_id == 53:
        return ROLE_MARKER if idx == 0 else ROLE_PATH
    if op_id == 54:
        return ROLE_PATH if idx == 0 else ROLE_POS
    if op_id == 55:
        return ROLE_PATH if idx in (0, 1) else ROLE_POS
    if op_id == 56:
        return ROLE_VALUE
    if op_id == 57:
        return ROLE_SWITCH if (idx % 2 == 0) else ROLE_MODE
    if op_id == 58:
        strict = bool(form & 2)
        explicit_dir = bool(form & 1)
        if strict and idx == total_body - 1:
            return ROLE_MARKER
        off = 1 if explicit_dir else 0
        if explicit_dir and idx == 0:
            return ROLE_PATH
        if idx == off:
            return ROLE_MARKER
        return ROLE_SPAN
    if op_id == 59:
        explicit_dir = bool(form & 1)
        off = 1 if explicit_dir else 0
        if explicit_dir and idx == 0:
            return ROLE_PATH
        if idx == off:
            return ROLE_MARKER
        return ROLE_SPAN
    if op_id == 60:
        explicit_dir = bool(form & 1)
        off = 1 if explicit_dir else 0
        if explicit_dir and idx == 0:
            return ROLE_PATH
        if idx == off:
            return ROLE_MARKER
        return ROLE_VALUE
    if op_id == 61:
        if idx == 0:
            return ROLE_MARKER
        if idx == 1:
            return ROLE_MARKER if lk == "fixed" and leaf.get("slot") is None else ROLE_DELIM
        return ROLE_POS
    if op_id == 63:
        if idx == 0:
            return ROLE_MARKER if lk == "fixed" and leaf.get("slot") is None else ROLE_DELIM
        return ROLE_POS
    if op_id == 64:
        if form >= 2:
            return ROLE_MARKER if idx == 0 or (idx == 1 and lk == "fixed" and leaf.get("slot") is None) else (ROLE_DELIM if idx == 1 else (ROLE_POS if idx == 2 else ROLE_VALUE))
        return ROLE_MARKER if idx == 0 else ROLE_COUNT
    if op_id == 65:
        return ROLE_DATE if idx == 0 else ROLE_FORMAT
    if op_id == 66:
        if idx == 0:
            return ROLE_WHOLE
        if idx == 1:
            return ROLE_MARKER
        return ROLE_SPAN
    if op_id == 68:
        if idx == 0:
            return ROLE_POS
        return ROLE_VALUE
    if op_id == 69:
        if idx == 0:
            return ROLE_SCHEDULE
        return ROLE_ZONE
    if op_id == 70:
        return ROLE_PATH
    if op_id == 71:
        return ROLE_PATH if idx in (0, 1) else ROLE_MARKER
    if op_id == 72:
        return ROLE_PATH
    if op_id in (73, 74, 75):
        return ROLE_PATH
    return ROLE_VALUE


def _encode_value_expr(val, line, col, role, remap, prefix=b""):
    """Encode a parsed value_expr dict (from source_value or env_value)."""
    vk = val.get("value_kind")
    if vk == "quoted":
        tag, slot, cap, payload = TAG_QUOTED, 0, 0, val["decoded"].encode("utf-8")
    elif vk == "number":
        tag, slot, cap, payload = TAG_NUMBER, 0, 0, val["raw"].encode("ascii")
    elif vk == "last":
        tag, slot, cap, payload = TAG_LAST, 0, 0, b""
    elif vk == "member":
        tag, slot, cap, payload = TAG_MEMBER, 0, 0, b""
    elif vk == "control":
        raw = val["raw"]
        if raw == "command status":
            tag = TAG_STATUS
        elif raw == "block failed":
            tag = TAG_BLOCK_FAILED
        else:
            raise PlanError(f"unknown control: {raw!r}")
        slot, cap, payload = 0, 0, b""
    elif vk == "name":
        orig = val.get("slot")
        if orig is None or int(orig) not in remap:
            raise PlanError(f"missing slot for stored value {val.get('raw')!r} on line {line}")
        tag, slot, cap, payload = TAG_STORED, remap[int(orig)], 0, b""
    elif vk == "capture":
        grp = int(val["group"])
        if grp not in (1, 2, 3):
            raise PlanError(f"invalid capture group {grp} on line {line}")
        if val["base"] == "last":
            tag, slot, cap, payload = TAG_LAST, 0, grp, b""
        else:
            orig = val.get("slot")
            if orig is None or int(orig) not in remap:
                raise PlanError(f"missing slot for capture {val.get('raw')!r} on line {line}")
            tag, slot, cap, payload = TAG_STORED, remap[int(orig)], grp, b""
    else:
        raise PlanError(f"unknown value_kind {vk!r} on line {line}")
    return (
        b""
        + _u32(line, "line")
        + _u32(col, "column")
        + _u8(role, "role")
        + _u8(tag, "tag")
        + _u32(slot, "slot")
        + _u8(cap, "capture")
        + _blob(prefix, "prefix")
        + _blob(payload, "payload")
    )


def _encode_leaf(leaf, role, remap):
    """Encode a checked leaf node as a §K2 operand (tag 0x02)."""
    line = int(leaf["line"])
    col = _col(leaf)
    lk = leaf.get("leaf_kind")

    if lk == "env_assign":
        key_b = leaf["env_key"].encode("ascii")
        if not _IDENT_RE.fullmatch(key_b):
            raise PlanError(f"invalid environment key {leaf['env_key']!r} on line {line}")
        return _encode_value_expr(leaf["env_value"], line, col, ROLE_ENV, remap, prefix=key_b)

    if lk == "label":
        payload = leaf["label_value"].encode("utf-8")
        return (
            b"" + _u32(line) + _u32(col) + _u8(ROLE_LABEL) + _u8(TAG_LABEL)
            + _u32(0) + _u8(0) + _blob(b"") + _blob(payload)
        )

    if lk == "switch_mode":
        orig = leaf.get("slot")
        if orig is None or int(orig) not in remap:
            raise PlanError(f"missing slot for switch mode on line {line}")
        mode_b = leaf["switch_mode"].encode("ascii")
        if mode_b not in (b"value", b"yes or no"):
            raise PlanError(f"invalid switch mode {mode_b!r} on line {line}")
        return (
            b"" + _u32(line) + _u32(col) + _u8(ROLE_MODE) + _u8(TAG_DEST)
            + _u32(remap[int(orig)]) + _u8(0) + _blob(b"") + _blob(mode_b)
        )

    if lk == "schedule":
        payload = leaf["raw"].encode("utf-8")
        return (
            b"" + _u32(line) + _u32(col) + _u8(ROLE_SCHEDULE) + _u8(TAG_FIXED)
            + _u32(0) + _u8(0) + _blob(b"") + _blob(payload)
        )

    # Declaration destination on name a value / search naming child
    if role == ROLE_NAME:
        orig = leaf.get("slot")
        if orig is None or int(orig) not in remap:
            raise PlanError(f"missing slot for destination name on line {line}")
        return (
            b"" + _u32(line) + _u32(col) + _u8(ROLE_NAME) + _u8(TAG_DEST)
            + _u32(remap[int(orig)]) + _u8(0) + _blob(b"") + _blob(b"")
        )

    # Required environment identifier (bare identifier inside op 24)
    if role == ROLE_ENV:
        payload = leaf["raw"].encode("ascii")
        if not _IDENT_RE.fullmatch(payload):
            raise PlanError(f"invalid environment identifier {leaf['raw']!r} on line {line}")
        return (
            b"" + _u32(line) + _u32(col) + _u8(ROLE_ENV) + _u8(TAG_FIXED)
            + _u32(0) + _u8(0) + _blob(b"") + _blob(payload)
        )

    if lk == "quoted":
        tag, slot, cap, payload = TAG_QUOTED, 0, 0, leaf["decoded"].encode("utf-8")
    elif lk == "number":
        tag, slot, cap, payload = TAG_NUMBER, 0, 0, leaf["raw"].encode("ascii")
    elif lk == "last":
        if role == ROLE_MARKER:
            tag, slot, cap, payload = TAG_FIXED, 0, 0, b"last"
        else:
            tag, slot, cap, payload = TAG_LAST, 0, 0, b""
    elif lk == "member":
        tag, slot, cap, payload = TAG_MEMBER, 0, 0, b""
    elif lk == "control":
        raw = leaf["raw"]
        if raw == "command status":
            tag = TAG_STATUS
        elif raw == "block failed":
            tag = TAG_BLOCK_FAILED
        else:
            raise PlanError(f"unknown control: {raw!r}")
        slot, cap, payload = 0, 0, b""
    elif lk == "capture":
        grp = int(leaf["group"])
        if grp not in (1, 2, 3):
            raise PlanError(f"invalid capture group {grp} on line {line}")
        if leaf["base"] == "last":
            tag, slot, cap, payload = TAG_LAST, 0, grp, b""
        else:
            orig = leaf.get("slot")
            if orig is None or int(orig) not in remap:
                raise PlanError(f"missing slot for capture on line {line}")
            tag, slot, cap, payload = TAG_STORED, remap[int(orig)], grp, b""
    elif lk == "file_mode":
        tag, slot, cap, payload = TAG_FIXED, 0, 0, leaf["raw"].encode("ascii")
    elif lk == "fixed":
        # Check if a fixed-looking word was actually resolved as a stored name
        orig = leaf.get("slot")
        if orig is not None and role not in (ROLE_MARKER, ROLE_ENV, ROLE_SCHEDULE, ROLE_SWITCH):
            if int(orig) not in remap:
                raise PlanError(f"missing slot for stored name on line {line}")
            tag, slot, cap, payload = TAG_STORED, remap[int(orig)], 0, b""
        else:
            tag, slot, cap, payload = TAG_FIXED, 0, 0, leaf["raw"].encode("utf-8")
    elif lk == "identifier":
        orig = leaf.get("slot")
        if role == ROLE_SWITCH:
            tag, slot, cap, payload = TAG_FIXED, 0, 0, leaf["raw"].encode("utf-8")
        elif orig is not None:
            if int(orig) not in remap:
                raise PlanError(f"missing slot for identifier {leaf['raw']!r} on line {line}")
            tag, slot, cap, payload = TAG_STORED, remap[int(orig)], 0, b""
        else:
            raise PlanError(f"unresolved identifier {leaf['raw']!r} on line {line}")
    else:
        raise PlanError(f"unsupported leaf_kind {lk!r} on line {line}")

    return (
        b""
        + _u32(line, "line")
        + _u32(col, "column")
        + _u8(role, "role")
        + _u8(tag, "tag")
        + _u32(slot, "slot")
        + _u8(cap, "capture")
        + _blob(b"")
        + _blob(payload, "payload")
    )


def _encode_step(node, remap, tokens, parent_op=None):
    if node.get("kind") != "step":
        raise PlanError("expected step node")
    oid = int(node.get("op_id", node.get("number")))
    if oid < 1 or oid > 75:
        raise PlanError(f"invalid operation id {oid}")
    if oid not in IMPLEMENTED_OPS:
        raise PlanError(_error(node, tokens))

    line = int(node["line"])
    col = _col(node)
    form = _compute_form(node, parent_op=parent_op)

    as_orig = node.get("as_slot")
    if as_orig is not None:
        if int(as_orig) not in remap:
            raise PlanError(f"missing slot for header output on line {line}")
        output_slot = remap[int(as_orig)]
    else:
        output_slot = 0

    children = node.get("children", [])
    from_child = node.get("from_child")
    if from_child is not None:
        src_present = 1
        src_bytes = _encode_value_expr(
            from_child["source_value"],
            int(from_child["line"]),
            _col(from_child),
            _source_role(oid),
            remap,
        )
        body = children[1:]
    else:
        src_present = 0
        src_bytes = b""
        body = children

    encoded_kids = []
    total_body = len(body)
    for idx, ch in enumerate(body):
        ck = ch.get("kind")
        if ck == "dash":
            sep_text = ch.get("sep") or ch.get("raw") or ch.get("text")
            if sep_text not in SEP_LABELS:
                raise PlanError(f"unknown separator {sep_text!r} on line {ch.get('line')}")
            encoded_kids.append(
                b""
                + _u32(int(ch["line"]), "line")
                + _u32(_col(ch), "column")
                + _u8(SEP_LABELS[sep_text], "separator label")
            )
        elif ck == "step":
            encoded_kids.append(_encode_step(ch, remap, tokens, parent_op=oid))
        elif ck == "text":
            role = _child_role(oid, form, idx, ch, total_body, parent_op=parent_op)
            encoded_kids.append(_encode_leaf(ch, role, remap))
        else:
            raise PlanError(f"unknown child kind {ck!r} on line {ch.get('line')}")

    return (
        b""
        + _u32(line, "line")
        + _u32(col, "column")
        + _u8(oid, "operation")
        + _u8(form, "form")
        + _u32(output_slot, "output slot")
        + _u8(src_present, "sourcePresent")
        + src_bytes
        + _u32(len(encoded_kids), "childCount")
        + b"".join(encoded_kids)
    )


def _find_unsupported(nodes, tokens):
    for node in nodes:
        if node.get("kind") != "step":
            return "the compiler cannot lower this tree. No binary is written."
        oid = node.get("op_id", node.get("number"))
        if oid not in IMPLEMENTED_OPS:
            return _error(node, tokens)
        found = _find_unsupported(
            [ch for ch in node.get("children", []) if ch.get("kind") == "step"],
            tokens,
        )
        if found:
            return found
    return None


def encode_plan(nodes, slot_names, tokens=None):
    """Encode checked root steps + canonical slot spelling table to P906 bytes."""
    if not nodes:
        raise PlanError("the compiler cannot lower this tree. No binary is written.")
    remap, spellings = _compact_slots(nodes, slot_names)
    parts = [
        MAGIC,
        _u32(len(spellings), "slotCount"),
    ]
    for sp in spellings:
        parts.append(_blob(sp, "spelling"))
    parts.append(_u32(len(nodes), "rootCount"))
    for root in nodes:
        parts.append(_encode_step(root, remap, tokens or {}))
    return b"".join(parts)


def compose_steps(nodes, tokens, slot_names=None):
    """Return (steps, error). One of the two is None."""
    if not nodes:
        return None, "the compiler cannot lower this tree. No binary is written."
    unsupported = _find_unsupported(nodes, tokens)
    if unsupported:
        return None, unsupported
    try:
        plan = encode_plan(nodes, slot_names, tokens=tokens)
    except PlanError as err:
        msg = str(err)
        if "No binary is written." in msg:
            return None, msg
        return None, msg
    return [("compose_program", [plan], None)], None
