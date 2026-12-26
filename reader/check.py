#!/usr/bin/env python3
"""Check the meaning and flow of one Perform v1 listing (Perform v1 specification).

Implements §§D–F, H–I, K1: single 75-op registry, strict signatures/arity,
from/as rules, every-path dataflow with slot coalescing and repeat fixed points,
choice partitions (H/M/X/E), live-file rules and exact §H3 repair diagnostics,
literal sublanguages, and recursive checked-tree classifiers for detectors.
"""

import ctypes
import re
import sys
from collections.abc import MutableMapping
from dataclasses import dataclass, field, replace
from decimal import Decimal, InvalidOperation
from pathlib import Path

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from read import (  # noqa: E402
    INT64_MAX,
    ReadError,
    ascii_digits,
    fail,
    is_quoted,
    is_valid_name,
    is_valid_number,
    line_text,
    load_tokens,
    parse_source_bytes,
    quoted_value,
    read_listing,
    read_listing_bundle,
    unescape_quoted,
)
from registry import (  # noqa: E402
    ARITHMETIC,
    BY_ID,
    DANGEROUS_IDS,
    FROM_PERMITTED,
    LIVE_FILE_PRESERVING_TESTS,
    METHODS,
    NUMERIC_ORDERS,
    ON_MISSING_ALLOWED,
    OP_TOOLS,
    PERMISSIONS,
    PHRASE_STEPS as _REGISTRY_PHRASE_STEPS,
    RELATIONS,
    RESERVED_NAMES,
    RESERVED_SWITCHES,
    SIZE_UNITS,
    SPAN_UNITS,
    UNSTABLE_IDS,
)

# Public ID-to-operation-name diagnostic map derived directly from registry.py.
PHRASE_STEPS = dict(_REGISTRY_PHRASE_STEPS)

INT64_MIN = -9223372036854775808
_REG_EXTENDED = 1
_LIBC = ctypes.CDLL(None, use_errno=True)


class _RegexT(ctypes.Structure):
    _fields_ = [("_opaque", ctypes.c_byte * 256)]


_LIBC.regcomp.argtypes = [ctypes.POINTER(_RegexT), ctypes.c_char_p, ctypes.c_int]
_LIBC.regcomp.restype = ctypes.c_int
_LIBC.regfree.argtypes = [ctypes.POINTER(_RegexT)]
_LIBC.regfree.restype = None

_SWITCH_SHORT = re.compile(r"^-[a-z]$")
_SWITCH_LONG = re.compile(r"^--[a-z]+$")
_WAIT_DECIMAL_RE = re.compile(r"^[0-9]+(?:\.[0-9]+)?$")
_WRITTEN_TIME_RE = re.compile(
    r"^([0-9]{4})-([0-9]{2})-([0-9]{2})(?: ([0-9]{2}):([0-9]{2})(?::([0-9]{2}))?)?$"
)
_DAYS_IN_MONTH = (0, 31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)
_SAFE_REPAIR_DIAG = (
    "in place cannot edit a file read by a choose test.\n"
    "A choose test does not leave a file open for editing.\n"
    "Save the contents, replace the text, then write the result.\n"
    "choose\n"
    "  read a file as contents\n"
    '    "config.txt"\n'
    "  --- on success\n"
    "  replace text\n"
    "    from contents\n"
    '    "debug=true"\n'
    "    ---\n"
    '    "debug=false"\n'
    "  write a file\n"
    '    "config.txt"\n'
    "    last\n"
    "  --- on missing\n"
    "  hand back a result\n"
    '    "No config file"\n'
    'Alternatively, read "config.txt" inside the success path directly above replace text and keep in place.'
)


class ClassificationError(Exception):
    """Raised when a tree cannot be safely classified (fail-closed)."""


def posix_extended_ok(pattern):
    """Validate pattern using the same libc POSIX extended regex engine."""
    if "\x00" in pattern:
        return False
    compiled = _RegexT()
    rc = _LIBC.regcomp(ctypes.byref(compiled), pattern.encode("utf-8"), _REG_EXTENDED)
    if rc == 0:
        _LIBC.regfree(ctypes.byref(compiled))
        return True
    return False


def _whole_value(text):
    """Return int if text is a valid §E1 whole number in int64 range, else None."""
    if text == "" or text[0] not in "-0123456789":
        return None
    body = text[1:] if text[0] == "-" else text
    if not ascii_digits(body):
        return None
    significant = body.lstrip("0") or "0"
    if len(significant) > 19:
        return None
    val = int(significant)
    if text[0] == "-":
        val = -val
    if val < INT64_MIN or val > INT64_MAX:
        return None
    return val


def _parse_span_text(text, unit_map, allow_zero):
    """Validate §I2 span/size literal. Returns error string or None."""
    parts = text.split(" ")
    if len(parts) != 2:
        return f'"{text}" needs a whole number, one space, and a valid unit.'
    qty_str, unit = parts
    if not ascii_digits(qty_str):
        return f'"{qty_str}" must be unsigned ASCII digits.'
    if unit not in unit_map:
        return f'"{unit}" is not a valid unit. Use one of: {", ".join(unit_map)}.'
    qty = _whole_value(qty_str)
    if qty is None:
        return f'"{text}" exceeds the 64-bit signed range.'
    if not allow_zero and qty <= 0:
        return f'"{text}" must be strictly positive.'
    if qty * unit_map[unit] > INT64_MAX:
        return f'"{text}" exceeds the 64-bit signed range.'
    return None


def _is_leap(year):
    return (year % 4 == 0 and year % 100 != 0) or (year % 400 == 0)


def _validate_written_time(text, line_no):
    if not _WRITTEN_TIME_RE.match(text):
        fail(line_no, f'"{text}" is not a valid written time. Use YYYY-MM-DD, YYYY-MM-DD HH:MM, or YYYY-MM-DD HH:MM:SS.')


def parse_count_filter(text, line_no):
    """Validate §I1 count filter EBNF. Returns list of terms."""
    if not text.startswith("count of "):
        fail(
            line_no,
            f'"{text}" is not a valid count filter. Start with "count of " followed by one or more terms.',
        )
    rest = text[len("count of "):]
    if rest.endswith(" lines"):
        rest = rest[: -len(" lines")]
    if rest == "":
        fail(line_no, 'count filter has no terms after "count of ".')
    terms = []
    pos = 0
    length = len(rest)
    # Match longest separator first: ", and ", ", ", " and ".
    seps = (", and ", ", ", " and ")
    cur = []
    while pos < length:
        matched = None
        for sep in seps:
            if rest.startswith(sep, pos):
                matched = sep
                break
        if matched is not None:
            term = "".join(cur)
            _check_count_term(term, line_no)
            terms.append(term)
            cur = []
            pos += len(matched)
            if pos == length:
                fail(line_no, f'count filter ends with separator "{matched.strip()}". Remove the trailing separator.')
        else:
            cur.append(rest[pos])
            pos += 1
    term = "".join(cur)
    _check_count_term(term, line_no)
    terms.append(term)
    return terms


def _check_count_term(term, line_no):
    if term == "":
        fail(line_no, "count filter contains an empty term.")
    if "," in term:
        fail(line_no, f'count term "{term}" contains a comma. Separate terms with ", ", " and ", or ", and ".')
    if term != term.strip(" "):
        fail(line_no, f'count term "{term}" has leading or trailing spaces.')
    if term == "and" or term.startswith("and ") or term.endswith(" and") or " and " in term:
        fail(line_no, f'count term "{term}" contains the conjunction "and".')


def validate_switch_spec(raw_decoded, line_no):
    """Validate §I4 switch declaration spelling. Returns tuple of individual flags."""
    parts = raw_decoded.split(" ")
    if len(parts) not in (1, 2):
        fail(line_no, f'"{raw_decoded}" is not a valid switch declaration. Use "-c", "--color", or "-c --color".')
    seen_short = False
    seen_long = False
    flags = []
    for p in parts:
        if p in RESERVED_SWITCHES:
            fail(line_no, f'switch "{p}" is reserved for the Perform binary and cannot be declared.')
        if _SWITCH_SHORT.match(p):
            if seen_short:
                fail(line_no, f'"{raw_decoded}" repeats a short switch.')
            seen_short = True
        elif _SWITCH_LONG.match(p):
            if seen_long:
                fail(line_no, f'"{raw_decoded}" repeats a long switch.')
            seen_long = True
        else:
            fail(line_no, f'"{p}" is not a valid switch. Use -a..-z or --a..zz.')
        flags.append(p)
    return tuple(flags)


def validate_search_label(label_text, line_no):
    """Scan §I3 decoded label once: {{ -> {, }} -> }, {} -> match substitution."""
    out = []
    i = 0
    n = len(label_text)
    while i < n:
        if label_text[i:i + 2] == "{{":
            out.append(("lit", "{"))
            i += 2
        elif label_text[i:i + 2] == "}}":
            out.append(("lit", "}"))
            i += 2
        elif label_text[i:i + 2] == "{}":
            out.append(("match",))
            i += 2
        else:
            out.append(("lit", label_text[i]))
            i += 1
    return out


# ---------------------------------------------------------------------------
# Dataflow state (§E3, §F2, §H2)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Binding:
    slot: int
    decl_line: int
    kinds: frozenset = frozenset({"text"})
    protected: bool = False
    time_ok: bool = False
    empty_seed: bool = False


class Names(MutableMapping):
    """Persistent hash trie. Clones share nodes; writes copy only one hash path."""

    def __init__(self, root=None, size=0):
        self.root = root if root is not None else {}
        self.size = size

    def clone(self):
        return Names(self.root, self.size)

    @classmethod
    def from_mapping(cls, mapping):
        result = cls()
        for key, value in mapping.items():
            result[key] = value
        return result

    def __len__(self):
        return self.size

    def __getitem__(self, key):
        node = self.root
        code = hash(key) & ((1 << 64) - 1)
        for shift in range(0, 64, 8):
            node = node[code >> shift & 255]
        for name, value in node:
            if name == key:
                return value
        raise KeyError(key)

    def __setitem__(self, key, value):
        code = hash(key) & ((1 << 64) - 1)
        path = []
        node = self.root
        for shift in range(0, 64, 8):
            index = code >> shift & 255
            path.append((node, index))
            node = node.get(index, {})
        bucket = list(node) if isinstance(node, tuple) else []
        for i, (name, _) in enumerate(bucket):
            if name == key:
                bucket[i] = (key, value)
                break
        else:
            bucket.append((key, value))
            self.size += 1
        new_node = tuple(bucket)
        for parent, index in reversed(path):
            parent = parent.copy()
            parent[index] = new_node
            new_node = parent
        self.root = new_node

    def __delitem__(self, key):
        code = hash(key) & ((1 << 64) - 1)
        path = []
        node = self.root
        for shift in range(0, 64, 8):
            index = code >> shift & 255
            path.append((node, index))
            node = node[index]
        bucket = tuple((name, value) for name, value in node if name != key)
        if len(bucket) == len(node):
            raise KeyError(key)
        new_node = bucket
        for parent, index in reversed(path):
            parent = parent.copy()
            if new_node:
                parent[index] = new_node
            else:
                del parent[index]
            new_node = parent
        self.root = new_node
        self.size -= 1

    def __iter__(self):
        def walk(node, depth):
            if depth == 8:
                for key, _ in node:
                    yield key
            else:
                for child in node.values():
                    yield from walk(child, depth + 1)
        return walk(self.root, 0)

    def differing_keys(self, other):
        """Yield keys under trie nodes that do not share identity with other."""
        def walk(left, right, depth):
            if left is right:
                return
            left = left if left is not None else ({} if depth < 8 else ())
            right = right if right is not None else ({} if depth < 8 else ())
            if depth == 8:
                yield from (key for key, _ in left)
                yield from (key for key, _ in right)
            else:
                for index in left.keys() | right.keys():
                    yield from walk(left.get(index), right.get(index), depth + 1)

        return walk(self.root, other.root, 0)

    def __eq__(self, other):
        if not isinstance(other, MutableMapping) or len(self) != len(other):
            return False
        return all(key in other and other[key] == value for key, value in self.items())


@dataclass
class ReadTestInfo:
    choose_line: int
    choose_indent: int
    read_node: dict
    path_node: dict
    as_name: str | None
    choice_form: str = "A"
    edit_branch_sep: str = "--- on success"
    all_branches: list = field(default_factory=list)
    other_branches: list = field(default_factory=list)
    test_has_on_error: bool = False
    test_has_on_missing: bool = False
    replace_parent: dict | None = None
    safe_only: bool = False


@dataclass
class LiveFile:
    mode: str  # "armed" | "read_test"
    read_test: ReadTestInfo | None = None
    origin_node: dict | None = None


@dataclass
class FlowState:
    last_avail: bool = False
    last_kinds: frozenset = frozenset()
    last_time_ok: bool = False
    names: dict = field(default_factory=Names)  # name -> Binding
    member_avail: bool = False
    member_kinds: frozenset = frozenset()
    member_time_ok: bool = False
    live_file: LiveFile | None = None
    continues: bool = True
    exit_kind: str = "normal"  # "normal" | "stop" | "fail" | "nonfinishing"
    catcher_may_fail: bool = False
    catcher_must_fail: bool = False

    def clone(self):
        return FlowState(
            last_avail=self.last_avail,
            last_kinds=self.last_kinds,
            last_time_ok=self.last_time_ok,
            names=self.names.clone() if isinstance(self.names, Names) else Names.from_mapping(self.names),
            member_avail=self.member_avail,
            member_kinds=self.member_kinds,
            member_time_ok=self.member_time_ok,
            live_file=(
                LiveFile(
                    self.live_file.mode,
                    self.live_file.read_test,
                    self.live_file.origin_node,
                )
                if self.live_file is not None
                else None
            ),
            continues=self.continues,
            exit_kind=self.exit_kind,
            catcher_may_fail=self.catcher_may_fail,
            catcher_must_fail=self.catcher_must_fail,
        )

    def sig(self):
        return (
            self.last_avail,
            self.last_kinds,
            self.last_time_ok,
            tuple(sorted((k, v.slot, v.kinds, v.protected, v.time_ok, v.empty_seed) for k, v in self.names.items())),
            self.member_avail,
            self.member_kinds,
            self.member_time_ok,
            self.live_file.mode if self.live_file else None,
            self.continues,
            self.exit_kind,
            self.catcher_may_fail,
            self.catcher_must_fail,
        )


def _merge_live_file(states):
    if not states:
        return None
    # If ANY edge has a read_test origin, keep it so §H3 gives the specific repair.
    for st in states:
        if st.live_file is not None and st.live_file.mode == "read_test":
            return st.live_file
    if all(st.live_file is not None and st.live_file.mode == "armed" for st in states):
        return states[0].live_file
    return None


def _merge_states(states, slot_alloc, coalesce_same_name=True):
    """Merge continuing FlowStates per §E3: intersect guaranteed names, union kinds."""
    live = [s for s in states if s.continues]
    if not live:
        kinds = {s.exit_kind for s in states}
        ek = "stop" if "stop" in kinds else ("fail" if "fail" in kinds else "nonfinishing")
        common_dead = set(states[0].names.keys()) if states else set()
        for s in states[1:]:
            common_dead &= set(s.names.keys())
        dead_names = {}
        for name in sorted(common_dead):
            bs = [s.names[name] for s in states]
            dead_names[name] = Binding(
                slot=bs[0].slot,
                decl_line=min(b.decl_line for b in bs),
                kinds=frozenset().union(*(b.kinds for b in bs)),
                protected=any(b.protected for b in bs),
                time_ok=all(b.time_ok for b in bs),
                empty_seed=all(b.empty_seed for b in bs),
            )
        dead_member = all(s.member_avail for s in states) if states else False
        dead_last = all(s.last_avail for s in states) if states else False
        return FlowState(
            last_avail=dead_last,
            last_kinds=(frozenset().union(*(s.last_kinds for s in states)) if dead_last else frozenset()),
            last_time_ok=(all(s.last_time_ok for s in states) if dead_last else False),
            names=dead_names,
            member_avail=dead_member,
            member_kinds=(frozenset().union(*(s.member_kinds for s in states)) if dead_member else frozenset()),
            member_time_ok=(all(s.member_time_ok for s in states) if dead_member else False),
            continues=False,
            exit_kind=ek,
            catcher_may_fail=any(s.catcher_may_fail for s in states),
            catcher_must_fail=(all(s.catcher_must_fail for s in states) if states else False),
        )
    if len(live) == 1:
        return live[0].clone()

    last_avail = all(s.last_avail for s in live)
    last_kinds = frozenset().union(*(s.last_kinds for s in live)) if last_avail else frozenset()
    last_time_ok = all(s.last_time_ok for s in live) if last_avail else False

    name_maps = [s.names if isinstance(s.names, Names) else Names.from_mapping(s.names) for s in live]
    merged_names = name_maps[0].clone()
    changed = set()
    for names in name_maps[1:]:
        changed.update(merged_names.differing_keys(names))
    for name in sorted(changed):
        if not all(name in names for names in name_maps):
            if name in merged_names:
                del merged_names[name]
            continue
        bs = [s.names[name] for s in live]
        slots = {b.slot for b in bs}
        slot = bs[0].slot
        if len(slots) > 1 and coalesce_same_name:
            # Coalesce same-named fresh declarations on disjoint paths into one slot.
            chosen = min(slots)
            for s in live:
                old = s.names[name].slot
                if old != chosen:
                    slot_alloc.alias(old, chosen)
            slot = chosen
        merged_names[name] = Binding(
            slot=slot,
            decl_line=min(b.decl_line for b in bs),
            kinds=frozenset().union(*(b.kinds for b in bs)),
            protected=any(b.protected for b in bs),
            time_ok=all(b.time_ok for b in bs),
            empty_seed=all(b.empty_seed for b in bs),
        )

    member_avail = all(s.member_avail for s in live)
    member_kinds = frozenset().union(*(s.member_kinds for s in live)) if member_avail else frozenset()
    member_time_ok = all(s.member_time_ok for s in live) if member_avail else False
    live_file = _merge_live_file(live)
    return FlowState(
        last_avail=last_avail,
        last_kinds=last_kinds,
        last_time_ok=last_time_ok,
        names=merged_names,
        member_avail=member_avail,
        member_kinds=member_kinds,
        member_time_ok=member_time_ok,
        live_file=live_file,
        continues=True,
        exit_kind="normal",
        catcher_may_fail=any(s.catcher_may_fail for s in live),
        catcher_must_fail=False,
    )


class SlotAllocator:
    def __init__(self):
        self.next_slot = 1
        self.slots = {}     # slot -> name
        self.aliases = {}   # old_slot -> target_slot

    def new_slot(self, name):
        slot = self.next_slot
        self.next_slot += 1
        self.slots[slot] = name
        return slot

    def alias(self, old_slot, target_slot):
        root_old = self.resolve(old_slot)
        root_tgt = self.resolve(target_slot)
        if root_old != root_tgt:
            if root_old < root_tgt:
                self.aliases[root_tgt] = root_old
            else:
                self.aliases[root_old] = root_tgt

    def resolve(self, slot):
        while slot in self.aliases:
            slot = self.aliases[slot]
        return slot


# ---------------------------------------------------------------------------
# Checker core
# ---------------------------------------------------------------------------

def _kind_for_op(op_id):
    if op_id == 33:
        return frozenset({"match"})
    if op_id in (16, 18):
        return frozenset({"json"})
    if op_id in (19, 65, 66):
        return frozenset({"time"})
    if op_id == 34:
        return frozenset({"csv_row"})
    return frozenset({"text"})


def _is_step(node):
    return node.get("kind") == "step"


def _is_sep(node, text=None):
    if node.get("kind") != "dash":
        return False
    if text is None:
        return True
    return node.get("sep") == text


def _is_fixed(node, word):
    return node.get("kind") == "text" and node.get("leaf_kind") == "fixed" and node.get("raw") == word


def _is_fixed_or_last(node, word):
    if node.get("kind") != "text":
        return False
    if word == "last":
        return node.get("leaf_kind") == "last"
    return node.get("leaf_kind") == "fixed" and node.get("raw") == word


def _is_source(node):
    return node.get("kind") == "text" and node.get("leaf_kind") == "source"


def _is_quoted_leaf(node):
    return node.get("kind") == "text" and node.get("leaf_kind") == "quoted"


def _leaf_value_str(node):
    if node.get("leaf_kind") == "quoted":
        return node["decoded"]
    return node["raw"]


def _format_node_for_repair(node, indent_str):
    if node["kind"] == "step":
        header = node["name"] + (f' as {node["as_name"]}' if node.get("as_name") else "")
        lines = [f"{indent_str}{header}"]
        for ch in node["children"]:
            lines.extend(_format_node_for_repair(ch, indent_str + "  "))
        return lines
    return [f"{indent_str}{node['raw']}"]


def _has_step_op(nodes, op_id):
    for node in nodes:
        if node.get("kind") == "step":
            if node["op_id"] == op_id:
                return True
            if _has_step_op(node["children"], op_id):
                return True
    return False


def _writes_name_in_nodes(nodes, target_name):
    for node in nodes:
        if node.get("kind") != "step":
            continue
        if node.get("as_name") == target_name:
            return True
        if node["op_id"] == 4 and node["children"]:
            ch0 = node["children"][0]
            if ch0.get("kind") == "text" and ch0.get("raw") == target_name:
                return True
        if node["op_id"] == 13 and node["children"] and _is_step(node["children"][-1]):
            sn = node["children"][-1]
            if sn["children"] and sn["children"][0].get("raw") == target_name:
                return True
        if node["op_id"] == 57:
            for ch in node["children"]:
                if ch.get("leaf_kind") == "switch_mode" and ch.get("switch_name") == target_name:
                    return True
        if _writes_name_in_nodes(node["children"], target_name):
            return True
    return False


class Checker:
    def __init__(self, bundle):
        self.bundle = bundle
        self.nodes = bundle["nodes"]
        self.all_identifiers = set(bundle.get("all_identifiers", ()))
        self.slots = SlotAllocator()
        self.has_start = _has_step_op(self.nodes, 40)
        self.protected_slots = set()
        self.protected_names = set()
        self._last_line = 1
        self._collect_protected_names(self.nodes)

    def _collect_protected_names(self, nodes):
        stack = list(nodes)
        while stack:
            node = stack.pop()
            if node.get("kind") != "step":
                continue
            oid = node["op_id"]
            if oid in (27, 49, 51):
                idxs = {27: (2,), 49: (0, 1), 51: (4,)}[oid]
                for idx in idxs:
                    if idx < len(node["children"]):
                        ch = node["children"][idx]
                        if ch.get("kind") == "text" and ch.get("leaf_kind") == "identifier":
                            self.protected_names.add(ch["raw"])
            stack.extend(node["children"])

    def _pick_repair_name(self, read_test):
        if read_test.as_name:
            return read_test.as_name
        candidate = "contents"
        idx = 2
        while candidate in self.all_identifiers:
            candidate = f"contents{idx}"
            idx += 1
        return candidate

    def _emit_h3_repair(self, marker_node, replace_node, read_test):
        line_no = marker_node["line"]
        pnode = read_test.path_node
        path_raw = pnode["raw"]
        path_kind = pnode.get("leaf_kind")

        edit_branch_idx = None
        prefix_nodes = []
        suffix_nodes = []
        for idx, (_sep, bnodes) in enumerate(read_test.all_branches):
            if replace_node in bnodes:
                edit_branch_idx = idx
                pos = bnodes.index(replace_node)
                prefix_nodes = bnodes[:pos]
                suffix_nodes = bnodes[pos + 1:]
                break

        is_protected = (path_kind == "identifier" and path_raw in self.protected_names)
        unstable = False
        if path_kind not in ("quoted", "identifier"):
            unstable = True
        elif path_kind == "identifier":
            if read_test.as_name == path_raw or _writes_name_in_nodes(prefix_nodes, path_raw):
                unstable = True

        rep_uses_protected = any(
            ch.get("kind") == "text" and ch.get("leaf_kind") == "identifier" and ch["raw"] in self.protected_names
            for ch in replace_node["children"]
        )

        if read_test.safe_only or is_protected or rep_uses_protected or unstable or edit_branch_idx is None:
            if unstable:
                fail(line_no, _SAFE_REPAIR_DIAG + " (Save the path to a name before the choose test first.)")
            fail(line_no, _SAFE_REPAIR_DIAG)

        bind_name = self._pick_repair_name(read_test)
        ind = " " * read_test.choose_indent
        sub = ind + "  "
        sub2 = ind + "    "
        lines = [
            "in place cannot edit a file read by a choose test.",
            "A choose test does not leave a file open for editing.",
            "Save the contents, replace the text, then write the result.",
            f"{ind}choose",
            f"{sub}read a file as {bind_name}",
            f"{sub2}{path_raw}",
        ]
        for idx, (sep_text, bnodes) in enumerate(read_test.all_branches):
            lines.append(f"{sub}{sep_text}")
            if idx == edit_branch_idx:
                for pn in prefix_nodes:
                    lines.extend(_format_node_for_repair(pn, sub))
                lines.append(_format_node_for_repair(replace_node, sub)[0])
                lines.append(f"{sub2}from {bind_name}")
                for ch in replace_node["children"]:
                    if _is_fixed(ch, "in place"):
                        continue
                    lines.append(f"{sub2}{ch['raw']}")
                lines.extend([
                    f"{sub}write a file",
                    f"{sub2}{path_raw}",
                    f"{sub2}last",
                ])
                for sn in suffix_nodes:
                    lines.extend(_format_node_for_repair(sn, sub))
            else:
                for bn in bnodes:
                    lines.extend(_format_node_for_repair(bn, sub))
        where_label = "the success path" if read_test.choice_form == "A" else "that path"
        lines.append(
            f"Alternatively, read {path_raw} inside {where_label} directly above replace text and keep in place."
        )
        fail(line_no, "\n".join(lines))

    def _expr_time_ok(self, node, state, allow_direct_int=False):
        if node is None:
            return False
        vk = node.get("value_kind") or node.get("leaf_kind")
        if vk == "last":
            return state.last_avail and state.last_time_ok
        if vk == "member":
            return state.member_avail and state.member_time_ok
        if vk == "number":
            return allow_direct_int and (_whole_value(node.get("raw", "")) is not None)
        if vk == "quoted":
            return allow_direct_int and (_whole_value(node.get("decoded", "")) is not None)
        if vk == "name":
            name = node.get("decoded")
            return name in state.names and state.names[name].time_ok
        if vk == "identifier":
            raw = node.get("raw")
            return raw in state.names and state.names[raw].time_ok
        if vk == "fixed":
            raw = node.get("raw")
            return raw in state.names and state.names[raw].time_ok
        return False

    def _find_status_choice(self, node):
        if not _is_step(node):
            return None
        if node["op_id"] == 1 and node["children"]:
            t0 = node["children"][0]
            if t0.get("kind") == "text" and t0.get("leaf_kind") == "control":
                return t0
            if _is_step(t0) and t0["op_id"] == 5:
                for side in t0["children"][:2]:
                    if side.get("kind") == "text" and side.get("leaf_kind") == "control":
                        return side
        for ch in node.get("children", ()):
            hit = self._find_status_choice(ch)
            if hit is not None:
                return hit
        return None

    def _check_value_expr(self, val, line_no, state, role="value", allow_absent_last=False, require_path=False):
        vk = val["value_kind"]
        if vk == "quoted":
            if require_path:
                decoded = val["decoded"]
                if decoded == "" or "\n" in decoded or "\r" in decoded or "\x00" in decoded:
                    fail(line_no, "a path must be nonempty and cannot contain line breaks, CR, or NUL.")
            return frozenset({"text"})
        if vk == "number":
            if require_path and val["raw"] == "":
                fail(line_no, "a path cannot be empty.")
            return frozenset({"text", "number"})
        if vk == "control":
            # Controls are always defined (empty before first report).
            return frozenset({"text"})
        if vk == "member":
            if not state.member_avail:
                fail(line_no, '"this item" is only available inside an active repeat pass.')
            return state.member_kinds
        if vk == "last":
            if not state.last_avail:
                if allow_absent_last:
                    return frozenset({"text"})
                fail(line_no, 'no previous result is available for "last". Save an earlier value with "as" or "name a value" first.')
            return state.last_kinds
        if vk == "capture":
            base = val["base"]
            if base == "last":
                if not state.last_avail:
                    fail(line_no, f'"{val["raw"]}" needs a match result in "last", but no result is available.')
                if state.last_kinds != frozenset({"match"}):
                    fail(line_no, f'"{val["raw"]}" requires "last" to be a match result on every reaching path.')
                return frozenset({"text"})
            if base not in state.names:
                fail(line_no, f'"{val["raw"]}" refers to unknown or unavailable name "{base}".')
            if state.names[base].kinds != frozenset({"match"}):
                fail(line_no, f'"{val["raw"]}" requires "{base}" to be a match result on every reaching path.')
            val["slot"] = state.names[base].slot
            return frozenset({"text"})
        if vk == "name":
            name = val["decoded"]
            if name not in state.names:
                fail(
                    line_no,
                    f'unknown name "{name}". Quote it as "{name}" for literal text, or define it on every path before use.',
                )
            b = state.names[name]
            val["slot"] = b.slot
            return b.kinds
        fail(line_no, f'"{val.get("raw", "")}" is not a valid {role}.')

    def _file_writer_mode(self, children, writer):
        markers = [c for c in children if c.get("leaf_kind") == "file_mode"]
        if not markers:
            return children
        marker = markers[0]
        raw = marker["raw"]
        match = re.fullmatch(r'mode "(0?[0-7]{3})"', raw)
        if len(markers) != 1 or marker is not children[-1] or not match:
            fail(marker["line"], f'{writer} has invalid mode {raw!r}; use a final mode "0600" (three octal digits, optionally prefixed by 0).')
        marker["role"] = "mode"
        return children[:-1]

    def _check_value_leaf(self, node, state, role="value", require_path=False, require_uint=False, require_zint=False, allow_absent_last=False):
        if _is_step(node):
            fail(node["line"], f'expected a {role} line, not a nested step "{node["name"]}".')
        if node.get("kind") != "text":
            fail(node["line"], f'expected a {role} line, not "{node["raw"]}".')
        lk = node.get("leaf_kind")
        raw = node["raw"]
        if lk == "quoted":
            decoded = node["decoded"]
            if require_path and (decoded == "" or "\n" in decoded or "\r" in decoded or "\x00" in decoded):
                fail(node["line"], "a path must be nonempty and cannot contain line breaks, CR, or NUL.")
            if require_uint or require_zint:
                num = _whole_value(decoded)
                if num is None or (require_uint and num <= 0) or (require_zint and num < 0):
                    want = "a positive whole number" if require_uint else "a nonnegative whole number"
                    fail(node["line"], f'"{decoded}" must be {want}.')
            node["role"] = role
            node["kinds"] = frozenset({"text"})
            return frozenset({"text"})
        if lk == "number":
            if require_uint or require_zint:
                num = _whole_value(raw)
                if num is None or (require_uint and num <= 0) or (require_zint and num < 0):
                    want = "a positive whole number" if require_uint else "a nonnegative whole number"
                    fail(node["line"], f'"{raw}" must be {want}.')
            node["role"] = role
            node["kinds"] = frozenset({"text", "number"})
            return frozenset({"text", "number"})
        if lk == "control":
            node["role"] = role
            return frozenset({"text"})
        if lk == "member":
            if not state.member_avail:
                fail(node["line"], '"this item" is only available inside an active repeat pass.')
            node["role"] = role
            return state.member_kinds
        if lk == "last":
            if not state.last_avail:
                if allow_absent_last:
                    node["role"] = role
                    return frozenset({"text"})
                fail(node["line"], 'no previous result is available for "last". Save an earlier value with "as" or "name a value" first.')
            node["role"] = role
            return state.last_kinds
        if lk == "capture":
            base = node["base"]
            if base == "last":
                if not state.last_avail:
                    fail(node["line"], f'"{raw}" needs a match result in "last", but no result is available.')
                if state.last_kinds != frozenset({"match"}):
                    fail(node["line"], f'"{raw}" requires "last" to be a match result on every reaching path.')
                node["role"] = role
                return frozenset({"text"})
            if base not in state.names:
                fail(node["line"], f'"{raw}" refers to unknown or unavailable name "{base}".')
            if state.names[base].kinds != frozenset({"match"}):
                fail(node["line"], f'"{raw}" requires "{base}" to be a match result on every reaching path.')
            node["slot"] = state.names[base].slot
            node["role"] = role
            return frozenset({"text"})
        if lk == "identifier":
            if raw not in state.names:
                fail(
                    node["line"],
                    f'unknown name "{raw}". Quote it as "{raw}" for literal text, or define it on every path before use.',
                )
            b = state.names[raw]
            node["slot"] = b.slot
            node["role"] = role
            return b.kinds
        if lk == "fixed":
            # Contextual fixed words (like "equal", "move", "GET") are legal identifiers in value slots!
            if raw not in RESERVED_NAMES and is_valid_name(raw):
                if raw not in state.names:
                    fail(
                        node["line"],
                        f'unknown name "{raw}". Quote it as "{raw}" for literal text, or define it on every path before use.',
                    )
                b = state.names[raw]
                node["slot"] = b.slot
                node["role"] = role
                return b.kinds
            fail(node["line"], f'"{raw}" is a structural marker and cannot be used as a {role}. Quote it for literal text.')
        fail(node["line"], f'"{raw}" is not a valid {role}.')

    def _check_stored_name(self, node, state, role="stored name"):
        """Require an actual stored name R (§E2, §E3). Never echo protected data."""
        if _is_step(node) or node.get("kind") != "text":
            fail(node["line"], "A required stored name must be a plain visible name. Save the value first.")
        lk = node.get("leaf_kind")
        raw = node["raw"]
        # Contextual fixed words can be valid variable names.
        is_name_token = (lk == "identifier") or (
            lk == "fixed" and raw not in RESERVED_NAMES and is_valid_name(raw)
        )
        if not is_name_token:
            fail(node["line"], "A required stored name must be a plain visible name. Save the value first.")
        if raw not in state.names:
            # Exact §E3 messages: no lowercase 'x', no protected value.
            if raw in self.slots.slots.values():
                fail(node["line"], "A required stored name is unavailable on some paths. Define it on every path.")
            fail(node["line"], 'A required stored name has not been defined. Save the value with "as" first.')
        b = state.names[raw]
        state.names[raw] = replace(b, protected=True)
        self.protected_slots.add(b.slot)
        node["slot"] = b.slot
        node["role"] = role
        return b

    def _check_fresh_name(self, name, line_no, state, forbid_outer=False):
        if name in RESERVED_NAMES or not is_valid_name(name):
            fail(line_no, f'"{name}" is not a valid name.')
        if name in state.names:
            orig = state.names[name].decl_line
            fail(line_no, f'name "{name}" is already defined on line {orig}. Choose a different name.')
        slot = self.slots.new_slot(name)
        return slot

    def _check_operand(self, node, state, role="operand", allow_step=True, op_ctx=None, return_state=False):
        """Check an O operand (value or captured value-producing step with no 'as')."""
        if _is_step(node):
            if not allow_step:
                fail(node["line"], f'expected a value for {role}, not a nested step.')
            if node.get("as_name"):
                fail(
                    node["line"],
                    f'"{node["name"]} as {node["as_name"]}" cannot declare a name as an operand. '
                    "Move the step before the parent to reuse its value.",
                )
            op = BY_ID[node["op_id"]]
            if op.result in ("a", "x"):
                fail(node["line"], f'"{node["name"]}" produces no value and cannot be used as an operand.')
            child_state = state.clone()
            child_state.live_file = None  # §H2: operand starts without live file
            out_state = self.check_step(node, child_state, ctx=op_ctx)
            if out_state.continues and not out_state.last_avail:
                fail(node["line"], f'"{node["name"]}" does not guarantee a value as an operand.')
            if return_state:
                return out_state.last_kinds, out_state
            return out_state.last_kinds
        kinds = self._check_value_leaf(node, state, role=role)
        if return_state:
            return kinds, None
        return kinds

    def _apply_operand_flow(self, out, op_state):
        if op_state is not None:
            if not op_state.continues:
                out.continues = False
                out.exit_kind = op_state.exit_kind
                out.catcher_may_fail = out.catcher_may_fail or op_state.catcher_may_fail
                out.catcher_must_fail = out.catcher_must_fail or op_state.catcher_must_fail

    def _check_from_prefix(self, node, state):
        """Check optional leading 'from V' per §D1. Returns (has_from, remaining_children)."""
        children = node["children"]
        oid = node["op_id"]
        has_from = False
        if children and _is_source(children[0]):
            if oid not in FROM_PERMITTED:
                fail(children[0]["line"], f'"{node["name"]}" does not accept a "from" line.')
            has_from = True
            self._check_value_expr(children[0]["source_value"], children[0]["line"], state,
                                   role="source", require_path=oid in (73, 74, 75))
            node["from_child"] = children[0]
            rest = children[1:]
        else:
            rest = children
        for ch in rest:
            if _is_source(ch):
                fail(ch["line"], '"from" must be the first line under the step and may appear at most once.')
        return has_from, rest

    def _step_can_fail_direct(self, node):
        """True if node can trigger a direct catcher (choose E/M, retry attempt, or outer block stop)."""
        if not _is_step(node):
            return False
        oid = node["op_id"]
        children = node.get("children", ())
        if self._step_can_reject(node):
            return True
        if oid in (23, 28, 33, 56):
            return True
        if oid == 29:
            return bool(children) and self._step_can_fail_direct(children[-1])
        if oid == 31:
            return any(ch["op_id"] != 31 and self._step_can_fail_direct(ch) for ch in children if _is_step(ch))
        return False

    def _step_can_reject(self, node):
        if not _is_step(node):
            return False
        oid = node["op_id"]
        children = node.get("children", ())
        if oid == 57:
            return len(children) > 0
        if oid == 21:
            return bool(children) and self._step_can_reject(children[0])
        if oid == 29:
            # Dynamic retry count can fail validation before retrying; exhaustion continues (§G4).
            return bool(children) and not _is_step(children[0]) and not _is_fixed(children[0], "quiet failure") and not (
                _is_quoted_leaf(children[0]) or children[0].get("leaf_kind") == "number"
            )
        if oid == 31:
            # In-order blocks contain their own stop (§G3); direct catchers inspect catcher flags.
            return False
        if oid == 1:
            # Choose catches test rejections with E (or M in Form B); only uncovered test rejections
            # or rejecting reachable branch steps escape (§1, §F2).
            parts = []
            cur_sep = None
            cur_items = []
            for ch in children:
                if _is_sep(ch):
                    parts.append((cur_sep, cur_items))
                    cur_sep = ch["sep"]
                    cur_items = []
                else:
                    cur_items.append(ch)
            parts.append((cur_sep, cur_items))
            if not parts or not parts[0][1]:
                return False
            test_node = parts[0][1][0]
            seps = [sp for sp, _ in parts[1:] if sp is not None]
            has_error = "--- on error" in seps
            is_form_a = "--- on success" in seps
            test_is_step = _is_step(test_node)
            if is_form_a and not has_error and test_is_step and self._step_can_reject(test_node):
                return True
            test_may_err = test_is_step and self._step_can_fail_direct(test_node)
            for sp, items in parts[1:]:
                if sp == "--- on error" and not test_may_err:
                    continue
                for it in items:
                    if _is_step(it) and self._step_can_reject(it):
                        return True
            return False
        if oid == 2:
            # Repeat rejects on multi-value group items with embedded/dynamic LF or rejecting body steps (§G2).
            values = []
            steps = []
            seen_step = False
            for ch in children:
                if _is_sep(ch):
                    continue
                if _is_step(ch):
                    seen_step = True
                    steps.append(ch)
                elif not seen_step:
                    values.append(ch)
            if len(values) > 1:
                for v in values:
                    if _is_quoted_leaf(v):
                        txt = v.get("decoded", "")
                        if txt.endswith("\n"):
                            txt = txt[:-1]
                        if "\n" in txt:
                            return True
                    elif v.get("leaf_kind") != "number":
                        return True
            return any(self._step_can_reject(s) for s in steps)
        if BY_ID[oid].can_reject:
            return True
        fc = node.get("from_child")
        if fc is not None and _is_step(fc.get("source_value")):
            if self._step_can_reject(fc["source_value"]):
                return True
        for ch in children:
            if _is_step(ch) and self._step_can_reject(ch):
                return True
        return False

    def _check_whole_literal(self, node, role="operand"):
        if not _is_step(node) and (_is_quoted_leaf(node) or node.get("leaf_kind") == "number"):
            s = _leaf_value_str(node)
            if _whole_value(s) is None:
                fail(node["line"], f'"{s}" must be a whole number in signed 64-bit range for {role}.')

    def _check_sequence(self, nodes, state, ctx=None):
        cur = state.clone()
        dead_cur = None
        dead_ctx = dict(ctx) if ctx else None
        if dead_ctx is not None:
            dead_ctx["stop_exits"] = None
        for node in nodes:
            if not cur.continues:
                # Validate structural syntax (including "as" and sequential names)
                # in unreachable code without recording repeat stop exits.
                if dead_cur is None:
                    dead_cur = cur.clone()
                dead_cur.continues = True
                dead_cur.exit_kind = "normal"
                dead_cur.live_file = None
                dead_cur = self.check_step(node, dead_cur, ctx=dead_ctx)
                continue
            cur = self.check_step(node, cur, ctx=ctx)
        return cur

    def _check_choice(self, node, state, ctx=None):
        children = node["children"]
        if len(children) < 5:
            fail(node["line"], f'choose has {len(children)} direct lines. It needs at least 5.')

        # Partition children on separators.
        parts = []   # list of (sep_text_or_None, sep_node_or_None, [child_nodes])
        cur_sep = None
        cur_sep_node = None
        cur_items = []
        for ch in children:
            if _is_sep(ch):
                parts.append((cur_sep, cur_sep_node, cur_items))
                cur_sep = ch["sep"]
                cur_sep_node = ch
                cur_items = []
            else:
                cur_items.append(ch)
        parts.append((cur_sep, cur_sep_node, cur_items))

        seps = tuple(p[0] for p in parts[1:])
        form_a_shapes = {
            ("--- on success", "--- on missing"),
            ("--- on success", "--- on error"),
            ("--- on success", "--- on missing", "--- on error"),
        }
        form_b_shapes = {
            ("---", "---"),
            ("---", "---", "--- on error"),
        }
        if seps in form_a_shapes:
            form = "A"
        elif seps in form_b_shapes:
            form = "B"
        else:
            fail(
                node["line"],
                "choose separators must be Form A ('--- on success', '--- on missing', and/or '--- on error') "
                "or Form B ('---', '---', optional '--- on error') with no extras or mixing.",
            )

        test_items = parts[0][2]
        if len(test_items) != 1:
            fail(node["line"], "choose must have exactly one test (one value or one step) before the first separator.")
        test_node = test_items[0]
        for sep_text, sep_node, items in parts[1:]:
            if not items:
                fail(sep_node["line"], f'"{sep_text}" path cannot be empty. Use steps or "nothing".')
            if len(items) == 1 and _is_fixed(items[0], "nothing"):
                continue
            for item in items:
                if not _is_step(item):
                    fail(item["line"], 'each choose path must be "nothing" or one or more steps.')

        node["choice_form"] = form

        # Validate test node.
        test_is_step = _is_step(test_node)
        test_is_plain = not test_is_step
        if test_is_plain:
            if form == "A":
                fail(test_node["line"], "Form A choose ('--- on success') requires a step test, not a plain value.")
            self._check_value_leaf(test_node, state, role="test")
        else:
            op = BY_ID[test_node["op_id"]]
            if not op.testable:
                fail(test_node["line"], f'"{test_node["name"]}" cannot be used as a choose test.')
            if test_node["op_id"] == 24:
                fail(test_node["line"], '"environment" is structural and cannot be used as a choose test.')

        has_missing = "--- on missing" in seps
        has_error = "--- on error" in seps
        is_direct_path_read = (
            test_is_step
            and test_node["op_id"] == 7
            and len(test_node["children"]) == 1
            and not _is_fixed(test_node["children"][0], "standard input")
        )
        if has_missing and not is_direct_path_read:
            fail(
                node["line"],
                '"--- on missing" is allowed only when the choose test is a direct path "read a file".',
            )

        # Pre-test state snapshot.
        pre_state = state.clone()

        # Run test step (if step) from pre_state, preserving header slot reservation.
        test_as = test_node.get("as_name") if test_is_step else None
        if test_is_step:
            test_entry = pre_state.clone()
            # Inside direct test step, live file starts cleared (§H2).
            test_entry.live_file = None
            test_depth = (ctx.get("catch_depth", 0) if ctx else 0)
            if test_depth >= 64:
                fail(test_node["line"], "this listing is nested too deeply (at most 64 nested catchers).")
            test_ctx = dict(ctx) if ctx else {}
            test_ctx["catch_depth"] = test_depth + 1
            test_out = self.check_step(test_node, test_entry, ctx=test_ctx, is_choice_test=True)
            if not test_out.continues and test_out.exit_kind in ("stop", "nonfinishing"):
                fail(test_node["line"], f'"{test_node["name"]}" cannot be used as a choose test.')
            test_can_reject = (
                self._step_can_reject(test_node)
                or test_out.catcher_may_fail
                or test_out.catcher_must_fail
            )
            test_is_compare = test_node["op_id"] == 5
        else:
            test_out = None
            test_can_reject = False
            test_is_compare = False

        # Compute live file for selected success/held/false-miss path (§H2).
        all_branches_list = [(sep_text, items) for sep_text, _sn, items in parts[1:]]

        def _success_live_file(other_branches_list, branch_sep="--- on success", safe_only=False):
            if test_is_plain:
                return pre_state.live_file
            if test_node["op_id"] in LIVE_FILE_PRESERVING_TESTS:
                return pre_state.live_file
            if is_direct_path_read:
                rt = ReadTestInfo(
                    choose_line=node["line"],
                    choose_indent=node["indent"],
                    read_node=test_node,
                    path_node=test_node["children"][0],
                    as_name=test_as,
                    choice_form=form,
                    edit_branch_sep=branch_sep,
                    all_branches=all_branches_list,
                    other_branches=other_branches_list,
                    test_has_on_error=has_error,
                    test_has_on_missing=has_missing,
                    safe_only=safe_only,
                )
                return LiveFile("read_test", read_test=rt, origin_node=test_node)
            return None

        branch_map = {sep_text: items for sep_text, _sn, items in parts[1:]}
        other_for_repair = [
            (sep_text, items) for sep_text, _sn, items in parts[2:]
        ]

        def _run_branch(items, entry_state):
            if len(items) == 1 and _is_fixed(items[0], "nothing"):
                st = entry_state.clone()
                st.last_avail = True
                st.last_kinds = frozenset({"text"})
                st.live_file = None
                return st
            return self._check_sequence(items, entry_state, ctx=ctx)

        merged_inputs = []

        test_never_succeeds = (
            not test_is_plain
            and (test_node["op_id"] == 28 or test_out.catcher_must_fail)
        )

        if form == "A":
            # S receives test result + test exports (even compare predicate!).
            s_state = test_out.clone()
            s_state.continues = True
            s_state.exit_kind = "normal"
            s_state.catcher_may_fail = False
            s_state.catcher_must_fail = False
            s_state.live_file = _success_live_file(other_for_repair)
            s_out = _run_branch(branch_map["--- on success"], s_state)
            if not test_never_succeeds:
                merged_inputs.append(s_out)
            if has_missing:
                x_state = pre_state.clone()
                merged_inputs.append(_run_branch(branch_map["--- on missing"], x_state))
            if has_error:
                e_state = pre_state.clone()
                e_out = _run_branch(branch_map["--- on error"], e_state)
                if test_can_reject:
                    merged_inputs.append(e_out)
        else:
            # Form B: H, M, optional E
            parts_b = parts[1:]
            h_items = parts_b[0][2]
            m_items = parts_b[1][2]
            e_items = parts_b[2][2] if has_error else None

            if test_is_plain:
                h_state = pre_state.clone()
                m_state = pre_state.clone()
                merged_inputs.append(_run_branch(h_items, h_state))
                merged_inputs.append(_run_branch(m_items, m_state))
                if has_error:
                    # Check E internally from pre-test state, OMIT from post-choice merge!
                    _run_branch(e_items, pre_state.clone())
            else:
                # Test is a step.
                h_state = test_out.clone()
                h_state.continues = True
                h_state.exit_kind = "normal"
                h_state.catcher_may_fail = False
                h_state.catcher_must_fail = False
                if test_is_compare:
                    # Direct compare in B preserves incoming last on success (§F2)!
                    h_state.last_avail = pre_state.last_avail
                    h_state.last_kinds = pre_state.last_kinds
                    h_state.last_time_ok = pre_state.last_time_ok
                h_state.live_file = _success_live_file([("---", m_items)] + ([("--- on error", e_items)] if has_error else []), branch_sep="---")

                m_false = test_out.clone()
                m_false.continues = True
                m_false.exit_kind = "normal"
                m_false.catcher_may_fail = False
                m_false.catcher_must_fail = False
                if test_is_compare:
                    m_false.last_avail = pre_state.last_avail
                    m_false.last_kinds = pre_state.last_kinds
                    m_false.last_time_ok = pre_state.last_time_ok
                m_false.live_file = _success_live_file(
                    [("---", h_items)] + ([("--- on error", e_items)] if has_error else []),
                    branch_sep="---",
                    safe_only=True,
                )

                if has_error:
                    m_entry = m_false
                else:
                    # Without on error, rejection also reaches M!
                    if test_never_succeeds:
                        m_entry = pre_state.clone()
                    elif test_can_reject:
                        m_entry = _merge_states([m_false, pre_state.clone()], self.slots)
                    else:
                        m_entry = m_false

                h_out = _run_branch(h_items, h_state)
                if not test_never_succeeds:
                    merged_inputs.append(h_out)
                m_out = _run_branch(m_items, m_entry)
                if not (test_never_succeeds and has_error):
                    merged_inputs.append(m_out)
                if has_error:
                    e_out = _run_branch(e_items, pre_state.clone())
                    if test_can_reject:
                        merged_inputs.append(e_out)

        out = _merge_states(merged_inputs, self.slots)
        out.live_file = None
        if out.continues:
            out.catcher_may_fail = False
            out.catcher_must_fail = False
        return out

    def _check_repeat(self, node, state, ctx=None, is_parallel=False):
        children = node["children"]
        values = []
        steps = []
        seen_step = False
        for ch in children:
            if _is_sep(ch):
                fail(ch["line"], "repeat does not take separator lines.")
            if _is_step(ch):
                seen_step = True
                steps.append(ch)
            else:
                if seen_step:
                    fail(ch["line"], "repeat puts all value lines before all step lines.")
                values.append(ch)
        if not values:
            fail(node["line"], "repeat needs at least one value line before its steps.")
        if not steps:
            fail(node["line"], "repeat needs at least one step line.")

        val_kinds_list = [self._check_value_leaf(v, state, role="repeat item") for v in values]
        val_time_ok_list = [self._expr_time_ok(v, state) for v in values]

        is_batch_repeat = (len(values) == 1 and val_kinds_list[0] == frozenset({"path_batch"}))
        if is_batch_repeat:
            eff_member_kinds = frozenset({"path_member"})
            eff_member_time_ok = False
        else:
            eff_member_kinds = frozenset().union(*val_kinds_list) if val_kinds_list else frozenset({"text"})
            eff_member_time_ok = bool(val_time_ok_list) and all(val_time_ok_list)

        outer_names = set(state.names.keys())
        pass_entry = state.clone()
        pass_entry.member_avail = True
        pass_entry.member_kinds = eff_member_kinds
        pass_entry.member_time_ok = eff_member_time_ok
        pass_entry.last_avail = True
        pass_entry.last_kinds = eff_member_kinds
        pass_entry.last_time_ok = eff_member_time_ok
        pass_entry.live_file = None

        stop_exits = []
        pass_ctx = dict(ctx) if ctx else {}
        pass_ctx["in_repeat"] = True
        pass_ctx["stop_exits"] = stop_exits
        if is_batch_repeat:
            pass_ctx["in_batch_repeat"] = True
        if is_parallel:
            pass_ctx["in_parallel"] = True
            pass_ctx["forbid_stdin"] = True
            pass_ctx["parallel_outer_names"] = frozenset(outer_names)

        zero_exit = state.clone()
        zero_exit.last_avail = True
        zero_exit.last_kinds = frozenset({"text"})
        zero_exit.last_time_ok = False
        zero_exit.live_file = None

        cur_entry = pass_entry.clone()
        body_exit = None
        while True:
            prev_sig = cur_entry.sig()
            stop_exits.clear()
            trial = self._check_sequence(steps, cur_entry.clone(), ctx=pass_ctx)
            back = trial.clone()
            if back.continues:
                back.names = {k: v for k, v in back.names.items() if k in outer_names}
                back.member_avail = True
                back.member_kinds = eff_member_kinds
                back.member_time_ok = eff_member_time_ok
                back.last_avail = True
                back.last_kinds = eff_member_kinds
                back.last_time_ok = eff_member_time_ok
                back.live_file = None
                back.catcher_may_fail = False
                back.catcher_must_fail = False
            body_exit = back
            if back.continues:
                next_entry = _merge_states([pass_entry.clone(), back], self.slots)
            else:
                next_entry = pass_entry.clone()
            if next_entry.sig() == prev_sig:
                break
            cur_entry = next_entry

        exit_inputs = [zero_exit]
        if body_exit is not None and body_exit.continues:
            exit_inputs.append(body_exit)
        for se in stop_exits:
            sn = se.clone()
            sn.names = {k: v for k, v in sn.names.items() if k in outer_names}
            sn.continues = True
            sn.exit_kind = "normal"
            sn.live_file = None
            sn.catcher_may_fail = False
            sn.catcher_must_fail = False
            exit_inputs.append(sn)
        merged = _merge_states(exit_inputs, self.slots)
        merged.last_avail = True
        merged.last_kinds = frozenset({"text"})
        merged.last_time_ok = False
        merged.member_avail = state.member_avail
        merged.member_kinds = state.member_kinds
        merged.member_time_ok = state.member_time_ok
        merged.live_file = None
        merged.continues = True
        merged.exit_kind = "normal"
        merged.catcher_may_fail = False
        merged.catcher_must_fail = False
        return merged

    def _check_name_a_value(self, node, state, ctx=None):
        children = node["children"]
        if len(children) not in (1, 2):
            fail(node["line"], f"name a value has {len(children)} lines. Use 1 line (name) or 2 lines (name, value).")
        ch0 = children[0]
        if _is_step(ch0) or ch0.get("kind") != "text":
            fail(ch0["line"], "the first line of name a value must be an unquoted name.")
        if ch0.get("leaf_kind") == "quoted":
            fail(ch0["line"], "a declaration name cannot be quoted. Use a plain unquoted name.")
        raw_name = ch0["raw"]
        is_name_tok = (ch0.get("leaf_kind") == "identifier") or (
            ch0.get("leaf_kind") == "fixed" and raw_name not in RESERVED_NAMES and is_valid_name(raw_name)
        )
        if not is_name_tok:
            fail(ch0["line"], f'"{raw_name}" is not a valid name.')

        out = state.clone()
        if len(children) == 1:
            # One-line form: requires last, replaces/creates N, preserves last AND live_file!
            if not state.last_avail:
                fail(node["line"], 'one-line "name a value" requires a previous result ("last").')
            if raw_name in out.names:
                if ctx and ctx.get("in_parallel") and raw_name in ctx.get("parallel_outer_names", ()):
                    fail(node["line"], f'cannot update outer name "{raw_name}" inside "do several at once".')
                existing = out.names[raw_name]
                out.names[raw_name] = replace(existing, kinds=state.last_kinds,
                                              time_ok=state.last_time_ok, empty_seed=False)
                ch0["slot"] = existing.slot
            else:
                slot = self.slots.new_slot(raw_name)
                out.names[raw_name] = Binding(slot, ch0["line"], state.last_kinds, time_ok=state.last_time_ok)
                ch0["slot"] = slot
            node["form"] = "snapshot"
            return out

        # Two-line form: creates from explicit value or appends; leaves last unchanged, clears live_file (§H2).
        ch1 = children[1]
        if _is_sep(ch1):
            fail(ch1["line"], "name a value does not take separator lines.")
        val_kinds = self._check_value_leaf(ch1, state, role="value")
        val_time_ok = self._expr_time_ok(ch1, state)
        is_empty_seed = (_is_quoted_leaf(ch1) and ch1["decoded"] == "")
        if raw_name in out.names:
            if ctx and ctx.get("in_parallel") and raw_name in ctx.get("parallel_outer_names", ()):
                fail(node["line"], f'cannot update outer name "{raw_name}" inside "do several at once".')
            existing = out.names[raw_name]
            if existing.empty_seed and not is_empty_seed:
                out.names[raw_name] = replace(existing, kinds=val_kinds,
                                              time_ok=val_time_ok, empty_seed=False)
            elif not is_empty_seed:
                out.names[raw_name] = replace(existing, kinds=existing.kinds | val_kinds | {"text"},
                                              time_ok=False, empty_seed=False)
            ch0["slot"] = existing.slot
            node["form"] = "append"
        else:
            slot = self.slots.new_slot(raw_name)
            out.names[raw_name] = Binding(slot, ch0["line"], val_kinds, time_ok=val_time_ok, empty_seed=is_empty_seed)
            ch0["slot"] = slot
            node["form"] = "create"
        out.live_file = None
        return out

    def _check_search_naming_child(self, sn, incoming_state, out_state, ctx=None):
        """Validate special naming child of search text (§D1, §I3)."""
        if sn.get("as_name"):
            fail(sn["line"], 'the naming child under "search text" cannot have an "as" binding.')
        children = sn["children"]
        if len(children) not in (1, 2):
            fail(sn["line"], 'the naming child under "search text" takes 1 or 2 lines.')
        ch0 = children[0]
        if _is_step(ch0) or ch0.get("kind") != "text":
            fail(ch0["line"], "the first line of the naming child must be an unquoted name.")
        if ch0.get("leaf_kind") == "quoted":
            fail(ch0["line"], "a declaration name cannot be quoted. Use a plain unquoted name.")
        raw_name = ch0["raw"]
        is_name_tok = (ch0.get("leaf_kind") == "identifier") or (
            ch0.get("leaf_kind") == "fixed" and raw_name not in RESERVED_NAMES and is_valid_name(raw_name)
        )
        if not is_name_tok:
            fail(ch0["line"], f'"{raw_name}" is not a valid name.')
        val_time_ok = False
        is_empty_seed = False
        if len(children) == 2:
            ch1 = children[1]
            if ch1.get("leaf_kind") == "label":
                validate_search_label(ch1["label_value"], ch1["line"])
                sn["search_store_form"] = "label"
                new_kinds = frozenset({"text"})
            else:
                # Two-child store without label uses search's INCOMING environment!
                val_kinds = self._check_value_leaf(ch1, incoming_state, role="value")
                val_time_ok = self._expr_time_ok(ch1, incoming_state)
                is_empty_seed = (_is_quoted_leaf(ch1) and ch1["decoded"] == "")
                sn["search_store_form"] = "value"
                new_kinds = val_kinds
        else:
            sn["search_store_form"] = "matches"
            new_kinds = frozenset({"text"})

        if raw_name in out_state.names:
            if ctx and ctx.get("in_parallel") and raw_name in ctx.get("parallel_outer_names", ()):
                fail(sn["line"], f'cannot update outer name "{raw_name}" inside "do several at once".')
            existing = out_state.names[raw_name]
            if sn["search_store_form"] == "value":
                if existing.empty_seed and not is_empty_seed:
                    out_state.names[raw_name] = replace(existing, kinds=new_kinds,
                                                        time_ok=val_time_ok, empty_seed=False)
                elif not is_empty_seed:
                    out_state.names[raw_name] = replace(existing, kinds=existing.kinds | new_kinds | {"text"},
                                                        time_ok=False, empty_seed=False)
            else:
                out_state.names[raw_name] = replace(existing, kinds=new_kinds,
                                                    time_ok=False, empty_seed=False)
            ch0["slot"] = existing.slot
        else:
            slot = self.slots.new_slot(raw_name)
            out_state.names[raw_name] = Binding(
                slot,
                ch0["line"],
                new_kinds,
                time_ok=(val_time_ok if sn["search_store_form"] == "value" else False),
                empty_seed=(is_empty_seed if sn["search_store_form"] == "value" else False),
            )
            ch0["slot"] = slot

    def check_step(self, node, state, ctx=None, is_choice_test=False):
        state = state.clone()
        state.catcher_may_fail = False
        state.catcher_must_fail = False
        oid = node["op_id"]
        op = BY_ID[oid]
        name = op.name
        children = node["children"]
        as_name = node.get("as_name")
        line_no = node["line"]
        self._last_line = line_no

        # Reserve header slot BEFORE visiting children, NOT visible inside children (§K1).
        reserved_slot = None
        if as_name is not None:
            if op.result in ("a", "x") and oid not in (12,):
                fail(line_no, f'"{name}" does not produce a value and cannot use "as {as_name}".')
            if oid == 12:
                # Only move/copy inside active watch a path may bind a quiet destination.
                if not (ctx and ctx.get("in_watch")):
                    fail(line_no, '"move, copy, or delete" can use "as" only for move or copy inside "watch a path".')
            reserved_slot = self._check_fresh_name(as_name, line_no, state)
            node["as_slot"] = reserved_slot

        has_from, rest = self._check_from_prefix(node, state)
        out = state.clone()
        out.last_time_ok = False
        out.live_file = None  # Default: clear live file (§H2); specific ops override.

        # --- Dispatch exact signature/semantic checks for ops 1..75 ---
        if oid == 1:
            out = self._check_choice(node, state, ctx=ctx)

        elif oid == 2:
            if ctx and ctx.get("is_parallel_repeat"):
                pass
            out = self._check_repeat(node, state, ctx=ctx)

        elif oid == 3:
            if children:
                fail(line_no, '"stop" takes no lines under it.')
            if not (ctx and ctx.get("in_repeat")):
                fail(line_no, '"stop" is only allowed inside a "repeat" step.')
            if ctx and ctx.get("stop_exits") is not None:
                snap = state.clone()
                snap.live_file = None
                ctx["stop_exits"].append(snap)
            out.continues = False
            out.exit_kind = "stop"

        elif oid == 4:
            out = self._check_name_a_value(node, state, ctx=ctx)

        elif oid == 5:
            if len(children) != 3:
                fail(line_no, f'compare needs 3 lines (left, right, relation), got {len(children)}.')
            _, l_st = self._check_operand(children[0], state, role="left", op_ctx=ctx, return_state=True)
            _, r_st = self._check_operand(children[1], state, role="right", op_ctx=ctx, return_state=True)
            self._apply_operand_flow(out, l_st)
            self._apply_operand_flow(out, r_st)
            rel = children[2]
            if rel.get("kind") != "text" or rel.get("quoted") or rel.get("raw") not in RELATIONS:
                fail(rel["line"], f'compare relation must be one of: {", ".join(RELATIONS)}.')
            out.last_avail = True
            out.last_kinds = frozenset({"text"})

        elif oid == 6:
            if not children:
                fail(line_no, '"hand back a result" needs at least one value line.')
            for ch in children:
                self._check_value_leaf(ch, state, role="value")
            out.last_avail = True
            out.last_kinds = frozenset({"text"})
            out.last_time_ok = (len(children) == 1 and _is_quoted_leaf(children[0]))

        elif oid == 7:
            if len(children) != 1:
                fail(line_no, f'"read a file" needs exactly 1 line (a path or "standard input"), got {len(children)}.')
            ch0 = children[0]
            if _is_fixed(ch0, "standard input"):
                if ctx and ctx.get("forbid_stdin"):
                    fail(ch0["line"], "Read standard input before this operation and save it with as.")
                node["form"] = "stdin"
                out.live_file = None
            else:
                self._check_value_leaf(ch0, state, role="path", require_path=True)
                node["form"] = "path"
                if not is_choice_test:
                    out.live_file = LiveFile("armed", origin_node=node)
            out.last_avail = True
            out.last_kinds = frozenset({"text"})
            out.last_time_ok = True

        elif oid == 8:
            children = self._file_writer_mode(children, "write a file")
            if not children:
                fail(line_no, '"write a file" needs a path (or "exact bytes", path, value).')
            if _is_fixed(children[0], "exact bytes"):
                if len(children) != 3:
                    fail(line_no, '"write a file" with "exact bytes" needs exactly 3 lines: exact bytes, path, value.')
                self._check_value_leaf(children[1], state, role="path", require_path=True)
                self._check_value_leaf(children[2], state, role="value")
                node["form"] = "exact_bytes"
            else:
                self._check_value_leaf(children[0], state, role="path", require_path=True)
                for ch in children[1:]:
                    self._check_value_leaf(ch, state, role="value")
                node["form"] = "lines"
            out.last_avail = False
            out.last_kinds = frozenset()

        elif oid == 9:
            if len(children) < 2:
                fail(line_no, '"append" needs a path and at least one value line.')
            self._check_value_leaf(children[0], state, role="path", require_path=True)
            for ch in children[1:]:
                self._check_value_leaf(ch, state, role="value")
            out.last_avail = False
            out.last_kinds = frozenset()

        elif oid == 10:
            if len(children) != 1:
                fail(line_no, f'"list a directory" needs exactly 1 path line, got {len(children)}.')
            self._check_value_leaf(children[0], state, role="path", require_path=True)
            out.last_avail = True
            out.last_kinds = frozenset({"text"})

        elif oid == 11:
            if len(children) not in (1, 2):
                fail(line_no, f'"find files by name" needs 1 or 2 lines ([path], pattern), got {len(children)}.')
            if len(children) == 2:
                self._check_value_leaf(children[0], state, role="path", require_path=True)
                self._check_value_leaf(children[1], state, role="pattern")
            else:
                self._check_value_leaf(children[0], state, role="pattern")
            out.last_avail = True
            out.last_kinds = frozenset({"text"})

        elif oid == 12:
            if not children:
                fail(line_no, '"move, copy, or delete" needs a mode line ("move", "copy", or "delete").')
            mode_ch = children[0]
            if mode_ch.get("kind") != "text" or mode_ch.get("quoted") or mode_ch.get("raw") not in ("move", "copy", "delete"):
                fail(mode_ch["line"], 'mode must be "move", "copy", or "delete".')
            mode = mode_ch["raw"]
            replace = len(children) > 2 and _is_fixed(children[-1], "replace")
            if replace and mode == "delete":
                fail(children[-1]["line"], '"replace" is only allowed with "move" or "copy".')
            if mode == "delete":
                if as_name is not None:
                    fail(line_no, '"move, copy, or delete" with "delete" cannot use "as".')
                if len(children) != 2:
                    fail(line_no, f'"delete" needs exactly 2 lines (delete, path), got {len(children)}.')
                self._check_value_leaf(children[1], state, role="path", require_path=True)
                node["form"] = "delete"
                out.last_avail = False
                out.last_kinds = frozenset()
            else:
                operands = children[:-1] if replace else children
                if len(operands) == 3:
                    self._check_value_leaf(children[1], state, role="path", require_path=True)
                    self._check_value_leaf(children[2], state, role="path", require_path=True)
                elif len(operands) == 4:
                    if not (ctx and ctx.get("in_watch") and ctx.get("in_batch_repeat")):
                        fail(line_no, 'the four-child "move"/"copy ... the folder" form is only allowed inside the batch repeat of "watch a path".')
                    src_kinds = self._check_value_leaf(children[1], state, role="path", require_path=True)
                    if src_kinds != frozenset({"path_member"}):
                        fail(children[1]["line"], 'the four-child "move"/"copy ... the folder" form requires a watched member as source.')
                    if not _is_fixed(children[2], "the folder"):
                        fail(children[2]["line"], 'optional 3rd line for move/copy must be "the folder".')
                    self._check_value_leaf(children[3], state, role="path", require_path=True)
                else:
                    fail(line_no, f'"{mode}" needs 3 or 4 lines ({mode}, source, [the folder], destination), optionally followed by "replace".')
                if replace:
                    node["replace"] = True
                node["form"] = mode
                if ctx and ctx.get("in_watch"):
                    node["in_watch"] = True
                    out.last_avail = True
                    out.last_kinds = frozenset({"text"})
                else:
                    out.last_avail = False
                    out.last_kinds = frozenset()

        elif oid == 13:
            if not has_from and not state.last_avail:
                fail(line_no, '"search text" needs a previous result or a "from" line.')
            if not rest:
                fail(line_no, '"search text" needs at least one search term.')
            search_name = None
            if _is_step(rest[-1]):
                if rest[-1]["op_id"] != 4:
                    fail(rest[-1]["line"], 'only a trailing "name a value" step is allowed under "search text".')
                search_name = rest[-1]
                terms = rest[:-1]
            else:
                terms = rest
            if not terms:
                fail(line_no, '"search text" needs at least one search term before the naming child.')
            for t in terms:
                self._check_value_leaf(t, state, role="term")
            out.last_avail = True
            out.last_kinds = frozenset({"text"})
            if search_name is not None:
                self._check_search_naming_child(search_name, state, out, ctx=ctx)

        elif oid == 14:
            in_place_node = None
            if rest and _is_fixed(rest[0], "in place"):
                if has_from:
                    fail(rest[0]["line"], '"replace text" cannot combine "from" and "in place".')
                in_place_node = rest[0]
                body = rest[1:]
            else:
                body = rest
            # Also reject "in place" after anything else.
            for ch in body:
                if _is_fixed(ch, "in place"):
                    if has_from:
                        fail(ch["line"], '"replace text" cannot combine "from" and "in place".')
                    fail(ch["line"], '"in place" must be the first line under "replace text".')
            seps = [i for i, ch in enumerate(body) if _is_sep(ch)]
            if len(seps) != 1 or body[seps[0]]["sep"] != "---":
                fail(line_no, '"replace text" needs exactly one plain "---" separator between old and new lines.')
            s_idx = seps[0]
            old_part = body[:s_idx]
            new_part = body[s_idx + 1:]
            if not old_part:
                fail(line_no, '"replace text" needs at least one old line before "---".')
            if len(old_part) == 1 and _is_quoted_leaf(old_part[0]) and not old_part[0]["decoded"]:
                fail(old_part[0]["line"], '"replace text" needs nonempty old text before "---".')
            for ch in old_part:
                self._check_value_leaf(ch, state, role="old text")
            for ch in new_part:
                self._check_value_leaf(ch, state, role="new text")
            if in_place_node is not None:
                if state.live_file is None:
                    fail(
                        in_place_node["line"],
                        "in place needs a live file on every path. Read the file directly above replace text, or use a pure replacement and write the result.",
                    )
                if state.live_file.mode == "read_test":
                    self._emit_h3_repair(in_place_node, node, state.live_file.read_test)
                node["form"] = "in_place"
                out.live_file = LiveFile("armed", origin_node=node)
            else:
                if not has_from and not state.last_avail:
                    fail(line_no, '"replace text" needs a previous result, a "from" line, or "in place".')
                node["form"] = "pure"
                out.live_file = None
            out.last_avail = True
            out.last_kinds = frozenset({"text"})

        elif oid == 15:
            seps = [i for i, ch in enumerate(children) if _is_sep(ch)]
            if seps:
                if len(seps) != 1 or children[seps[0]]["sep"] != "---":
                    fail(line_no, '"split and join lines" allows at most one plain "---" separator.')
                s_idx = seps[0]
                if s_idx < 1 or len(children) - s_idx - 1 != 1:
                    fail(line_no, 'split form needs one or more values, "---", then one delimiter value.')
                for ch in children[:s_idx]:
                    self._check_value_leaf(ch, state, role="value")
                self._check_value_leaf(children[s_idx + 1], state, role="separator")
                if _is_quoted_leaf(children[s_idx + 1]) and children[s_idx + 1]["decoded"] == "":
                    fail(children[s_idx + 1]["line"], "delimiter cannot be empty.")
                node["form"] = "split"
            else:
                if len(children) < 2:
                    fail(line_no, 'join form needs at least two value lines.')
                for ch in children:
                    self._check_value_leaf(ch, state, role="value")
                node["form"] = "join"
            out.last_avail = True
            out.last_kinds = frozenset({"text"})

        elif oid == 16:
            if has_from:
                if len(rest) == 0:
                    node["form"] = "from_value"
                elif len(rest) == 1 and _is_fixed(rest[0], "lines"):
                    node["form"] = "from_lines"
                else:
                    fail(line_no, '"read JSON" with "from" accepts only an optional "lines" marker (no path).')
            else:
                if len(rest) == 0:
                    if not state.last_avail:
                        fail(line_no, '"read JSON" without a path needs a previous result or a "from" line.')
                    node["form"] = "implicit_value"
                elif len(rest) == 1:
                    if _is_fixed(rest[0], "lines"):
                        if not state.last_avail:
                            fail(line_no, '"read JSON" with "lines" and no path needs a previous result or a "from" line.')
                        node["form"] = "implicit_lines"
                    else:
                        self._check_value_leaf(rest[0], state, role="path", require_path=True)
                        node["form"] = "file_value"
                elif len(rest) == 2 and _is_fixed(rest[0], "lines"):
                    self._check_value_leaf(rest[1], state, role="path", require_path=True)
                    node["form"] = "file_lines"
                else:
                    fail(line_no, '"read JSON" takes empty, path, "lines" [path], or "from" V ["lines"].')
            out.last_avail = True
            out.last_kinds = frozenset({"json"})

        elif oid == 17:
            rest = self._file_writer_mode(rest, "write JSON")
            if not has_from and not state.last_avail:
                fail(line_no, '"write JSON" needs a previous result or a "from" line.')
            if len(rest) == 1:
                self._check_value_leaf(rest[0], state, role="path", require_path=True)
                node["form"] = "value"
            elif len(rest) == 2 and _is_fixed(rest[0], "lines"):
                self._check_value_leaf(rest[1], state, role="path", require_path=True)
                node["form"] = "lines"
            else:
                fail(line_no, '"write JSON" needs [from V] [lines] P.')
            out.last_avail = True
            out.last_kinds = frozenset({"text"})

        elif oid == 18:
            if not has_from and not state.last_avail:
                fail(line_no, '"get one field" needs a previous result or a "from" line.')
            if len(rest) not in (1, 2) or (len(rest) == 2 and not any(
                _is_fixed(rest[1], "type " + kind)
                for kind in ("string", "number", "boolean", "array", "object", "null")
            )):
                fail(line_no, '"get one field" needs a field name and optionally a type string, number, boolean, array, object, or null line.')
            self._check_value_leaf(rest[0], state, role="field")
            out.last_avail = True
            out.last_kinds = frozenset({"json"})

        elif oid == 19:
            if len(children) > 1:
                fail(line_no, '"current time" takes 0 or 1 zone line.')
            if len(children) == 1:
                self._check_value_leaf(children[0], state, role="zone")
            out.last_avail = True
            out.last_kinds = frozenset({"time"})
            out.last_time_ok = True

        elif oid == 20:
            if len(children) != 1:
                fail(line_no, '"wait" needs exactly 1 duration line.')
            self._check_value_leaf(children[0], state, role="seconds")
            if _is_quoted_leaf(children[0]) or children[0].get("leaf_kind") == "number":
                raw_w = _leaf_value_str(children[0])
                if not _WAIT_DECIMAL_RE.match(raw_w):
                    fail(children[0]["line"], f'"{raw_w}" is not a valid wait duration.')
                try:
                    dw = Decimal(raw_w)
                except InvalidOperation:
                    fail(children[0]["line"], f'"{raw_w}" is not a valid wait duration.')
                if not dw.is_finite() or dw <= 0 or dw > Decimal(INT64_MAX):
                    fail(children[0]["line"], "wait duration must be a finite positive decimal within signed 64-bit seconds.")
            out.last_avail = False
            out.last_kinds = frozenset()

        elif oid == 21:
            if len(children) != 1 or not _is_step(children[0]):
                fail(line_no, '"how long something took" needs exactly 1 nested step.')
            t_state = state.clone()
            t_state.live_file = None
            t_out = self.check_step(children[0], t_state, ctx=ctx)
            out.names = {k: v for k, v in t_out.names.items() if k in state.names}
            out.continues = t_out.continues
            out.exit_kind = t_out.exit_kind
            out.catcher_may_fail = (False if t_out.continues else t_out.catcher_may_fail)
            out.catcher_must_fail = (False if t_out.continues else t_out.catcher_must_fail)
            out.live_file = None
            if out.continues:
                out.last_avail = True
                out.last_kinds = frozenset({"text"})
                out.last_time_ok = False
            else:
                out.last_avail = False
                out.last_kinds = frozenset()
                out.last_time_ok = False

        elif oid == 22:
            if len(children) < 3:
                fail(line_no, '"HTTP request" needs method, address, timeout, optional header pairs, and optional "read JSON".')
            m_ch = children[0]
            if m_ch.get("kind") != "text" or m_ch.get("quoted") or m_ch.get("raw") not in METHODS:
                fail(m_ch["line"], 'HTTP method must be "GET" or "POST".')
            self._check_value_leaf(children[1], state, role="address")
            self._check_value_leaf(children[2], state, role="timeout", require_uint=True)
            tail = children[3:]
            if tail and _is_step(tail[-1]):
                rj = tail[-1]
                if rj["op_id"] != 16:
                    fail(rj["line"], 'only a trailing "read JSON" step is allowed under "HTTP request".')
                if rj.get("as_name"):
                    fail(rj["line"], 'trailing "read JSON" under "HTTP request" cannot have an "as" binding.')
                # Check read JSON operand as a no-from step (request body from prior last, C259).
                rj_state = state.clone()
                rj_state.live_file = None
                self.check_step(rj, rj_state, ctx=ctx)
                tail = tail[:-1]
            if len(tail) % 2 != 0:
                fail(line_no, '"HTTP request" headers must come in name/value pairs.')
            for h in tail:
                self._check_value_leaf(h, state, role="header")
            out.last_avail = True
            out.last_kinds = frozenset({"text"})

        elif oid in (23, 40):
            if not children:
                fail(line_no, f'"{name}" needs a program line.')
            tail = children
            if _is_step(tail[-1]):
                env_step = tail[-1]
                if env_step["op_id"] != 24:
                    fail(env_step["line"], f'only a trailing "environment" step is allowed under "{name}".')
                if env_step.get("as_name"):
                    fail(env_step["line"], '"environment" cannot have an "as" binding.')
                self._check_environment_step(env_step, state)
                tail = tail[:-1]
            if not tail:
                fail(line_no, f'"{name}" needs at least one program line before "environment".')
            for ch in tail:
                self._check_value_leaf(ch, state, role="argument")
            if oid == 23:
                out.last_avail = True
                out.last_kinds = frozenset({"text"})
            else:
                out.last_avail = False
                out.last_kinds = frozenset()

        elif oid == 24:
            # Standalone/root environment is ALWAYS a signature error (§D, §L).
            fail(
                line_no,
                '"environment" is only valid as the last child of "run a command" or "start a command and leave it running".',
            )

        elif oid == 25:
            if len(children) != 1:
                fail(line_no, '"working directory" needs exactly 1 path line.')
            self._check_value_leaf(children[0], state, role="path", require_path=True)
            out.last_avail = True
            out.last_kinds = frozenset({"text"})

        elif oid == 26:
            if len(rest) > 1:
                fail(line_no, '"count" takes at most 1 quoted filter line (after optional "from").')
            if len(rest) == 1:
                fch = rest[0]
                if not _is_quoted_leaf(fch):
                    fail(fch["line"], '"count" filter must be one quoted literal such as "count of Hit, Get".')
                parse_count_filter(fch["decoded"], fch["line"])
                node["form"] = "filtered"
            else:
                if not has_from and not state.last_avail:
                    fail(line_no, 'unfiltered "count" needs a previous result or a "from" line.')
                node["form"] = "all_lines"
            out.last_avail = True
            out.last_kinds = frozenset({"text"})

        elif oid == 27:
            if len(children) != 3:
                fail(line_no, '"new user id" needs 3 lines: first name, last name, and existing usernames name.')
            self._check_value_leaf(children[0], state, role="first name")
            self._check_value_leaf(children[1], state, role="last name")
            self._check_stored_name(children[2], state, role="usernames")
            out.last_avail = True
            out.last_kinds = frozenset({"text"})

        elif oid == 28:
            if not children:
                fail(line_no, '"fail with a short message" needs at least 1 message line.')
            for ch in children:
                self._check_value_leaf(ch, state, role="message")
            out.continues = False
            out.exit_kind = "fail"
            out.catcher_may_fail = True
            out.catcher_must_fail = True

        elif oid == 29:
            args = list(children)
            if args and not _is_step(args[0]) and not _is_fixed(args[0], "quiet failure"):
                self._check_value_leaf(args.pop(0), state, role="retries", require_zint=True)
            if args and _is_fixed(args[0], "quiet failure"):
                args.pop(0)
            if len(args) != 1:
                fail(line_no, '"retry a step" takes [count], [quiet failure], and 1 step.')
            target = args[0]
            if not _is_step(target):
                fail(target["line"], '"retry a step" target must be a step.')
            r_depth = (ctx.get("catch_depth", 0) if ctx else 0)
            if r_depth >= 64:
                fail(line_no, "this listing is nested too deeply (at most 64 nested catchers).")
            r_ctx = dict(ctx) if ctx else {}
            r_ctx["catch_depth"] = r_depth + 1
            r_state = state.clone()
            r_state.live_file = None  # §H2: retry child does not inherit live file
            r_out = self.check_step(target, r_state, ctx=r_ctx, is_choice_test=True)
            exhaust = state.clone()
            exhaust.continues = True
            exhaust.exit_kind = "normal"
            exhaust.live_file = None
            exhaust.catcher_may_fail = True
            if BY_ID[target["op_id"]].result not in ("a", "x"):
                exhaust.last_avail = True
                exhaust.last_kinds = frozenset({"text"})
                exhaust.last_time_ok = False
            else:
                exhaust.last_avail = False
                exhaust.last_kinds = frozenset()
                exhaust.last_time_ok = False
            target_can_exhaust = (
                self._step_can_reject(target)
                or r_out.catcher_may_fail
                or r_out.catcher_must_fail
                or target["op_id"] in (23, 33, 56)
            )
            if r_out.exit_kind in ("nonfinishing", "stop"):
                if target_can_exhaust:
                    out = exhaust
                    out.catcher_must_fail = True
                else:
                    out = r_out.clone()
                    out.names = {k: v for k, v in out.names.items() if k in state.names}
                    out.live_file = None
            else:
                if r_out.exit_kind == "fail" or r_out.catcher_must_fail:
                    # §G4: always-exhausted retry continues for caller, fails for direct catcher
                    out = exhaust
                    out.catcher_must_fail = True
                else:
                    succ = r_out.clone()
                    succ.names = {k: v for k, v in succ.names.items() if k in state.names}
                    succ.live_file = None
                    succ.continues = True
                    succ.exit_kind = "normal"
                    can_exhaust = (
                        self._step_can_reject(target)
                        or r_out.catcher_may_fail
                        or r_out.catcher_must_fail
                        or target["op_id"] in (23, 33, 56)
                    )
                    if can_exhaust:
                        # A directly tested exhaustion takes the rejection edge.
                        out = succ if is_choice_test else _merge_states([succ, exhaust], self.slots)
                        out.live_file = None
                        out.catcher_may_fail = True
                        out.catcher_must_fail = False
                    else:
                        out = succ

        elif oid == 30:
            if len(children) != 2:
                fail(line_no, '"do several at once" needs 2 lines: worker count and a nested "repeat" step.')
            self._check_value_leaf(children[0], state, role="worker count", require_uint=True)
            rep = children[1]
            if not _is_step(rep) or rep["op_id"] != 2:
                fail(rep["line"], 'the second child of "do several at once" must be a "repeat" step.')
            if rep.get("as_name"):
                fail(rep["line"], 'the "repeat" step inside "do several at once" cannot have an "as" binding.')
            out = self._check_repeat(rep, state.clone(), ctx=ctx, is_parallel=True)

        elif oid == 31:
            if not children:
                fail(line_no, '"do several in order and stop at the first failure" needs at least 1 step.')
            for ch in children:
                if not _is_step(ch):
                    fail(ch["line"], 'every child of "do several in order and stop at the first failure" must be a step.')
            seen_fail = False
            seen_cmd = False
            for ch in children:
                if seen_fail:
                    fail(ch["line"], 'no direct step is allowed after "fail with a short message" in an in-order block.')
                if ch["op_id"] == 28:
                    seen_fail = True
                if seen_cmd:
                    hit = self._find_status_choice(ch)
                    if hit is not None:
                        fail(hit["line"], f'put the choice checking "{hit["raw"]}" after this block, not inside it.')
                if ch["op_id"] in (23, 56):
                    seen_cmd = True
            cur = state.clone()
            cur.live_file = None
            stop_states = []
            block_must_fail = False
            b_depth = (ctx.get("catch_depth", 0) if ctx else 0)
            if b_depth >= 64:
                fail(line_no, "this listing is nested too deeply (at most 64 nested catchers).")
            b_ctx = dict(ctx) if ctx else {}
            b_ctx["catch_depth"] = b_depth + 1
            dead_ctx = dict(b_ctx)
            dead_ctx["stop_exits"] = None
            dead_cur = None
            for ch in children:
                if not cur.continues:
                    if dead_cur is None:
                        dead_cur = cur.clone()
                    dead_cur.continues = True
                    dead_cur.exit_kind = "normal"
                    dead_cur.live_file = None
                    dead_cur = self.check_step(ch, dead_cur, ctx=dead_ctx)
                    continue
                ch_entry = cur.clone()
                nxt = self.check_step(ch, cur.clone(), ctx=b_ctx, is_choice_test=ch["op_id"] == 29)
                is_nested_block = (ch["op_id"] == 31)
                ch_can_stop = (
                    self._step_can_reject(ch)
                    or ch["op_id"] in (23, 28, 33, 56)
                    or (
                        not is_nested_block
                        and (nxt.exit_kind == "fail" or nxt.catcher_may_fail or nxt.catcher_must_fail)
                    )
                )
                if ch_can_stop:
                    stopped = ch_entry.clone()
                    stopped.names = {k: v for k, v in stopped.names.items() if k in state.names}
                    stopped.continues = True
                    stopped.exit_kind = "normal"
                    stopped.live_file = None
                    stopped.last_avail = True
                    stopped.last_kinds = frozenset({"text"})
                    stopped.last_time_ok = False
                    stop_states.append(stopped)
                if not is_nested_block and nxt.catcher_must_fail:
                    block_must_fail = True
                    cur = nxt.clone()
                    cur.continues = False
                    cur.exit_kind = "fail"
                    cur.live_file = None
                elif is_nested_block:
                    cur = nxt.clone()
                    cur.catcher_may_fail = False
                    cur.catcher_must_fail = False
                else:
                    cur = nxt
            if cur.exit_kind in ("nonfinishing", "stop") and not stop_states:
                out = cur.clone()
                out.names = {k: v for k, v in out.names.items() if k in state.names}
                out.live_file = None
            elif cur.exit_kind in ("nonfinishing", "stop") or cur.exit_kind == "fail" or block_must_fail:
                # §G3: earlier rejection or unconditional stop still lets caller proceed;
                # a direct catcher sees the block as failing.
                out = _merge_states(stop_states, self.slots) if stop_states else state.clone()
                out.names = {k: v for k, v in out.names.items() if k in state.names}
                out.continues = True
                out.exit_kind = "normal"
                out.live_file = None
                out.catcher_may_fail = True
                out.catcher_must_fail = True
            else:
                norm = cur.clone()
                norm.names = {k: v for k, v in norm.names.items() if k in state.names}
                norm.live_file = None
                if stop_states:
                    out = norm if is_choice_test else _merge_states([norm] + stop_states, self.slots)
                    out.live_file = None
                    out.catcher_may_fail = True
                    out.catcher_must_fail = False
                else:
                    out = norm

        elif oid == 32:
            if len(children) < 3:
                fail(line_no, '"watch a path" needs seconds, path, and at least 1 step.')
            self._check_value_leaf(children[0], state, role="seconds", require_uint=True)
            self._check_value_leaf(children[1], state, role="path", require_path=True)
            for ch in children[2:]:
                if not _is_step(ch):
                    fail(ch["line"], 'work under "watch a path" must be steps.')
            w_state = state.clone()
            w_state.last_avail = True
            w_state.last_kinds = frozenset({"path_batch"})
            w_state.last_time_ok = False
            w_state.member_avail = False
            w_state.member_kinds = frozenset()
            w_state.member_time_ok = False
            w_state.live_file = None
            w_ctx = dict(ctx) if ctx else {}
            w_ctx["in_watch"] = True
            w_ctx["forbid_stdin"] = True
            # Event handler boundary: stop cannot exit an enclosing outer repeat (Python/Rust/Go/C/Bash convention).
            w_ctx["in_repeat"] = False
            w_ctx["stop_exits"] = None
            self._check_sequence(children[2:], w_state, ctx=w_ctx)
            out.continues = False
            out.exit_kind = "nonfinishing"

        elif oid == 33:
            if len(children) not in (3, 4) or (len(children) == 4 and not _is_fixed(children[3], "each line")):
                fail(line_no, '"match a pattern" needs mode (search/whole), pattern, text, and optional "each line".')
            mode_ch = children[0]
            if mode_ch.get("kind") != "text" or mode_ch.get("quoted") or mode_ch.get("raw") not in ("search", "whole"):
                fail(mode_ch["line"], '"match a pattern" mode must be "search" or "whole".')
            self._check_value_leaf(children[1], state, role="pattern")
            if _is_quoted_leaf(children[1]) and not posix_extended_ok(children[1]["decoded"]):
                fail(children[1]["line"], f'"{children[1]["decoded"]}" is not a valid POSIX extended pattern.')
            self._check_value_leaf(children[2], state, role="text")
            out.last_avail = True
            out.last_kinds = frozenset({"match"})

        elif oid == 34:
            if len(children) == 1:
                self._check_value_leaf(children[0], state, role="path", require_path=True)
                node["form"] = "whole"
            elif len(children) == 3 and _is_fixed(children[0], "column"):
                self._check_value_leaf(children[1], state, role="column")
                self._check_value_leaf(children[2], state, role="row")
                node["form"] = "column"
            else:
                fail(line_no, '"read a table" needs a path, or "column", column name, and row.')
            out.last_avail = True
            out.last_kinds = frozenset({"csv_row"})

        elif oid == 35:
            children = self._file_writer_mode(children, "write a table")
            minimal = bool(children and _is_fixed(children[0], "minimal quotes"))
            args = children[1:] if minimal else children
            if args and _is_fixed(args[0], "whole"):
                if len(args) < 6 or not _is_fixed(args[2], "columns"):
                    fail(line_no, '"write a table" with "whole" needs a path, "columns", names, and "row" with cells.')
                self._check_value_leaf(args[1], state, role="path", require_path=True)
                row_candidates = [i for i, ch in enumerate(args) if _is_fixed(ch, "row")]
                markers = row_candidates[:1]
                if not markers or markers[0] <= 3:
                    fail(line_no, '"write a table" with "whole" needs column names followed by "row" and cells.')
                width = markers[0] - 3
                markers += [i for i in range(markers[0] + width + 1, len(args), width + 1)
                            if _is_fixed(args[i], "row")]
                for i, ch in enumerate(args[3:], 3):
                    if i not in markers and _is_fixed(ch, "row") and "row" in state.names:
                        ch["leaf_kind"] = "identifier"
                for ch in args[3:markers[0]]:
                    self._check_value_leaf(ch, state, role="column")
                for start, end in zip(markers, markers[1:] + [len(args)]):
                    if end - start - 1 != width:
                        fail(args[start]["line"], '"write a table" row needs one cell per column.')
                    for ch in args[start + 1:end]:
                        self._check_value_leaf(ch, state, role="value")
                node["form"] = "whole"
            elif args and _is_fixed(args[0], "columns"):
                if len(args) < 3:
                    fail(line_no, '"write a table" with "columns" needs "columns", path, and at least 1 column name.')
                self._check_value_leaf(args[1], state, role="path", require_path=True)
                for ch in args[2:]:
                    self._check_value_leaf(ch, state, role="column")
                node["form"] = "columns"
            else:
                if len(args) < 2:
                    fail(line_no, '"write a table" needs a path and at least 1 value.')
                self._check_value_leaf(args[0], state, role="path", require_path=True)
                for ch in args[1:]:
                    self._check_value_leaf(ch, state, role="value")
                node["form"] = "rows"
            node["minimal_quotes"] = minimal
            out.last_avail = True
            out.last_kinds = frozenset({"csv_row"})

        elif oid == 36:
            if len(children) != 2:
                fail(line_no, '"read a config file" needs 2 lines: path and key.')
            self._check_value_leaf(children[0], state, role="path", require_path=True)
            self._check_value_leaf(children[1], state, role="key")
            if (_is_quoted_leaf(children[1]) or children[1].get("leaf_kind") == "number") and "." in _leaf_value_str(children[1]):
                fail(children[1]["line"], "config keys cannot contain dots.")
            out.last_avail = True
            out.last_kinds = frozenset({"text"})

        elif oid == 37:
            if has_from:
                sv = node["from_child"]["source_value"]
                ok = self._expr_time_ok(sv, state, allow_direct_int=True)
            else:
                if not state.last_avail:
                    fail(line_no, '"format a time" needs a previous result or a "from" line.')
                ok = state.last_time_ok
            if not ok:
                fail(line_no, '"format a time" requires an eligible time source.')
            if len(rest) != 1:
                fail(line_no, '"format a time" needs exactly 1 format line (after optional "from").')
            self._check_value_leaf(rest[0], state, role="format")
            out.last_avail = True
            out.last_kinds = frozenset({"text"})

        elif oid == 38:
            if len(children) < 4 or (len(children) - 1) % 3 != 0:
                fail(line_no, '"listen for HTTP" needs a port followed by one or more (method, path, step) routes.')
            self._check_value_leaf(children[0], state, role="port", require_uint=True)
            if _is_quoted_leaf(children[0]) or children[0].get("leaf_kind") == "number":
                port_val = _whole_value(_leaf_value_str(children[0]))
                if port_val is not None and not (1 <= port_val <= 65535):
                    fail(children[0]["line"], f"port {port_val} must be between 1 and 65535.")
            for i in range(1, len(children), 3):
                m_ch, p_ch, s_ch = children[i], children[i + 1], children[i + 2]
                if m_ch.get("kind") != "text" or m_ch.get("quoted") or m_ch.get("raw") not in METHODS:
                    fail(m_ch["line"], 'route method must be "GET" or "POST".')
                self._check_value_leaf(p_ch, state, role="route path")
                if (_is_quoted_leaf(p_ch) or p_ch.get("leaf_kind") == "number") and not _leaf_value_str(p_ch).startswith("/"):
                    fail(p_ch["line"], 'route path must begin with "/".')
                if not _is_step(s_ch):
                    fail(s_ch["line"], 'route handler must be a step.')
                ev_state = state.clone()
                ev_state.last_avail = True
                ev_state.last_kinds = frozenset({"text"})
                ev_state.last_time_ok = False
                ev_state.member_avail = False
                ev_state.member_kinds = frozenset()
                ev_state.member_time_ok = False
                ev_state.live_file = None
                ev_ctx = dict(ctx) if ctx else {}
                ev_ctx["forbid_stdin"] = True
                ev_ctx["in_repeat"] = False
                ev_ctx["stop_exits"] = None
                l_depth = (ctx.get("catch_depth", 0) if ctx else 0)
                if l_depth >= 64:
                    fail(s_ch["line"], "this listing is nested too deeply (at most 64 nested catchers).")
                ev_ctx["catch_depth"] = l_depth + 1
                self.check_step(s_ch, ev_state, ctx=ev_ctx)
            out.continues = False
            out.exit_kind = "nonfinishing"

        elif oid == 39:
            if len(children) != 3:
                fail(line_no, '"download to a file" needs 3 lines: address, path, and timeout.')
            self._check_value_leaf(children[0], state, role="address")
            self._check_value_leaf(children[1], state, role="path", require_path=True)
            self._check_value_leaf(children[2], state, role="timeout", require_uint=True)
            out.last_avail = False
            out.last_kinds = frozenset()

        elif oid == 41:
            if children:
                fail(line_no, '"stop a running command" takes no lines under it.')
            if not self.has_start:
                fail(line_no, '"stop a running command" requires a "start a command and leave it running" step in the listing.')
            out.last_avail = False
            out.last_kinds = frozenset()

        elif oid == 42:
            if len(children) < 4 or len(children) % 2 != 0:
                fail(line_no, '"save a row" needs database path, table name, and one or more column/value pairs.')
            self._check_value_leaf(children[0], state, role="path", require_path=True)
            self._check_value_leaf(children[1], state, role="table")
            for index, ch in enumerate(children[2:]):
                self._check_value_leaf(ch, state, role="pair")
                if index % 2 == 0 and _is_quoted_leaf(ch) and ch["decoded"].lower() == "id":
                    fail(ch["line"], '"save a row" generates the id. Remove the id pair.')
            out.last_avail = True
            out.last_kinds = frozenset({"text"})

        elif oid == 43:
            if len(children) != 4:
                fail(line_no, '"find a row" needs 4 lines: database path, table name, column, and value.')
            self._check_value_leaf(children[0], state, role="path", require_path=True)
            self._check_value_leaf(children[1], state, role="table")
            self._check_value_leaf(children[2], state, role="column")
            self._check_value_leaf(children[3], state, role="value")
            out.last_avail = True
            out.last_kinds = frozenset({"text"})

        elif oid == 44:
            if len(children) < 6 or len(children) % 2 != 0:
                fail(line_no, '"change a row" needs database path, table name, match pair, and one or more update pairs.')
            self._check_value_leaf(children[0], state, role="path", require_path=True)
            self._check_value_leaf(children[1], state, role="table")
            for ch in children[2:]:
                self._check_value_leaf(ch, state, role="pair")
            out.last_avail = True
            out.last_kinds = frozenset({"text"})

        elif oid == 45:
            if len(children) != 4:
                fail(line_no, '"delete a row" needs 4 lines: database path, table name, column, and value.')
            self._check_value_leaf(children[0], state, role="path", require_path=True)
            self._check_value_leaf(children[1], state, role="table")
            self._check_value_leaf(children[2], state, role="column")
            self._check_value_leaf(children[3], state, role="value")
            out.last_avail = False
            out.last_kinds = frozenset()

        elif oid == 46:
            if len(children) != 1:
                fail(line_no, '"random number" needs exactly 1 positive whole number line.')
            self._check_value_leaf(children[0], state, role="maximum", require_uint=True)
            out.last_avail = True
            out.last_kinds = frozenset({"text"})

        elif oid == 47:
            if len(children) != 3:
                fail(line_no, '"math" needs 3 lines: left, right, and arithmetic operator.')
            _, l_st = self._check_operand(children[0], state, role="left", op_ctx=ctx, return_state=True)
            self._check_whole_literal(children[0], role="math operand")
            _, r_st = self._check_operand(children[1], state, role="right", op_ctx=ctx, return_state=True)
            self._check_whole_literal(children[1], role="math operand")
            self._apply_operand_flow(out, l_st)
            self._apply_operand_flow(out, r_st)
            op_ch = children[2]
            if op_ch.get("kind") != "text" or op_ch.get("quoted") or op_ch.get("raw") not in ARITHMETIC:
                fail(op_ch["line"], f'math operator must be one of: {", ".join(ARITHMETIC)}.')
            out.last_avail = True
            out.last_kinds = frozenset({"text", "number"})
            out.last_time_ok = True

        elif oid == 48:
            if len(children) != 1:
                fail(line_no, '"hash" needs exactly 1 path line.')
            self._check_value_leaf(children[0], state, role="path", require_path=True)
            out.last_avail = True
            out.last_kinds = frozenset({"text"})

        elif oid == 49:
            if len(children) != 2:
                fail(line_no, '"compare a secret" needs exactly 2 stored name lines.')
            self._check_stored_name(children[0], state, role="first secret")
            self._check_stored_name(children[1], state, role="second secret")
            out.last_avail = True
            out.last_kinds = frozenset({"text"})

        elif oid == 50:
            if len(children) != 2:
                fail(line_no, '"random token" needs 2 lines: length and alphabet.')
            self._check_value_leaf(children[0], state, role="length", require_uint=True)
            if _is_quoted_leaf(children[0]) or children[0].get("leaf_kind") == "number":
                tok_n = _whole_value(_leaf_value_str(children[0]))
                if tok_n is not None and tok_n > 1048576:
                    fail(children[0]["line"], f"random token length {tok_n} exceeds maximum 1048576.")
            self._check_value_leaf(children[1], state, role="alphabet")
            if _is_quoted_leaf(children[1]) or children[1].get("leaf_kind") == "number":
                tok_a = _leaf_value_str(children[1])
                if tok_a.endswith("\n"):
                    tok_a = tok_a[:-1]
                if tok_a == "":
                    fail(children[1]["line"], "random token requires a nonempty alphabet.")
            out.last_avail = True
            out.last_kinds = frozenset({"text"})

        elif oid == 51:
            if len(children) < 7 or not _is_sep(children[5], "---"):
                fail(line_no, '"send mail" needs 4 values, password name, plain "---", and at least 1 body line.')
            for ch in children[:4]:
                self._check_value_leaf(ch, state, role="mail field")
            self._check_stored_name(children[4], state, role="password")
            for ch in children[6:]:
                self._check_value_leaf(ch, state, role="body")
            out.last_avail = False
            out.last_kinds = frozenset()

        elif oid == 52:
            if len(children) != 2:
                fail(line_no, '"read the text of a web page" needs 2 lines: address and timeout.')
            self._check_value_leaf(children[0], state, role="address")
            self._check_value_leaf(children[1], state, role="timeout", require_uint=True)
            out.last_avail = True
            out.last_kinds = frozenset({"text"})

        elif oid == 53:
            if len(children) != 3:
                fail(line_no, '"zip and unzip" needs 3 lines: "zip" or "unzip", source path, and target path.')
            m_ch = children[0]
            if m_ch.get("kind") != "text" or m_ch.get("quoted") or m_ch.get("raw") not in ("zip", "unzip"):
                fail(m_ch["line"], 'mode must be "zip" or "unzip".')
            self._check_value_leaf(children[1], state, role="path", require_path=True)
            self._check_value_leaf(children[2], state, role="path", require_path=True)
            out.last_avail = False
            out.last_kinds = frozenset()

        elif oid == 54:
            if len(children) not in (1, 3):
                fail(line_no, '"read the text of a PDF" needs a path, or path, first page, and last page.')
            self._check_value_leaf(children[0], state, role="path", require_path=True)
            if len(children) == 3:
                self._check_value_leaf(children[1], state, role="first page", require_uint=True)
                self._check_value_leaf(children[2], state, role="last page", require_uint=True)
                if (
                    (_is_quoted_leaf(children[1]) or children[1].get("leaf_kind") == "number")
                    and (_is_quoted_leaf(children[2]) or children[2].get("leaf_kind") == "number")
                ):
                    p1 = _whole_value(_leaf_value_str(children[1]))
                    p2 = _whole_value(_leaf_value_str(children[2]))
                    if p1 is not None and p2 is not None and p1 > p2:
                        fail(children[2]["line"], f"PDF last page {p2} cannot be before first page {p1}.")
            out.last_avail = True
            out.last_kinds = frozenset({"text"})

        elif oid == 55:
            if len(children) != 4:
                fail(line_no, '"resize an image" needs 4 lines: source path, target path, width, and height.')
            self._check_value_leaf(children[0], state, role="source path", require_path=True)
            self._check_value_leaf(children[1], state, role="target path", require_path=True)
            if (
                (_is_quoted_leaf(children[0]) or children[0].get("leaf_kind") == "number")
                and (_is_quoted_leaf(children[1]) or children[1].get("leaf_kind") == "number")
                and _leaf_value_str(children[0]) == _leaf_value_str(children[1])
            ):
                fail(children[1]["line"], '"resize an image" source and target paths cannot be identical.')
            self._check_value_leaf(children[2], state, role="width", require_uint=True)
            self._check_value_leaf(children[3], state, role="height", require_uint=True)
            out.last_avail = True
            out.last_kinds = frozenset({"text"})

        elif oid == 56:
            if not children:
                fail(line_no, '"raise privileges" needs at least 1 program line.')
            for ch in children:
                self._check_value_leaf(ch, state, role="argument")
            out.last_avail = False
            out.last_kinds = frozenset()

        elif oid == 57:
            if not children:
                out.last_avail = True
                out.last_kinds = frozenset({"text"})
            else:
                if as_name is not None:
                    fail(line_no, '"program arguments" with switches cannot have an "as" binding.')
                if len(children) % 2 != 0:
                    fail(line_no, '"program arguments" needs complete (quoted switch, mode) pairs.')
                seen_flags = set()
                seen_names = set()
                for i in range(0, len(children), 2):
                    sw_ch, md_ch = children[i], children[i + 1]
                    if not _is_quoted_leaf(sw_ch):
                        fail(sw_ch["line"], 'a switch declaration must be a quoted literal like "-c --color".')
                    flags = validate_switch_spec(sw_ch["decoded"], sw_ch["line"])
                    for fl in flags:
                        if fl in seen_flags:
                            fail(sw_ch["line"], f'switch "{fl}" is already declared in this step.')
                        seen_flags.add(fl)
                    if md_ch.get("leaf_kind") != "switch_mode":
                        fail(md_ch["line"], 'expected "value as NAME" or "yes or no as NAME".')
                    sw_name = md_ch["switch_name"]
                    if sw_name in seen_names:
                        fail(md_ch["line"], f'switch name "{sw_name}" is repeated in this step.')
                    seen_names.add(sw_name)
                    slot = self._check_fresh_name(sw_name, md_ch["line"], out)
                    md_ch["slot"] = slot
                    out.names[sw_name] = Binding(slot, md_ch["line"], frozenset({"text"}))
                out.last_avail = False
                out.last_kinds = frozenset()

        elif oid == 58:
            body = children
            strict = False
            if body and _is_fixed(body[-1], "strict walk"):
                strict = True
                body = body[:-1]
                node["strict_walk"] = True
            if len(body) == 2:
                m_idx = 0
            elif len(body) == 3:
                self._check_value_leaf(body[0], state, role="path", require_path=True)
                m_idx = 1
            else:
                fail(line_no, '"find files by age" needs [path], "older than"/"newer than", span, [strict walk].')
            m_ch = body[m_idx]
            if m_ch.get("kind") != "text" or m_ch.get("quoted") or m_ch.get("raw") not in ("older than", "newer than"):
                fail(m_ch["line"], 'expected "older than" or "newer than".')
            span_ch = body[m_idx + 1]
            self._check_value_leaf(span_ch, state, role="age span")
            if _is_quoted_leaf(span_ch) or span_ch.get("leaf_kind") == "number":
                err = _parse_span_text(_leaf_value_str(span_ch), SPAN_UNITS, allow_zero=True)
                if err:
                    fail(span_ch["line"], err)
            out.last_avail = True
            out.last_kinds = frozenset({"text"})

        elif oid == 59:
            if len(children) == 2:
                m_idx = 0
            elif len(children) == 3:
                self._check_value_leaf(children[0], state, role="path", require_path=True)
                m_idx = 1
            else:
                fail(line_no, '"find files by size" needs [path], "larger than"/"smaller than", and size.')
            m_ch = children[m_idx]
            if m_ch.get("kind") != "text" or m_ch.get("quoted") or m_ch.get("raw") not in ("larger than", "smaller than"):
                fail(m_ch["line"], 'expected "larger than" or "smaller than".')
            sz_ch = children[m_idx + 1]
            self._check_value_leaf(sz_ch, state, role="size")
            if _is_quoted_leaf(sz_ch) or sz_ch.get("leaf_kind") == "number":
                err = _parse_span_text(_leaf_value_str(sz_ch), SIZE_UNITS, allow_zero=True)
                if err:
                    fail(sz_ch["line"], err)
            out.last_avail = True
            out.last_kinds = frozenset({"text"})

        elif oid == 60:
            if len(children) == 1:
                p_idx = 0
            elif len(children) == 2:
                self._check_value_leaf(children[0], state, role="path", require_path=True)
                p_idx = 1
            else:
                fail(line_no, '"find files by permission" needs [path] and a permission phrase.')
            perm_ch = children[p_idx]
            if perm_ch.get("kind") != "text" or perm_ch.get("quoted") or perm_ch.get("raw") not in PERMISSIONS:
                fail(perm_ch["line"], f'permission must be one of: {", ".join(PERMISSIONS)}.')
            out.last_avail = True
            out.last_kinds = frozenset({"text"})

        elif oid == 61:
            if not has_from and not state.last_avail:
                fail(line_no, '"sort lines" needs a previous result or a "from" line.')
            if not rest:
                fail(line_no, '"sort lines" needs a direction line.')
            d_ch = rest[0]
            if d_ch.get("kind") == "text" and not d_ch.get("quoted") and d_ch.get("raw") in ("a to z", "z to a"):
                if len(rest) != 1:
                    fail(line_no, f'"{d_ch["raw"]}" sort does not take delimiter or field lines.')
                node["form"] = "alpha"
            elif d_ch.get("kind") == "text" and not d_ch.get("quoted") and d_ch.get("raw") in NUMERIC_ORDERS:
                if len(rest) == 1:
                    node["form"] = "numeric"
                elif len(rest) == 3:
                    delim = rest[1]
                    if not _is_fixed(delim, "spaces"):
                        self._check_value_leaf(delim, state, role="delimiter")
                        if _is_quoted_leaf(delim) and delim["decoded"] == "":
                            fail(delim["line"], "delimiter cannot be empty.")
                    self._check_value_leaf(rest[2], state, role="field", require_uint=True)
                    node["form"] = "numeric_field"
                else:
                    fail(line_no, 'numeric sort takes either neither or both of delimiter and field number.')
            else:
                fail(d_ch["line"], 'sort direction must be "a to z", "z to a", "smallest first", or "largest first".')
            out.last_avail = True
            out.last_kinds = frozenset({"text"})

        elif oid in (62, 67):
            if not has_from and not state.last_avail:
                fail(line_no, f'"{name}" needs a previous result or a "from" line.')
            if rest:
                fail(line_no, f'"{name}" takes no lines (other than optional "from").')
            out.last_avail = True
            out.last_kinds = frozenset({"text"})

        elif oid == 63:
            if not has_from and not state.last_avail:
                fail(line_no, '"take a field" needs a previous result or a "from" line.')
            if len(rest) != 2:
                fail(line_no, '"take a field" needs delimiter and positive field number (after optional "from").')
            if not _is_fixed(rest[0], "spaces"):
                self._check_value_leaf(rest[0], state, role="delimiter")
                if _is_quoted_leaf(rest[0]) and rest[0]["decoded"] == "":
                    fail(rest[0]["line"], "delimiter cannot be empty.")
            self._check_value_leaf(rest[1], state, role="field", require_uint=True)
            out.last_avail = True
            out.last_kinds = frozenset({"text"})

        elif oid == 64:
            if not has_from and not state.last_avail:
                fail(line_no, '"keep lines" needs a previous result or a "from" line.')
            if rest and (_is_fixed(rest[0], "where field") or _is_fixed(rest[0], "require fields")):
                equality = _is_fixed(rest[0], "where field")
                if len(rest) != (4 if equality else 3):
                    fail(line_no, '"keep lines" needs delimiter, positive field number, and an equality value for "where field".')
                if not _is_fixed(rest[1], "spaces"):
                    self._check_value_leaf(rest[1], state, role="delimiter")
                    if _is_quoted_leaf(rest[1]) and rest[1]["decoded"] == "":
                        fail(rest[1]["line"], "delimiter cannot be empty.")
                self._check_value_leaf(rest[2], state, role="field", require_uint=True)
                if equality:
                    self._check_value_leaf(rest[3], state, role="value")
                node["form"] = "field_equal" if equality else "require_fields"
            else:
                if len(rest) != 2:
                    fail(line_no, '"keep lines" needs direction ("first" or "last") and quantity (after optional "from").')
                if not (_is_fixed_or_last(rest[0], "first") or _is_fixed_or_last(rest[0], "last")):
                    fail(rest[0]["line"], '"keep lines" direction must be "first" or "last".')
                rest[0]["role"] = "direction"
                self._check_value_leaf(rest[1], state, role="quantity", require_zint=True)
            out.last_avail = True
            out.last_kinds = frozenset({"text"})

        elif oid == 65:
            if len(children) != 1:
                fail(line_no, '"read a written time" needs exactly 1 value line.')
            self._check_value_leaf(children[0], state, role="written time")
            if _is_quoted_leaf(children[0]) or children[0].get("leaf_kind") == "number":
                _validate_written_time(_leaf_value_str(children[0]), children[0]["line"])
            out.last_avail = True
            out.last_kinds = frozenset({"time"})
            out.last_time_ok = True

        elif oid == 66:
            if len(children) != 3:
                fail(line_no, '"change a time" needs 3 lines: time, "add" or "subtract", and span.')
            _, t_st = self._check_operand(children[0], state, role="time", op_ctx=ctx, return_state=True)
            self._check_whole_literal(children[0], role="time operand")
            self._apply_operand_flow(out, t_st)
            dir_ch = children[1]
            if dir_ch.get("kind") != "text" or dir_ch.get("quoted") or dir_ch.get("raw") not in ("add", "subtract"):
                fail(dir_ch["line"], '"change a time" direction must be "add" or "subtract".')
            self._check_value_leaf(children[2], state, role="span")
            if _is_quoted_leaf(children[2]) or children[2].get("leaf_kind") == "number":
                err = _parse_span_text(_leaf_value_str(children[2]), SPAN_UNITS, allow_zero=False)
                if err:
                    fail(children[2]["line"], err)
            out.last_avail = True
            out.last_kinds = frozenset({"time"})
            out.last_time_ok = True

        elif oid == 68:
            if len(children) < 3:
                fail(line_no, '"watch a page" needs seconds, address, and at least 1 step.')
            self._check_value_leaf(children[0], state, role="seconds", require_uint=True)
            self._check_value_leaf(children[1], state, role="address")
            for ch in children[2:]:
                if not _is_step(ch):
                    fail(ch["line"], 'work under "watch a page" must be steps.')
            wp_state = state.clone()
            wp_state.last_avail = True
            wp_state.last_kinds = frozenset({"text"})
            wp_state.last_time_ok = False
            wp_state.live_file = None
            wp_state.member_avail = False
            wp_state.member_kinds = frozenset()
            wp_state.member_time_ok = False
            wp_ctx = dict(ctx) if ctx else {}
            wp_ctx["forbid_stdin"] = True
            wp_ctx["in_repeat"] = False
            wp_ctx["stop_exits"] = None
            self._check_sequence(children[2:], wp_state, ctx=wp_ctx)
            out.continues = False
            out.exit_kind = "nonfinishing"

        elif oid == 69:
            if len(children) < 2:
                fail(line_no, '"clock" needs a schedule, optional zone, and at least 1 step.')
            if children[0].get("leaf_kind") != "schedule":
                fail(children[0]["line"], '"clock" first line must be a valid schedule.')
            idx = 1
            if idx < len(children) and not _is_step(children[idx]):
                self._check_value_leaf(children[idx], state, role="zone")
                idx += 1
            if idx >= len(children):
                fail(line_no, '"clock" needs at least 1 step after its schedule and optional zone.')
            for ch in children[idx:]:
                if not _is_step(ch):
                    fail(ch["line"], 'work under "clock" must be steps.')
            c_state = state.clone()
            c_state.last_avail = False
            c_state.live_file = None
            c_state.member_avail = False
            c_state.member_kinds = frozenset()
            c_ctx = dict(ctx) if ctx else {}
            c_ctx["forbid_stdin"] = True
            c_ctx["in_repeat"] = False
            c_ctx["stop_exits"] = None
            self._check_sequence(children[idx:], c_state, ctx=c_ctx)
            out.continues = False
            out.exit_kind = "nonfinishing"

        elif oid == 70:
            if len(children) != 1:
                fail(line_no, '"file exists" needs exactly 1 path line.')
            self._check_value_leaf(children[0], state, role="path", require_path=True)
            out.last_avail = True
            out.last_kinds = frozenset({"text"})

        elif oid == 71:
            if len(children) < 2 or len(children) > 4:
                fail(line_no, '"same file contents" needs 2 paths and optional markers in order: "second may be missing", "require separate files".')
            self._check_value_leaf(children[0], state, role="first path", require_path=True)
            self._check_value_leaf(children[1], state, role="second path", require_path=True)
            markers = children[2:]
            seen_missing = False
            seen_separate = False
            for m in markers:
                if _is_fixed(m, "second may be missing"):
                    if seen_missing:
                        fail(m["line"], '"second may be missing" is repeated.')
                    if seen_separate:
                        fail(m["line"], '"second may be missing" must come before "require separate files".')
                    seen_missing = True
                elif _is_fixed(m, "require separate files"):
                    if seen_separate:
                        fail(m["line"], '"require separate files" is repeated.')
                    seen_separate = True
                else:
                    fail(m["line"], f'"{m["raw"]}" is not a valid option for "same file contents".')
            out.last_avail = True
            out.last_kinds = frozenset({"text"})

        elif oid == 72:
            if len(children) < 2:
                fail(line_no, '"join path" needs a base path and at least 1 relative component.')
            # §72 order across ALL operands, matching do_join_path:
            # (1) empty/invalid literal, (2) absolute later literal, (3) any "..".
            for ch in children:
                self._check_value_leaf(ch, state, role="path", require_path=False)
            literals = []
            for idx, ch in enumerate(children):
                if _is_quoted_leaf(ch) or ch.get("leaf_kind") == "number":
                    literals.append((idx, ch, _leaf_value_str(ch)))
            for idx, ch, pv in literals:
                if pv == "" or "\n" in pv or "\r" in pv or "\x00" in pv:
                    fail(ch["line"], "join path could not use the path")
            for idx, ch, pv in literals:
                if idx > 0 and pv.startswith("/"):
                    fail(ch["line"], "join path requires a relative component")
            for idx, ch, pv in literals:
                if ".." in pv.split("/"):
                    fail(ch["line"], "join path cannot use a parent component")
            out.last_avail = True
            out.last_kinds = frozenset({"text"})

        elif oid in (73, 74):
            if not has_from and not state.last_avail:
                fail(line_no, f'"{name}" needs a previous result or a "from" line.')
            if rest:
                hint = (" for this path; automatic input is last, which earlier repeat work may replace."
                        if rest[0]["raw"] == "this item" else " for an explicit path.")
                fail(rest[0]["line"], f'"{name}" takes only automatic input or a "from" line. Use "from {rest[0]["raw"]}"{hint}')
            out.last_avail = True
            out.last_kinds = frozenset({"text"})

        elif oid == 75:
            if not has_from and not state.last_avail:
                fail(line_no, '"relative path" needs a previous result or a "from" line for the input path.')
            if len(rest) != 1:
                fail(line_no, '"relative path" needs exactly 1 base path line (after optional "from").')
            self._check_value_leaf(rest[0], state, role="base path", require_path=True)
            base_lit = _leaf_value_str(rest[0]) if (_is_quoted_leaf(rest[0]) or rest[0].get("leaf_kind") == "number") else None
            in_lit = None
            if has_from:
                sv = node["from_child"]["source_value"]
                if sv.get("value_kind") == "quoted":
                    in_lit = sv.get("decoded", "")
                elif sv.get("value_kind") == "number":
                    in_lit = sv.get("raw", "")
            if base_lit is not None and ".." in base_lit.split("/"):
                fail(rest[0]["line"], "relative path cannot use a parent component")
            if in_lit is not None and ".." in in_lit.split("/"):
                fail(node["from_child"]["line"], "relative path cannot use a parent component")
            if base_lit is not None and in_lit is not None:
                if base_lit.startswith("/") != in_lit.startswith("/"):
                    fail(line_no, "relative path requires matching path types")
                norm_b = [seg for seg in base_lit.split("/") if seg and seg != "."]
                norm_i = [seg for seg in in_lit.split("/") if seg and seg != "."]
                if norm_i[:len(norm_b)] != norm_b:
                    fail(line_no, "relative path is outside the base")
            out.last_avail = True
            out.last_kinds = frozenset({"text"})

        else:
            fail(line_no, f"unknown operation ID {oid}.")

        # Finalize header 'as' binding (§E2): valid iff >=1 completion continues & result guaranteed.
        if as_name is not None:
            if not out.continues:
                fail(line_no, f'"{name} as {as_name}" does not continue normally, so it cannot bind a name.')
            if not out.last_avail:
                fail(line_no, f'"{name} as {as_name}" does not guarantee a result on every continuing path.')
            if as_name in out.names:
                fail(line_no, f'duplicate destination "{as_name}" (already declared on line {out.names[as_name].decl_line}).')
            out.names[as_name] = Binding(reserved_slot, line_no, out.last_kinds, time_ok=out.last_time_ok)

        return out

    def _check_environment_step(self, env_step, state):
        children = env_step["children"]
        if not children:
            fail(env_step["line"], '"environment" needs at least one variable name or assignment.')
        for ch in children:
            if _is_step(ch):
                fail(ch["line"], '"environment" cannot contain nested steps (including one-word operation names).')
            lk = ch.get("leaf_kind")
            if lk == "env_assign":
                self._check_value_expr(ch["env_value"], ch["line"], state, role="environment value")
            elif lk == "identifier":
                # External identifier — never consumes a local slot (§K1).
                ch["role"] = "env_var"
            elif lk in ("fixed", "last") and ch["raw"].isascii() and ch["raw"].replace("_", "a").isalnum() and not ch["raw"][0].isdigit():
                ch["role"] = "env_var"
            else:
                fail(ch["line"], f'"{ch["raw"]}" is not a valid environment variable name or assignment.')

    def _canonicalize_slots(self, nodes):
        stack = list(nodes)
        while stack:
            node = stack.pop()
            if node.get("as_slot") is not None:
                node["as_slot"] = self.slots.resolve(node["as_slot"])
            if node.get("slot") is not None:
                node["slot"] = self.slots.resolve(node["slot"])
            for key in ("source_value", "env_value"):
                sub = node.get(key)
                if isinstance(sub, dict) and sub.get("slot") is not None:
                    sub["slot"] = self.slots.resolve(sub["slot"])
            if node.get("children"):
                stack.extend(node["children"])

    def check(self):
        if not self.nodes:
            fail(1, "a listing needs at least one step.")
        state = FlowState()
        try:
            self._check_sequence(self.nodes, state)
        except RecursionError:
            fail(self._last_line, "this listing is nested too deeply.")
        self._canonicalize_slots(self.nodes)
        return self.nodes


def check_plan(bundle):
    """Check a source bundle once in process and return (nodes, slot_names)."""
    checker = Checker(bundle)
    nodes = checker.check()
    slot_names = {}
    for slot, name in checker.slots.slots.items():
        canon = checker.slots.resolve(slot)
        if canon not in slot_names:
            slot_names[canon] = name
    return nodes, slot_names


def check_bundle(bundle):
    """Check a source bundle once in process and return the checked tree."""
    return Checker(bundle).check()


def check_node(node, ancestors=(), listed=None, inherited=None):
    """Check a listing root wrapper dict (legacy helper signature preserved)."""
    if node.get("kind") == "listing":
        nodes = node.get("children", [])
        all_ids = set()
        from read import _collect_identifiers
        _collect_identifiers(nodes, all_ids)
        bundle = {"source_name": "<listing>", "raw_bytes": b"", "nodes": nodes, "all_identifiers": frozenset(all_ids)}
        return check_bundle(bundle)
    return check_bundle({"source_name": "<step>", "raw_bytes": b"", "nodes": [node], "all_identifiers": frozenset()})


# ---------------------------------------------------------------------------
# Recursive checked-tree classifier (shared by the specification checks)
# ---------------------------------------------------------------------------

_ALLOWED_FORMS = {
    4: frozenset({"snapshot", "append", "create"}),
    7: frozenset({"stdin", "path"}),
    8: frozenset({"exact_bytes", "lines"}),
    12: frozenset({"delete", "move", "copy"}),
    14: frozenset({"in_place", "pure"}),
    15: frozenset({"join", "split"}),
    16: frozenset({"from_value", "from_lines", "implicit_value", "implicit_lines", "file_value", "file_lines"}),
    17: frozenset({"value", "lines"}),
    26: frozenset({"filtered", "all_lines"}),
    34: frozenset({"whole", "column"}),
    35: frozenset({"columns", "rows", "whole"}),
    61: frozenset({"alpha", "numeric", "numeric_field"}),
}


def _visit_steps(nodes, op_ids):
    if not isinstance(nodes, (list, tuple)):
        raise ClassificationError("children must be a list of nodes")
    for node in nodes:
        if not isinstance(node, dict):
            raise ClassificationError("node must be a dict")
        kind = node.get("kind")
        if kind == "step":
            oid = node.get("op_id")
            num = node.get("number")
            if oid is not None and num is not None and oid != num:
                raise ClassificationError(f"conflicting op_id {oid!r} and number {num!r}")
            if oid is None:
                oid = num
            if not isinstance(oid, int) or isinstance(oid, bool) or oid not in BY_ID:
                raise ClassificationError(f"unknown or missing operation ID: {oid!r}")
            step_name = node.get("name")
            if step_name is not None and step_name != BY_ID[oid].name:
                raise ClassificationError(f"conflicting step name {step_name!r} for op {oid} ({BY_ID[oid].name!r})")
            step_form = node.get("form")
            if step_form is not None and step_form not in _ALLOWED_FORMS.get(oid, frozenset()):
                raise ClassificationError(f"unknown form {step_form!r} for op {oid}")
            op_ids.add(oid)
            children = node.get("children")
            if children is None:
                raise ClassificationError(f"step {oid} missing children metadata")
            _visit_steps(children, op_ids)
        elif kind in ("text", "dash"):
            # Leaves are data, markers, or separators — never operations.
            if node.get("children"):
                raise ClassificationError("leaf node unexpectedly has children")
        else:
            raise ClassificationError(f"unknown node kind: {kind!r}")


def classify_checked_tree(nodes):
    """Recursively classify every parsed step ID in a checked tree.

    Visits nested operands, unreachable branches, Form B plain-test E paths,
    callbacks, structural children, search naming children, and bound headers.
    Fails closed (raises ClassificationError) on missing metadata, unknown
    form/ID, or malformed tree structure.
    """
    if not isinstance(nodes, (list, tuple)) or not nodes:
        raise ClassificationError("empty or invalid tree")
    op_ids = set()
    _visit_steps(nodes, op_ids)
    ordered = sorted(op_ids)
    dangerous = [BY_ID[oid].name for oid in ordered if oid in DANGEROUS_IDS]
    unstable = [BY_ID[oid].name for oid in ordered if oid in UNSTABLE_IDS]
    tools = []
    for oid in ordered:
        for tool in OP_TOOLS.get(oid, ()):
            if tool not in tools:
                tools.append(tool)
    return {
        "op_ids": set(op_ids),
        "ordered_ids": ordered,
        "dangerous": dangerous,
        "unstable": unstable,
        "tools": tools,
    }


def classify_source_text(text, source_name="<memory>"):
    """Parse, check, and classify v1 listing source text. Fails closed."""
    raw = text.encode("utf-8") if isinstance(text, str) else bytes(text)
    bundle = parse_source_bytes(raw, source_name=source_name)
    checked = check_bundle(bundle)
    return classify_checked_tree(checked)


def main(argv):
    if len(argv) != 2:
        sys.stderr.write("usage: python3 reader/check.py <listing>\n")
        return 2
    path = Path(argv[1])
    if not path.is_file():
        sys.stderr.write(f"cannot open {path}\n")
        return 1
    try:
        bundle = read_listing_bundle(path)
        check_bundle(bundle)
    except ReadError as err:
        sys.stderr.write(f"{err}\n")
        return 1
    except OSError as err:
        sys.stderr.write(f"cannot read {path}: {err}\n")
        return 1
    sys.stdout.write(f"accepted {path}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
