#!/usr/bin/env python3
"""Read one Perform v1 listing and accept it or reject it (Perform v1 specification §C).

Checks UTF-8 encoding, line endings, indentation, strict spelling, longest-match
operation headers, optional 'as NAME', and leaf syntax. Preserves original bytes
and physical line numbers for diagnostics and checked handoff (§K1).
"""

import os
import re
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from registry import (  # noqa: E402
    BY_ID,
    CONTROLS,
    FIXED_LINES,
    INTERVAL_UNITS,
    OPERATIONS_BY_LONGEST_NAME,
    PHRASE_STEPS,
    RESERVED_NAMES,
    SEPARATORS,
    WEEKDAYS,
)

INT64_MAX = 9223372036854775807
_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_NUMBER_RE = re.compile(r"^-?[0-9]+(?:\.[0-9]+)?$")
_CAPTURE_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\.(1|2|3)$")
_SCHED_DAY_RE = re.compile(r"^every day at ([0-9]{2}):([0-9]{2})$")
_SCHED_WEEK_RE = re.compile(r"^every ([A-Za-z]+) at ([0-9]{2}):([0-9]{2})$")
_SCHED_EVERY_RE = re.compile(r"^every ([0-9]+) ([A-Za-z]+)$")


class ReadError(Exception):
    pass


def fail(line_no, rule):
    raise ReadError(f"line {line_no}: {rule}")


def ascii_digits(text):
    """True iff text is a nonempty string of ASCII digits 0..9."""
    return text != "" and all("0" <= ch <= "9" for ch in text)


def is_identifier(text):
    return bool(_IDENT_RE.match(text))


def is_valid_name(text):
    return is_identifier(text) and text not in RESERVED_NAMES


def is_valid_number(text):
    return bool(_NUMBER_RE.match(text))


def is_quoted(text):
    return len(text) >= 2 and text[0] == '"' and text[-1] == '"'


def unescape_quoted(body):
    """Single-pass left-to-right decode of \" to "; keep all other backslashes."""
    out = []
    index = 0
    length = len(body)
    while index < length:
        if body[index] == "\\" and index + 1 < length and body[index + 1] == '"':
            out.append('"')
            index += 2
        else:
            out.append(body[index])
            index += 1
    return "".join(out)


def quoted_value(text):
    """Decoded value of a quoted literal, or None if not quoted."""
    if not is_quoted(text):
        return None
    return unescape_quoted(text[1:-1])


def line_text(text):
    """Decoded text if quoted, else raw text."""
    value = quoted_value(text)
    if value is not None:
        return value
    return text


def load_tokens(path):
    """Load the 1..75 token table from LANGUAGE.md."""
    tokens = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        text = line.strip()
        if not text.startswith("|"):
            continue
        cells = [cell.strip() for cell in text.strip("|").split("|")]
        if len(cells) < 2 or not ascii_digits(cells[0]):
            continue
        tokens[int(cells[0])] = cells[1]
    if not tokens:
        raise ReadError(f"{path} has no token table")
    return tokens


def _byte_offset_to_line(raw_bytes, offset):
    return raw_bytes[:offset].count(b"\n") + 1


def decode_source_bytes(raw_bytes):
    """Validate UTF-8, NUL, and CRLF/LF endings; return physical lines without endings."""
    nul_at = raw_bytes.find(b"\x00")
    if nul_at != -1:
        fail(_byte_offset_to_line(raw_bytes, nul_at), "NUL byte is not allowed in source.")
    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as err:
        fail(_byte_offset_to_line(raw_bytes, err.start), "source must be valid UTF-8.")

    lines = []
    parts = text.split("\n")
    for line_no, part in enumerate(parts, 1):
        has_ending = line_no < len(parts)
        if not has_ending and not part:
            break
        if "\r" in part:
            if has_ending and part.endswith("\r") and "\r" not in part[:-1]:
                part = part[:-1]
            else:
                fail(line_no, "stray carriage return (CR) is not allowed in source. Use LF or CRLF line endings.")
        lines.append((line_no, part))
    return lines


def _check_invalid_number_or_capture(text, line_no):
    if text.startswith("+") and is_valid_number(text[1:]):
        fail(line_no, f'"{text}" is not a valid number. Remove the leading "+".')
    if re.match(r"^-?[0-9]+\.$", text) or re.match(r"^-?\.[0-9]+$", text) or re.match(r"^-?[0-9]+\.[0-9]+\.", text):
        fail(line_no, f'"{text}" is not a valid number. Use digits with an optional single decimal point and digits on both sides.')
    base, dot, suffix = text.partition(".")
    if dot and is_identifier(base) and ascii_digits(suffix):
        fail(line_no, f'"{text}" is not a valid capture. Only .1, .2, or .3 on last or a stored match name is allowed.')
    if dot and '"' not in text:
        fail(line_no, f'Names cannot contain dots. Quote "{text}" for literal text.')


def parse_value_expr(text, line_no, allow_fixed_last=True):
    """Parse §C1 value = literal | reference | control."""
    if text == "":
        fail(line_no, "expected a value.")
    if text.startswith('"'):
        if not is_quoted(text):
            fail(line_no, "unterminated quoted text. End it with a double quote.")
        return {
            "value_kind": "quoted",
            "raw": text,
            "quoted": True,
            "decoded": unescape_quoted(text[1:-1]),
        }
    if is_valid_number(text):
        return {
            "value_kind": "number",
            "raw": text,
            "quoted": False,
            "decoded": text,
        }
    if text in CONTROLS:
        return {
            "value_kind": "control",
            "raw": text,
            "quoted": False,
            "decoded": text,
        }
    if text == "this item":
        return {
            "value_kind": "member",
            "raw": text,
            "quoted": False,
            "decoded": text,
        }
    if text == "last" and allow_fixed_last:
        return {
            "value_kind": "last",
            "raw": text,
            "quoted": False,
            "decoded": text,
        }
    cap = _CAPTURE_RE.match(text)
    if cap:
        base, grp = cap.group(1), int(cap.group(2))
        if base == "last":
            return {
                "value_kind": "capture",
                "raw": text,
                "quoted": False,
                "decoded": text,
                "base": "last",
                "group": grp,
            }
        if base in RESERVED_NAMES:
            fail(line_no, f'"{base}" is a reserved word and cannot be captured.')
        return {
            "value_kind": "capture",
            "raw": text,
            "quoted": False,
            "decoded": text,
            "base": base,
            "group": grp,
        }
    if is_identifier(text):
        if text in RESERVED_NAMES:
            fail(line_no, f'"{text}" is a reserved word and cannot be used as a value name. Quote it to use literal text.')
        return {
            "value_kind": "name",
            "raw": text,
            "quoted": False,
            "decoded": text,
        }
    _check_invalid_number_or_capture(text, line_no)
    if "  " in text and " ".join(text.split()) in ("this item", "command status", "block failed"):
        fail(line_no, f'"{text}" has extra internal spacing. Use "{" ".join(text.split())}".')
    fail(line_no, f'"{text}" is not a valid value. Quote literal text, or use a valid name or number.')


def parse_header(text, line_no):
    """Match longest complete operation name + optional exact ' as NAME'."""
    if text.startswith('"'):
        return None
    for op in OPERATIONS_BY_LONGEST_NAME:
        name = op.name
        if text == name:
            return {
                "kind": "step",
                "number": op.id,
                "op_id": op.id,
                "name": name,
                "as_name": None,
                "line": line_no,
                "indent": 0,
                "raw": text,
                "children": [],
            }
        if text.startswith(name + " "):
            rest = text[len(name):]
            if not rest.startswith(" as "):
                fail(
                    line_no,
                    f'"{text}" is not a valid header for "{name}". '
                    f'Write "{name}" alone or "{name} as NAME" with single spaces.',
                )
            as_part = rest[len(" as "):]
            if as_part == "":
                fail(line_no, f'"{name} as" is missing a name after "as".')
            if as_part.startswith('"'):
                fail(line_no, 'a header binding name cannot be quoted. Use a plain name after "as".')
            if " " in as_part:
                fail(
                    line_no,
                    f'"{as_part}" is not a valid single name after "as". '
                    'Use one plain name with no extra suffix or spaces.',
                )
            if not is_identifier(as_part):
                fail(line_no, f'"{as_part}" is not a valid name. Use ASCII letters, digits, and underscores, starting with a letter or underscore.')
            if as_part in RESERVED_NAMES:
                fail(line_no, f'"{as_part}" is a reserved word and cannot be used as a name.')
            return {
                "kind": "step",
                "number": op.id,
                "op_id": op.id,
                "name": name,
                "as_name": as_part,
                "line": line_no,
                "indent": 0,
                "raw": text,
                "children": [],
            }
    return None


def _parse_schedule(text, line_no):
    m = _SCHED_DAY_RE.match(text)
    if m:
        hh, mm = int(m.group(1)), int(m.group(2))
        if not (0 <= hh <= 23 and 0 <= mm <= 59):
            fail(line_no, f'"{text}" has an invalid clock time. Hours are 00-23 and minutes are 00-59.')
        return {"kind": "day", "hour": hh, "minute": mm}
    m = _SCHED_WEEK_RE.match(text)
    if m:
        wd, hh, mm = m.group(1), int(m.group(2)), int(m.group(3))
        if wd not in WEEKDAYS:
            fail(
                line_no,
                f'"{wd}" is not a valid weekday in a schedule. '
                f'Use one of: {", ".join(WEEKDAYS)}.',
            )
        if not (0 <= hh <= 23 and 0 <= mm <= 59):
            fail(line_no, f'"{text}" has an invalid clock time. Hours are 00-23 and minutes are 00-59.')
        return {"kind": "weekday", "weekday": wd, "hour": hh, "minute": mm}
    m = _SCHED_EVERY_RE.match(text)
    if m:
        qty_str, unit = m.group(1), m.group(2)
        if unit not in INTERVAL_UNITS:
            fail(
                line_no,
                f'"{unit}" is not a valid interval unit. '
                f'Use one of: {", ".join(INTERVAL_UNITS)}.',
            )
        significant = qty_str.lstrip("0") or "0"
        if len(significant) > 19:
            fail(line_no, f'"{text}" exceeds the 64-bit signed range.')
        qty = int(significant)
        if qty <= 0:
            fail(line_no, f'"{text}" needs a positive interval of at least 1 second.')
        mult = 1 if unit in ("second", "seconds") else 60 if unit in ("minute", "minutes") else 3600
        if qty * mult > INT64_MAX:
            fail(line_no, f'"{text}" exceeds the 64-bit signed range.')
        return {"kind": "interval", "quantity": qty, "unit": unit, "seconds": qty * mult}
    fail(
        line_no,
        f'"{text}" is not a valid schedule. Use "every day at HH:MM", '
        '"every Monday at HH:MM", or "every N minutes".',
    )


def classify_leaf(text, line_no, indent):
    """Parse one non-header leaf line under §C1."""
    if text in SEPARATORS:
        return {
            "kind": "dash",
            "leaf_kind": "separator",
            "sep": text,
            "line": line_no,
            "indent": indent,
            "text": text,
            "raw": text,
            "quoted": False,
            "children": [],
        }
    if text.startswith("---"):
        fail(
            line_no,
            f'"{text}" is not a valid separator. Use "---", "--- on success", '
            '"--- on missing", or "--- on error".',
        )

    if text == "from":
        fail(line_no, '"from" needs a single space and a value on the same line.')
    if text.startswith("from "):
        rest = text[len("from "):]
        if rest.startswith(" "):
            fail(line_no, 'use exactly one space after "from".')
        val = parse_value_expr(rest, line_no)
        return {
            "kind": "text",
            "leaf_kind": "source",
            "line": line_no,
            "indent": indent,
            "text": text,
            "raw": text,
            "quoted": False,
            "source_value": val,
            "children": [],
        }

    if text == "label":
        fail(line_no, '"label" needs a single space and a quoted string on the same line.')
    if text.startswith("label "):
        rest = text[len("label "):]
        if rest.startswith(" "):
            fail(line_no, 'use exactly one space after "label".')
        if not is_quoted(rest):
            fail(line_no, 'a label line requires a quoted string, such as: label "Result: {}".')
        return {
            "kind": "text",
            "leaf_kind": "label",
            "line": line_no,
            "indent": indent,
            "text": text,
            "raw": text,
            "quoted": False,
            "label_raw": rest,
            "label_value": unescape_quoted(rest[1:-1]),
            "children": [],
        }

    if text.startswith("mode "):
        return {
            "kind": "text", "leaf_kind": "file_mode", "line": line_no,
            "indent": indent, "text": text, "raw": text,
            "quoted": False, "children": [],
        }

    for mode in ("value", "yes or no"):
        prefix = mode + " as "
        if text.startswith(prefix):
            name = text[len(prefix):]
            if name.startswith('"'):
                fail(line_no, "a switch mode name cannot be quoted. Use a plain name.")
            if not is_valid_name(name):
                fail(line_no, f'"{name}" is not a valid switch mode name.')
            return {
                "kind": "text",
                "leaf_kind": "switch_mode",
                "line": line_no,
                "indent": indent,
                "text": text,
                "raw": text,
                "quoted": False,
                "switch_mode": mode,
                "switch_name": name,
                "children": [],
            }

    if text.startswith("every "):
        sched = _parse_schedule(text, line_no)
        return {
            "kind": "text",
            "leaf_kind": "schedule",
            "line": line_no,
            "indent": indent,
            "text": text,
            "raw": text,
            "quoted": False,
            "schedule": sched,
            "children": [],
        }

    if not text.startswith('"') and "=" in text:
        eq = text.index("=")
        key, rhs = text[:eq], text[eq + 1:]
        if not key:
            fail(line_no, 'an environment assignment needs a variable name before "=".')
        if not is_identifier(key):
            fail(line_no, f'"{key}" is not a valid environment variable name.')
        if rhs == "":
            fail(line_no, f'environment assignment "{key}=" is missing a value after "=".')
        val = parse_value_expr(rhs, line_no)
        return {
            "kind": "text",
            "leaf_kind": "env_assign",
            "line": line_no,
            "indent": indent,
            "text": text,
            "raw": text,
            "quoted": False,
            "env_key": key,
            "env_value": val,
            "children": [],
        }

    if text.startswith('"'):
        if not is_quoted(text):
            fail(line_no, "unterminated quoted text. End it with a double quote.")
        return {
            "kind": "text",
            "leaf_kind": "quoted",
            "line": line_no,
            "indent": indent,
            "text": text,
            "raw": text,
            "quoted": True,
            "decoded": unescape_quoted(text[1:-1]),
            "children": [],
        }

    if is_valid_number(text):
        return {
            "kind": "text",
            "leaf_kind": "number",
            "line": line_no,
            "indent": indent,
            "text": text,
            "raw": text,
            "quoted": False,
            "decoded": text,
            "children": [],
        }

    if text in CONTROLS:
        return {
            "kind": "text",
            "leaf_kind": "control",
            "line": line_no,
            "indent": indent,
            "text": text,
            "raw": text,
            "quoted": False,
            "decoded": text,
            "children": [],
        }

    if text == "this item":
        return {
            "kind": "text",
            "leaf_kind": "member",
            "line": line_no,
            "indent": indent,
            "text": text,
            "raw": text,
            "quoted": False,
            "decoded": text,
            "children": [],
        }

    if text in FIXED_LINES:
        lk = "last" if text == "last" else "fixed"
        return {
            "kind": "text",
            "leaf_kind": lk,
            "line": line_no,
            "indent": indent,
            "text": text,
            "raw": text,
            "quoted": False,
            "decoded": text,
            "children": [],
        }

    cap = _CAPTURE_RE.match(text)
    if cap:
        base, grp = cap.group(1), int(cap.group(2))
        if base != "last" and base in RESERVED_NAMES:
            fail(line_no, f'"{base}" is a reserved word and cannot be captured.')
        return {
            "kind": "text",
            "leaf_kind": "capture",
            "line": line_no,
            "indent": indent,
            "text": text,
            "raw": text,
            "quoted": False,
            "decoded": text,
            "base": base,
            "group": grp,
            "children": [],
        }

    if is_identifier(text):
        if text in RESERVED_NAMES:
            fail(line_no, f'"{text}" is a reserved word and cannot be used as a name. Quote it to use literal text.')
        return {
            "kind": "text",
            "leaf_kind": "identifier",
            "line": line_no,
            "indent": indent,
            "text": text,
            "raw": text,
            "quoted": False,
            "decoded": text,
            "children": [],
        }

    _check_invalid_number_or_capture(text, line_no)
    if "  " in text:
        collapsed = " ".join(text.split())
        if collapsed in FIXED_LINES or collapsed in CONTROLS or collapsed == "this item":
            fail(line_no, f'"{text}" has extra internal spacing. Use "{collapsed}".')
    fail(
        line_no,
        f'"{text}" is not a valid step, marker, value, or name. '
        "Quote literal text, or check the exact spelling.",
    )


def _space_word(count):
    return "space" if count == 1 else "spaces"


MAX_STEP_DEPTH = 256


def _collect_identifiers(nodes, out):
    stack = list(nodes)
    while stack:
        node = stack.pop()
        if node["kind"] == "step":
            if node.get("as_name"):
                out.add(node["as_name"])
            stack.extend(node["children"])
        else:
            lk = node.get("leaf_kind")
            if lk == "identifier":
                out.add(node["raw"])
            elif lk == "switch_mode":
                out.add(node["switch_name"])
            elif lk == "capture" and node.get("base") and node["base"] != "last":
                out.add(node["base"])
            elif lk == "source":
                sv = node["source_value"]
                if sv["value_kind"] == "name":
                    out.add(sv["decoded"])
                elif sv["value_kind"] == "capture" and sv["base"] != "last":
                    out.add(sv["base"])
            elif lk == "env_assign":
                out.add(node["env_key"])
                ev = node["env_value"]
                if ev["value_kind"] == "name":
                    out.add(ev["decoded"])
                elif ev["value_kind"] == "capture" and ev["base"] != "last":
                    out.add(ev["base"])


def parse_source_bytes(raw_bytes, source_name="<memory>"):
    """Parse raw UTF-8 .perform bytes into a source bundle retaining raw bytes."""
    phys_lines = decode_source_bytes(raw_bytes)
    significant = []
    for line_no, raw in phys_lines:
        indent_end = len(raw) - len(raw.lstrip(" \t"))
        if "\t" in raw[:indent_end]:
            fail(line_no, "a tab is not an indent. Use ASCII spaces; one level is exactly 2 spaces.")
        stripped = raw.strip(" \t")
        if stripped == "" or stripped.startswith("#"):
            continue
        if raw.endswith(" ") or raw.endswith("\t"):
            fail(line_no, "trailing whitespace is not allowed on a significant line.")
        indent = 0
        while indent < len(raw) and raw[indent] in (" ", "\t"):
            if raw[indent] == "\t":
                fail(line_no, "a tab is not an indent. Use ASCII spaces; one level is exactly 2 spaces.")
            indent += 1
        text = raw[indent:]
        significant.append((line_no, indent, text))

    roots = []
    step_stack = []
    prev_indent = None
    prev_node = None

    for line_no, indent, text in significant:
        if prev_indent is None:
            if indent != 0:
                fail(
                    line_no,
                    f"This input is indented {indent} {_space_word(indent)}.\n"
                    "It is a top-level step.\n"
                    "Use 0 spaces.",
                )
        elif indent > prev_indent:
            if prev_node is None or prev_node["kind"] != "step":
                fail(
                    line_no,
                    f'this line cannot sit under "{prev_node["raw"]}" on line {prev_node["line"]}. '
                    "Only a step header can have children.",
                )
            expected = prev_indent + 2
            if indent != expected:
                fail(
                    line_no,
                    f"This input is indented {indent} {_space_word(indent)}.\n"
                    f'It belongs under "{prev_node["name"]}" on line {prev_node["line"]}.\n'
                    f"Use {expected} spaces.",
                )
            step_stack.append((prev_indent, prev_node))
        elif indent < prev_indent:
            valid_levels = [lvl for lvl, _ in step_stack]
            target_levels = {0} | {lvl + 2 for lvl in valid_levels}
            if indent not in target_levels:
                fail(
                    line_no,
                    f"This input is indented {indent} {_space_word(indent)}.\n"
                    "That does not match any open step level.\n"
                    "Use a multiple of 2 spaces matching an enclosing level.",
                )
            while step_stack and step_stack[-1][0] >= indent:
                step_stack.pop()

        step = parse_header(text, line_no)
        if step is not None:
            if len(step_stack) > MAX_STEP_DEPTH:
                fail(line_no, "this listing is nested too deeply.")
            step["indent"] = indent
            node = step
        else:
            if indent == 0:
                fail(
                    line_no,
                    f'"{text}" is not a step. Every top-level line must be a complete operation name.',
                )
            in_env = bool(step_stack and step_stack[-1][1]["op_id"] == 24)
            if in_env and is_identifier(text):
                node = {
                    "kind": "text",
                    "leaf_kind": "identifier",
                    "line": line_no,
                    "indent": indent,
                    "text": text,
                    "raw": text,
                    "quoted": False,
                    "decoded": text,
                    "children": [],
                }
            else:
                node = classify_leaf(text, line_no, indent)

        if step_stack:
            step_stack[-1][1]["children"].append(node)
        else:
            roots.append(node)

        prev_indent = indent
        prev_node = node

    all_ids = set()
    _collect_identifiers(roots, all_ids)
    return {
        "source_name": str(source_name),
        "raw_bytes": raw_bytes,
        "nodes": roots,
        "all_identifiers": frozenset(all_ids),
    }


def read_listing_bundle(path, tokens=None):
    """Read a listing file once and return the full source bundle."""
    import stat
    path = Path(path)
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
    try:
        source = os.fdopen(fd, "rb")
    except BaseException:
        os.close(fd)
        raise
    with source:
        if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
            raise OSError(f"{path} is not a regular file")
        raw_bytes = source.read()
    return parse_source_bytes(raw_bytes, source_name=str(path))


def read_listing(path, tokens=None):
    """Read a listing file and return its root step nodes."""
    return read_listing_bundle(path, tokens=tokens)["nodes"]


def main(argv):
    if len(argv) != 2:
        sys.stderr.write("usage: python3 reader/read.py <listing>\n")
        return 2
    path = Path(argv[1])
    try:
        read_listing_bundle(path)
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
