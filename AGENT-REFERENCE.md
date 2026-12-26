AI agents: before writing Perform, read examples/AGENT-BOOTCAMP.md (16 core recipes) and examples/AGENT-ADVANCED.md (20 tricky patterns and traps).

perform check job.perform
perform run job.perform -- input.txt
perform help "same file contents"
Run perform steps to list all 75 operations by purpose.

Write one operation per line. Indent each child two spaces deeper.
Use # for whole-line comments. Write numbers directly. Quote paths and spans like "30 days".
Quote all literal text. Unknown unquoted data fails at compile time. All line N: errors go to stderr.
Quoting a name silently uses its letters. Use the bare name for its value.
Names match [A-Za-z_][A-Za-z0-9_]* and are case sensitive.
Reserve all one-word operations and as, from, last, nothing, spaces, lines,
column, columns, first and label. Quote fixed phrases used as text.
Transforms use last automatically. Where allowed, put from VALUE first to override.
as NAME saves a new result. Every use needs a value on every reaching path.
Empty is a value. An action clears last. A final unwritten unnamed result prints.
hand back a result writes now. A named result skips automatic display.
After match a pattern as hit, use hit.1, hit.2 or hit.3 for captures.
Add each line after match a pattern text to keep complete matching lines.
read a file
  "app.log"
search text as errors
  "ERROR"
keep lines
  from errors
  last
  2
Here last means the end of the list. Use from last for an explicit source.
count counts all input lines. Use "count of ERROR lines" for a filter.
keep lines accepts where field DELIM N VALUE or require fields DELIM N.

choose takes a test, then --- for true and --- for false. Use nothing to skip.
A successful false test leaves its result in last. Use this item in a loop.
Plain tests and ordinary compare keep the earlier last.
A rejected test restores last and reports once. It takes the false path
unless a final --- on error handles it. Later repeat passes still run.
For outcomes use --- on success then --- on missing, --- on error or both.
Only a direct file read takes on missing. Empty files succeed. A missing
path is silent there. Inability to inspect or read takes the error route.
Without on error an uncovered outcome failure propagates. Use labels in order.
file exists returns false for a missing file or link. Handle errors separately.
For a JSON field, put `type string`, `type number`, `type boolean`,
`type array`, `type object`, or `type null` after the key to require its JSON kind.
For example: `get one field` with children `"id"` and `type number`.
Malformed JSON files report invalid JSON; JSON Lines errors name the line.

replace text is pure. in place edits the full live file and forbids from.
in place cannot edit a file read by a choose test.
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
write a file takes path then zero or more lines, or exact bytes then path
then one value. A final mode "0600" child on write a file, write JSON, or write a table sets exact octal permissions on the staged file. File and table writes preserve links and update their targets.
write a table accepts optional minimal quotes and whole (path, columns, names, row cells) for atomic CSV writes; it returns the table, so use as updated to silence it.
move or copy accepts a final replace line for atomic regular-file overwrite without following a destination link.

repeat takes the group then the work. Each pass starts with last = this item.
repeat as report collects unwritten final results. Use split and join lines
with two values to collect two lines. A hand-back prints instead.
name a value takes a name to save last, or a name then a value to append.
Seed an accumulator before repeat with its name then "". Pass locals expire.
retry a step restores values and names after failure. External effects remain.
Add quiet failure before retry child to defer command status handling.
A choose test of command status holds for exit 0 and handles the live status.
fail with a short message accepts several lines. Unhandled failures exit 1.

In a repeat, name a final get one field with as field to validate only. Use this item for the member, or from this item for each key.
```perform
read JSON
  lines
  "people.jsonl"
repeat
  last
  get one field as person
    from this item
    "name"
  get one field
    from this item
    "city"
  hand back a result
    person
    last
```

Both attempts fail. The retry restores state to "ready" and reports "Upload failed" once.
```perform
name a value
  state
  "ready"
retry a step
  2
  do several in order and stop at the first failure
    name a value
      state
      "pending"
    fail with a short message
      "Upload failed"
hand back a result
  state
```

A search test preserves the live file. Use in place to edit it without losing unmatched lines.
```perform
read a file
  "config.txt"
choose
  search text
    "debug=true"
  ---
  replace text
    in place
    "debug=true"
    ---
    "debug=false"
  ---
  nothing
```
