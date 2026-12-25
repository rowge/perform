# Contributing to Perform

Contributions that make Perform more reliable, clearer and more consistent with its documented behavior are welcome.

## Before you start

Read these documents:

1. [README.md](README.md) for an overview, the command line and the cookbook.
2. [AGENT-REFERENCE.md](AGENT-REFERENCE.md) for the short writing guide.
3. [LANGUAGE.md](LANGUAGE.md) for the full language reference.
4. [RULES.md](RULES.md) for how arrangements of operations behave.

Perform v1 has exactly 75 operations. Propose a new operation only with a clear use case and an explanation of how it fits the existing language.

## Hard invariants

- Perform v1 has exactly 75 operations. Adding, removing, or renaming an operation requires explicit maintainer approval.
- Keep `-O2` and all compiler and linker hardening flags enabled. Never weaken security or hardening checks for speed or convenience.
- Never modify `compiler/golden/data/`. The golden reference inputs and outputs stay immutable.
- The documented behavior in `LANGUAGE.md` and `RULES.md` wins over the implementation. Every bug fix must include a regression test that fails before the fix and passes after it.

## Making a change

- Keep each change small and focused on one problem.
- Fix root causes rather than symptoms, and reuse existing code before adding new code, files or dependencies.
- The documented behavior wins. If the documentation looks wrong or unclear, open an issue that describes the problem, the options and a recommendation, instead of changing the documentation to match a bug.
- Every bug fix includes a regression test that fails before the fix and passes after it.
- Keep comments, examples and documentation in neutral, professional English, without personal names, local paths or private history.

## Checks

Run these from the repository root and include the exact commands and their output in the pull request:

| Command | Purpose |
|---|---|
| `perform check FILE.perform` | Checks a listing without running it. |
| The test suite distributed with the source | Runs the compiler, runtime and example tests. |

A skipped test is not a passed test. If a test is skipped because a required tool such as `curl`, `sqlite3`, `magick`, `pdftotext`, `zip` or `unzip` is missing, install the tool or list the skipped tests as not verified. Never report a check as passing without its output.

## Security

Perform programs can run commands, change files, send mail and open network connections. Treat any listing that builds commands or paths from untrusted input as risky, and never commit secrets or tokens, including in tests.
