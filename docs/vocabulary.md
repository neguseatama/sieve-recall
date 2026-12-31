# Vocabulary

Every answer rides a closed vocabulary: the words below are the only ones
the engine and the CLI produce. New words arrive only with a new version.

## Entities

An entity names one subject of the work: `^[a-z0-9][a-z0-9-]{0,62}$` (one
lowercase letter or digit first, then lowercase letters, digits or
hyphens, at most 63 characters).

## Decisions

A decision records one design choice with a short summary and a reason.

| Word | Meaning |
| --- | --- |
| `goal` | what the work aims at |
| `context` | the situation the choice stands in |
| `implementation` | how the work is built |
| `caveat` | what to watch out for |
| `learning` | what the work taught |

| Review state | Meaning |
| --- | --- |
| `proposed` | written by an AI client, not yet reviewed by a person |
| `confirmed` | reviewed by a person |

One decision can supersede one earlier decision of the same entity; the
superseded decision keeps a pointer to its successor.

## Checkpoints

A checkpoint records the state of one session and its next action.

| Word | Meaning |
| --- | --- |
| `open` | the checkpoint to continue from |
| `closed` | an older checkpoint of the same session label, or one a person closed |

## Drift

A decision or a checkpoint can point at one note inside a vault root by
its relative path. Recall and resume compare the recorded SHA-256 digest
of the note bytes with the bytes as they are now:

| Word | Meaning |
| --- | --- |
| `fresh` | the note bytes still match the recorded digest |
| `modified` | the note bytes changed |
| `missing` | the note file is gone |
| `unlinked` | the record carries no note link |
| `unverified` | the record carries a link but no comparable root rides the call (no root at all, or another root than the one recorded) |

## Actors

| Word | Meaning |
| --- | --- |
| `ai` | an AI client writes (the library default; the CLI takes `--as ai`) |
| `human` | a person writes (the CLI default) |

Confirm and forget (and the checkpoint status changes) are human-only
operations.

## Markdown headings

The paste-ready resume markdown and the exported files carry their
headings from the closed `RESUME_MD_HEADINGS` vocabulary:

| `ja` | `en` | Meaning |
| --- | --- | --- |
| 到達点 | Checkpoint | the open checkpoint to continue from |
| 確認済みの判断 | Confirmed decisions | the confirmed decisions in category order |
| 提案中 | Proposed decisions | the decisions a person has not confirmed yet |
| 変更検知 | Change detection | the drifted items (`modified`, `missing`, `unverified`) |
| 置き換え済み | Superseded | the records a newer decision replaced |

In the markdown answers every body field is collapsed to one line, so
stored text never passes for a heading or a bullet.

## Diagram

`diagram` answers one entity's records as Mermaid text. The kind picks
the shape:

| Kind | Meaning |
| --- | --- |
| `flow` | `flowchart TD`: one node per decision (a rectangle when confirmed, a rounded box when `proposed`), one stadium per checkpoint, the replacement lines as solid arrows old to new, and the checkpoint links as dotted arrows |
| `timeline` | the same labels under their `created_at` dates, the date ascending, inside a date the creation time with the decisions before the checkpoints |

The labels carry `#ID category summary` for a decision and
`checkpoint #ID session` for a checkpoint. The label tail rides the
first line of the stored text; the characters Mermaid reads as
structure (`"`, `[`, `]`, `(`, `)`, `{`, `}`, `<`, `>`, `|`, `:`) and
the control characters ride as spaces, the whitespace runs collapse to
one space, and a tail past `DIAGRAM_LABEL_CHARS` answers its first 24
characters plus one ellipsis. An empty tail carries no summary.

## Error words

Every refusal raises `RecallError` with one word from this list; the CLI
prints it as `error <word>` with exit code 2.

| Word | Meaning |
| --- | --- |
| `invalid_category` | the category is not in the list above |
| `invalid_review` | the review state is not `proposed` or `confirmed` |
| `invalid_status` | the checkpoint status is not `open` or `closed` |
| `invalid_entity` | the entity does not match the form above |
| `invalid_actor` | the actor is not `ai` or `human` |
| `empty_text` | a text field holds nothing after the write pipeline |
| `too_long` | a text or label field passes its limit |
| `path_not_allowed` | a note path is not a plain relative path inside the root (absolute form, `..`, empty element, backslash, NUL, a symbolic link element, or a missing root); or the export folder names the database file, the folder the database sits in, a file, or a symbolic link; or the backup target names the database file or a path in the folder the database sits in |
| `target_not_found` | a named target does not exist (a note file, a supersede target, a linked decision) |
| `receipt_not_found` | the receipt folder `out_dir/<run_id>` does not exist |
| `invalid_digest` | a receipt digest is neither empty nor 64 hexadecimal digits |
| `supersede_conflict` | the supersede target belongs to another entity or already has a successor |
| `human_only` | an AI actor called a human-only operation |
| `db_inside_root` | the database path sits inside the vault root |
| `db_unusable` | the database path cannot be opened as a SQLite database |
| `db_version_unsupported` | the database was written by a newer version |
| `not_found` | a record id does not exist |
| `out_exists` | the export folder already holds content, or the backup target names an existing file or folder |
| `invalid_dump` | a dump file is not readable JSON, does not carry the dump format word and the version number, is larger than the size limit, or holds a record the engine refuses: an entity outside the form, a malformed field, a supersedes pointer that does not name an earlier decision of the same file and entity, or a link to a decision the file does not hold |
| `dump_version_unsupported` | the dump file was written by a newer version |
| `entity_exists` | the new name of a rename already holds records |
| `confirm_mismatch` | the `--confirm` value of a forget-entity run does not name the same entity again |
| `invalid_history` | the history depth of a resume runs outside 0–`RESUME_HISTORY_MAX`, or the `--limit` value of a diagram runs outside 1–100 |
| `invalid_date` | the `--before` value of a prune is not a `YYYY-MM-DD` date |

## Limits

| Constant | Value | Meaning |
| --- | --- | --- |
| `MAX_TEXT_CHARS` | 400 | the processed length of one text field (summary, reason, current state, next action) |
| `MAX_QUERY_CHARS` | 100 | the length of one search query |
| `MAX_LABEL_CHARS` | 100 | the length of one label field (source client, session label, pack template name); one line, no control characters |
| `MAX_RECALL_ITEMS` | 100 | the largest answer size of one recall and one list |
| `MAX_DUMP_BYTES` | 20 MiB | the largest size of one dump file that `import` reads |
| `RESUME_HISTORY_MAX` | 10 | the largest history depth of one `resume --history` |
| `DOCTOR_OPEN_MAX` | 5 | the open checkpoints of one entity above which the `doctor` answers an `open_checkpoints` finding |
| `DIAGRAM_DEFAULT_LIMIT` | 40 | the records each side of one diagram takes when `--limit` does not name a value |
| `DIAGRAM_LIMIT_MAX` | 100 | the largest `--limit` of one diagram |
| `DIAGRAM_LABEL_CHARS` | 24 | the label tail of one diagram node past which one ellipsis rides |

| Constant | Value | Meaning |
| --- | --- | --- |
| `LIST_ORDER` | `id_desc` | the item order of `list` (the descending id); the order never changes |
| `DOCTOR_KINDS` | `proposed_backlog`, `open_checkpoints`, `duplicate_decision`, `note_modified`, `note_missing` | the fixed kinds and order of the `doctor` findings |

| Form | Meaning |
| --- | --- |
| `created_at` | `YYYY-MM-DDTHH:MM:SSZ`, always UTC |
| `root_id` | the first 12 hexadecimal digits of the SHA-256 of the resolved root path; the absolute path itself is never stored or answered |
| `note_sha256` | the SHA-256 of the note file bytes as they sit on disk |
| `receipt_digest` | 64 hexadecimal digits or empty |

## Exit codes

| Code | Meaning |
| --- | --- |
| 0 | ok |
| 1 | notice (a write was masked, or a read saw `modified`, `missing` or `unverified` drift) |
| 2 | error (`error <word>` from the list above, or `error invalid_option` for an unknown or malformed option) |
