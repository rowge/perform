# Security policy

## Supported versions

| Version | Supported |
|---|---|
| v1.x | Yes |

## Reporting a vulnerability

Please report security issues privately. Do not open a public issue for a vulnerability.

- Preferred: open a private report through GitHub Security Advisories at https://github.com/rowge/perform/security/advisories/new
- Or email rowge@protonmail.com

Include the Perform version, the listing or steps that trigger the problem, the commands you ran, and what you expected versus what happened. I aim to acknowledge reports within a few days and will keep you updated while a fix is prepared. Please give me a reasonable chance to release a fix before disclosing the issue publicly.

## Security model

- **Compiled programs.** Perform compiles a listing into a native binary through C and LLVM. The compiler checks the listing first and rejects anything outside the language.
- **No shell execution.** The runtime starts helper programs directly with an argument list. It does not pass program text to a shell, so data placed in an argument is not interpreted as shell code. A listing can still choose to run a shell explicitly, for example `/bin/sh -c`; treat that as running whatever the listing supplies.
- **Runs as the caller.** A compiled program runs with the rights of the user who starts it. `raise privileges` goes through the system's own `pkexec` prompt.
- **Hardened builds.** Binaries are built with `-O2` and the full set of compiler and linker hardening flags. These flags are a project invariant and are not weakened for speed.
- **Paths and files.** File operations are written to resist time-of-check to time-of-use races: paths are resolved and pinned through directory file descriptors, and replacements check that the file or folder is still the one that was opened. Symbolic links are handled deliberately, and a path that changes underneath an operation is refused rather than followed.
- **HTTP.** `listen for HTTP` binds to the local loopback address only. Requests and replies have time limits. Outgoing requests pass addresses and headers to the helper as separate arguments.
- **ZIP.** Archive extraction checks entry names and refuses entries that would escape the destination folder, and it guards against archives that change while they are being extracted.
- **SQLite.** Row operations use bound parameters rather than building SQL from text, and updates check the row they act on.
- SQLite’s stock VFS derives journal/WAL paths from a filename, so an uncooperative process can still race commit by renaming the database or its side files after the in-transaction filename check.
- **Secrets.** `compare a secret` compares digests in full and does not print either value. Mail passwords are kept out of command lines. Random values come from the operating system's random source.

If you find a case where one of these guarantees does not hold, please report it as described above.
