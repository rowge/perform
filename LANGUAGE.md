# Perform language reference

This reference describes Perform v1: the source grammar, the 75 operations, values and names, choices, execution, files and the command line. [RULES.md](RULES.md) summarizes how arrangements of operations behave. The [agent reference](AGENT-REFERENCE.md) is the short writing guide, also printed by `perform help`.

Operation names are always written in full. Numbers in this document are never instructions.

## Source grammar and layout

A listing is a UTF-8 `.perform` file. Preserve its original bytes for source display. Number physical lines from 1. Accept LF and CRLF as source line endings and supply a logical newline at EOF if needed. Reject NUL, stray CR and invalid encoding in source. Ignore blank lines and whole lines whose first non-space character is `#`. There are no inline comments. Horizontal spaces within quotes are data. Outside quotes use exact spacing. Reject trailing spaces on significant lines and tabs in indentation. Never collapse spaces inside a phrase. A comment cannot supply a child or a part.

The first step starts in column one. Each additional level is exactly two ASCII spaces. A decrease returns to an existing level. At an increase only the immediately preceding significant header can own the new level. Values, markers, declarations and separators are leaves. A non-step at the root, a skipped level, an odd indent or a leaf with children is a reader error. A separator sits **at the same indentation as the children it separates**. It owns no block.

For a child indented three spaces under a root `read a file` on line 7 the exact message is

```text
line 8: This input is indented 3 spaces.
It belongs under "read a file" on line 7.
Use 2 spaces.
```

Substitute the actual line, parent, count and required total (parent indent plus two). For an indented first root request zero spaces. A tab error asks for spaces.

### Merged EBNF

Commas concatenate, `|` selects alternatives, brackets mean optional and braces mean zero or more. Quoted terminals are case sensitive. `NL`, `INDENT` and `DEDENT` are the logical tokens produced above. Character ranges are inclusive and subtraction excludes reserved names. The first productions recognize the tree. The immediate-child productions and the ordered signatures in "Operation inventory, child order and arity" constrain it. Each signature item is a complete child, never an extra suffix on the header.

```ebnf
listing       = step, { step } ;
step          = header, NL, [ INDENT, child, { child }, DEDENT ] ;
header        = operation, [ " as ", name ] ;
child         = step | leaf, NL ;
leaf          = source | value | declaration | fixed-line | separator
              | "nothing" | label-line | switch-mode | env-line | schedule ;
source        = "from ", value ;
declaration   = name ;
value         = literal | reference | control ;
literal       = quoted | number ;
reference     = "last" | "this item" | name | capture ;
capture       = ( "last" | name ), ".", ( "1" | "2" | "3" ) ;
control       = "command status" | "block failed" ;
name          = identifier - reserved-name ;
identifier    = initial, { initial | digit } ;
initial       = "A"…"Z" | "a"…"z" | "_" ;
digit         = "0"…"9" ;
digits        = digit, { digit } ;
number        = [ "-" ], digits, [ ".", digits ] ;
quoted        = DQUOTE, { content-character }, DQUOTE ;
DQUOTE        = ? ASCII 34 ? ;
content-character = ? any source character except NUL, CR or LF ? ;
separator     = "---" | "--- on success" | "--- on missing" | "--- on error" ;
label-line    = "label ", quoted ;
switch-mode   = ( "value" | "yes or no" ), " as ", name ;
env-line      = identifier, [ "=", value ] ;
schedule      = "every ", ( ( "day" | weekday ), " at ", hhmm
                           | digits, " ", interval-unit ) ;
weekday       = "Monday" | "Tuesday" | "Wednesday" | "Thursday"
              | "Friday" | "Saturday" | "Sunday" ;
hhmm          = digit, digit, ":", digit, digit ;
interval-unit = "second" | "seconds" | "minute" | "minutes" | "hour" | "hours" ;
relation      = "equal" | "not equal" | "less than" | "greater than"
              | "less than or equal" | "greater than or equal" ;
arithmetic    = "add" | "subtract" | "multiply" | "divide" | "modulo"
              | "least" | "greatest" ;
permission    = ( "owner" | "others" ), " can ", ( "read" | "write" | "run" ) ;
method        = "GET" | "POST" ;
numeric-order = "smallest first" | "largest first" ;
fixed-line    = relation | arithmetic | permission | method | numeric-order
              | "a to z" | "z to a" | "spaces" | "first" | "last"
              | "lines" | "column" | "columns" | "search" | "whole"
              | "move" | "copy" | "delete" | "the folder" | "zip" | "unzip"
              | "older than" | "newer than" | "larger than" | "smaller than"
              | "in place" | "standard input" | "exact bytes" | "strict walk"
              | "second may be missing" | "require separate files" | "quiet failure" ;
reserved-name = "as" | "from" | "last" | "nothing" | "spaces" | "lines"
              | "column" | "columns" | "first" | "label"
              | "choose" | "repeat" | "stop" | "compare" | "append"
              | "environment" | "count" | "wait" | "math" | "hash" | "clock" ;

operation     = "choose" | "repeat" | "stop" | "name a value" | "compare"
              | "hand back a result" | "read a file" | "write a file" | "append"
              | "list a directory" | "find files by name"
              | "move, copy, or delete" | "search text" | "replace text"
              | "split and join lines" | "read JSON" | "write JSON"
              | "get one field" | "current time" | "wait"
              | "how long something took" | "HTTP request" | "run a command"
              | "environment" | "working directory" | "count" | "new user id"
              | "fail with a short message" | "retry a step"
              | "do several at once"
              | "do several in order and stop at the first failure"
              | "watch a path" | "match a pattern" | "read a table"
              | "write a table" | "read a config file" | "format a time"
              | "listen for HTTP" | "download to a file"
              | "start a command and leave it running" | "stop a running command"
              | "save a row" | "find a row" | "change a row" | "delete a row"
              | "random number" | "math" | "hash" | "compare a secret"
              | "random token" | "send mail" | "read the text of a web page"
              | "zip and unzip" | "read the text of a PDF" | "resize an image"
              | "raise privileges" | "program arguments" | "find files by age"
              | "find files by size" | "find files by permission" | "sort lines"
              | "drop repeated lines" | "take a field" | "keep lines"
              | "read a written time" | "change a time" | "count each group"
              | "watch a page" | "clock" | "file exists" | "same file contents"
              | "join path" | "file name" | "parent folder" | "relative path" ;

(* Ordered children between the parent's INDENT and DEDENT. *)
data-line     = value, NL ;
from-line     = source, NL ;
path-work     = "nothing", NL | step, { step } ;
success-part  = "--- on success", NL, path-work ;
missing-part  = "--- on missing", NL, path-work ;
error-part    = "--- on error", NL, path-work ;
choice-A      = step, success-part,
                ( missing-part, [ error-part ] | error-part ) ;
choice-B      = ( data-line | step ), "---", NL, path-work,
                "---", NL, path-work, [ error-part ] ;
replacement   = [ from-line | "in place", NL ], data-line, { data-line },
                "---", NL, { data-line } ;
sort-inputs   = [ from-line ], ( ( "a to z" | "z to a" ), NL
              | numeric-order, NL, [ ( "spaces", NL | data-line ), data-line ] ) ;
json-inputs   = [ from-line, [ "lines", NL ] | "lines", NL, [ data-line ]
                | data-line ] ;
search-name   = "name a value", NL, INDENT, declaration, NL,
                [ ( label-line | value ), NL ], DEDENT ;
```

Apply `replacement`, `sort-inputs` and `json-inputs` respectively to `replace text`, `sort lines` and `read JSON`. An empty child list means no indent tokens. `search-name` spells out a nested header and its children. Recognize all four separators at read time, then validate placement. A named step still obeys its own signature.

### Recognition and strict spelling

Match the longest complete operation name first. A header ends there or continues with exactly one space, `as`, one space and one valid name. Resolve `stop a running command` before `stop`, `compare a secret` before `compare`, and `count each group` before `count`. Never split ordinary data at `as`. A child that is a complete header is always a nested step. A child written `"hash"` is text. An incomplete suffix, second declaration, quoted name or extra spacing in a header fails. No source aliases, legend, tree wrapper or bare numerical instruction exists. The first child of `name a value`, including the naming child under `search text`, must be an unquoted `name`. A quoted declaration is a source error. Quotes remain valid in a following literal value.

A number uses ASCII digits. Preserve its spelling, including leading zeroes. Unquoted `+3`, `3.`, `.5` and `1.2.3` are errors. An integer like `42` is data only. A quoted number is text and may satisfy a numeric role. A quoted literal occupies the entire value position. Strip the first and last quote, decode each `\"` once from left to right, preserve every other backslash and allow raw interior quotes. Thus `\n` is two data characters. Never decode a resolved value again.

Choose roles from syntax before resolving values. All one-word operation names and the other `reserved-name` terminals are unavailable as names. Composite phrases, controls, separators, `this item`, `the folder`, the file and walk markers, both numeric directions and both comparison modes are structural in their declared positions. `nothing` is a complete choice path only. Quote any of these spellings to supply literal data, including `"nothing"`, `"standard input"`, `"in place"`, `"---"` and `"last"`. In a direction slot `last` is structural. In a value slot it reads the current result. `this  item` with two internal spaces fails.

Other fixed words such as `equal`, `move` and `GET` are contextual. They can be identifiers elsewhere. A word inside a longer operation name, such as `download`, is available unless independently reserved. An environment identifier is an external variable name in a structural role. A bare identifier identical to a one-word operation is still a header and thus cannot stand alone as an environment requirement. A declared switch mode is structural. No value, even if it contains a fixed spelling, can select a different form. Every ordinary unquoted nonnumeric value must resolve. Unknown data fails at compile time. Quoting a defined name silently selects its spelling as literal text.

## Operation inventory, child order and arity

Each internal ID and exact operation name identify one contract under [Operation contracts](#operation-contracts). This table completes the grammar. Each item is one direct child, including a separator, marker or entire nested step. Space separates items. A multiword fixed phrase in backticks occupies one line. Parentheses group items, brackets make a group optional, `+` repeats one or more times, `*` repeats zero or more times and a slash between alternatives means choose one. `∅` means no children. A dash in the `from` column prohibits it.

- `V` is any value. `P` is a path value, `U` a positive whole-number value, `Z` a nonnegative whole-number value, `Q` a quoted literal, `N` a name being declared or updated and `R` an existing name only. `S` is an executable step. `O` is a value or one captured value-producing step. `D` is `spaces` or a nonempty delimiter value. `F` means the single line `from V`.
- Uppercase roles describe the required bytes after resolution. Lowercase words outside backticks in a signature denote the specified role or named grammar production. `repeat-step` is one nested `repeat` without an `as` binding, used as the job description in `do several at once`. `environment-step` is one nested `environment` without an `as` binding, permitted only as the last child of `run a command` or `start a command and leave it running`. `cmd` means `V V* [environment-step]`. `pair` means `V V`. `route` means `method V S`. `switch` means `Q switch-mode`. A comma inside an operation name is literal.
- The signature shows all forms **without** `F`. Unless explicitly qualified, prepend `F` to get the other signature. Both count columns include all immediate children, even `F`. `∞` means no grammatical upper bound. A range with gaps lists its actual members or stride. The permitted F column is exhaustive. In particular the permitted set is search, replacement, both JSON operations, field lookup, count, time formatting, the five line transformations (`sort lines`, `drop repeated lines`, `take a field`, `keep lines` and `count each group`) and the three path transformations (`file name`, `parent folder` and `relative path`).
- Result codes are `v` for a defined value, `a` for no result, `p` for pass-through, `b` for a boundary determined by its paths, `q` for a quiet value and `x` for control or structural use with no ordinary completion. These determine `as` through "Values, bindings and structural reachability".
- Number children in source order from 1. In `compare` and `math`, child 1 is the left operand and child 2 the right operand. Child 3 is the relation for `compare` and the arithmetic operator for `math`. In `match a pattern`, child 1 is the mode, child 2 the pattern and child 3 the text. In the column form of `read a table`, child 1 is `column`, child 2 the column name and child 3 the row. 

| ID | Operation | Ordered children without F | Without F | With F | Result |
|---:|---|---|---|---|---|
| 1 | choose | choice-A / choice-B | 5..∞ | — | b |
| 2 | repeat | V+ S+ | 2..∞ | — | v |
| 3 | stop | ∅ | 0 | — | x |
| 4 | name a value | N [V] | 1..2 | — | p |
| 5 | compare | O O relation | 3 | — | v |
| 6 | hand back a result | V+ | 1..∞ | — | v |
| 7 | read a file | P / `standard input` | 1 | — | v |
| 8 | write a file | P V* [`mode Q`] / `exact bytes` P V [`mode Q`] | 1..∞ / 3..4 | — | a |
| 9 | append | P V+ | 2..∞ | — | a |
| 10 | list a directory | P | 1 | — | v |
| 11 | find files by name | [P] V | 1..2 | — | v |
| 12 | move, copy, or delete | `delete` P / (`move` / `copy`) P [`the folder`] P [`replace`] | 2 / 3..5 | — | a or q |
| 13 | search text | V+ [search-name] | 1..∞ | 2..∞ | v |
| 14 | replace text | [`in place`] V+ `---` V* | 2..∞ (edit 3..∞) | 3..∞ pure | v |
| 15 | split and join lines | V V+ / V+ `---` V | 2..∞ / 3..∞ | — | v |
| 16 | read JSON | ∅ / P / `lines` [P] | 0..2 | 1..2 (F [`lines`]) | v |
| 17 | write JSON | [`lines`] P [`mode Q`] | 1..3 | 2..4 | v |
| 18 | get one field | V [`type string` / `type number` / `type boolean` / `type array` / `type object` / `type null`] | 1..2 | 2..3 | v |
| 19 | current time | [V] | 0..1 | — | v |
| 20 | wait | V | 1 | — | a |
| 21 | how long something took | S | 1 | — | v |
| 22 | HTTP request | method V U pair* [read JSON step] | 3..∞ | — | v |
| 23 | run a command | cmd | 1..∞ | — | v |
| 24 | environment | env-line+ | 1..∞ | — | x |
| 25 | working directory | P | 1 | — | v |
| 26 | count | [Q] | 0..1 | 1..2 | v |
| 27 | new user id | V V R | 3 | — | v |
| 28 | fail with a short message | V+ | 1..∞ | — | x |
| 29 | retry a step | [Z] [`quiet failure`] S | 1..3 | — | b |
| 30 | do several at once | U repeat-step | 2 | — | v |
| 31 | do several in order and stop at the first failure | S+ | 1..∞ | — | b |
| 32 | watch a path | U P S+ | 3..∞ | — | x |
| 33 | match a pattern | (`search` / `whole`) V V [`each line`] | 3..4 | — | v |
| 34 | read a table | P / `column` V V | 1 / 3 | — | v |
| 35 | write a table | `columns` P V+ [`mode Q`] / P V+ [`mode Q`] | 3..∞ / 2..∞ | — | v |
| 36 | read a config file | P V | 2 | — | v |
| 37 | format a time | V | 1 | 2 | v |
| 38 | listen for HTTP | U route+ | 4..∞ by 3 | — | x |
| 39 | download to a file | V P U | 3 | — | a |
| 40 | start a command and leave it running | cmd | 1..∞ | — | a |
| 41 | stop a running command | ∅ | 0 | — | a |
| 42 | save a row | P V pair+ | 4..∞ even | — | v |
| 43 | find a row | P V pair | 4 | — | v |
| 44 | change a row | P V pair pair+ | 6..∞ even | — | v |
| 45 | delete a row | P V pair | 4 | — | a |
| 46 | random number | U | 1 | — | v |
| 47 | math | O O arithmetic | 3 | — | v |
| 48 | hash | P | 1 | — | v |
| 49 | compare a secret | R R | 2 | — | v |
| 50 | random token | U V | 2 | — | v |
| 51 | send mail | V V V V R `---` V+ | 7..∞ | — | a |
| 52 | read the text of a web page | V U | 2 | — | v |
| 53 | zip and unzip | (`zip` / `unzip`) P P | 3 | — | a |
| 54 | read the text of a PDF | P [U U] | 1 / 3 | — | v |
| 55 | resize an image | P P U U | 4 | — | v |
| 56 | raise privileges | V V* | 1..∞ | — | a |
| 57 | program arguments | ∅ / switch+ | 0 / 2..∞ even | — | v / a |
| 58 | find files by age | [P] (`older than` / `newer than`) V [`strict walk`] | 2..4 | — | v |
| 59 | find files by size | [P] (`larger than` / `smaller than`) V | 2..3 | — | v |
| 60 | find files by permission | [P] permission | 1..2 | — | v |
| 61 | sort lines | `a to z` / `z to a` / (`smallest first` / `largest first`) [D U] | 1 / 3 | 2 / 4 | v |
| 62 | drop repeated lines | ∅ | 0 | 1 | v |
| 63 | take a field | D U | 2 | 3 | v |
| 64 | keep lines | (`first` / `last`) Z / `where field` D U V / `require fields` D U | 2..4 | 3..5 | v |
| 65 | read a written time | V | 1 | — | v |
| 66 | change a time | O (`add` / `subtract`) V | 3 | — | v |
| 67 | count each group | ∅ | 0 | 1 | v |
| 68 | watch a page | U V S+ | 3..∞ | — | x |
| 69 | clock | schedule [V] S+ | 2..∞ | — | x |
| 70 | file exists | P | 1 | — | v |
| 71 | same file contents | P P [`second may be missing`] [`require separate files`] | 2..4 | — | v |
| 72 | join path | P P+ | 2..∞ | — | v |
| 73 | file name | ∅ | 0 | 1 | v |
| 74 | parent folder | ∅ | 0 | 1 | v |
| 75 | relative path | P | 1 | 2 | v |

### Sources and combined forms

Where the table permits `F`, the operation takes the incoming `last` automatically unless an explicit source or a special form below replaces it. `F` must be first, exactly once if present, with one space after `from`. It selects input without changing the environment used for the other operands. `from last` requires a defined result. A source cannot be a nested step. No other step reads `last` implicitly as a transformation. A one-line `name a value` saves it, and sequence and control steps pass it according to their own rules.

| Operation | Complete order or restriction |
|---|---|
| choose | Only the five sequences in "Choice forms and outcome routing". A fourth part raises the minimum to seven children. |
| read a file | A path or the lone marker `standard input`. Any extra child in that mode fails. |
| write a file | Path then zero or more line values, or `exact bytes`, path, exactly one value. Zero or two values after the exact destination fail. A final `mode "0600"` may follow either form. No implicit content. |
| search text | [F] terms, then at most one special naming child. Its own children are an unquoted N, optionally followed by V or `label Q`. |
| replace text | [F] old+ `---` new* or `in place` old+ `---` new*. Never both markers in either order. Only the new part may be empty. |
| read JSON | Empty or F reads one value from bytes. `lines` or F followed by `lines` reads line records from bytes. P and `lines` P read files. F with a path, or F following `lines`, fails. |
| write JSON | [F] [`lines`] P [`mode Q`]. A path is always required. |
| count | Empty, Q, F, or F then Q. Without Q count all lines. Only the filtered implicit form permits absent input. |
| keep lines | [F] direction quantity, or `where field` delimiter field value, or `require fields` delimiter count. The first child without F, second with F, is structural, including `last`. |
| sort lines | [F] direction, then either neither or both delimiter and field, only for numeric direction. |
| program arguments | No children returns raw arguments. Otherwise require complete switch and named-mode pairs. |
| find files by age | Two or three ordinary lines. Appending `strict walk` gives three or four. No other search accepts that marker. |
| file name, parent folder | Automatic input or F only. A lone `this item` child fails. Use `from this item`. |
| relative path | [F] base. A lone value is the base. The path being shortened comes from F or `last`. |
| file exists, same file contents, join path | Supply every path explicitly. A value line `last` is legal. No automatic input. |

All other changes to child roles, including `stop a running command` without children and the four-child watched form, are exhaustive in "Operation inventory, child order and arity". Separators under replacement, splitting and mail are plain `---` only. No marker can be supplied by a stored value.

## Values, bindings and structural reachability

### Bytes and roles

A result is absent, present with zero bytes, or present with one or more bytes. Empty files, misses, empty lists, `nothing` and zero-pass aggregates are defined. An action clears `last`. A plain read of either built-in control is always defined, with an empty result before the first report. A reported status or step number is canonical decimal text without a terminal LF. Execution begins with absent `last` and no repeat member. Evaluate inputs against the incoming state. Publish the output and any `as` name together on completion.

An LF terminates a line. A final LF adds no further line. An unterminated nonempty suffix is a line. No bytes means no lines. Preserve a distinct explicit empty scalar for a written empty line. A line writer emits each supplied line with one terminating LF, preserving existing LF boundaries and completing an unterminated line. A literal `""` supplies a blank line. An empty result with no lines adds none. Ordinary final display writes the retained bytes exactly. A final unterminated file stays unterminated. A raw byte operation never relies on a zero terminator.

For a single-line role remove at most one final LF, then reject embedded LF and NUL. Paths also reject CR and empty values. Preserve spaces including leading and trailing spaces. CR is data in ordinary line processing. CSV separately recognizes CRLF. A resolved path is never replaced by its variable name. Path validation is independent of whether the caller used a literal, reference, capture or member.

Whole numbers are optional ASCII minus followed by one or more ASCII digits and nothing else, in [−9223372036854775808, 9223372036854775807]. No plus, space or decimal point. Leading zeroes are allowed. Results use canonical decimal, including `0`. Byte order means unsigned lexicographic order, shorter equal prefix first, independent of locale.

Check invalid fixed literals and incompatible known kinds before execution. Examples include a negative quantity, zero wait, dotted config key and identical literal resize paths. Check values supplied through references at use time for actual content, range and operating system errors. Do not constant-fold a stored value into a literal. Missing files, impossible calendar dates and data-dependent failures remain runtime outcomes. A bad dynamic argument rejects normally, including a bad quantity in `keep lines` or unusable input in `count`. It never aborts the runtime directly. Unless an operation specifies a reason, a dynamic role violation reports `OP could not use ROLE` using the operation name and role word from the checked tree. Never echo protected data. When a reason would disclose a protected value, replace that value with `[redacted]`. A missing protected declaration uses the diagnostic in "Every-path checking".

### Names and results (§E2)

A name is case sensitive and denotes a storage slot. `as` on a producer creates a fresh name after that step finishes, even for a zero-byte success. Reject visible-name shadowing, duplicate declarations, self-reference to an output being created and rebinding by `as`. Report the original declaration line on a duplicate. A step with multiple outputs must give distinct destinations. A switch-mode name follows the same freshness rule.

Use `as` only if at least one completion continues and a result is guaranteed on every continuing completion. It is valid for values and quiet values, pass-through with a guaranteed input, and boundaries that guarantee a value. It is invalid on actions, unconditional failure, `stop`, nonfinishing or structural headers, the job-describing parallel `repeat` and a captured operand root whose declaration would be discarded. Move an operand producer before the parent to reuse it. A direct choice test has its own export rule in "Choice forms and outcome routing". Only a move or copy within the active path-watch context returns a quiet destination. Reject its binding outside that context and on every delete.

An ordinary one-line `name a value` requires `last`, creates or replaces the named value with an exact snapshot, and passes `last` through. The two-line form creates from its explicit value or appends to an existing name. It leaves `last` as it was, even if absent. Neither form prints. Initialize an empty accumulator before the work that adds to it.

```perform
name a value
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
```

This writes `first` and `second` on separate lines. For accumulation, an initial zero-byte value contributes no prefix. Between nonempty contributions insert one LF only if the existing bytes do not already end in LF. Append the new bytes verbatim. Appending zero bytes adds nothing. A fresh assignment preserves the supplied kind. An empty seed receiving its first nonempty contribution takes that contribution's kind. Combining nonempty contributions yields ordinary line data. One-line replacement never appends.

A saved value carries its entire kind and associated data. Keep displayed bytes distinct from the original JSON value, a CSV header distinct from a row, a match distinct from its captures, a time's eligibility and zone distinct from digit text, and a watched member's source folder distinct from its bare name. Preserve member boundaries when a list has explicit members. Saving, referencing or passing through an unchanged value loses none of this information. Producing new text does not give it the source's special capabilities.

Only `last.1`, `last.2`, `last.3` or the same suffixes on a named match are captures. Require a match kind on all reaching paths. A missing or unmatched group and a miss give an empty component. A second match cannot alter an earlier one. There is no general dotted lookup.

Both secret comparison inputs, the mail password and the username list require an actual stored name. A value from `as` qualifies. A direct literal, control, `last`, member or capture does not. A protected-input diagnostic never displays the supplied bytes or guesses their spelling.

### Every-path checking (§E3)

Track availability, possible kinds and provenance for `last`, each name, the current member and the live file at each point in execution. For each merge, intersect guaranteed definitions and union the possible kinds of each survivor. A consumer must work for every possible kind. Map same-named fresh definitions on disjoint paths to one slot at their join. A name defined on just some reaching paths is unavailable after the merge. Drop the corresponding branch-only slots on exit. A later fresh declaration starts a new slot and cannot acquire their values. A read always requires definite availability. An update to a name already visible on entry uses that existing slot.

Use structural reachability only. Consider both truth alternatives even for `"no"`, both operation outcomes where possible, zero and subsequent passes, caught failures and every branch that can finish. Never use file contents, literal truth, constant propagation or a guessed command result to eliminate a path. A direct `stop`, an escaping unconditional failure or a nonfinishing step has no normal successor in that sequence. Propagate those edges to the nearest actual boundary. A caught failure may reach code after that boundary. Do not treat a hand-back as a terminator. For purposes of definite availability a direct step test can reject if its contract allows a rejection, including an operand failure, dynamic validation failure, stopped block or exhausted retry. Count its rejection edge even when its arguments appear safe. A plain value test has no rejection edge. Check a written Form B error path internally even then, but exclude it from the merge. An error path contributes to the merge only if a rejection can reach it and it can continue. Reject `this item` without a lexically enclosing active repeat pass, including in that repeat's own group if there is no outer member. Validate structural syntax even in unreachable text.

Check repeated work to a fixed point, merging the initial outer state with every continuing back edge and including early exits at the repeat boundary. Validate zero passes even for a written group. Newly declared names live only in their pass, operand, block, attempt or event unless a specified boundary exports them. Clear local slots on normal return, rejection, stop and retry. Updates to visible outer names persist in serial work except where a snapshot is restored. Workers cannot update outer names. A branch inside a pass can export to that pass only.

A secret name created on just one continuing branch is a compile error at use, including a use guarded only by a literal false test. For that case emit `line N: A required stored name is unavailable on some paths. Define it on every path.` with the actual line number. The diagnostic contains no lowercase `x` and no protected value. For ordinary unknown data identify the line and missing name and suggest quoting literal text or using a visible name. For absent `last` identify the action or missing producer and suggest saving the earlier value.

### Operands and sequence boundaries (§E4)

A nested operand starts with the enclosing input snapshot. Evaluate siblings left to right against that same input. Capture its output in place of display, take its value for the parent, then restore the enclosing flow, names, member and file context before the next operand. Rejection supplies no successful operand and propagates to the parent. Physical effects are real. Control failure accounting follows "Execution, containment and publication". Work sequences, direct tests and the special search naming child are not ordinary operand captures.

At a normal sequence boundary take only the specified result and exported bindings. Never export an edit permission with a value. A trailing named result suppresses automatic root display, including through a pass-through boundary. Explicit `hand back a result` writes even on a named header unless executing in capture or as an HTTP reply. It marks those bytes written. Never display or aggregate that write twice. A later transformation owns a new result.

## Choice forms and outcome routing (§F)

### Legal parts

Let T be one direct test, H and M the held and missed paths, S the success path, X the missing path and E the error path. Each path is one or more executable steps or the single line `nothing`. No empty test or path, adjacent separators, extra or repeated labels, different order, other bare text path or mixed separator style is legal. The reader checks the partition before the checker checks test roles.

| Form | Entire sequence in source order | Test |
|---|---|---|
| A | T `--- on success` S `--- on missing` X | Direct path read |
| A | T `--- on success` S `--- on error` E | One step |
| A | T `--- on success` S `--- on missing` X `--- on error` E | Direct path read |
| B | T `---` H `---` M | One value or one step |
| B | T `---` H `---` M `--- on error` E | One value or one step |

A test step runs once in capture. Its retained bytes do not print. Only a test that can return a test outcome is legal. A finished action can be tested. A structural child, `stop` or a nonfinishing operation cannot supply a test. A plain value never rejects merely because it is false. For Form B on a plain value, including a control, check E for syntax, roles, names and internal flow from the pre-test state. It cannot be selected and contributes no edge to the "Every-path checking" merge. Form A tests completion independently of truth, including zero bytes or an action with no result.

### Truth, state and failure (§F2)

For a value test or successful step result remove exactly one final LF. False means empty, all ASCII spaces and tabs, or exactly `no`, `0` or `false`. Every other byte sequence holds. CR left by CRLF holds. `"ready"`, `"No"`, `"00"` and `"FALSE"` hold. Quoted and resolved data use the same rule. No trimming of other bytes. A successful action with absent result misses in B. A direct `command status` test holds only for an actual exit status 0. A direct `block failed` test holds for a nonempty step number. Quoted controls are ordinary text.

| Outcome | Form A | Form B | State entering selected work |
|---|---|---|---|
| Plain value or control | Illegal | Truth selects H or M | Incoming result and names |
| Successful step with a true result | S | H | Test result and successful exports |
| Successful step with a false result | S | M | Test result, even when empty, and successful exports |
| Successful action | S | M | Absent result and successful exports |
| Missing path covered by X | X, silent | X unavailable | Pre-test result and names |
| Rejection with E and no matching X | E | E | Pre-test result and names |
| Rejection without E and without matching X | Propagate | M | Restore pre-test state before handling |

A direct `compare` in B is the result exception. It selects by the comparison and leaves incoming `last` on either success outcome. Its own `as` still captures the predicate. In A, S receives the actual comparison result. This distinction preserves ordinary comparison flow while making success uniform in A. Other successful false tests replace `last`. In a repeat use `this item` to recover the member.

A successful direct test publishes its own output name to the selected path, including on a successful false result. It also publishes successful switch or search declarations and serial updates. A rejected test publishes none. A nested operand's local names remain private. For example, given a path read named `contents`, S and H may use `contents`. X and E cannot. The ordinary M path may use it with a separate E path, because only a successful false read can reach M in that form. Without E a rejected read can also reach M and the reference fails at compile time. On a path reachable both from false success and from rejection, use only what both supply. After the choice merge only structurally reachable paths that continue ("Every-path checking"). Include a continuing X for a covered missing outcome. Include a continuing E only when the test can reject in a way that reaches E. For Form B on a plain value merge the continuing H and M paths alone. A name defined on both survives even if the checked E path omits it. Test names survive only under that same rule. A path ending in `nothing` supplies a defined empty result. A final action leaves the result absent. Bind the choice itself only for a guaranteed result.

The closed `on missing` list consists solely of a direct `read a file` with a path, including a named path or result binding. Classify the actual open of the resolved path. only `ENOENT` is missing, covering absent ancestors and a dangling link followed by this read. A non-directory ancestor (`ENOTDIR`), permissions, loops, invalid input, directory in place of a file and errors after open are errors. This keeps a broken directory layout visible. Do not preflight with `file exists`. Standard input, JSON, wrapped reads and all other operations reject an `--- on missing` separator at compile time. A missing condition without X is an ordinary rejection. X has priority over E.

A rejected direct test includes a stopped in-order block and an exhausted retry. A finished command with a nonzero status is a completed test. Use its captured bytes in B, select S in A and retain its independent status accounting. Do not reinterpret that status as a missing input or a rejected test.

For a contained rejection restore the incoming result, names, field and member state and pending-failure snapshot. Keep an applicable reported command status or failed block number readable, with the overwrite protection in "Execution, containment and publication". Emit the operation's exact reason once plus LF on stderr before E or ordinary M. X emits nothing. A successful false test emits nothing. No choice prefix, status summary or duplicate reason is added. An enclosing retry suppresses discarded attempts' diagnostics. In a listen reply a contained diagnostic still goes to stderr and does not force a 500.

**Containment.** E and B's implicit rejection-to-M handling consume the failed test. They leave no pending failure from it, do not stop an enclosing block and do not trigger a retry or interrupt later repeat passes. Earlier failures remain. With only X in A, an uncovered rejection escapes the choice with its original reason. An enclosing in-order block can stop on it, a retry can retry it and an outer test can handle it. Otherwise it stops ordinary work, including later serial passes. A failure in selected work never goes back to a sibling path of the same choice. Route it through the enclosing boundaries. Report the reason exactly once at the responsible boundary.

## Execution, containment and publication

### Results, messages and exit status (§G1)

Run roots in order. Only the final root automatically displays an unwritten, unsuppressed result. Explicit output and file effects occur when requested. A captured hand-back writes to its capture. A listener writes its reply. At ordinary completion exit 0 if no failure remains, even for output `2`. Exit 1 on an escaping rejection or any unhandled failure. A later success, binding, hand-back or reference to `last` cannot erase failure. On rejection stop the current sequence unless a specific rule continues it. Do not feed stale input to the next step as a failed result.

Runtime reasons in this specification are exact text before one LF. In templates `OP`, `P`, `N`, `R`, `K`, `V`, `A` and similar uppercase placeholders are replaced by the specified operation, path, number, row, key, value or address, without enclosing quotes. No source-line prefix is added at runtime. Multiple lines of explicit failure are written as supplied under the line rule. Failure propagation transports a reason, not another copy of an already emitted message. A failed inner operation does not receive a second parent diagnostic.

Maintain four pending records.

1. A live failed command status.
2. A live in-order block stop.
3. A live continued rejection of another kind.
4. A count of earlier failures whose reporting state was overwritten before a matching read.

Replacing a live report, including by a later success, moves its unhandled failure to the count before overwriting it. Only a later choice test actually reading the corresponding built-in `command status` or `block failed`, including as a comparison input, handles the matching live record. A quoted spelling, stored copy, ordinary print or unrelated success never handles it. Reading leaves the reporting value available. A failed test restores pending records. If it replaced an older reporting value, protect the older failure in the count instead of associating it with an unrelated new value. Handling a newer record cannot clear that count.

Defer recording a failure while a direct test, direct retry target or direct block child is deciding its disposition. Record only the surviving failure. A stopped block records only the stop, even when a command stopped it. An exhausted command retry leaves its status handleable, including the unsuccessful start case with empty status. A non-command exhaustion without a reporting control leaves a continued rejection. A nested stop or exhaustion that does not propagate to the enclosing catcher still counts. Pending accounting does not terminate a listener or watch. Parallel member failure stays inside its worker.

A command that finishes with nonzero status keeps its own stdout and status. As a normal root or serial pass step it continues without a status diagnostic and leaves a pending failure. As the last root it exits 1 with its output unless that output was explicitly suppressed. A direct retry target fails the attempt. A direct block child stops the block. A direct listener reply fails the reply. A choice whose selected path ends in that command passes the same signal to these direct parents. An earlier command on a path does not skip its later steps. An inner choice earlier on an outer path does not stop that path. Timing the command or choice does not pass a direct status failure to a surrounding retry or block. The pending record still matters.

### Repeats and workers (§G2)

Evaluate the group once before installing a new member. A single reference walks its explicit members or lines. Apply the same rule to a lone built-in control (`command status` or `block failed`). An empty report gives zero passes. A reported decimal value, including status `0`, gives one member. JSON arrays walk their elements, JSON Lines walks its records and table results walk their data rows. A single literal, including an empty literal or number, supplies one member. With multiple group values, require each to supply one single-line member under "Bytes and roles". Validate the entire group before any pass or worker starts. After removing at most one final LF, an embedded LF in any value, including a stored name holding several lines, rejects the group. Never split that value into extra members. A lone reference still uses the walk rule above. A zero-member list does no work. Preserve raw JSON even for a string resembling an object, the row's own header, an empty explicit member and watched source context.

Start each pass with both `this item` and `last` equal to the full member value, including the raw JSON needed by `get one field`. An action clears only `last`. The member stays stable. Save an outer member before an inner repeat if needed inside it. Restore the outer member on return. An unprocessed seed is never emitted. A two-line store that only changes a name does not count as processing the seed. A one-line store of the current result explicitly passes it through and makes it eligible for collection. Local declarations start fresh every pass. To accumulate over passes initialize a name outside and use two-line stores inside.

On normal completion concatenate the final unwritten results of processed passes, in order, as line blocks. Insert one LF between nonempty blocks when the preceding block lacks a final LF. Keep the last block's original termination. Empty results add no lines. Suppressing final display by naming does not by itself mark bytes written. A pass ending in a one-line store can contribute its passed result. A quiet watched destination contributes nothing automatically. Explicitly handed-back lines already written do not enter the aggregate. The aggregate is always defined, even if empty. Publish `repeat as name` before executing the next step.

`stop` leaves the nearest repeat, drops the unfinished pass contribution, preserves completed contributions and resumes after that repeat. Reject it outside a repeat. A rejection escaping serial work stops later passes and retains only completed output for a boundary entitled to receive it. A finished nonzero command, a contained test, a contained block stop or an exhausted retry is not such a rejection. Later work and later passes continue subject to pending accounting.

For parallel work evaluate the positive cap and group once. Give each worker a separate value snapshot and a fresh seeded member. Do not permit an outer name as a mutation target. No worker name or pending record escapes. Limit concurrent members to the cap. Serialize appends to the same resolved destination under "File writes and links". Keep final member lines in completion order with intra-member order intact, respecting explicit output ownership. A rejected member reports its reason, ends that member and adds no lines. Other jobs still run and the operation itself succeeds unless job management fails. A worker's `stop` in the job-defining repeat ends only that job. This rule applies because workers cannot retract other jobs.

### In-order blocks (§G3)

Start with incoming flow. Run one or more children serially. Stop at the first direct rejection, explicit failure, exhausted retry or reportable command failure. Retain a one-based direct child number in `block failed`, or empty on success. Report the original reason once. A nested block contains its own stop. A stopped block normally lets its caller proceed, including a repeat's next pass. A retry or choice directly testing the stopped block sees that stop as a failure.

On success publish the last child's result, including absence. On a stop retain only the failing child's own retained output, such as a partial repeat, or a defined empty value when the block otherwise promises a result. Never relabel incoming data as that output. Bind the block only if all continuing outcomes supply a value. Discard block-local names. Retain explicit serial updates to existing names unless the block is itself discarded. A failed child cannot create its own successful binding. Reject a direct step after unconditional `fail with a short message` in this block. Reject a same-block choice checking `command status` or `block failed` after a direct command whose failure would skip that check. Put the choice after the block.

### Retry isolation and committed writes (§G4)

Retry exactly one child. Resolve the count once. Omitted means two total attempts, zero means one and a positive count is the maximum total attempts. Stop on the first success. A direct child rejection, reportable nonzero command, stopped direct block or exhausted direct retry fails the attempt. A nested failure already contained by other work does not independently trigger another attempt. The finality rules below limit when a failed attempt can run again.

Snapshot the incoming result and kind, `pass_input`, `flow_named`, field and row state, member, captures, file context, display flags, control values, pending records and **all visible bindings**. Run each attempt with fresh locals. Discard failed attempt changes, including new names, replacements, appends and updates to outer slots. Restore the snapshot before every new attempt. No stale result, name, field, reason or failure survives from a discarded attempt. An outer discarded attempt also discards inner changes. On success commit the outer-name updates and final result. Keep the successful attempt's `command status`, other control values, pending records and reporting state under "Results, messages and exit status". Only attempt-local declarations are excluded. External commands, bytes already sent and committed filesystem effects cannot be undone by restoring memory.

Buffer failure diagnostics per attempt. Discard earlier failed attempts' diagnostics and command output. Preserve diagnostics of a successful attempt's contained work. On exhaustion restore the input state before publishing the exhausted outcome, discard failed name changes, expose the final applicable status or block report and issue only the final failure reason. Exhaustion supplies no success lines and a defined empty value for a value-producing retry. A successful action remains absent. A retry with an action success cannot be bound. An exhausted retry continues except at its direct catcher. The normal pending rules apply.

With the optional `quiet failure` line before the target step, defer only the canned final `run a command finished with status N C` reason. A later choice that reads the live `command status` handles that reason, so it is not printed. If the status remains unhandled, print the reason on failure or before replacing its live status. Other failure reasons still print. The modifier does not change retries, command output, status, rollback or pending failure accounting.

**Commit point.** A file write commits at atomic publication of all staged bytes at the resolved path ("File writes and links"). For file `append` and table append publish the previous bytes and the complete addition together while still holding "File writes and links"'s append lock. Filling a temporary file alone leaves the write uncommitted. For an existing SQLite database the commit point is transaction commit on the resolved database. For a missing database the private sibling's transaction commit only prepares the file. The write commits at atomic publication of that file after revalidation. Obtain the new row id within the inserting transaction. An id, a completed insert statement or helper output alone cannot establish commit ("Runtime values and completion").

- **Known failure before commit.** If publication failed without changing the target or the transaction was rolled back, reject with the operation's reason. Ordinary retry applies. This includes failures of a required close or `fsync` on the staged file before publication and any failure between a private database commit and publication.
- **Confirmed commit.** A later helper failure (including a failed wait or pipe teardown), close, `fsync`, readback, result publication or display failure alone leaves the write successful. Finish immediately with no rejection, diagnostic or new pending failure. Never repeat a write to recover its result. This rule covers file `append` on the same terms as table append, `save a row` and `change a row`. It describes completion, without promising crash durability.
- **Uncertain commit.** If neither commit nor absence of effect can be established, give a **non-retryable rejection** with the writer's existing failure reason. Use `append could not write the file P` for file append, `write a table could not write P` for table append, the applicable `save a row` reason for an insert and `change a row could not run sqlite3` for an update. Publish no successful result or binding. Loss of the SQLite commit acknowledgement cannot justify another insert or update. This rule reports uncertainty without risking duplicate rows.

For an uncertain commit, carry the reason and the prohibition on replay through blocks and nested retries. Every retry already enclosing the write must forgo further attempts, including through a worker or an intervening catcher. A failed attempt at such a boundary takes the ordinary exhaustion outcome immediately, with the usual restoration, empty result when applicable, single report and pending accounting. Containment under "Truth, state and failure" still handles the rejection and allows selected work to continue. It cannot re-enable replay of that attempt, even on a later failure. Restoring memory never clears this restriction.

After a confirmed commit publish the exact known result to `last` and any eligible `as` binding. For a table append build it from the previous bytes, the boundary required by `write a table` (CRLF after a bare final CR, otherwise LF if needed) and the exact added record. For `save a row` and `change a row` keep the complete id with LF. If the exact result is unavailable, use a defined zero-byte result. An empty table result keeps the CSV table kind and the committed table's own header, with zero data members. An unavailable id gives zero bytes with no LF. Never publish partial data, an invented id or the previous table. File `append` remains an action with absent `last`.

A later independent failure in a larger retried sequence can repeat its earlier external work unless replay is prohibited above. Place a nonrepeatable write outside such a sequence.

## Replacement and live files

### Text and edit rules (§H1)

An ordinary replacement transforms its selected bytes and returns them. It never modifies a file, even immediately after a read. The explicit source form is always pure. Join the old lines with LF and likewise the new lines, excluding a single terminal LF supplied by a line value. Replace left-to-right, nonoverlapping occurrences, without rescanning the replacement. Require a nonempty old block. A completely empty new part removes the match and its immediately following LF, if present. A written `""` instead replaces with empty text without consuming that LF. Other bytes, including final line termination, remain unchanged. A miss returns the original bytes. These boundary details distinguish line deletion from blanking text.

`in place` uses the remembered full bytes and path from the live file, even when a successful search or count test changed `last`. It stages and publishes the new file bytes through the destination link under "File writes and links", returns those bytes and remembers that updated snapshot for another edit. Reject simultaneous `from` and `in place` in either order. A saved value never carries permission to edit. A read-only target, including mode 0444, must remain unchanged on refusal.

### Static file rule (§H2)

Track a separate file snapshot and a compile-time guarantee of its availability at every position. Start without one. Reject `in place` unless **every** structurally reaching edge has a live snapshot. The snapshot need not refer to the same filename on different edges. Use the snapshot on the actual edge.

| Immediately preceding event in this sequence | File state for the next step |
|---|---|
| Successful ordinary path `read a file` as work, with or without `as` | Set to the read path and full bytes |
| One-line `name a value` | Preserve incoming state |
| Successful edit with `in place` | Keep the path and updated full bytes |
| Plain choice test, successful `compare`, `search text` or `count` test | Carry the pre-choice state into the selected path |
| Rejected test, including missing | Restore the pre-choice state on that rejection edge only |
| Any other successful step test, including successful false or empty file read | Clear for the selected path |
| Pure replacement, stdin read, two-line store, ordinary search or count, any other work or return from a parent | Clear |

Propagate the test transfer to the first path step, then apply the ordinary transfers. A completed parent never exports a nested read. For entry into other nested work or an operand start without a live file. A retry snapshots its incoming state for isolation, but entering the child does not grant an edit based on an earlier sibling of the retry. This rule enforces adjacency. A plain test cannot establish a new file. A rejected step test can preserve an earlier one. If false success and rejection enter the same path, the intersection decides. After an unlisted successful test the snapshot is gone even if the result is false. A pure transformation always clears the snapshot, preventing a later edit from silently discarding that transformation.

For a general violation report `line N: in place needs a live file on every path. Read the file directly above replace text, or use a pure replacement and write the result.` Use the more specific diagnostic below when a choice test is the supposed source.

### Required read-test diagnostic and repair (§H3)

A `read a file` test never leaves its file armed for editing. For a rejected edit on its success path point to the `in place` marker. For the config case with that marker on physical line 6 the **exact diagnostic**, including the repair listing, is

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

Use the actual line number. For the same idiom substitute the source path, test binding, original replacement parts and other paths. Reuse the read test's existing binding if it has one. Otherwise try `contents`, `contents2`, `contents3` and so on in that order. Take the first name unused as an identifier anywhere in the listing so the repair neither shadows a visible name nor changes a later binding. Use it in both `as` and `from`. Preserve indentation relative to the enclosing sequence. Never print resolved data. When a displayed substitution would disclose protected content use the complete safe config example above instead. For a path held in a variable reuse the expression only if its value is stable across the repair. Otherwise show the safe config example and advise saving the path first. The repair keeps the child order shown above unchanged. The alternative places a fresh `read a file` with its path inside the success path immediately before the edit. The named repair uses ordinary line output and can add a final LF. For byte-preserving output the separate `exact bytes` form is available. The reference and `perform help` include the repair and explanation.

## Literal sublanguages and structured lines

The grammar below applies to the **decoded bytes** of a literal or compatible value, except for the unquoted structural schedule, mode and assignment syntax already defined in "Source grammar and layout". A literal remains literal when a consumer interprets its bytes. No name lookup occurs inside those bytes.

### Count expressions (§I1)

The only filter spelling is one quoted literal, consistent with pattern inputs. The optional `from` selects the lines to count, never a filter. An unquoted expression, a filter supplied as a name, a second expression or a separate `of` marker fails. Interpret the literal as follows.

```ebnf
filter       = "count of ", term, { separator-word, term }, [ " lines" ] ;
separator-word = ", " | " and " | ", and " ;
term         = ? nonempty text without a comma, leading or trailing space,
                 or the separate conjunction "and" ? ;
```

Remove the optional final ` lines` once before splitting. Match the longest separator first. Reject an empty term or malformed separator. A term may include internal spaces. Match literal substrings case sensitively. Count each input line once if any term occurs. For more general search data use `search text` followed by an unfiltered `count`.

```perform
read a file as updates
  "updates.log"
count as installs
  "count of Inst lines"
count as sources
  from updates
  "count of Hit, Get, and Ign"
hand back a result
  installs
  sources
```

An unfiltered `count` requires input. With no previous result and no `from`, a filtered count yields `0` plus LF. This preserves the existing filter exception without hiding broken unfiltered pipelines. An explicit missing reference is always an error. A defined empty input counts zero in either form.

### Time, size, formats and patterns (§I2)

| Role | Spelling and interpretation |
|---|---|
| Age | One quoted compound value such as `"30 days"` or a value resolving to that form. Unsigned digits, one space and a time unit. Zero permitted. |
| Time change | Same compound syntax, strictly positive, for example `"1 day"`. The separate preceding operation marker is `add` or `subtract`. |
| Time units | `second`, `minute`, `hour`, `day`, `week` or the same spelling with final `s`. Multipliers in seconds are 1, 60, 3600, 86400 and 604800. No calendar-month inference. |
| Size | Unsigned digits, one space and `bytes`, `KB`, `MB` or `GB`, for example `"0 bytes"`. Multipliers are 1, 1024, 1048576 and 1073741824. |
| Written time | A quoted date or date and time, or a value, in the exact forms `YYYY-MM-DD`, `YYYY-MM-DD HH:MM` or `YYYY-MM-DD HH:MM:SS`. Zero-pad each field. Use UTC and zero missing fields. |
| Format | One quoted POSIX `strftime` string, such as `"%Y-%m-%d"`, or a single-line value. An empty format produces a blank line. |
| Match | A quoted C extended regular expression such as `"([a-z]+)"` or a value. The separate leading `search` or `whole` is structural. Use the same expression engine in checker and runtime. `[0-9]` selects a digit. Reject `(?:x)` and accept `a**` as the POSIX extended regular expression rules do. |
| Schedule | One unquoted structural line, for instance `every day at 07:00`, `every Monday at 07:00` or `every 5 minutes`. Use "Source grammar and layout"'s exact case and spacing. A following zone, if present, is a value such as `"UTC"`. |

Require signed 64-bit range after multiplication. Clock hours run 00–23, minutes 00–59. An interval is positive with at least one second. The grammar enumerates second through week for fixed spans, use the listed second through hour interval units and capitalized weekday names for schedules. This gives a finite grammar. Accept both listed singular and plural unit forms independent of the quantity.

### Search labels (§I3)

A trailing `name a value` under `search text` has no header binding. Its first child is the destination identifier. With only this child save the raw matches, replacing the destination. With an explicit second line `label "Disk check — {}"` replace the destination with one rendered line per match, in order, or zero lines on a miss. Each `{}` stands for the entire matching line without LF. A label without a placeholder repeats literally for each match. The search result itself remains the raw matching lines.

Scan the decoded label once. Consume `{{` as a literal left brace and `}}` as a literal right brace, so `{{}}` produces literal `{}`. Otherwise consume `{}` as a substitution and copy any other character literally. Never rescan inserted text. This brace escape leaves ordinary quote decoding unchanged.

A two-child store **without** `label` does the ordinary explicit-value store once on successful search, including a miss. It creates or appends and performs no substitution. Its value uses the search's incoming environment. The destination of each of these forms belongs to the search's enclosing scope subject to test, branch, operand and attempt boundaries. No other operation processes placeholders.

### Switches and environment (§I4)

A switch declaration uses one quoted literal, then one mandatory named mode. The decoded spelling grammar is

```ebnf
lower    = "a"…"z" ;
short    = "-", lower ;
long     = "--", lower, { lower } ;
switches = short, [ " ", long ] | long, [ " ", short ] ;
```

```perform
program arguments
  "-c --color"
  value as color
  "-d --dance"
  yes or no as dance
choose
  dance
  ---
  hand back a result
    color
  ---
  nothing
```

No implied aliases. Require distinct spellings and fresh mode names. Reserved binary switches `-h`, `-t`, `-a`, `--help`, `--tree`, `--about` cannot be declared. A bare `program arguments` supplies all application words as raw members, including such words passed after the delimiter. The switch form has no header binding. An omitted switch still creates its empty binding. Parse the whole argument vector successfully before publishing any switch names.

An `environment` line is a required external identifier or `identifier=value`. Split at the first equals sign only. The left side is literal structure, the right side uses ordinary value syntax. `MARK="blue"` sets those letters, `MARK=color` reads a name, and `MARK=""` sets empty. Neither an empty left side nor an absent right side is valid. An assignment affects only that child process. Keep the rest of the environment. No implicit reinterpretation of a resolved argument as another line of syntax.

## Files, streams and ordering

### File writes and links (§J1)

A symbolic link is a directory entry referring to another path. **Every operation writing file or table contents preserves the link and writes through to its target.** This includes ordinary and exact writes, append, table header replacement and append, JSON and JSON Lines, in-place replacement, download, SQLite inserts, changes and deletes, and file outputs of archive and image operations. Resolve link chains, including relative targets relative to the containing directory. Do not rename a temporary file onto a link itself. Use the resolved target for replacement and the requested path in user diagnostics. Follow normal directory lookup for ancestors.

**Dangling destinations.** If the final target is missing and its parent folder exists, create a regular file there only for an operation that may create a missing destination. These are `write a file`, file `append`, `write a table` with `columns`, JSON and JSON Lines writes, `download to a file`, archive and image file outputs including `resize an image`, and `save a row` on a missing database. Preserve the link entry and its stored path so that the same link now reaches the created target. A new ordinary unlinked destination may be created where the operation permits.

A writer requiring an existing destination keeps its usual miss or rejection, with or without a link. Table append rejects a missing target because it needs an existing header. `replace text` with `in place` rejects a missing target even with a live snapshot. On a missing database `change a row` returns empty and `delete a row` succeeds. Create nothing and leave any dangling link untouched. On a missing database, directly or through a dangling link, `find a row` returns defined empty without opening `sqlite3`, creating a file or changing the link. Inspection and helper failures still reject. A direct `read a file` through a dangling link still encounters `ENOENT` and takes `--- on missing` when supplied ("Truth, state and failure"), leaving the link untouched.

**Publication.** Stage file contents privately beside the resolved target, including both forms of `write a file` and outputs produced by helpers. For an existing SQLite database stage changes in a transaction on the resolved database and publish by committing that transaction. For a missing database, including through a dangling link, prepare and commit a complete private sibling database. Revalidate and publish it atomically at the resolved path without overwriting a file that appeared meanwhile. Never open the missing destination for creation before publication. Honor the destination's write permission. Recheck the link chain and target before publication, including that an initially missing target is still absent. Reject a loop, a missing target parent, a nonregular target such as a directory, or a detected change of target during preparation. Preserve the link in every case. An initially absent final target is distinct from a target that disappears or changes after the write lookup.

Publish only complete bytes in one atomic replacement or creation at the resolved path, or by transaction commit for an existing database. Never truncate the live destination to prepare a write. On failure before commit discard unused staging files. Leave a previous target byte-for-byte intact and a missing target absent. Apply "Retry isolation and committed writes" when commit is confirmed or uncertain, including under retry.

**Parallel appends.** Serialize file and table appends by resolved destination across `do several at once` workers and separate processes, including different links to one target. For each append open the resolved target's existing parent directory separately and take `flock(LOCK_EX)` on that directory, creating no lock file. The lock must survive the rename. Locking only the old inode leaves the replacement unprotected. After acquiring the lock check that the resolved path is unchanged and its parent is the locked directory, then determine whether the target exists. Hold the lock continuously while reading the previous bytes and any header, staging those bytes and the addition together, revalidating and publishing atomically. Release with `flock(LOCK_UN)` only, never by unlinking a file. The kernel drops the lock on process exit. Each append starts from the latest committed bytes and every successful addition survives exactly once.

**Permissions.** For every staged content writer keep an existing target's ordinary permission bits (`mode & 0777`). A new ordinary file, including one created through a dangling link, gets `0666 & ~umask` using the caller's umask. This is the shared POSIX default of Python, Rust, Go, C and Bash under the shared POSIX convention. A new download follows the same rule. A refreshed download retains the old ordinary `0777` bits only. Atomic replacement may change ownership. Other hard links still name the old file.

A deliberate directory-entry move, copy with no overwrite, or deletion addresses the entry. An existing destination, including a link, is a collision for move or copy. These rules do not authorize replacing a link when writing content. Filesystem effects inside arbitrary external commands are those commands' own.

For every byte output, including streams and "Binary switches and argument boundary", retry `EINTR` and advance by the number of bytes written after each positive short write. Continue with just the remaining suffix until all bytes are written. A `write()` returning zero while bytes remain is a write failure. Stop on that or any other unrecoverable write error. An empty buffer needs no write call and can still produce an empty file. For every file read, including `hash`, `same file contents` and reads used to prepare a write, retry `EINTR` at the same position, retain progress after a short read and distinguish errors from EOF.

### Standard input and byte output (§J2)

Read `standard input` from the program's actual stdin at its current position until EOF. Preserve all bytes, including NUL, without adding LF. Never rewind, copy a cached read, close the caller's stream or create a live file. EOF yields a defined empty value. Retry an interrupted system read (`EINTR`) within the same attempt, keeping all bytes read so far. Other failures use `read a file could not read standard input`. A later read after EOF, including a later serial repeat pass or retry, returns empty. Attempt rollback does not restore the stream. If a different error follows a partial read, reject that attempt and publish none of its bytes. Following the language design's standing rule for sequential streams, bytes already consumed stay consumed. A new attempt starts at the actual current position and can return only the unread suffix, or empty at EOF. To reuse complete input, read it once and save it before the retried work.

reject this form statically in job bodies of `do several at once`, and in work under either watch, `clock` or `listen for HTTP`, even through nested steps. Shared consumers would race or stall event handling. Report `line N: Read standard input before this operation and save it with as.` A prior named read is usable throughout. A program started with no input receives immediate end of file, never an inherited terminal. Stream tests provide explicit byte sequences.

The `exact bytes` form writes exactly the selected buffer and length, including empty data, NUL and any final LF. No line conversion, no JSON re-encoding and no content inferred from the previous step. Both write modes replace existing contents and return no result.

### Path and comparison policy (§J3)

the exact reason templates below distinguish the failing operation and argument without exposing invalid input bytes. All four lexical path operations return exactly one path followed by LF. This makes their outputs composable as ordinary lines. Apply "Bytes and roles" single-line normalization on input. Use POSIX `/` only. Preserve spaces, case, quotes and other legal bytes. Reduce repeated separators to one, discard `.` components and trailing separators, keep one leading slash on absolute paths and use `.` for an empty normalized relative path. Do not open files, expand variables or resolve links. Preserve `..` literally for filename and parent selection. Reject every `..` component in either operand of `relative path` and anywhere in `join path`, including the base, before normalization. This avoids dependence on filesystem link resolution.

ordinary `same file contents` follows links, including final links, and allows identical underlying files. `require separate files` rejects traversal of a symbolic link in **any** component of either supplied path, even a link to a different file or a linked root folder. Inspect relative paths from the actual working directory. Reject identical device and inode, including hard links. Check links before treating a broken link as missing in separate mode. In default mode the target of a dangling second link can be missing. `file exists` instead inspects the final entry itself. These distinct policies support both ordinary comparison and an independent-backup audit.

Only `ENOENT` during the initial second lookup with `second may be missing` makes absence an ordinary false result. `ENOTDIR` is an inspection error. Never mask a first-file failure. Validate paths in order, verify and open the first regular file before accepting a missing second, and recheck the first before returning that finding. An observed disappearance or change after a file has been inspected is an error, even with the missing mode. No guarantee extends beyond observation.

Compare lengths and contents with bounded byte buffers. Handle empty files, embedded zeroes, partial reads, interruptions, differing terminal newlines and large files. Verify the identity, size and modification/change metadata of opened files and their path entries before returning a result, including an early difference. Reject an observed change or premature EOF. Do not read both whole files into memory or infer equality from text, paths or digests.

### Discovery and sorting (§J4)

The default search directory is the current directory. For age, size and permission searches descend recursively without following directory links. A link to a regular file may match by its target under ordinary search. A root that cannot be read rejects. Ordinary walks skip inaccessible descendants. Return one path per line, no folder suffix. use depth-first traversal in unsigned byte order of entry names within each directory, preserve a supplied root prefix and omit an implicit `./`. This fixes a reproducible output order. Skip `.` and `..`.

`strict walk` belongs only to `find files by age`. Require a real readable root directory, reject a link as the final root entry and exclude all encountered links, including broken links. Visit regular files only. Fail on a directory open or enumeration failure, failed entry inspection, an entry that disappears during inspection or a name containing LF or CR. Never return a successful partial walk. Use `find files by age could not read P` for an unreadable directory or invalid root, `find files by age could not inspect P` for a failed entry inspection and `find files by age could not represent a path` for unsafe line names. For ordinary and strict age walks capture the comparison time once per walk. Compare whole epoch seconds (the `tv_sec` fields of the clock and modification time), ignoring nanoseconds on both sides to preserve the existing whole-second precision. Older means modification time strictly less than now minus the span. Newer means strictly greater. Equality satisfies neither.

`spaces` splits on runs of ASCII spaces, ignoring leading and trailing spaces. A literal delimiter splits at exact nonoverlapping occurrences, retaining empty fields. Field indices start at 1. `take a field` emits a blank line when the field is missing. A numeric key may not be empty or missing. A quoted `"spaces"` is a literal delimiter. these splitting rules make aligned fields usable without changing exact delimiters.

`a to z` and `z to a` take no field arguments. Sort numerically only if **every whole line** is a signed 64-bit whole number, otherwise use byte order for the entire list. In `smallest first` and `largest first`, require a whole-number key on every row. Without a field use the whole line, otherwise use the selected field and retain the original row. Preserve equal-key order in both directions, including distinct spellings of equal numbers. Retain duplicates. Emit one LF per row. Empty input succeeds with no rows.

Validate in original one-based row order before producing any output. On the first missing, malformed or overflowing numeric key, reject with exactly `sort lines expected a whole number in field K of input row R` or `sort lines expected a whole number in input row R` for a whole-line key. For example, the first form at field 1 and row 42 writes `sort lines expected a whole number in field 1 of input row 42` plus LF. Do not use the compile-time `line N:` prefix or reveal the row.

## Operation contracts

The numbered headings and "Operation inventory, child order and arity" correspond one to one. These entries supply the semantics and specific reasons for each signature. Shared rules in "Source grammar and layout" through "Files, streams and ordering" apply throughout. A predicate returns `yes` and LF for true and a defined zero-byte result for false. A line or set of lines ends each emitted line with LF unless a different byte rule is explicit. Where several quoted reason suffixes are given after an operation name, prepend that exact name and one space. A nested failure keeps its own reason.

where an operation below applies a conventional boundary rule absent from the inputs, fix that rule here for reproducible results. These include creation by file `append`, empty split fields, line-delimited JSON validation and spacing, UTC defaults for unzoned values, division toward zero, first-match routing, the clock's interval origin and the resource limits given below. They remove dependencies on incidental host settings. A failed allocation is an ordinary operation failure even below a specified maximum.

## 1. choose

Execute the test once and run exactly the selected work under "Choice forms and outcome routing", or propagate an uncovered failure. Return the selected path's final outcome. No independent failure message.

## 2. repeat

Run the body over the group in order using "Repeats and workers". Return the unwritten aggregate. Keep the member distinct from changes to the current result and restore the enclosing member on exit.

## 3. stop

Exit the nearest repeat as described in "Repeats and workers". No value, retry or failure. It does not terminate the program.

## 4. name a value

Store, replace or accumulate under "Names and results". The special naming child of a search follows "Search labels". Storage failure reports `name a value could not keep the lines`.

## 5. compare

Child 1 is the left operand, child 2 the right operand and child 3 the relation of the left to the right. Evaluate the two sides independently, remove one terminal LF per side and apply the specified equality or ordering relation. When both are whole numbers compare numerically, otherwise compare bytes. Return a predicate. A missed comparison succeeds. As a direct ordinary test preserve the previous result.

## 6. hand back a result

Assemble all supplied lines, keep them and write them once under "Operands and sequence boundaries". A failure to write reports `hand back a result could not write the lines`. Subsequent work continues.

## 7. read a file

Read a path's complete bytes through links. A missing or unreadable file or directory in place of a file rejects with `read a file could not read P`. Only the actual not-found outcome can take the silent path in "Truth, state and failure". For a stream follow "Standard input and byte output". Only a successful path read as work establishes a live file.

## 8. write a file

A final `mode "0600"` child may request exact file permissions on the staged file before publication. Accept exactly three octal digits or four with a leading zero, from `000` through `777`; reject other forms at check time with the writer and bad mode in the diagnostic. Without it, retain the existing destination mode, or use `0666 & ~umask` for a new file.

Create or replace the destination with the supplied line values. A path alone writes zero bytes. The three-child exact form follows "Standard input and byte output". Both ordinary and exact modes stage beside the resolved target and publish the complete file under "File writes and links", preserving the old bytes on failure. Through a dangling link create its missing target and keep the link. Return no result. Reasons are `write a file could not write the file P` and `write a file could not write the lines`.

## 9. append

Preserve the previous file bytes, adding the supplied line output at EOF. Create a missing ordinary file, including the target of a dangling link. Read, stage, revalidate and publish under "File writes and links"'s append lock. Apply "Retry isolation and committed writes" to completion and retry. Return no result. Reasons are `append could not read the file P`, `append could not write the file P` and `append could not write the lines`.

## 10. list a directory

Return bare names of all entries at one level in byte order, including dotfiles and links, excluding `.` and `..`. Do not follow entries, mark folders or create a missing directory. Failure reports `list a directory could not read P`.

## 11. find files by name

Search one directory only. Match the entire entry name using `*` for any sequence including empty and other characters literally. Return matching file paths in byte order. Failure reports `find files by name could not read P`. There is no recursive name mode in v1.

## 12. move, copy, or delete

Move removes the source entry after success, copy retains the original, and delete removes its operand. Directory operations include their contents. A destination must be new. An existing target reports `move, copy, or delete could not replace P` using the target. Other failures use `move, copy, or delete could not move P`, `move, copy, or delete could not copy P` or `move, copy, or delete could not delete P` with the source.

A final `replace` line on move or copy explicitly permits replacing an existing regular file or symbolic link entry, without following the destination link. The source must be a regular file. Move publishes with one rename on the same filesystem; a cross-device move fails. Copy stages a private file in the destination folder, preserves the source mode, syncs its bytes and mode, then publishes with one rename. If staging fails, the old destination remains. Neither form replaces a directory. `delete` cannot use `replace`. Without `replace`, the new-destination rule above is unchanged.

The checker carries a lexical path-watch flag through its work, and a watched-member kind through the batch, saved values and repeat. A watched member as source resolves relative to its recorded folder. Within path-watch work only, successful move and copy return the actual destination as a quiet path line, eligible for `as`. Other uses and every delete return no result. The four-child move or copy additionally requires a watched member as source within the corresponding batch repeat. `the folder` is a fixed marker, never a stored name. The final path is an existing destination folder.

For that form split the extension at the last dot only if some preceding character is not a dot. Retain letters, digits, underscore, dot, hyphen and space in the stem. Drop other characters, collapse space runs, trim spaces and dots at the ends, and use `video` if empty. Append the original extension including its dot in lowercase. Do not invent an extension, create the folder, hide files, skip download suffixes, discard zero-byte files or append command options. Apply the ordinary collision rule.

## 13. search text

For each input line containing any supplied literal substring, keep that line once with LF, in input order. No matches is a defined empty result. Search never opens an implied file. Use "Search labels" for the optional naming child. Output failure reports `search text could not write the lines`.

## 14. replace text

Apply "Text and edit rules" through "Required read-test diagnostic and repair". A pure replacement returns transformed bytes. Only the explicit live-file form writes, following "File writes and links" even when the saved path is a link. Reject a missing target without creating it. Reasons are `replace text could not write the file P` and `replace text could not write the lines`.

## 15. split and join lines

Without dashes join at least two supplied values by the ordinary line-writing rule and retain the block without explicitly printing it. With dashes combine the preceding values separated by LF without an added terminal LF, then split on the single nonempty delimiter and emit one line per piece, including empty pieces. The delimiter itself is omitted.

## 16. read JSON

Parse one complete JSON value, allowing surrounding JSON whitespace, from the selected bytes or file. Retain the JSON spelling without surrounding whitespace plus LF and also the typed raw value. Pretty-printed input is one value. In `lines` mode parse one complete JSON value per physical line. Reject blank or malformed records. Empty input in this mode is an empty list. Retain one JSON record per line and its original typed member. File I/O failure reports `read JSON could not read P`; malformed file content reports `read JSON invalid JSON in P`, with ` at line N` for a malformed line record. Invalid selected bytes report `read JSON could not read the input`.

## 17. write JSON

A final `mode "0600"` child may request exact file permissions on the staged file before publication. Accept exactly three octal digits or four with a leading zero, from `000` through `777`; reject other forms at check time with the writer and bad mode in the diagnostic. Without it, retain the existing destination mode, or use `0666 & ~umask` for a new file.

Replace the destination with one JSON value and LF, or in `lines` mode one value per line. Use a retained JSON value's raw representation, preserving string quotes and escapes. Otherwise parse input bytes as `read JSON` does. In line mode use retained record members or parse records. Encode each record on one line by removing insignificant whitespace outside strings. Never turn a string into an object because its contents resemble JSON. Return the exact file bytes. Reject invalid input with `write JSON could not use the input` and output failure with `write JSON could not write P`. Stage both forms under "File writes and links". Keep staging files private and remove them on failure.

## 18. get one field

Read an exact key of the selected JSON object. Use typed raw JSON when available, otherwise parse one value. A JSON string is a string even when its displayed bytes resemble an object. An optional `type KIND` child after the key requires the field's JSON kind to be string, number, boolean, array, object, or null. A mismatch reports `get one field key K expected KIND, got ACTUAL`. Return the field with no added LF, decoding a string to its contents and retaining the raw JSON for further use. An array supplies typed repeat members. A missing key or non-object reports `get one field could not find K`.

## 19. current time

Read whole seconds since 1970-01-01 00:00:00 UTC. Return decimal seconds and LF with the specified zone for subsequent formatting, or UTC when omitted. Reasons are `current time could not read the zone V` and `current time could not read the clock`.

## 20. wait

Pause for a finite positive decimal number of seconds, including a fraction, with whole seconds fitting signed 64-bit range. No result. A bad dynamic duration or failed pause reports `wait could not pause for V`.

## 21. how long something took

Time one child, discard the child's ordinary output as the result of the timing step and return the elapsed whole seconds with LF, dropping the fraction. Child rejection propagates. A completed command's bad status remains subject to "Results, messages and exit status".

## 22. HTTP request

Use `curl` with method, address, positive timeout in seconds, zero or more header name/value pairs and at most one final nested `read JSON` body. Evaluate the body against the incoming snapshot. Return the response status line followed by response bytes, including for an HTTP error status. Close the request. Reasons are `HTTP request could not find curl`, `HTTP request could not reach A` (including timeout) and `HTTP request could not write the response`.

## 23. run a command

Resolve the executable and each argument independently. Preserve a value containing spaces as one argument. There is no implicit shell or watched-command substitution. Apply the optional environment. Keep stdout as bytes and record the exit status separately. Start failure clears output and status. A rejection stops serial repeat work. A completed nonzero command follows "Results, messages and exit status". For executable C and status N the reasons are `run a command could not start C`, `run a command was stopped by a signal C` and, when a block or retry reports a bad exit, `run a command finished with status N C`. Never append the remaining arguments to these messages.

## 24. environment

This is a final structural child of `run a command` or `start a command and leave it running` only. A root `environment` fails signature checking with a `line N:` source diagnostic on stderr under "Command line and diagnostics". Apply "Switches and environment". On failure do not start the command. Reasons are `environment variable V is not set`, `environment variable name is empty` and `environment variable is not set` when the required name or detailed reason cannot be retained. A missing left side written directly is a compile error.

## 25. working directory

Change the program's working directory for subsequent relative paths. Return the directory entered as a line. Absolute paths remain absolute. Failure reports `working directory could not change to P`.

## 26. count

Return a decimal count with LF using "Count expressions". Count only the selected lines. There is no hidden command output or special conversion of search results inside a comparison.

## 27. new user id

Take given name, family name and the stored list of taken usernames, one per line. An empty list is valid. Use lowercase folded components separated by a dot. Remove straight and curly apostrophes. Retain ASCII letters, digits, dot and hyphen. Fold accented Latin letters to their base. For reproducibility use canonical decomposition of accented Latin letters with ASCII bases, dropping their accent marks. Use fixed mappings `Æ→ae`, `Œ→oe`, `ß→ss`, `Þ→th`, `Ð→d`, `Đ→d`, `Ł→l`, `Ŋ→ng`, `Ĳ→ij` and `Ø→o`, including case variants. Do not use locale transliteration. Reject empty components, unsupported characters such as spaces or underscore, and a candidate longer than 255 ASCII bytes. This limit keeps the identifier within one conventional filename component. Try the plain name first, then suffixes 2 through 420 inclusive. Return the first untaken candidate and LF. Reject failure or exhaustion with `new user id could not make a username`. Never echo the list.

## 28. fail with a short message

Accept one or more values, including several lines from a single value. Raise failure with those lines as its message. It has no successful result. Routes include normal stderr, a stopped block, a failed attempt, a choice test, a worker or a listener reply. Failure to write reports `fail with a short message could not write the lines`.

## 29. retry a step

Apply "Retry isolation and committed writes". Put optional `quiet failure` after the optional count and before the single step. Return only the successful result or the exhaustion outcome. No extra reason or retry counter is printed.

## 30. do several at once

Use one cap and one unbound `repeat` as job description. Apply "Repeats and workers". Return the completion-order aggregate. Failure to wait reports `do several at once could not wait for a member`.

## 31. do several in order and stop at the first failure

Run "In-order blocks"'s sequence. Return the boundary result, report the original reason on failure and expose `block failed`. Do not count an `as` suffix as a step.

## 32. watch a path

Poll at the supplied positive interval in seconds. Take the first look as the starting snapshot. At one folder level report new or newly written regular files when size is stable on three successive looks. A disappearance does not contribute a name. Include zero-byte files. Deliver each ready batch in byte order as bare name lines carrying their folder. For a watched file observe that file. Initialize event `last` to the batch. Run the work for each batch. A path that cannot be watched reports `watch a path could not watch P`. A move failure that escapes the work ends the watch.

## 33. match a pattern

Child 1 selects the mode, child 2 supplies the pattern and child 3 supplies the text to match. Apply "Time, size, formats and patterns" to the supplied text. `search` selects the first match anywhere and `whole` requires the entire text. Optional final `each line` tests each input line independently and returns the complete matching lines in their original order, one LF each. Without it, match the whole supplied value. In line mode captures are empty. Keep matched text with LF and captures in opening-parenthesis order in the default mode. A miss is an empty match result. Reasons are `match a pattern could not use the pattern V` and `match a pattern could not write the match`.

## 34. read a table

Read single-line comma-separated records. LF and CRLF end records. Bare CR is data. Skip blank records and keep an unterminated final record. `""` followed by LF is one record with one empty field. A CR just before a final closing quote is field data. The first record supplies the headers. Return the subsequent rows with LF, preserving cell spelling and carrying the original header with each row. Zero rows is legal. In column form child 1 is `column`, child 2 the column name and child 3 the row. Look up the name in that row's own header. A comma inside quotes belongs to a field. Decode doubled inner quotes once, including in headers and while skipping quoted cells. Return the decoded cell, or empty for a short row, empty cell or missing column. Never borrow another table's header. An unreadable table reports `read a table could not read P`.

## 35. write a table

A final `mode "0600"` child may request exact file permissions on the staged file before publication. Accept exactly three octal digits or four with a leading zero, from `000` through `777`; reject other forms at check time with the writer and bad mode in the diagnostic. Without it, retain the existing destination mode, or use `0666 & ~umask` for a new file.

`columns` replaces a file with one header row. The path-first form appends one row to an existing header, one cell per column. This form rejects a missing target without creating it. Remove one terminal LF from a supplied field, reject embedded LF, double inner quotes and enclose comma- or quote-containing fields in quotes. Quote a final field ending in CR. A written empty string supplies an empty cell. Write every empty cell as `""` in both forms. End each new record with LF. In both forms write a one-column record with an empty field as `""` followed by LF (`22 22 0A`), never a bare LF. Stage either form under "File writes and links", including when `columns` creates a missing link target. For append hold "File writes and links"'s lock from reading the header and prior bytes through publication. Before adding the new row, complete an unterminated record with CRLF if it ends in bare CR, otherwise with LF. The original CR stays data under `read a table`. Return all file bytes after success, subject to "Retry isolation and committed writes". Preserve the table kind and its own header even on the zero-row fallback. A resolved path spelling cannot switch forms. Reasons are `write a table could not read P` and `write a table could not write P`.

## 36. read a config file

Read a top-level YAML mapping with one plain scalar setting per line. Ignore comments outside quotes, remove enclosing value quotes and preserve numeric text. Reject dotted keys, nested values, collections and empty values. Return the selected text and LF. Prefix each of these reasons with `read a config file` and one space — `could not read P`, `could not read a mapping in P`, `could not find K`, `has an empty value for K`, `could not use the value of K` or `could not write the value`.

## 37. format a time

The selected source is signed whole epoch seconds, ignoring one final LF. Eligible sources are `current time`, `read a written time`, `change a time`, `math`, `read a file`, a hand-back with exactly one quoted literal, or a direct whole-number literal in `from`. Preserve eligibility through unchanged bindings and passes. A count, elapsed duration or formatted text does not qualify even if digits. Apply the retained zone or UTC. Return the formatted text and LF. Reasons are `format a time could not format the time` and `format a time could not write the lines`.

## 38. listen for HTTP

Bind `127.0.0.1` at the supplied port (1–65535). Accept one client at a time. Each route gives a method, an exact path beginning with `/` and one reply step. Use the first exact match. A complete request, including headers and body, has five seconds total. Sending the reply has another five seconds total. Neither interval restarts on progress. Drop stalled, incomplete or disconnected clients and continue.

A request supplies its body as initial `last`. Hand-back lines form a 200 response. No match gives 404. An escaping failure gives 500 with its message as body instead of stderr. A bad exit of a command serving directly as reply, including through a choice, gives 500 with empty body and no status diagnostic. Contained errors keep their ordinary stderr rules and do not force 500. Failure to bind reports `listen for HTTP could not listen on N`.

## 39. download to a file

Take address, destination, then positive stall limit in seconds. Use `curl`. Measure time without new bytes, allowing continued progress. Stage and publish as in "File writes and links", including creation of a missing target through a dangling destination link without changing that link. On failure preserve any existing file and leave no partial or temporary download. Return no result. Reasons are `download to a file could not find curl` and `download to a file could not reach A`. A download that cannot start reports and returns with a continued failure when no direct catcher takes it. Later work may run, and a later hand-back cannot clear the failure. A local staging or publication failure rejects under "Results, messages and exit status" with `download to a file could not write P` using the requested destination path. The continuation for a failed start does not apply.

## 40. start a command and leave it running

Use the command and optional environment syntax of `run a command`. Start one background command and return no result. Preserve an earlier status on successful start. On failure clear status and do not create a running command. Reject a second live command. Permit a new start after termination or stop. Reasons are `start a command and leave it running could not start C` and `start a command and leave it running already has one running`, plus environment failures.

## 41. stop a running command

Take no children. Require a start somewhere in the listing. At runtime ask the one started command to stop without waiting and clear ownership. An already terminated command succeeds. A start that never ran leaves nothing to stop. Failure reports `stop a running command could not stop the running command`. No phrase is accepted as an input.

## 42. save a row

Use a SQLite database file, table name and one or more column/value pairs. Create a missing table with a unique generated `id`. Do not supply the id as a pair. Insert one row and obtain its new id within the same SQLite transaction. Enforce existing uniqueness constraints. For an existing database commit the transaction on the resolved database. For a missing one, including through a dangling link, commit in a private sibling and publish it atomically after revalidation ("File writes and links"). Return the id with LF after the "Retry isolation and committed writes" commit point.

An insert, commit or database publication failure reports `save a row could not save the row`. A required SQLite helper failure before confirmed commit ("Runtime values and completion") reports `save a row could not run sqlite3`. If commit is uncertain, retain the applicable reason and reject without retry under "Retry isolation and committed writes". Use `save a row could not write the id` only for failure to prepare the id output before commit with a known rollback or discard of the unpublished database. After confirmed commit (§G4 and §K3), a failed helper wait, pipe teardown, close or failure to write or display the id leaves the step successful. Keep the complete known id or the "Retry isolation and committed writes" empty value, issue no such diagnostic, add no pending failure and never insert again to recover output.

## 43. find a row

Use the database, table, column and equality value to select a single row. Return its values one per line with `id` first, then the remaining columns in table order. No row or a missing table gives defined empty. If the database is missing, directly or through a dangling link, return defined empty without opening `sqlite3`, creating a file or changing the link. Inspection and helper failures still reject. Reasons are `find a row could not run sqlite3`, `find a row could not write the row` and `find a row found more than one row`.

## 44. change a row

The first four inputs select as above. The remaining pairs supply changes. Update one match and return its id and LF. A miss, including a missing database, returns empty without creating a file. Multiple matches change nothing. Reasons are `change a row could not run sqlite3` and `change a row found more than one row`. If commit is uncertain, reject without retry under "Retry isolation and committed writes" with `change a row could not run sqlite3`. Use `change a row could not write the id` only for failure to prepare the id output before commit with a known rollback. After confirmed commit, failure to write or display the id or result leaves the step successful. Keep the complete known id with LF or the "Retry isolation and committed writes" empty value, issue no diagnostic, add no pending failure and never repeat the update to recover output.

## 45. delete a row

Remove one matching row, succeed on a miss and remove none on multiple matches. A missing database is a miss and stays absent. Return no result. Reasons are `delete a row could not run sqlite3` and `delete a row found more than one row`.

## 46. random number

Draw uniformly using system secure randomness from zero inclusive to the positive limit exclusive. Return decimal digits and LF. Failure reports `random number could not draw V` with the limit.

## 47. math

Child 1 is the left whole-number operand, child 2 the right whole-number operand and child 3 the arithmetic operator. Apply the operator to the left and right operands in that order. Divide toward zero. Modulo is the remainder with that quotient. Use mathematical intermediate values and reject a final result outside signed 64-bit range. Return canonical decimal and LF. Reasons are `math could not use V`, `math could not divide by zero` for zero divisors including modulo, and `math could not use the result`.

## 48. hash

Return the SHA-256 digest of every file byte as 64 lowercase hexadecimal digits and LF. Retry interrupted reads (`EINTR`) under "File writes and links" without skipping or hashing any bytes twice. Failure reports `hash could not read P`.

## 49. compare a secret

Read each stored value as one line. Ignore one terminal LF. Empty never matches, including two empty values. Compare the complete SHA-256 digests of the nonempty values. Return a predicate. A missing definition is a compile error under "Every-path checking". For unusable dynamic input append one space and the failing identifier from the slot table (§K2) to `compare a secret could not use the stored name`. Use the first failing input in child order. Display only the identifier. Output failure reports `compare a secret could not write the result`. Do not disclose either value.

## 50. random token

Draw the requested positive number of characters independently from a nonempty alphabet using system secure randomness. Return the text and LF. Use a maximum of 1,048,576 characters per draw to bound a single allocation. Reject larger counts. Choose uniformly among alphabet positions, preserving repeated characters as separate positions. Failure reports `random token could not draw N` with the count. Never log the result.

## 51. send mail

Use server, sender, recipient, subject, stored password name, plain separator and at least one message line. No result. Reject CR or LF in sender, recipient or subject before sending. Require a nonempty single-line password without NUL, preserving spaces and dropping one terminal LF. Use `curl` with a private temporary configuration, never a password argument. Remove the configuration on every return. Require encryption and certificate verification before sending credentials. Reasons are `send mail could not read a password`, `send mail could not find curl`, `send mail could not encrypt the connection` and `send mail could not send the message`.

## 52. read the text of a web page

Take an address and positive timeout in seconds. Return the entire `lynx -dump` page text. A "Runtime values and completion" helper failure rejects with the read reason, even after some text arrives. Reasons are `read the text of a web page could not read A` and `read the text of a web page could not write the text`.

## 53. zip and unzip

Use mode, folder and archive in that order for either mode. Use `tar`. Packing creates or replaces a gzip-compressed tar archive. Extraction creates a missing folder and replaces same-named files under "File writes and links". No result. Reasons are `zip and unzip could not pack the folder` (also for uncopyable or NUL-bearing input) and `zip and unzip could not unpack the archive`.

## 54. read the text of a PDF

Use Poppler `pdftotext` on the document or on the inclusive first and last pages, positive and ordered. Preserve page breaks including on blank pages and complete a missing final LF. Prefix the reasons `could not read P`, `could not read the pages of P` and `could not write the text` with `read the text of a PDF` and a space. A "Runtime values and completion" helper failure rejects with the read reason for the selected form, including when only part of a page arrived.

## 55. resize an image

Use ImageMagick `magick` with original, distinct destination, positive width and positive height. Fit inside the box without cropping, enlarging or changing aspect ratio. Keep the original. Return the new path and LF. Reasons are `resize an image could not read P` and `resize an image could not use the same file P`. Check identity after resolving links. A local staging or publication failure under "File writes and links" rejects with `resize an image could not write P` using the requested destination path.

## 56. raise privileges

Run the command with its ordered arguments using the system privilege prompt and wait. Never accept a password line or return a password. Record command status. No ordinary result. Cancellation or start failure reports `raise privileges could not start C`. Preparation failure reports `raise privileges could not write the lines`.

## 57. program arguments

Take only the application arguments defined in "Command line and diagnostics", excluding the executable name. With no children return them as ordered members, one displayed line per word, without opening any path. Retain empty argument boundaries. With declarations apply "Switches and environment", consume switches in any order and publish only their named values. A value switch consumes the next word unless absent or another declared switch. A yes-or-no switch alone or followed by `yes` gives `yes`. Followed by `no` or absent it gives empty. A following declared switch starts its own pair. Either alias counts as the same switch.

For word W, report `program arguments does not list W` for an unknown switch or stray word, `program arguments repeats W` for a duplicate, `program arguments is missing a word after W` for a missing value, or `program arguments does not take W` for an invalid yes-or-no argument. These are ordinary rejections.

## 58. find files by age

Apply "Discovery and sorting" to modification times using "Time, size, formats and patterns" spans. Return the matching path lines. `strict walk` is the optional final child only here. Use the exact directory, inspection and representation reasons in "Discovery and sorting".

## 59. find files by size

Use "Discovery and sorting" and strict greater-than or less-than byte-size comparison with "Time, size, formats and patterns" units. Return path lines. Failure reports `find files by size could not read P`.

## 60. find files by permission

Return path lines for which the named owner or others read, write or execute permission bit is set. Additional bits do not affect the match. `run` denotes execute. Failure reports `find files by permission could not read P`.

## 61. sort lines

Return sorted original lines under "Discovery and sorting". No implicit field selection. Validate explicit numeric keys and reject the entire step on the first bad key using the row-specific runtime reason.

## 62. drop repeated lines

Keep the first copy of each byte-distinct line, in first occurrence order, and append LF to each. An empty list remains empty.

## 63. take a field

Use the delimiter and one-based field number in "Discovery and sorting". Return one line per input row, with a blank line for a missing field. An empty input returns no rows.

## 64. keep lines

Return at most the requested number of first or last lines in original order. Zero gives no rows. The direction is never a data reference. A bad dynamic quantity rejects with `keep lines could not use the count`. With `where field`, keep whole rows whose one-based field equals the supplied value byte for byte; a missing field does not match. With `require fields`, pass through the original rows only when input is nonempty and every row is nonblank and has exactly the specified number of fields. Check all rows before producing output. Reject the first bad row with `keep lines expected N fields in input row R`; empty input rejects with `keep lines expected input row 1`. Both forms use the delimiter rules in Discovery and sorting. A bad dynamic delimiter or field count rejects with `keep lines could not use delimiter` or `keep lines could not use positive number`.

## 65. read a written time

Parse "Time, size, formats and patterns"'s written time and return UTC epoch seconds and LF. Reject an impossible calendar date at runtime with `read a written time could not read V`.

## 66. change a time

Add or subtract the positive span in seconds from the first whole-number operand, including a captured step result. Keep its zone when present, otherwise UTC. Return canonical seconds and LF. Reasons are `change a time could not use V` and `change a time could not fit the result`.

## 67. count each group

Group by the exact bytes of each whole line. Return one line per group, in first occurrence order, containing its decimal frequency, one space and the original line. No implicit sorting.

## 68. watch a page

Wait the given positive seconds between looks at the address. Allow each look its own 30 seconds. The first page is the starting snapshot. On change run the work with the entire new page as `last`. Failure, including timeout or a "Runtime values and completion" helper failure on any look, rejects with `watch a page could not read A`. A partial page can neither establish the starting snapshot nor trigger work.

## 69. clock

Follow the structural schedule in "Time, size, formats and patterns", using the supplied zone or UTC. A daily or weekday time is local in that zone. In a spring gap shift by the gap length once, so 02:30 moves to 03:30 for a one-hour gap. In an autumn overlap fire only on the first occurrence. Fixed intervals fire on successive multiples of their period in epoch seconds. Skip ticks during work without catch-up. Start a tick with absent `last`. Zone failure reports `clock could not read the zone V`.

For all event operations (`watch a path`, `listen for HTTP`, `watch a page` and `clock`) create a fresh local scope per batch, request, change or tick with enclosing names visible. Do not retain an earlier event's result, member, local names, pending records or file state. Hand-backs do not terminate the service. These steps have no normal return and no header binding. A service setup failure rejects. An uncontained work rejection ends a watch or clock. A listener handles reply failure per `listen for HTTP`.

## 70. file exists

Take one explicit path. Inspect the final directory entry itself without opening file contents. Follow intermediate links only. Return the true predicate for a regular file, even empty or unreadable if its metadata can be inspected. Return false for `ENOENT`, a directory, any final link (even one to a real file) or any other nonregular entry. A bad path reports `file exists could not use the path`. Any other inspection failure, including `ENOTDIR` or access denial, reports `file exists could not inspect P`. No trailing slash may force a final link to be followed. A true result does not promise a subsequent read.

## 71. same file contents

Take two explicit paths. The two optional markers may occur independently or once each in the order `second may be missing`, then `require separate files`. A duplicate, reversed order or extra line is a compile error. Under "Path and comparison policy" return the true predicate for identical bytes in regular files, including two empty files. Return false for a length or byte difference, or an allowed absent second. No ordinary false result emits stderr.

Use the first applicable failure in inspection order. These templates, including the wording for a change, are fixed so callers can distinguish absence from inability to compare.

| Condition | Exact reason before LF |
|---|---|
| Invalid first or second path data | `same file contents could not use the first path` or `same file contents could not use the second path` |
| Prohibited link in either path | `same file contents cannot follow a symbolic link in P` using the full offending operand |
| Required path missing | `same file contents could not find P` |
| Inspection failed, including a non-folder ancestor | `same file contents could not inspect P` |
| Existing entry resolves to a nonregular file | `same file contents requires a regular file P` |
| Regular file cannot be opened for reading or a read fails | `same file contents could not read P` |
| Same device and inode in separate mode | `same file contents requires separate files` |
| Observed change or disappearance after inspection | `same file contents detected a change in P` |

Check both path shapes first. Inspect each path's components, kind and readability in first-then-second order. After both opens check separation, compare, then recheck stability in the same order. A detected change takes precedence over a difference. No on-missing branch is defined for this operation.

## 72. join path

Use the explicit base and at least one later relative component, which may itself contain slashes. Join at a single slash, normalize as in "Path and comparison policy" and return one path line. `"backups/"` and `"photos/image.jpg"` produce `backups/photos/image.jpg` and LF. Validate in order. Empty or invalid input reports `join path could not use the path`, an absolute later input reports `join path requires a relative component` and any parent component reports `join path cannot use a parent component`. A base may be absolute.

## 73. file name

Select the last normalized path component and append LF. `"downloads/photos/cat.png/"` gives `cat.png` and LF. Invalid data reports `file name could not use the path`. A normalized root or current directory without a component reports `file name requires a final component`.

## 74. parent folder

Return all but the final normalized component and LF. A bare relative name or normalized current directory gives `.` and LF. Root and an absolute single-component path give `/` and LF. Invalid data reports `parent folder could not use the path`.

## 75. relative path

Select the input path, then take the sole ordinary child as base. Normalize both per "Path and comparison policy". Require matching absolute or relative class and an exact component-prefix base. Remove the base and return the remaining components joined by slashes and LF. A normalized `.` base is the empty relative prefix. A root base is the empty absolute prefix. Equality returns `.` and LF to represent the same location without an empty path. `downloads-old` is outside `downloads`.

In order, reject invalid input with `relative path could not use the path`, invalid base with `relative path could not use the base`, traversal in either with `relative path cannot use a parent component`, different path classes with `relative path requires matching path types` and unrelated paths with `relative path is outside the base`.

## Name slots (§K2)

Each slot pairs a stored value with its source name. When `compare a secret` reports an unusable input, it identifies the slot by that name and never displays the value.

## Runtime values and completion (§K3)

For `read the text of a web page`, `read the text of a PDF` and `watch a page`, a failed helper cannot supply a result, even if it produced partial output. For SQLite writes, use the commit rules in §G4. A returned row ID alone does not confirm a commit.

## L. Command line and diagnostics (§L)

| Invocation | Contract |
|---|---|
| `perform check FILE.perform` | Read, check and validate composition support in memory. Do no program work. Write and delete no files, including binaries, stale outputs, caches, intermediate files and temporary files. Success is silent, status 0. |
| `perform run FILE.perform [SWITCH ...] [-- ARG ...]` | Compile the same program afresh in a private temporary directory, execute it and return its status. |
| `perform build FILE.perform` | Produce the standalone executable in the caller's working directory using the listing basename without its last `.perform`. |
| `perform help` | Print the complete tested reference in the agent reference, including the read-test repair. |
| `perform help "OPERATION"` | Print the exact signatures, child order, roles, defaults, `from`, `as`, result, effects, failure reasons, dependencies and tested example for that operation. |
| `perform steps` | List the 75 canonical names once each by purpose with a short description. No IDs or alternative source spellings. |

`perform run` preserves the caller's working directory, environment, stdin, stdout and stderr for the program. Compiler progress must not contaminate program output. Create a unique owner-only directory outside the source and output locations and keep all binary and intermediate products there. Clean it on success, compile or launch failure and catchable interruption. Forward termination signals to the child and reap it before cleanup. A signaled child maps to 128 plus the signal number. Never inspect, delete or reuse the caller's same-stem binary in `run` or `check`. Neither command executes an old binary on failure.

Only `build` retains named-output replacement and cleanup. Remove a stale generated ELF at the intended output on a failed build. Never delete unrelated nonbinary files, follow an output symlink for cleanup or run the output during build. Keep existing direct compiler entry points for tooling, using the same compiler. Compile failure exits 1 without a new binary. Every source error begins `line N:` and identifies the offending role, cause and smallest correction. Write the entire diagnostic, including continuation lines and repairs, once to **stderr only** in `perform check`, `perform run`, `perform build` and `compile.py`. This includes reader, checker and composition errors on a source line. Under the language design's standing five-language rule, Python, Rust, Go, C and Bash all send syntax and compile errors to stderr. A lone `environment` is an ordinary signature error under `environment`. There is no special lowering diagnostic. Send command diagnostics unrelated to source lines to stderr. Runtime reasons follow "Execution, containment and publication". unknown commands, missing or extra command operands and unknown help topics give usage on stderr and exit 2, distinguishing invocations from program errors.

### L1. Binary switches and argument boundary

A built executable scans exact standalone switches **only before the first literal `--`**. Remove that delimiter, never scan the remainder and preserve all remaining words, including empty words, another `--`, short switches and long switches. The launcher passes the delimiter through to the executable when forwarding application words. Thus `perform run job.perform -- -a --tree` sends two program arguments and does no introspection. With no delimiter, normal binary scanning applies. Between the listing and the optional delimiter the launcher accepts only the listed introspection switches and forwards them to the same scan. Arbitrary application arguments to the launcher require `--`. A standalone executable accepts ordinary words before the delimiter.

| Switch | Binary behavior |
|---|---|
| `-h`, `--help` | Print three help lines explaining help, source display and about. |
| `-t`, `--tree` | Write the exact embedded listing bytes, including comments and original line endings. |
| `-a`, `--about` | Print `ABOUT` with its three short paragraphs and final cross. |

Any such request skips all program work. For `-h`, `-t`, `-a` and their long forms write the complete selected bytes to stdout under "File writes and links". Retry `EINTR`, finish positive short writes and treat zero progress with bytes remaining as failure. Exit 0 only after full output and 1 on a write failure, including a broken pipe. Apply the same output rule to launcher help and about. More than one introspection request selects help. Case variants and combined letters such as `-ht` are ordinary words. After `--` the raw argument form retains reserved spellings. A declared switch parser still applies "Switches and environment", so a reserved spelling is not automatically a declared switch.

At the launcher without a file, `perform -h` and `perform --help` print command usage and the reference. `perform -a` and `perform --about` print the same `ABOUT`. A source display needs a listing and uses the binary or `perform run FILE.perform -t`. `ABOUT` identifies the language and native compiler, explains agent-authored human-readable source and `-t`, and supplies the compiler location. Retain the approved address text until a public address is authorized. Preserve the exact last line, UTF-8 `✝` (U+271D) followed by one LF. No trailing spaces or further output.

### L2. Help coverage

Group discovery under decisions and flow, files and paths, text and lines, data and tables, numbers and time, commands, and network and services. Grouping carries no language restrictions. Help lookup additionally maps `basename` to `file name`, `dirname` to `parent folder` and `numeric sort` to `sort lines`. These are lookup terms only. Help for `choose`, `read a file`, `replace text` and `write a file` reproduces "Required read-test diagnostic and repair"'s explanation and full repair, including the reread alternative. Explain missing versus unreadable files. Link the same reference prominently from the README. `--json` and `--effects` are deferred, not recognized v1 options.
