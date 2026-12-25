# Perform rules

This page summarizes how arrangements of Perform operations behave. The [language reference](LANGUAGE.md) gives the full rules, and the [agent reference](AGENT-REFERENCE.md) is the short writing guide printed by `perform help`.

## Listings

- A listing is a UTF-8 file ending in `.perform`. Each step starts with a complete English operation name, written exactly.
- Start each top-level operation in column one. Indent each child exactly two spaces deeper than its parent. Use spaces, never tabs, and leave no trailing spaces.
- A line whose first non-space character is `#` is a comment. There are no inline comments.
- Quote all literal text in double quotes. Write `\"` for a quote inside a literal. Every other backslash is literal, so `"\n"` is a backslash and the letter `n`.
- An unquoted word that is not a number, a name or a fixed word of the operation is a compile error.

## Results and names

- `last` is the result of the preceding step. An action, such as `write a file`, clears `last`.
- Transforms such as `replace text`, `sort lines` and `count` use `last` automatically where the language reference allows it. Put `from VALUE` first to choose another source.
- `OPERATION as NAME` saves the result under a new name. Names match `[A-Za-z_][A-Za-z0-9_]*` and are case sensitive. One-word operation names and the words `as`, `from`, `last`, `nothing`, `spaces`, `lines`, `column`, `columns`, `first` and `label` cannot be names.
- Quoting a name uses its letters as text. Use the bare name for its value.
- Every use of a name needs a value on every path that can reach it. A name saved on only some paths is unavailable after those paths join.
- Empty is a value. The final unwritten, unnamed result of a listing prints. `hand back a result` writes immediately. Naming a result suppresses its automatic display.

## Choices

- `choose` takes a test. With two plain `---` lines, the first path runs when the test holds and the second when it does not. After removing one final LF, an empty value, only spaces or tabs, and exactly `no`, `0` or `false` are false.
- `--- on success`, then `--- on missing`, `--- on error` or both, select by outcome. Only a direct `read a file` with a path can take `--- on missing`. An empty file succeeds.
- A rejected test restores the incoming result and names and reports its reason once. It takes the error path if one is written, otherwise the false path of a plain choice, and otherwise the failure leaves the choice.
- Use `nothing` as the only line of a path that does no work.

## Editing files

- `replace text` returns new text and never changes a file. `in place` edits the live file.
- `in place` needs a file read directly above it on every path. A successful `read a file` used as a `choose` test does not leave its file open for editing. Save the contents, replace the text, then write the result.

## Repeats, blocks and retries

- `repeat` runs its work once per member. Each pass starts with `this item` and `last` equal to the member. `repeat as NAME` collects the unwritten final results of the passes. `stop` leaves the nearest repeat.
- `do several in order and stop at the first failure` stops at the first failing step and records its number in `block failed`.
- `do several at once` runs members in parallel up to a limit. Workers cannot change outer names.
- `retry a step` restores values and names after a failed attempt. External effects, such as completed writes and commands, remain. A write whose commit is uncertain is never retried.

## Files and output

- Every writer of file or table contents follows a destination symbolic link and keeps the link, except an explicit `replace` on `move, copy, or delete`, which replaces the final link entry. A missing target is created only by an operation that creates files.
- File and table appends to the same destination run one at a time, across workers and processes.
- `read a file` with `standard input` reads standard input to its end. `write a file` with `exact bytes` writes a value unchanged, including zero bytes and the final line ending.

## Failures and exit status

- A source error starts with `line N:`, names the problem and gives the smallest usable correction. `perform check`, `perform run` and `perform build` write the whole diagnostic to stderr, leave stdout empty, exit 1 and produce no new executable.
- A runtime reason names the operation and the failure. Protected values are never printed.
- A program exits 0 when no failure remains and 1 when a failure escapes or stays unhandled. A later success does not clear an earlier unhandled failure.
