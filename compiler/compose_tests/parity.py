import tempfile
from pathlib import Path

from .listen import prove_listen
from .common import compile_one, run_one, write_listing


def command_choose_parity():
    """D350. One failing command, bare and inside choose yes, matches.

    Clock, watch a path, and watch a page do not finish, so they are not
    in this loop. Search text rejects a command under it, so that shape
    is not forced. A listen does not exit. Both replies must be HTTP 500
    with an empty body and empty standard error.
    """
    command = (
        "23\n"
        "  /bin/sh\n"
        "  -c\n"
        '  "echo out; exit 1"'
    )
    names = {
        "1": "choose",
        "2": "repeat",
        "6": "hand back a result",
        "21": "how long something took",
        "23": "run a command",
        "29": "retry a step",
        "30": "do several at once",
        "31": "do several in order and stop at the first failure",
        "38": "listen for HTTP",
    }

    def nest(text, spaces):
        pad = " " * spaces
        return "\n".join(
            (pad + line) if line else line
            for line in text.rstrip("\n").split("\n")
        )

    def choose_yes(inner):
        return (
            "1\n"
            '  "yes"\n'
            "  ---\n"
            + nest(inner, 2)
            + "\n"
            "  ---\n"
            "  6\n"
            '    "missed"'
        )

    def program(tree):
        out = []
        for line in tree.split("\n"):
            stripped = line.strip()
            if stripped in names:
                indent = line[: len(line) - len(line.lstrip(" "))]
                out.append(indent + names[stripped])
            elif stripped and not stripped.startswith("\"") and stripped not in ("---", "nothing", "command status", "block failed", "equal", "not equal", "less than", "greater than", "less than or equal", "greater than or equal", "add", "subtract", "multiply", "divide", "modulo", "least", "greatest", "this item", "last") and not stripped.isdigit():
                indent = line[: len(line) - len(line.lstrip(" "))]
                esc = stripped.replace("\\", "\\\\").replace("\"", "\\\"")
                out.append(f'{indent}"{esc}"')
            else:
                out.append(line)
        body = "\n".join(out)
        if not body.endswith("\n"):
            body += "\n"
        return body

    status = b"run a command finished with status 1 /bin/sh\n"
    parents = (
        ("root-last", lambda body: body, 1, b"out\n", b""),
        ("root-then", lambda body: body + '\n6\n  "after"', 1, b"after\n", b""),
        ("block-last", lambda body: "31\n" + nest(body, 2), 1, b"", status),
        (
            "block-then",
            lambda body: "31\n" + nest(body, 2) + '\n6\n  "after"',
            1,
            b"after\n",
            status,
        ),
        ("retry-last", lambda body: "29\n" + nest(body, 2), 1, b"", status),
        (
            "retry-then",
            lambda body: "29\n" + nest(body, 2) + '\n6\n  "after"',
            1,
            b"after\n",
            status,
        ),
        (
            "repeat-last",
            lambda body: '2\n  "a"\n' + nest(body, 2),
            1,
            b"out\n",
            b"",
        ),
        ("howlong-last", lambda body: "21\n" + nest(body, 2), 1, b"0\n", b""),
        (
            "atonce-last",
            lambda body: '30\n  "1"\n  2\n    "a"\n' + nest(body, 4),
            0,
            b"out\n",
            b"",
        ),
        (
            "choose-path",
            lambda body: (
                "1\n"
                '  "yes"\n'
                "  ---\n"
                + nest(body, 2)
                + "\n"
                "  ---\n"
                "  6\n"
                '    "missed"'
            ),
            1,
            b"out\n",
            b"",
        ),
        (
            "choose-test",
            lambda body: (
                "1\n"
                + nest(body, 2)
                + "\n"
                "  ---\n"
                "  6\n"
                '    "held"\n'
                "  ---\n"
                "  6\n"
                '    "missed"'
            ),
            0,
            b"held\n",
            b"",
        ),
    )
    fails = 0
    wrapped = choose_yes(command)
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        for name, build, code, stdout, stderr in parents:
            got = {}
            for shape, body in (("bare", command), ("choose-yes", wrapped)):
                label = f"parity-{name}-{shape}"
                path = write_listing(folder, label, program(build(body)))
                built = compile_one(folder, path)
                if built is None or built.returncode != 0:
                    print("FAIL command-choose", name, shape, "compile")
                    if built is not None:
                        text = (built.stdout + built.stderr).decode()[-400:]
                        if text:
                            print(text)
                    fails += 1
                    got[shape] = None
                    continue
                ran = run_one(folder / label, timeout=15)
                if ran is None:
                    print("FAIL command-choose", name, shape, "timeout")
                    fails += 1
                    got[shape] = None
                    continue
                got[shape] = (ran.returncode, ran.stdout, ran.stderr)
            bare = got.get("bare")
            yes = got.get("choose-yes")
            if bare is None or yes is None:
                continue
            if bare != yes:
                print("FAIL command-choose", name, "bare and choose yes differ")
                print("  bare", bare[0], bare[1], bare[2])
                print("  choose yes", yes[0], yes[1], yes[2])
                fails += 1
                continue
            if bare != (code, stdout, stderr):
                print("FAIL command-choose", name, "outcome", bare[0], bare[1], bare[2])
                print("  expected", code, stdout, stderr)
                fails += 1
                continue
            print("ok  command-choose", name)

        def listen_tree(body, port):
            return (
                "38\n"
                f'  "{port}"\n'
                "  GET\n"
                "  /health\n"
                + nest(body, 2)
            )

        fails += prove_listen(
            folder,
            "listen-command-bare",
            program(listen_tree(command, 18085)),
            18085,
            b"HTTP/1.1 500",
            b"",
            b"",
        )
        fails += prove_listen(
            folder,
            "listen-command-choose",
            program(listen_tree(wrapped, 18086)),
            18086,
            b"HTTP/1.1 500",
            b"",
            b"",
        )
    return fails
