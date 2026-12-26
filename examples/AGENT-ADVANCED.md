# Agent Advanced Examples

Runnable, compiler-verified Perform recipes for agents. Each file in `examples/advanced/` builds with `perform build FILE.perform`. Every recipe below is the exact file content.

## Common Traps (DO NOT DO)

- `match a pattern` child order is mode (`search` or `whole`), then the pattern, then the text. There is no `from` line.
- Patterns are POSIX extended regular expressions. Do not use `(?m)`, `.*?`, or other PCRE syntax.
- `each line` returns whole matching lines, and captures are empty in that mode. For captures, `repeat` over lines and run `match a pattern whole "PATTERN" this item`, then read `hit.1`, `hit.2`, `hit.3`.
- A regex miss is an empty result, which is false in `choose`. Put `fail with a short message` on the false path so a miss does not exit 0.
- `replace text` is literal, not regex. Match first, then replace the exact matched text.
- Do not shell out to `python3`, `sh`, `bash`, `awk`, `sed`, or `perl`. `advanced/19_run_command_safe.perform` is the only example that uses `run a command`, and it passes each argument separately so no shell parses it.
- A value saved by `keep lines` keeps its terminating LF. Passing that saved value as a command argument or path can include the LF. Use `this item` inside `repeat` when the argument must be exact.
- `join path` returns one path followed by a trailing LF. Perform's own file steps accept that, but passing the saved result as a raw argument to `run a command` such as `/usr/bin/test` sends the LF as part of the argument, so the command fails even when the file exists. Prefer native file steps (`file exists`, `move, copy, or delete`). If an external command needs the path, build it from `this item` inside `repeat` over the original lines, or otherwise strip the trailing LF before passing it.
- `as NAME` cannot rebind an existing name. Use `name a value`, but note that its two-line form (name, then value) appends/concatenates to an existing name instead of overwriting it; only the one-line form (name only) replaces the name with `last`. See the Boot Camp traps.
- `run a command` (`test`, `tar`, and other programs) does not abort the script when the command exits nonzero. As a normal step it continues and leaves a pending failure. Check it right away with `choose` and `command status`, or make it a direct child of `do several in order and stop at the first failure` or of `retry a step`.
- A bare `this item` is not a legal `choose` path result. Yield it with `split and join lines` plus `this item` and `""`.
- `split and join lines` with `this item` and `""` adds a blank line after each record. Do not feed that aggregate to `write JSON lines`. Accumulate records with `name a value` instead, as in `advanced/16`.
- `write JSON` rejects invalid input and leaves an existing destination byte-identical.
- `download to a file` accepts HTTP 200 and 204 No Content. HTTP 404 and HTTP 302 exit 1 and preserve an existing `download.bin`.
- `move, copy, or delete` requires a new destination unless the final child is `replace`. `replace` on copy replaces an existing regular file. A directory copy keeps symlinks, including dangling symlinks.
- `zip and unzip` takes mode, folder, archive. Pack outside the source folder. `unzip` names the destination folder first, then the archive.

- One `hand back a result` can take many quoted lines, all at the same indent under it. Perform joins those lines in memory and writes the whole block with a single `write(1)` syscall. Prefer that over repeating `hand back a result` for each line: it avoids mid-frame flicker on a live redraw, keeps a multi-line log entry from interleaving with other writers in a shared log or pipe, and uses fewer tokens.

## Exact-byte limit

`write a file exact bytes` writes the selected bytes exactly, including NUL and a missing final LF. A single `read a file` keeps NUL bytes, and writing that value with `exact bytes` preserves them.

Perform has no native multi-file concatenation that is both NUL-safe and free of inserted line feeds. `name a value` accumulation inserts one LF between two nonempty pieces when the earlier piece does not already end in LF. `append` writes line output, so it also completes an unterminated line with LF. `advanced/08_exact_bytes_binary.perform` copies one binary file exactly, then joins the files named by `parts.lst` so the inserted LF is visible. If `x` contains `x\ny` with no final LF and `y` contains `z`, `joined.bin` is `x\ny\nz`.

## 01_regex_validate_lines.perform

```perform
# Every non-empty line of access.log must match the whole-line POSIX ERE.
# Blank lines are ignored. Any malformed line exits 1.
read a file as contents
  "access.log"
repeat as bad
  contents
  choose
    compare
      this item
      ""
      equal
    ---
    nothing
    ---
    choose
      match a pattern
        whole
        "user=[^ ]+ status=[0-9]+"
        this item
      ---
      nothing
      ---
      split and join lines
        this item
        ""
choose
  bad
  ---
  fail with a short message
    "Invalid access.log line"
  ---
  hand back a result
    "all lines valid"
```

## 02_regex_capture_extract.perform

```perform
# Extract capture group 1 from each line matching user=NAME status=500.
# Captures are empty in each line mode, so match whole against one line at a time.
read a file as contents
  "access.log"
repeat
  contents
  choose
    match a pattern as hit
      whole
      "user=([^ ]+) status=500"
      this item
    ---
    hand back a result
      hit.1
    ---
    nothing
```

## 03_regex_search_and_replace.perform

```perform
# search keeps matching lines. Anchored whole checks one value.
# replace text is literal, so replace the exact text that the regex matched.
read a file as contents
  "access.log"
match a pattern as hits
  search
  "status=500"
  contents
  each line
hand back a result
  hits
match a pattern as hit
  search
  "status=[0-9]+"
  contents
replace text as updated
  from contents
  hit
  ---
  "status=done"
hand back a result
  updated
choose
  match a pattern
    whole
    "^user=amy status=500$"
    "user=amy status=500"
  ---
  hand back a result
    "anchored match"
  ---
  fail with a short message
    "anchored match failed"
```

## 04_regex_nonmatch_branch.perform

```perform
# A regex miss is an empty result. The false path fails instead of exiting 0.
program arguments as args
keep lines as word
  from args
  first
  1
choose
  match a pattern
    whole
    "[a-z]+"
    word
  ---
  hand back a result
    "valid"
  ---
  fail with a short message
    "word must be lowercase letters"
```

## 05_hostile_filenames.perform

```perform
# Copy every program argument as a filename. No shell parses spaces, -rf, quotes, * or ?.
program arguments as names
repeat
  names
  join path as dest
    "copies"
    this item
  move, copy, or delete
    copy
    this item
    dest
  hand back a result
    this item
```

## 06_atomic_write_preserve_prior.perform

```perform
# Write in.json to out.json only if it is valid JSON. Invalid input exits 1
# and leaves an existing out.json byte-identical.
read a file as contents
  "in.json"
write JSON
  from contents
  "out.json"
  mode "0600"
```

## 07_download_reject_404_302.perform

```perform
# Download argument 1 to download.bin. HTTP 404 and 302 exit 1 and keep the old file.
program arguments as args
keep lines as url
  from args
  first
  1
download to a file
  url
  "download.bin"
  5
```

## 08_exact_bytes_binary.perform

```perform
# Copy one binary file exactly, including NUL bytes.
# parts.lst names more files. Joining them with name a value inserts one LF
# between two pieces when the earlier piece does not already end in LF.
read a file as blob
  "blob.bin"
write a file
  exact bytes
  "copy.bin"
  blob
name a value
  joined
  ""
read a file as paths
  "parts.lst"
repeat
  paths
  read a file as part
    this item
  name a value
    joined
    part
write a file
  exact bytes
  "joined.bin"
  joined
```

## 09_symlinks_and_dangling.perform

```perform
# Copy a directory, keeping symlinks and dangling symlinks. An existing destination fails.
move, copy, or delete
  copy
  "tree"
  "tree-copy"
```

## 10_copy_replace_atomic.perform

```perform
# Replace an existing regular file with the source, atomically.
move, copy, or delete
  copy
  "new.txt"
  "target.txt"
  replace
```

## 11_sqlite_text_and_int_ids.perform

```perform
# Look up rows by integer id and by a text key. A missing row is reported, not silent.
find a row as by_id
  "app.db"
  "items"
  "id"
  "1"
choose
  compare
    by_id
    ""
    equal
  ---
  fail with a short message
    "id 1 missing"
  ---
  hand back a result
    "by id:"
    by_id
find a row as by_code
  "app.db"
  "items"
  "code"
  "txt-9"
choose
  compare
    by_code
    ""
    equal
  ---
  fail with a short message
    "code txt-9 missing"
  ---
  hand back a result
    "by code:"
    by_code
find a row as missing
  "app.db"
  "items"
  "code"
  "no-such-code"
choose
  compare
    missing
    ""
    equal
  ---
  hand back a result
    "missing row handled"
  ---
  fail with a short message
    "unexpected row"
```

## 12_sqlite_json_ingest.perform

```perform
# Read JSON Lines, require a string name, insert each record, then query one back.
read JSON as records
  lines
  "in.jsonl"
repeat
  records
  get one field as name
    from this item
    "name"
    type string
  get one field as code
    from this item
    "code"
    type string
  save a row as inserted
    "app.db"
    "items"
    "name"
    name
    "code"
    code
find a row as found
  "app.db"
  "items"
  "code"
  "c2"
hand back a result
  found
```

## 13_parallel_fanout.perform

```perform
# Write three independent files concurrently, then read them back in name order.
do several at once
  3
  repeat
    "a.txt"
    "b.txt"
    "c.txt"
    write a file
      this item
      this item
read a file
  "a.txt"
read a file
  "b.txt"
read a file
  "c.txt"
```

## 14_http_request_json.perform

```perform
# GET argument 1 and parse the JSON body. The first response line is the status line.
program arguments as args
keep lines as url
  from args
  first
  1
HTTP request as resp
  GET
  url
  5
keep lines as status
  from resp
  first
  1
hand back a result
  status
count as n
  from resp
math
  n
  1
  subtract
name a value
  body_lines
keep lines as body
  from resp
  last
  body_lines
read JSON as doc
  from body
get one field as name
  from doc
  "name"
  type string
hand back a result
  name
```

## 15_http_server_route.perform

```perform
# Listen on 127.0.0.1 at the port in argument 1. GET /health returns JSON.
program arguments as args
keep lines as port
  from args
  first
  1
listen for HTTP
  port
  GET
  "/health"
  hand back a result
    "{\"ok\": true}"
```

## 16_config_driven_pipeline.perform

```perform
# Read input and output paths from config, keep records whose status is ok, write JSON Lines mode 0600.
# Kept records are accumulated with name a value, which adds no extra LF after a record that ends in LF.
read a config file as input
  "pipeline.yaml"
  "input"
read a config file as output
  "pipeline.yaml"
  "output"
read JSON as records
  lines
  input
name a value
  kept
  ""
repeat
  records
  get one field as status
    from this item
    "status"
    type string
  choose
    compare
      status
      "ok"
      equal
    ---
    name a value
      kept
      this item
    ---
    nothing
write JSON
  from kept
  lines
  output
  mode "0600"
```

## 17_archive_and_verify.perform

```perform
# Pack payload into an archive outside it, unpack, and verify one file.
zip and unzip
  zip
  "payload"
  "outside/payload.tgz"
zip and unzip
  unzip
  "restored"
  "outside/payload.tgz"
choose
  same file contents
    "payload/data.txt"
    "restored/data.txt"
  ---
  hand back a result
    "archive verified"
  ---
  fail with a short message
    "archive mismatch"
```

## 18_log_triage_pipeline.perform

```perform
# Ignore blank lines, reject any other malformed line, print users whose status is 500.
read a file as contents
  "access.log"
repeat as bad
  contents
  choose
    compare
      this item
      ""
      equal
    ---
    nothing
    ---
    choose
      match a pattern
        whole
        "user=[^ ]+ status=[0-9]+"
        this item
      ---
      nothing
      ---
      split and join lines
        this item
        ""
choose
  bad
  ---
  fail with a short message
    "Invalid access.log line"
  ---
  nothing
repeat
  contents
  choose
    match a pattern as hit
      whole
      "user=([^ ]+) status=500"
      this item
    ---
    hand back a result
      hit.1
    ---
    nothing
```

## 19_run_command_safe.perform

```perform
# The one external-tool example. Each argument is passed separately, so no shell splits it.
# Only the first program argument is passed to wc. A value saved by keep lines keeps its
# line LF, so the argument is taken as this item inside repeat.
program arguments as args
name a value
  idx
  0
repeat
  args
  math
    idx
    1
    add
  name a value
    idx
  choose
    compare
      idx
      1
      equal
    ---
    run a command
      "/usr/bin/wc"
      "-c"
      "--"
      this item
    hand back a result
      last
    ---
    nothing
```

## 20_multi_step_atomic_deploy.perform

```perform
# Read url and sha256 from deploy.yaml, download, verify the digest, then replace current.bin.
read a config file as url
  "deploy.yaml"
  "url"
read a config file as want
  "deploy.yaml"
  "sha256"
download to a file
  url
  "staged.bin"
  5
hash as got
  "staged.bin"
choose
  compare
    got
    want
    equal
  ---
  move, copy, or delete
    copy
    "staged.bin"
    "current.bin"
    replace
  hand back a result
    "deployed"
  ---
  fail with a short message
    "checksum mismatch"
```
