from .common import (
    ROOT,
    LISTING_READ,
    LISTING_SEARCH,
    NOTES,
    compile_one,
    expect,
    expect_compiles,
    expect_timing,
    run_one,
    write_listing,
)


def opening(folder):
        fails = 0
        # The opening v1 listing in LANGUAGE.md (tied via spec="listing.0").
        fails += expect_compiles(
            folder,
            "listing-shape",
            """name a value
  issues
  ""
repeat
  "first"
  "second"
  name a value
    issues
    this item
hand back a result
  issues
""",
            spec="listing.0",
        )
        # Preserved find-and-choose shape check (not a LANGUAGE.md example).
        shape_find = write_listing(
            folder,
            "listing-shape-find",
            """find files by name
  "*auth*"
choose
  compare
    command status
    "0"
    equal
  ---
  hand back a result
    "0"
  ---
  hand back a result
    "no match"
""",
        )
        built_find = compile_one(folder, shape_find)
        if built_find is not None and built_find.returncode == 0 and (folder / "listing-shape-find").is_file():
            print("ok  listing-shape-find")
        else:
            print("FAIL listing-shape-find", None if built_find is None else built_find.returncode)
            if built_find is not None:
                print(built_find.stderr.decode()[-400:])
            fails += 1
        fails += expect(
            folder, "read-then-hand", LISTING_READ, NOTES.encode(), b"", 0
        )
        fails += expect(
            folder, "search-then-hand", LISTING_SEARCH,
            b"keep this line\n", b"", 0,
        )
        # The wait example. A one-second pause keeps at least 1 whole second.
        # A pause that did not happen would keep 0. A slow host can show more.
        fails += expect_timing(
            folder,
            "wait-example",
            """how long something took
  wait
    "1"
""",
            "at_least",
            spec="20.0",
            timeout=10,
        )
        # The how long example. Sleeping one second keeps at least 1.
        # A count that did not run would keep 0. A slow host can show more.
        fails += expect_timing(
            folder,
            "howlong-example",
            """how long something took
  run a command
    "/bin/sleep"
    "1"
""",
            "at_least",
            spec="21.0",
            timeout=10,
        )
        # The working directory example. pwd prints the folder after the change.
        fails += expect(
            folder, "workdir-example",
            """working directory
  "/tmp"
run a command
  "/bin/pwd"
""",
            b"/tmp\n",
            b"",
            0,
        )
        fails += expect(
            folder, "hand-lines",
            """hand back a result
  "2"
  "ok"
""",
            b"2\nok\n", b"", 0,
        )
        return fails


def compiler_cases(folder):
        fails = 0
        other = write_listing(
            folder, "http-other",
            """HTTP request
  POST
  "http://127.0.0.1:9/nope"
  "1"
  read a file
    "missing.txt"
""",
        )
        refused = compile_one(folder, other)
        if refused is None:
            print("FAIL http-other timeout")
            fails += 1
        else:
            refused_text = refused.stderr.decode()
            if (
                refused.returncode == 1
                and refused.stdout == b""
                and 'only a trailing "read JSON" step is allowed under "HTTP request".' in refused_text
                and not (folder / "http-other").exists()
            ):
                print("ok  http-other")
            else:
                print("FAIL http-other", refused.returncode, refused.stdout, refused_text[-400:])
                fails += 1
        fails += expect(
            folder, "http-missing",
            """HTTP request
  POST
  "http://127.0.0.1:9/nope"
  "1"
  read JSON
    "missing.json"
""",
            b"", b"read JSON could not read missing.json\n", 1,
        )
        hand = ROOT / "compiler" / "checks" / "hand-back.perform"
        built = compile_one(folder, hand)
        if built is None:
            print("FAIL compile timeout hand-back")
            fails += 1
        elif built.returncode != 0:
            print("FAIL compile hand-back")
            print(built.stderr.decode()[-400:])
            fails += 1
        else:
            ran = run_one(folder / "hand-back")
            if ran is None:
                print("FAIL run timeout fixture-hand-back")
                fails += 1
            else:
                ok = ran.returncode == 0 and ran.stdout == b"2\nok\n" and ran.stderr == b""
                print(("ok " if ok else "FAIL "), "fixture-hand-back", ran.returncode, ran.stdout, ran.stderr)
                if not ok:
                    fails += 1
        return fails
