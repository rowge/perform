# Agent Boot Camp

Runnable, compiler-verified Perform recipes for agents. Each file in `examples/bootcamp/` builds with `perform build FILE.perform` and runs as `./FILE -- ARGS`. Every recipe below is the exact file content.

## Common Traps (DO NOT DO)

- Do not call `python3`, `sh`, `bash`, `awk`, `sed`, or `perl`. These recipes are native Perform.
- `as NAME` creates a fresh name only. It cannot rebind an existing name.
- `name a value` has two forms. The one-line form (`name a value` followed by only the name) replaces that name with `last`. The two-line form (`name a value`, then the name, then a value) creates the name, or **appends/concatenates** to it if it already exists. It does not overwrite or clear an existing name: setting `seen` to `0` and then to `1` with the two-line form leaves `"0\n1"`, not `1`. To replace a name, produce the new value as `last` and then use the one-line form. To accumulate, seed the name once with `""` before the loop, then append with the two-line form.
- `run a command` (`test`, `tar`, and other programs) does not abort the script when the command exits nonzero. As a normal step it continues and leaves a pending failure. Check it right away with `choose` and `command status`, or make it a direct child of `do several in order and stop at the first failure` or of `retry a step`.
- `first`, `lines`, `last`, `count` and other structural words cannot be names. `keep lines` direction is the bare word `first` or `last`.
- A bare `this item` is not a legal `choose` path result. End the path with a step, for example `split and join lines` plus `this item` and `""`, or use `nothing`.
- `--- on missing` is legal only when the `choose` test is a direct `read a file`. Other steps use `--- on error`.
- There is no `make a directory` and no `move or copy`. Directory changes use `move, copy, or delete`.
- `repeat` has no `separator lines` child.
- Quote literal text. A bare unknown word fails at compile time.
- Application arguments go after `--` when using `perform run`, and after `--` for a built binary when an argument could look like `-h`, `-t`, or `-a`.
- `program arguments` with no children returns each application argument as an item. `keep lines ... first 1` selects argument 1. Selecting argument N uses a counter, because a saved `keep lines` value keeps its line ending.
- An unhandled failure exits 1. `fail with a short message` writes the diagnostic to stderr and exits 1.
- `write a file`, `write JSON`, and `write a table` accept a final `mode "0600"`.
- `download to a file` publishes HTTP 200 and 204 No Content. Other statuses fail and leave an existing destination unchanged.
- Perform has no native environment-variable read. `bootcamp/16` copies `/proc/self/environ` with `read a file` and `write a file exact bytes`. The copy is NUL-separated.
- `join path` returns one path followed by a trailing LF. Perform's own file steps accept that, but passing the saved result as a raw argument to `run a command` such as `/usr/bin/test` sends the LF as part of the argument, so the command fails even when the file exists. Prefer native file steps (`file exists`, `move, copy, or delete`). If an external command needs the path, build it from `this item` inside `repeat` over the original lines, or otherwise strip the trailing LF before passing it.

## 01_args_basic.perform

```perform
# First program argument and the argument count.
program arguments as args
count as argc
  from args
keep lines as first_arg
  from args
  first
  1
hand back a result
  "count="
  argc
  "first="
  first_arg
```

## 02_args_nth.perform

```perform
# Argument 1 is a 1-based index N. Print the Nth argument after it.
# Words equal to "--" are skipped, so "2 -- a -- b" picks b.
# Missing or out-of-range N exits 1 with a diagnostic.
program arguments as args
name a value
  idx
  0
name a value
  want
  ""
name a value
  pos
  0
name a value
  picked
  ""
name a value
  found
  ""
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
      this item
      "--"
      equal
    ---
    nothing
    ---
    choose
      compare
        idx
        1
        equal
      ---
      name a value
        want
        this item
      ---
      math
        pos
        1
        add
      name a value
        pos
      choose
        compare
          pos
          want
          equal
        ---
        name a value
          picked
          this item
        name a value
          found
          "yes"
        ---
        nothing
choose
  compare
    found
    "yes"
    equal
  ---
  hand back a result
    picked
  ---
  fail with a short message
    "no argument at that index"
```

## 03_bindings_and_math.perform

```perform
# as saves a new name. The one-line form of name a value replaces an existing name with last. math does arithmetic.
math
  7
  6
  multiply
name a value
  total
math
  total
  8
  add
name a value
  total
math
  total
  2
  divide
hand back a result
  "total="
  total
  "half="
  last
```

## 04_compare_and_choose.perform

```perform
# compare works on strings and on whole numbers. Each choose path yields a value.
program arguments as args
keep lines as word
  from args
  first
  1
choose
  compare
    word
    "go"
    equal
  ---
  split and join lines
    "word=go"
    ""
  ---
  split and join lines
    "word=other"
    ""
hand back a result
  last
choose
  compare
    word
    10
    greater than
  ---
  split and join lines
    "number=big"
    ""
  ---
  split and join lines
    "number=small"
    ""
hand back a result
  last
```

## 05_repeat_and_filter.perform

```perform
# Repeat over the lines of items.txt. Keep lines containing "ok" and prefix them.
read a file as rows
  "items.txt"
repeat
  rows
  choose
    search text
      from this item
      "ok"
    ---
    hand back a result
      "kept:"
      this item
    ---
    nothing
```

## 06_error_handling.perform

```perform
# A missing input exits 1 with a custom diagnostic. A present input is printed.
choose
  read a file as contents
    "input.txt"
  --- on success
  hand back a result
    contents
  --- on missing
  fail with a short message
    "input.txt is missing"
  --- on error
  fail with a short message
    "input.txt could not be read"
```

## 07_files_read_write_append.perform

```perform
# Atomic write with mode 0600, append one line, then read the file back.
write a file
  "notes.txt"
  "alpha"
  mode "0600"
append
  "notes.txt"
  "beta"
read a file
  "notes.txt"
```

## 08_config_file.perform

```perform
# Read one key from a flat config file. A missing key or file exits 1.
choose
  read a config file as port
    "app.yaml"
    "port"
  --- on success
  hand back a result
    "port="
    port
  --- on error
  fail with a short message
    "app.yaml has no usable port"
```

## 09_json_read_write.perform

```perform
# Read JSON, require a string field, and write the document atomically.
read JSON as doc
  "in.json"
get one field as name
  from doc
  "name"
  type string
write JSON
  from doc
  "out.json"
  mode "0600"
hand back a result
  name
```

## 10_json_lines.perform

```perform
# Read JSON Lines and write them back in lines mode.
read JSON as records
  lines
  "in.jsonl"
write JSON as saved
  from records
  lines
  "out.jsonl"
repeat
  records
  get one field
    from this item
    "name"
  hand back a result
    last
```

## 11_table_csv.perform

```perform
# Read a CSV table, keep rows whose status is ok, and write those rows.
read a table as rows
  "in.csv"
write a table as header
  columns
  "out.csv"
  "name"
  "status"
repeat
  rows
  read a table as status
    column
    "status"
    this item
  choose
    compare
      status
      "ok"
      equal
    ---
    read a table as name
      column
      "name"
      this item
    write a table as written
      "out.csv"
      name
      status
    hand back a result
      name
    ---
    nothing
```

## 12_dirs_copy_move_delete.perform

```perform
# Copy a directory, move the copy, then delete the moved directory.
move, copy, or delete
  copy
  "src"
  "src-copy"
move, copy, or delete
  move
  "src-copy"
  "src-moved"
list a directory
  "src-moved"
move, copy, or delete
  delete
  "src-moved"
choose
  file exists
    "src/a.txt"
  ---
  hand back a result
    "source kept"
  ---
  fail with a short message
    "source lost"
```

## 13_zip_unzip.perform

```perform
# Pack a folder, unpack it to a new folder, and list the restored folder.
zip and unzip
  zip
  "payload"
  "payload.tgz"
zip and unzip
  unzip
  "restored"
  "payload.tgz"
list a directory
  "restored"
```

## 14_download_http200.perform

```perform
# Download argument 1. HTTP 200 and 204 No Content are published. Other statuses exit 1.
program arguments as args
keep lines as url
  from args
  first
  1
download to a file
  url
  "download.bin"
  5
read a file
  "download.bin"
```

## 15_sqlite_crud.perform

```perform
# Create, insert, query, update, and delete SQLite rows.
save a row as first_id
  "app.db"
  "items"
  "name"
  "alpha"
save a row as second_id
  "app.db"
  "items"
  "name"
  "beta"
find a row as found
  "app.db"
  "items"
  "name"
  "alpha"
hand back a result
  "found:"
  found
change a row as changed
  "app.db"
  "items"
  "id"
  first_id
  "name"
  "alpha2"
hand back a result
  "changed:"
  changed
delete a row
  "app.db"
  "items"
  "name"
  "beta"
find a row as gone
  "app.db"
  "items"
  "name"
  "beta"
choose
  compare
    gone
    ""
    equal
  ---
  hand back a result
    "beta deleted"
  ---
  fail with a short message
    "beta still present"
```

## 16_env_token_hash_clock.perform

```perform
# Environment bytes, a random token, its SHA-256, and the current UTC year.
# /proc/self/environ is NUL-separated, so it is copied with exact bytes.
read a file as env
  "/proc/self/environ"
write a file
  exact bytes
  "environ.bin"
  env
random token as token
  16
  "abcdef0123456789"
write a file
  "token.txt"
  token
  mode "0600"
hash as digest
  "token.txt"
current time as now
format a time as year
  from now
  "%Y"
hand back a result
  "sha256="
  digest
  "year="
  year
```
