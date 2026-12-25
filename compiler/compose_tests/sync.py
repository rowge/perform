import ast
import re
from pathlib import Path

from .common import ROOT


# A token in this map is an example the sandbox cannot run. The value
# is the reason. The map is empty: a draw in these examples has one
# fixed result, a listen on port 0 exits at once, and raise privileges
# is the compiler rejection.
EXAMPLE_SKIP = {}


def parse_output_phrase(desc):
    """Turn one Standard output or Standard error sentence into bytes."""
    desc = desc.strip()
    if desc.endswith("."):
        desc = desc[:-1].strip()
    if desc == "empty":
        return b"", "exact"
    if desc.startswith("those same bytes"):
        return None, "same"
    if "whole number of seconds" in desc or desc.startswith("that number"):
        kind = "at_least" if "at least" in desc else "digits"
        return None, kind
    repeated = re.match(r"two lines, each `([^`]*)`", desc)
    if repeated:
        return (repeated.group(1) + "\n").encode() * 2, "exact"
    body = bytearray()
    index = 0
    saw = False
    while index < len(desc):
        if desc.startswith("the word ", index):
            word = re.match(r"the word (\S+)", desc[index:])
            body += word.group(1).rstrip(",").encode()
            index += word.end()
            saw = True
            continue
        if desc[index] == "`":
            end = desc.find("`", index + 1)
            body += desc[index + 1:end].encode()
            index = end + 1
            saw = True
            continue
        matched = False
        for phrase, extra in (
            ("and a blank line", b"\n"),
            ("a blank line", b"\n"),
            ("and a form feed", b"\x0c"),
            ("a form feed", b"\x0c"),
            ("and a line break", b"\n"),
            ("a line break", b"\n"),
            ("with no line break", b""),
        ):
            if desc.startswith(phrase, index):
                body += extra
                index += len(phrase)
                saw = True
                matched = True
                break
        if matched:
            continue
        if desc[index] in " ,":
            index += 1
            continue
        if desc.startswith("and ", index) and saw:
            rest = desc[index + 4:]
            if rest.startswith("`") and "holds" in rest:
                break
        if saw:
            break
        index += 1
    return bytes(body), "exact"


def held_bytes(prose):
    """Bytes a sentence says a file holds, before Standard output."""
    found = re.search(r"holds (.*?)\. Standard output", prose)
    if not found:
        return None
    data, _kind = parse_output_phrase(found.group(1))
    return data


def language_examples():
    """Each fenced example under a LANGUAGE.md step, and the output it states."""
    text = (ROOT / "LANGUAGE.md").read_text(encoding="utf-8")
    found = []
    for part in re.split(r"\n(?=## \d+\. )", text):
        heading = re.match(r"## (\d+)\. ([^\n]+)", part)
        if heading is None or "**Example.**" not in part:
            continue
        token = heading.group(1)
        title = heading.group(2)
        body = part.split("**Example.**", 1)[1]
        spell = body.find("**Spelling detail.**")
        region = body if spell < 0 else body[:spell]
        pos = 0
        index = 0
        while True:
            try:
                start = region.index("```\n", pos)
            except ValueError:
                break
            end = region.index("```", start + 4)
            listing = region[start + 4:end].strip("\n")
            after = region[end + 3:]
            nxt = after.find("```")
            prose = " ".join((after if nxt < 0 else after[:nxt]).split())
            compile_at = prose.find("The compiler exits")
            process_at = prose.find("The process exits")
            compile_only = compile_at != -1 and (
                process_at == -1 or compile_at < process_at
            )
            out_match = re.search(
                r"Standard output is (.*?)(?:\. Standard error|"
                r"\. The process|\. The compiler|$)",
                prose,
            )
            err_match = re.search(
                r"Standard error is (.*?)(?:\. The process|"
                r"\. The compiler|\. No binary|$)",
                prose,
            )
            code_match = re.search(
                r"The (?:process|compiler) exits (\d+)", prose
            )
            chunk = out_match.group(1).strip().rstrip(".") if out_match else ""
            if chunk.startswith("those same bytes"):
                stdout, kind = held_bytes(prose), "exact"
            elif chunk:
                stdout, kind = parse_output_phrase(chunk)
            else:
                stdout, kind = b"", "exact"
            if err_match:
                stderr, _err_kind = parse_output_phrase(
                    err_match.group(1).strip().rstrip(".")
                )
            else:
                stderr = b""
            code = int(code_match.group(1)) if code_match else None
            found.append({
                "token": token,
                "index": index,
                "title": title,
                "listing": listing,
                "stdout": stdout,
                "stderr": stderr,
                "code": code,
                "kind": kind,
                "compile_only": compile_only,
            })
            pos = end + 3
            index += 1
    return found


def _const(node):
    if isinstance(node, ast.Constant):
        return node.value
    return None


def _keyword(node, name):
    for item in node.keywords:
        if item.arg == name:
            return _const(item.value)
    return None


def stored_example_runs(source):
    """Stored runs whose listing and expected bytes are written out.

    A custom, timing, or file-content run names its example with spec.
    The listing has to be an argument of that same call, or a name
    assigned in that function, so a neighbor's run cannot match.
    """
    tree = ast.parse(source)
    found = []

    def add(listing, stdout, stderr, code, compile_only, spec, kind):
        if not isinstance(listing, str) or not isinstance(code, int):
            return
        if spec is not None and not isinstance(spec, str):
            return
        found.append({
            "listing": listing.strip("\n"),
            "stdout": stdout,
            "stderr": stderr,
            "code": code,
            "compile_only": compile_only,
            "spec": spec,
            "kind": kind,
        })

    class Visit(ast.NodeVisitor):
        def __init__(self):
            self.names = [{}]

        def visit_FunctionDef(self, node):
            self.names.append({})
            self.generic_visit(node)
            self.names.pop()

        visit_AsyncFunctionDef = visit_FunctionDef

        def visit_Assign(self, node):
            self.generic_visit(node)
            if len(node.targets) != 1 or not isinstance(node.targets[0], ast.Name):
                return
            value = _const(node.value)
            if isinstance(value, str):
                self.names[-1][node.targets[0].id] = value

        def _text(self, node):
            if isinstance(node, ast.Name):
                return self.names[-1].get(node.id)
            value = _const(node)
            if isinstance(value, str):
                return value
            return None

        def visit_Call(self, node):
            name = node.func.id if isinstance(node.func, ast.Name) else None
            spec = _keyword(node, "spec")
            if name == "expect" and len(node.args) >= 6:
                add(
                    _const(node.args[2]),
                    _const(node.args[3]),
                    _const(node.args[4]),
                    _const(node.args[5]),
                    False,
                    spec,
                    "exact",
                )
            elif name == "expect_compiler_reject" and len(node.args) >= 4:
                add(
                    _const(node.args[2]),
                    _const(node.args[3]),
                    b"",
                    1,
                    True,
                    spec,
                    "exact",
                )
            elif name == "expect_timing" and len(node.args) >= 4:
                kind = _const(node.args[3])
                if spec is None and len(node.args) >= 5:
                    spec = _const(node.args[4])
                add(
                    _const(node.args[2]),
                    None,
                    b"",
                    0,
                    False,
                    spec,
                    kind,
                )
            elif name == "expect_compiles" and len(node.args) >= 3:
                if spec is None and len(node.args) >= 4:
                    spec = _const(node.args[3])
                add(
                    _const(node.args[2]),
                    None,
                    b"",
                    0,
                    False,
                    spec,
                    "compiles",
                )
            elif name == "tie_example" and len(node.args) >= 5:
                if spec is None:
                    spec = _const(node.args[0])
                kind = _keyword(node, "kind")
                if kind is None:
                    kind = "exact"
                compile_only = _keyword(node, "compile_only")
                if compile_only is None:
                    compile_only = False
                add(
                    self._text(node.args[1]),
                    _const(node.args[2]),
                    _const(node.args[3]),
                    _const(node.args[4]),
                    compile_only,
                    spec,
                    kind,
                )
            self.generic_visit(node)

        def visit_Tuple(self, node):
            if len(node.elts) == 3:
                listing = _const(node.elts[1])
                stdout = _const(node.elts[2])
                if isinstance(listing, str) and isinstance(stdout, bytes):
                    if "\n" in listing:
                        add(listing, stdout, b"", 1, True, None, "exact")
            self.generic_visit(node)

    Visit().visit(tree)
    return found


def listing_shape_example(text):
    """The opening v1 listing, the first perform code block in LANGUAGE.md."""
    marker = "```perform\n"
    start = text.find(marker)
    if start < 0:
        return None
    start += len(marker)
    end = text.find("\n```", start)
    if end < 0:
        return None
    return {
        "token": "listing",
        "index": 0,
        "title": "the opening listing",
        "listing": text[start:end].strip("\n"),
        "stdout": None,
        "stderr": b"",
        "code": 0,
        "kind": "compiles",
        "compile_only": False,
    }


def _same_run(run, example, label):
    """True when this stored run is the example, not a neighbor."""
    if run["listing"] != example["listing"]:
        return False
    if run["spec"] not in (None, label):
        return False
    if run["code"] != example["code"] or run["stderr"] != example["stderr"]:
        return False
    if run["compile_only"] != example["compile_only"]:
        return False
    if example["kind"] in ("digits", "at_least", "compiles"):
        return run["kind"] == example["kind"] and run["spec"] == label
    return run["kind"] == "exact" and run["stdout"] == example["stdout"]


def _tied(example, stored):
    """The example has one explicit stored run, and that run matches it."""
    label = f"{example['token']}.{example['index']}"
    owned = [run for run in stored if run["spec"] == label]
    if example["kind"] in ("digits", "at_least", "compiles") or owned:
        good = [run for run in owned if _same_run(run, example, label)]
        return len(owned) == 1 and len(good) == 1
    return any(_same_run(run, example, label) for run in stored)


def example_sync(source_paths):
    """Fail when a LANGUAGE.md example drifts from its stored run.

    The example's listing must be the listing of a stored run, and that
    run must expect the output the example states. A timing run, the
    opening shape, and a custom run name that example with spec, as in
    spec="19.0". A neighbor's bytes do not count. A stronger run may
    sit beside the example. It is a separate listing, so this check
    does not ask it to match the example.
    """
    if not source_paths:
        raise ValueError("example_sync source_paths is empty")
    resolved = []
    seen = set()
    for raw in source_paths:
        path = Path(raw).resolve()
        if not path.exists():
            raise FileNotFoundError(path)
        if not path.is_file():
            raise ValueError(f"example_sync source is not a file: {path}")
        if path in seen:
            raise ValueError(f"duplicate example_sync source path: {path}")
        seen.add(path)
        resolved.append(path)
    stored = []
    for path in resolved:
        stored.extend(stored_example_runs(path.read_text(encoding="utf-8")))
    text = (ROOT / "LANGUAGE.md").read_text(encoding="utf-8")
    examples = language_examples()
    shape = listing_shape_example(text)
    fails = 0
    if shape is None:
        print("FAIL example listing.0 opening perform listing missing in LANGUAGE.md")
        fails += 1
    else:
        examples.append(shape)
    checked = 0
    for example in examples:
        token = example["token"]
        if token in EXAMPLE_SKIP:
            print("skip example", token, EXAMPLE_SKIP[token])
            continue
        checked += 1
        label = f"{token}.{example['index']} {example['title']}"
        special = example["kind"] in ("digits", "at_least", "compiles")
        if not special and (example["stdout"] is None or example["code"] is None):
            print("FAIL example prose", label)
            fails += 1
            continue
        if not _tied(example, stored):
            print("FAIL example drift", label)
            fails += 1
    if fails == 0:
        print("ok  example sync", checked)
    return fails
