# Perform

Perform is a programming language designed for AI coding agents to write and people to read. Each step starts with a complete English operation name. Indentation shows which inputs and steps belong together. The compiler turns the listing into a native executable.

If Perform is useful to you, please [star the repo on GitHub](https://github.com/rowge/perform).

> **Launch write-up:** [Perform v1: Compiled Bash for AI Agents—Without the Shell](https://perform-v1-compiled-bash-for-ai-agents-sprd.pages.grok.bot/) — why I built Perform, blind tests across 5 frontier models, and how v1 was hardened.

[Agent reference](AGENT-REFERENCE.md) · [Worked examples](#worked-examples-for-perform) · [Cookbook](#cookbook)

> **AI agents:** before writing Perform, read [examples/AGENT-BOOTCAMP.md](examples/AGENT-BOOTCAMP.md) (16 core recipes) and [examples/AGENT-ADVANCED.md](examples/AGENT-ADVANCED.md) (20 tricky patterns and traps). Start there; there is no need to crawl the repository for instructions.

## When to use Perform

For tasks such as summarizing logs or updating a configuration file, choose Perform over Bash or Python when the reader needs to see the inputs, failure paths and file changes directly in the listing.

- **For readers**, `read a file` can distinguish a missing path from an unreadable file. `replace text` returns new text by default. The words `in place` make an edit explicit.
- **For authors and coding agents**, 75 operations share strict spelling and input rules. The compiler checks that a value exists on every path that reaches its use. A source diagnostic starts with `line N:`, identifies the problem and gives the smallest usable correction. On a compile error, `perform check`, `perform run` and `perform build` write the full diagnostic once to stderr, leave stdout empty and exit 1 without producing a new executable. The [tested reference](AGENT-REFERENCE.md) is also available through `perform help`.

## Quick start

With `perform` on the command path, save this listing as `alerts.perform`.

```perform
read a file
  standard input
count
  "count of WARN, ERROR, and FATAL lines"
```

```sh
perform check alerts.perform
printf 'INFO ready\nWARN slow\nERROR retry\nWARN ERROR\n' | perform run alerts.perform
```

The check is silent and exits 0. The run prints `3` followed by a newline, writes nothing to standard error and exits 0. The filter counts each line containing any of the three terms once. The last line contributes one even though it contains two terms.

Start each top-level operation in column one. Indent children with two spaces per level. Put literal text in double quotes. A bare name refers to a value. Here `count` takes the preceding result automatically.

## One command

| Invocation | What it does |
|---|---|
| `perform check FILE.perform` | Checks the listing in memory without running it or writing or deleting files. |
| `perform run FILE.perform [SWITCH ...] [-- ARG ...]` | Compiles afresh in a private temporary directory, runs the program in the caller's working directory and returns its status. Preserves a same-named executable in that directory. |
| `perform build FILE.perform` | Writes a standalone executable in the current directory. For example, `perform build alerts.perform` produces `./alerts`. |
| `perform help` | Prints the complete agent reference. |
| `perform help "OPERATION"` | Shows the operation's contract and an example. Try `perform help "sort lines"`. |
| `perform steps` | Lists all 75 operation names by purpose with short descriptions. |
| `perform -h` or `perform --help` | Prints command usage and the reference. |
| `perform -a` or `perform --about` | Prints `ABOUT`. |

The [operation table](LANGUAGE.md#operation-inventory-child-order-and-arity) lists the input lines for each form. An explicit `from` goes first and counts as one line. With automatic input, `file name` and `parent folder` take no lines, and `relative path` takes only the base. With `from` they take one, one and two lines respectively.

For `sort lines`, use `a to z` or `z to a` for automatic ordering. Use `smallest first` or `largest first` for numbers. Only numeric ordering accepts a delimiter followed by a field number. With `from`, that makes four lines. A missing or invalid key fails the sort and identifies the input row and, when selected, the field.

In `split and join lines`, use `---` followed by a delimiter to split text. Omit both to join values as lines.

### Executable switches

A built executable and `perform run FILE.perform` accept the same requests before the first `--`. Each skips program work. More than one request selects help.

| Switch | Output |
|---|---|
| `-h`, `--help` | Three lines of executable help |
| `-t`, `--tree` | The exact source bytes, including comments and line endings |
| `-a`, `--about` | `ABOUT` |

Put application arguments after `--` with `perform run`. For example, `perform run job.perform -- -a --tree` passes two words to the program. The executable removes the first delimiter and preserves every subsequent word. Use `perform run job.perform -t` to display the source.

Help, source and about requests write to stdout and exit 0 after the complete output. A write failure, including a broken pipe, gives exit 1.

## Cookbook

| Listing | Task |
|---|---|
| [Patch a config file](examples/cookbook/patch-config.perform) | Turn off debugging when the file exists and report a missing file. |
| [Check backup freshness](examples/cookbook/backup-freshness.perform) | Report files older than seven days across two directory trees. |
| [Count log errors](examples/cookbook/log-counts.perform) | Group errors by component and put the highest counts first. |
| [Retry a command](examples/cookbook/retry-command.perform) | Read a report with up to three attempts and handle the final status. |
| [Process JSON Lines](examples/cookbook/json-lines.perform) | Copy records to a new file and print each record's `name` field. |

From the repository root, run the public checks with

```sh
PERFORM_GATE_SCOPE=public python3 compiler/compose_check.py --gate
```

This command runs all 17 cases of `verify-backups`. Expect `comparisons 17`, `skipped 0` and `FAILS 0`. Missing cases or expectations, setup errors, skips and failed cases all fail the run.

## About and license

Use `perform --about` or `perform -a`. The unchanged `ABOUT` text ends with `✝` (U+271D) alone on its final line, followed by one LF. The last four bytes are `E2 9C 9D 0A`.

After `perform build alerts.perform`, each of these commands prints the same text and skips program work.

| Command | Final line before LF |
|---|---|
| `perform run alerts.perform -a` | `✝` |
| `perform run alerts.perform --about` | `✝` |
| `./alerts -a` | `✝` |
| `./alerts --about` | `✝` |

For licensing, see the LICENSE file distributed with Perform.

## Worked examples for Perform

[One-page reference](AGENT-REFERENCE.md) · [Cookbook](#cookbook)

Save each listing under the name used by its command. Use a fresh working directory for each case with just the listing and the stated inputs. The cookbook commands assume the linked listing is available at the indicated relative path. Supply empty standard input unless a case gives bytes to send.

In the tables, `\n` denotes one line feed (LF), `\r` denotes one carriage return (CR), `\0` denotes a zero byte and **empty** means zero bytes. These are descriptions of bytes. A quoted `"\n"` in a listing contains a backslash and the letter `n`. Files and links stay unchanged unless a case specifies a change.

For each runnable listing, `perform check` followed by the listing path gives empty stdout, empty stderr and exit 0 without touching files. The tables give the expected results of `perform run`. The compile diagnostic below has its own check.

### Save and reuse a result

The log example in the [reference](AGENT-REFERENCE.md) saves matches as `errors`. The first child of `keep lines` selects that value. Here `last` selects the end of the list. In `from last` it selects the preceding result.

```perform
read a file
  "app.log"
search text as errors
  "ERROR"
keep lines
  from errors
  last
  2
```

Run `perform check job.perform` and `perform run job.perform -- input.txt`. The program reads `app.log` and ignores the argument. No `input.txt` file is needed.

| `app.log` | stdout | stderr | Exit |
|---|---|---|---|
| `ERROR a\nINFO b\nERROR c\nERROR d` | `ERROR c\nERROR d\n` | empty | 0 |
| `INFO ready\n` | empty | empty | 0 |

For a count, use `count` on the matching lines or supply a filter directly to `count` as in the [quick start](#quick-start). Write the entire filter as one quoted literal beginning with `count of` and a space. The separators are `", "`, `" and "` and `", and "`. The quotes here show the spaces. The final word `lines` is optional. A space within a term stays part of that term.

For example, `"count of Hit, Get"` counts a line containing either term once, even if it contains both. To match the single substring `"Hit, Get"` including its comma, use `search text` followed by an unfiltered `count`. An unfiltered count requires input. A filtered count with no preceding result and no `from` returns `0\n`.

### Choose by outcome

Use `--- on success` first. Follow it with `--- on missing`, `--- on error` or both in that order. Each path contains steps or the single word `nothing`. Separators line up with the steps. The test runs once.

```perform
choose
  read a file as setting
    "setting.txt"
  --- on success
  hand back a result
    "Loaded"
  --- on missing
  hand back a result
    "Use default"
  --- on error
  hand back a result
    "Cannot load"
```

Run `perform run outcome.perform`.

| `setting.txt` | stdout | stderr | Exit |
|---|---|---|---|
| `no\n` | `Loaded\n` | empty | 0 |
| Empty regular file | `Loaded\n` | empty | 0 |
| Absent or a link to an absent file | `Use default\n` | empty | 0 |
| Directory | `Cannot load\n` | `read a file could not read setting.txt\n` | 0 |

Success includes zero bytes. Only a direct `read a file` with a path accepts `--- on missing`. An absent path component qualifies. A directory in place of the file, a link loop or a permission error takes the error path. The missing path takes priority and is silent. Without it, absence is an ordinary error. Without a matching handler, the failure escapes the choice.

For a single fallback, save a copy as `fallback.perform` and remove the three lines starting at `--- on missing`. Run `perform run fallback.perform` with `setting.txt` absent. Expect stdout `Cannot load\n`, stderr `read a file could not read setting.txt\n` and exit 0.

The success path can use `setting`. A rejected read restores the preceding values, so the other paths cannot use that name. A handled error prints its reason once before the selected work and leaves no failure from that test. A failure during the selected work passes outward.

### Choose by truth

Use two plain `---` lines for the true and false paths. A final `--- on error` separates a rejected test from a successful false result.

```perform
choose
  read a file
    "flag.txt"
  ---
  hand back a result
    "Enabled"
  ---
  hand back a result
    "Disabled"
  --- on error
  hand back a result
    "Unknown"
```

Run `perform run truth.perform`.

| `flag.txt` | stdout | stderr | Exit |
|---|---|---|---|
| `yes\n` or `00\n` | `Enabled\n` | empty | 0 |
| `no\n`, `false\n`, `0\n` or an empty file | `Disabled\n` | empty | 0 |
| Absent | `Unknown\n` | `read a file could not read flag.txt\n` | 0 |

After removing one final LF, an empty value, just ASCII spaces or tabs, and the exact values `no`, `0` and `false` are false. Case matters. A successful read leaves its result in `last` even when false. A plain value test and a direct `compare` in this form keep the previous `last`. A plain value cannot reject. The compiler still checks a written error path, but that unreachable path has no effect on which names are available after the choice.

With no error path a rejected test reports once, restores the incoming state and takes the false path. To see this, save the listing through `"Disabled"` as `plain.perform`. Run `perform run plain.perform` with `flag.txt` absent. Expect stdout `Disabled\n`, stderr `read a file could not read flag.txt\n` and exit 0.

Use only values available on every route into a path. The [backup recipe](examples/cookbook/backup-freshness.perform) tests the saved value `stale` with two plain separators.

### Preview or edit text

A plain `replace text` transforms the input and returns the new bytes. Save this preview as `preview.perform`.

```perform
read a file
  "config.txt"
replace text
  "debug=true"
  ---
  "debug=false"
```

To change the file, put `in place` first under `replace text`. Save this version as `edit.perform`.

```perform
read a file
  "config.txt"
replace text
  in place
  "debug=true"
  ---
  "debug=false"
```

Start each run with a writable `config.txt` containing `debug=true` without a final LF.

| Command | stdout | stderr | Exit | Final `config.txt` |
|---|---|---|---|---|
| `perform run preview.perform` | `debug=false` | empty | 0 | `debug=true` |
| `perform run edit.perform` | `debug=false` | empty | 0 | `debug=false` |

A path read outside the test makes the full file available for an immediately following edit. Every path reaching `in place` needs a live file. An edit keeps the updated file available for another edit. A successful `search text` or `count` test can preserve a live file even when it changes `last`. A pure replacement clears it. A saved value carries the data alone. A `from` source always gives a pure transformation. The compiler rejects `from` together with `in place`.

#### Why the compiler rejects an edit after a read test

A successful read used as a `choose` test gives the branch data without permission to edit the file. To reproduce the diagnostic, start with the [config recipe](examples/cookbook/patch-config.perform) as `rejected.perform`. Remove ` as contents` from line 2, change `from contents` on line 6 to `in place` and remove the original lines 10–12 (the write and its children). Keep the indentation and all other lines. This is a compile-error fixture only.

Run `perform check rejected.perform` with no data files. The check exits 1, leaves stdout empty and changes no files. The entire diagnostic below goes to stderr once, including the final LF. Compiling this listing with `perform run` or `perform build` gives the same diagnostic, empty stdout and exit 1. No new executable is produced.

```text
line 6: in place cannot edit a file read by a choose test.
A choose test does not leave a file open for editing.
Save the contents, replace the text, then write the result.
choose
  read a file as contents
    "config.txt"
  --- on success
  replace text
    from contents
    "debug=true"
    ---
    "debug=false"
  write a file
    "config.txt"
    last
  --- on missing
  hand back a result
    "No config file"
Alternatively, read "config.txt" inside the success path directly above replace text and keep in place.
```

The 15 lines from `choose` through `"No config file"` are the complete working repair. Run them directly with `perform run examples/cookbook/patch-config.perform`. The test names the read result. The success path transforms those bytes and writes lines. Line output completes an unterminated final line.

The repair reuses an existing read binding. Otherwise it picks the first unused name in the sequence `contents`, `contents2`, `contents3` and so on. Use `exact bytes` to preserve an unterminated final line when writing the result.

| Initial `config.txt` | stdout | stderr | Exit | Final `config.txt` |
|---|---|---|---|---|
| `debug=true\nport=8080\n` | empty | empty | 0 | `debug=false\nport=8080\n` |
| `debug=true` | empty | empty | 0 | `debug=false\n` |
| Absent | `No config file\n` | empty | 0 | Absent |
| Directory | empty | `read a file could not read config.txt\n` | 1 | Same directory |

#### Read again inside the success path

To edit the file as it exists at a second read, place that read immediately above the edit. The second read can fail independently.

```perform
choose
  read a file
    "config.txt"
  --- on success
  read a file
    "config.txt"
  replace text
    in place
    "debug=true"
    ---
    "debug=false"
  hand back a result
    last
  --- on missing
  hand back a result
    "No config file"
```

Run `perform run reread.perform`. The explicit `hand back a result` completes the output line. The edit preserves the file's final line ending.

| Initial `config.txt` | stdout | stderr | Exit | Final `config.txt` |
|---|---|---|---|---|
| `debug=true` | `debug=false\n` | empty | 0 | `debug=false` |
| Absent | `No config file\n` | empty | 0 | Absent |

### Copy standard input byte for byte

```perform
read a file as payload
  standard input
write a file
  exact bytes
  "out.bin"
  payload
```

Run `perform run copy.perform`. Supply the indicated bytes on standard input and then close the input. For the two `data/body` cases, create a real writable directory `data` and a symbolic link `out.bin` with the relative target `data/body`.

| Standard input | Initial destination | stdout | stderr | Exit | Final destination |
|---|---|---|---|---|---|
| `A\0B` | Absent | empty | empty | 0 | Regular `out.bin` contains `A\0B` |
| empty | `out.bin` contains `old\n` | empty | empty | 0 | Zero-byte `out.bin` |
| `end\n` | Link, `data/body` contains `old` | empty | empty | 0 | Same link, `data/body` contains `end\n` |
| `A\0B` | Link, `data/body` absent | empty | empty | 0 | Same link, new `data/body` contains `A\0B` |
| `x` | Directory `out.bin` | empty | `write a file could not write the file out.bin\n` | 1 | Same directory |
| `x` | Link `out.bin` pointing to itself | empty | `write a file could not write the file out.bin\n` | 1 | Same loop |

In the last two cases the path diagnostic names the requested destination `out.bin`.

`standard input` reads from the current position through end of file. A second read at the end returns an empty value. It creates no live file. An interrupted read resumes without losing progress. If a read fails after consuming part of the stream, the step rejects with `read a file could not read standard input` and returns no partial result. A retry can read only the unread suffix. Read and save input before parallel jobs, watches, `clock` or an HTTP listener. The compiler rejects standard input reads anywhere inside their work, including nested steps. `exact bytes` takes a path and one explicit value. It preserves NUL bytes, empty data and the presence or absence of a final LF. Both forms of `write a file` clear `last`.

#### Destination links and permissions

File and table content writers follow destination symbolic links and keep each link and its stored path intact. Relative targets resolve from the directory containing the link. If the final target is missing and its parent exists, only a writer that can create a destination creates the target.

| Operation | Missing target, directly or through a dangling link |
|---|---|
| `write a file` in either mode, file `append`, `write a table` with `columns`, `write JSON` in either mode, `download to a file`, archive and image file outputs including `resize an image` | Create the file on success. |
| `save a row` | Prepare a new database and publish it with the row. |
| Table append, `replace text` with `in place` | Reject without creating anything. A table append needs a header. Even a live snapshot cannot restore a missing edit target. |
| `change a row`, `delete a row` | A change returns an empty value. A delete succeeds without a result. Neither creates a database. |

If the database is missing, including through a dangling link, `find a row` returns a defined empty value without opening `sqlite3`. It creates nothing and leaves the link unchanged. A missing table or no matching row also gives an empty value. Inspection and helper failures still reject.

Perform stages complete file contents privately beside the resolved target. It checks write permission, rechecks the link chain and target, then publishes the file atomically. A loop, missing parent, nonregular target or detected target change causes failure. A failure before publication leaves old bytes intact or a missing destination absent and removes unused temporary files.

New ordinary files, including downloads and files created through links, get `0666 & ~umask`. Replacing a file keeps its ordinary permission bits (`mode & 0777`), including when refreshing a download. Ownership can change. Other hard links still refer to the old file.

When local staging or publication fails, `download to a file could not write P` and `resize an image could not write P` use the requested destination path for `P`. For a link named `out`, expect `download to a file could not write out\n` or `resize an image could not write out\n` on stderr. With no handler the program stops there and exits 1. If a download cannot start and no direct handler takes the failure, it reports the reason and allows subsequent work to run. The failure remains pending.

A read through a dangling link can take `--- on missing`. The config recipe therefore leaves that link dangling when the read finds no file. `file exists` inspects the final entry itself and gives false for any final link. Moving or deleting an entry is a separate operation.

#### Appending from several workers

Each file or table append opens the resolved target's existing parent directory separately and takes an exclusive `flock(LOCK_EX)` on that directory. Under the lock, it rechecks the path and parent, then determines whether the target exists. It reads the latest bytes and any header, stages the complete update, revalidates the destination and publishes the result before releasing the lock with `flock(LOCK_UN)`. No lock file is created. Each successful addition appears exactly once, even across separate processes or different links to the same target.

### See what a retry restores

This example records each attempt in memory and in a file. It deliberately fails while the file contains just one line.

```perform
name a value
  notes
  ""
retry a step
  2
  do several in order and stop at the first failure
    name a value
      notes
      "attempt"
    append
      "attempts.log"
      "attempt"
    read a file
      "attempts.log"
    count
    choose
      compare
        last
        1
        equal
      ---
      fail with a short message
        "Try again"
      ---
      nothing
hand back a result
  notes
```

| Command | Initial state | stdout | stderr | Exit | Final file |
|---|---|---|---|---|---|
| `perform run retry.perform` | No `attempts.log` | `attempt\n` | empty | 0 | `attempts.log` contains `attempt\nattempt\n` |

The first block stops. Before the next attempt, `notes` returns to its empty starting value. The discarded message disappears. The first file append remains, so the second count is 2 and the block succeeds. Only the successful update to `notes` reaches the final step.

`retry a step` takes one step to retry. The number limits total attempts. The default is two, and zero allows one attempt. Each discarded attempt restores the incoming result, names (including outer names), loop member, fields, captures, file context, display flags, control values and pending failures. A success keeps the final result, changes to outer names, `command status`, other controls and reporting state, including pending failures. Attempt-local names expire. If all attempts fail, the retry restores the incoming state and reports only the final failure, with the applicable status or block number. It cannot rewind a stream, undo an external command or retract a completed write. Keep work that must happen only once outside a larger retried block.

#### Stop after a committed write

```perform
retry a step as updated
  3
  write a table
    "jobs.csv"
    "ready"
```

Run `perform run row.perform` with `jobs.csv` containing just the header `state\n`. The second case uses a controlled test that fails only retrieval of the result after the append is confirmed. Both cases leave exactly one data row. Naming the result suppresses automatic display.

| Case | stdout | stderr | Exit | Final `jobs.csv` |
|---|---|---|---|---|
| Ordinary append | empty | empty | 0 | `state\nready\n` |
| Result retrieval fails after commit | empty | empty | 0 | `state\nready\n` |

A file write commits when the complete file appears atomically at the resolved path. A known failure before commit can be retried. After a confirmed file append, table append, insert or update, a failed close, sync, readback or display alone leaves the write successful. There is no diagnostic, new pending failure or retry to recover output.

File `append` has no result. A table append returns the previous bytes, any required line ending and the new record. If that exact result is unavailable, the result has zero bytes and keeps the table's own header and type with zero data rows. A successful `save a row` or matched `change a row` returns the complete ID with LF, or zero bytes without LF if the ID is unavailable. Both `last` and any result name receive the same value.

#### CSV record boundaries

`write a table` with `columns` writes a header. With the path first it appends one row to a table with an existing header. Both forms write every empty cell as `""` and end each new record with LF. One empty cell gives `""\n` (`22 22 0A`). An empty first cell followed by `5` gives `"",5\n` (`22 22 2C 35 0A`). Appending that row to `name,n\n` gives `name,n\n"",5\n`. Reading it back yields an empty first cell and `5` in the second.

`read a table` recognizes LF and CRLF as record endings. A bare CR is data. The reader skips blank records but keeps `""` followed by LF as a record with one empty field. The writer quotes a final field ending in CR. Before appending to an unterminated record, it adds CRLF after a bare final CR and LF otherwise. The original CR remains part of the field.

| Previous bytes | Row to append | File bytes and reconstructed result | Data rows on readback |
|---|---|---|---|
| `h\nx` | `v` | `h\nx\nv\n` | `x` then `v` |
| `h\nx\r` | `v` | `h\nx\r\r\nv\n` | `x\r` then `v` |
| `h\n\r` | `v` | `h\n\r\r\nv\n` | `\r` then `v` |

#### SQLite writes and retries

`save a row` obtains the ID in the inserting transaction. For an existing database, the write takes effect when the transaction commits on the resolved database. A direct SQLite call confirms it when `COMMIT` succeeds. With a helper, confirmation requires complete output capture, an explicit acknowledgement after `COMMIT` and exit status 0 observed before reaping the helper. A failed final wait to reap it or a pipe teardown failure after confirmation leaves the write successful.

For a missing database, including through a dangling link, `save a row` commits the transaction in a private sibling of the resolved destination. It reaps any helper, rechecks the path and publishes the database atomically only if the target is still absent. That publication commits the write. If the wait fails before publication, the private file is discarded and the operation can retry.

If the outcome of a write is uncertain, the writer rejects without a successful result or binding. No enclosing retry may replay that attempt, even after an intervening handler or a subsequent failure. An uncertain update reports `change a row could not run sqlite3`. A missing helper status that leaves the outcome unknown cannot justify another insert or update.

#### Check the command status

For command retries, the [report recipe](examples/cookbook/retry-command.perform) checks `command status` after the retry. This test handles the current status and holds for exit 0. A command that finishes with a nonzero status fails a direct retry attempt. When the first or third call succeeds, the following `choose` sees `command status` equal to `0`. Only the successful call's output reaches `report`.

| Command | Fixture | stdout | stderr | Exit |
|---|---|---|---|---|
| `perform run examples/cookbook/retry-command.perform` | `cat` available, `report.txt` contains `ready\n` | `ready\n` | empty | 0 |
| `perform run examples/cookbook/retry-command.perform` | Test `cat` writes `partial\n` and exits 1 twice, then writes `ready\n` and exits 0. All three calls have empty stderr. | `ready\n` | empty | 0 |
| `perform run examples/cookbook/retry-command.perform` | Test `cat` writes `partial\n` to stdout only and exits 1 on each of three calls | empty | `run a command finished with status 1 cat\nReport unavailable\n` | 1 |

A single `command status` or `block failed` used as the group of a `repeat` gives zero passes for an empty report. A reported number, including status `0`, gives one pass.

### Require a complete walk

```perform
find files by age
  "backups"
  older than
  "7 days"
  strict walk
```

Run `perform run stale.perform`. Use empty regular files and set modification times relative to the same fixed instant used for the comparison. The first case has a real directory `backups` with `a` eight days old, `db/b` nine days old, `edge` exactly seven days old and `link` pointing to `a`.

| Fixture | stdout | stderr | Exit |
|---|---|---|---|
| Tree above | `backups/a\nbackups/db/b\n` | empty | 0 |
| Same tree plus a directory `backups/locked` that the program cannot open | empty | `find files by age could not read backups/locked\n` | 1 |
| `backups` absent | empty | `find files by age could not read backups\n` | 1 |

Only `find files by age` takes `strict walk`, always as the final child. The root must be a real readable directory. A symbolic link at the root fails. This mode skips links and visits regular files depth first, sorting each directory by entry name in unsigned byte order. Each walk uses a single cutoff. The comparison uses whole epoch seconds for both the clock and the file, ignoring nanoseconds. Equality matches neither direction. An unreadable directory, failed inspection, disappearing entry or name containing CR or LF fails the walk. No partial list succeeds. Ordinary walks can skip inaccessible descendants.

### Sort on a numeric field

```perform
read a file as rows
  standard input
sort lines as low
  from rows
  smallest first
  spaces
  2
sort lines as high
  from rows
  largest first
  spaces
  2
hand back a result
  low
  high
```

Run `perform run ranks.perform` with the indicated standard input. The first three output lines show increasing order. The next three show decreasing order. The equal keys `02` and `2` keep their original order in both lists.

| Standard input | stdout | stderr | Exit |
|---|---|---|---|
| `red 02\nblue 10\ngreen 2\n` | `red 02\ngreen 2\nblue 10\nblue 10\nred 02\ngreen 2\n` | empty | 0 |
| `red 2\nblue\n` | empty | `sort lines expected a whole number in field 2 of input row 2\n` | 1 |
| `red 2\nblue 1.5\n` | empty | `sort lines expected a whole number in field 2 of input row 2\n` | 1 |
| `red 2\nblue 9223372036854775808\n` | empty | `sort lines expected a whole number in field 2 of input row 2\n` | 1 |

Field numbers start at 1. `spaces` splits runs of ASCII spaces and ignores leading and trailing spaces. A literal delimiter preserves empty fields. Both numeric directions require a signed 64-bit whole number on every row. An optional minus may precede the digits. A plus sign, decimal point, empty field, missing field or out-of-range value fails. The first bad row in input order determines the error before any rows print. The message names the one-based field and row as `sort lines expected a whole number in field K of input row R`.

Omit both the delimiter and field to use the whole line. The error then reads `sort lines expected a whole number in input row R`. Save this listing as `numbers.perform`.

```perform
read a file
  standard input
sort lines
  smallest first
```

| Command | Standard input | stdout | stderr | Exit |
|---|---|---|---|---|
| `perform run numbers.perform` | `10\n-2\n2\n` | `-2\n2\n10\n` | empty | 0 |
| `perform run numbers.perform` | `10\n+2\n` | empty | `sort lines expected a whole number in input row 2\n` | 1 |
