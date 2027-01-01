## [0.10.0] - 2027-01-01

### Added

- `find TEXT` answers the decisions and the checkpoints that carry one text across the entities (the casefolded substring over the summaries, the reasons, the session labels, the states and the next actions), the items carrying the kind, the id, the entity, the category or the status, the title and the matched field names only, with the whole count beside the cut and `--entity`, `--kind`, `--include-superseded` and `--limit` narrowing the answer.
- `where NOTE --root PATH` answers the decisions and the checkpoints that stand on one note - the replaced ones included, ascending by id - each with the drift word the note rides now and the counts beside; both commands read only, so the database is never written and a missing memory answers `db_unusable`.


## [0.9.0] - 2027-01-01

### Added

- `relink` rebinds the note links of the moved notes: `FROM TO` rebinds every record linked to `FROM` by hand, and `--auto` finds the one file under the vault whose content still matches the recorded basis digest, with the links that match nothing or match two or more files riding the answer unmatched and their candidate counts.
- `refresh --note PATH` accepts one edited note as the new basis of its records (the `modified` ones only); both commands are human-only, answer JSON as a dry run by default with the audit counts after the planned repair, and `--apply` writes all or nothing - the notes themselves never change.


## [0.8.0] - 2026-12-31

### Added

- `changes` answers what was recorded since one point (`--since YYYY-MM-DD` or `--since-checkpoint ID`): the decisions and the checkpoints of one entity or every entity, the proposed and the replaced ones included, as the `list` and the `checkpoints` items with their creation stamps, the newest ones kept by `--limit` with one flag naming what was left out.
- `--format md` writes the same answer as the one-screen Markdown (the `Since` line, one section per entity, one record per line) for reading before resuming; the operation reads only, so a missing memory answers `db_unusable` and is never created.


## [0.7.0] - 2026-12-31

### Added

- `resume --budget N` trims the markdown handoff to N code points (100–20000): the notice, the checkpoint and the drift rows always stay, the history and the decision rows leave the tails first until the answer fits, and one `(omitted: ...)` line names what left; a text the required part alone cannot fill answers `too_long`.
- `overview` answers every entity's present state — the decisions, the proposed backlog, the open checkpoints and the latest open checkpoint per entity, in the name order — as JSON by default or as the one-screen Markdown with `--format md`; the operation reads only, so a missing memory answers `db_unusable` and is never created.


## [0.6.0] - 2026-12-31

### Added

- `diagram` answers one entity's records as Mermaid text: `--kind flow` draws the replacement lines and the checkpoints that carry them (rectangles for the confirmed decisions, rounded boxes for the proposed ones, stadium shapes for the checkpoints, dotted arrows for the links), and `--kind timeline` sorts the same labels under their dates.
- `--confirmed-only` keeps the proposed records out, and `--limit N` (1–100, default 40) takes the newest records of the decisions and the checkpoints each; the labels carry the first line of the stored text with the characters Mermaid reads as structure turned into spaces, cut at 24 characters plus one ellipsis.
- The `--json` answer carries the counts (`decisions`, `checkpoints`, `edges` or `dates`), the `truncated` flag and the text, and the library rides `render_diagram_text` with the same answer.
- The diagram is read-only: it opens the memory read-only and never writes, an entity whose filtered records are empty answers `not_found`, a memory file that does not exist answers `db_unusable` and is never created.

## [0.5.0] - 2026-12-30

### Added

- The read-only operations (`list`, `show`, `stats`, `audit`, `entities`, `recall`, `resume`, `checkpoints`, `doctor` and their library functions) answer the empty shape without creating the memory file or its folder, `show` answering `not_found`; a failing import leaves no file and no folder behind, because the whole dump file is inspected before the database opens.
- `resume --history N` attaches the past checkpoints of the same entity before the chosen one, newest id first, up to 10 (`invalid_history` outside 0–10), as the `history` rows of the json answer and the `履歴` / `History` section of the markdown one; the plain call keeps the 0.4.0 bytes.
- `doctor` answers the memory's health findings in one run — the proposed backlog per entity (the proposed decisions and checkpoints together), the open checkpoints past the cap of 5 (`DOCTOR_OPEN_MAX`), the unreplaced decisions that share the entity, category and summary, and the drifted notes when a vault root rides the call — with the exit code 1 when a finding rode.
- `prune` deletes the replaced decisions and the closed checkpoints that predate `--before` (human-only; `--as ai` refuses with `human_only`), the dry run by default answering the counts and the ids, `--apply` deleting them and clearing the supersede pointers the deleted records left behind.

### Changed

- The error words `invalid_history` and `invalid_date` join the closed vocabulary.

## [0.4.0] - 2026-12-29

### Added

- `dump` writes every record of the database into one JSON file with the ids, the links and the note digests, the same bytes on every run, and `import` takes a dump file back in on another machine — all of it or none, every check of the write pipeline riding along, every record `proposed` until a person confirms it, and the records the database already holds are skipped.
- `rename-entity` gives one project a new name across its decisions and checkpoints, and `forget-entity` deletes every record of one project after `--confirm` names the same project again.
- The error words `invalid_dump`, `dump_version_unsupported`, `entity_exists` and `confirm_mismatch` join the closed vocabulary.

## [0.3.0] - 2026-12-29

### Added

- `list` shows the decisions across the entities with the filters for entity, review state, category and text, and `show` answers one decision or checkpoint in full with its replacement line and its checkpoints.
- `audit` counts every record by its drift word in one run, so a changed or missing note answers without walking the records one by one.
- `backup` writes one copy of the database into a new file through the SQLite online backup and checks the integrity of the copy; `check` reports the integrity, the schema version and the record counts.
- `stats` counts the decisions by review state and category, the checkpoints by status and the entities; `confirm --all-proposed` and `confirm` with several ids confirm the proposed records in one step.

### Changed

- `export` answers the number of the decisions it actually lists: the `index.md` counts and the `--json` `decisions` answer the lines of the written files, with `--include-proposed` adding the proposed ones.

## [0.2.0] - 2026-12-29

### Added

- `resume --format md` answers the paste-ready handoff markdown for the next session — the fixed reminder, the open checkpoint, the confirmed decisions in category order, the proposed ones under their own heading and the drifted items — with the heading words riding the closed `RESUME_MD_HEADINGS` vocabulary and every body field collapsed to one line.
- `export` (library `export_markdown`) writes the records out as Markdown files into a new empty folder: `index.md` with the counts and the per-entity links, one `decisions/<entity>.md` per entity with the confirmed decisions in category order and the replaced records gathered under the superseded heading at the end, and `checkpoints.md` newest first.
- The export builds every file in a temporary folder and renames it into place, so a folder with content answers the new `out_exists` error word, a failure leaves nothing behind, and the database is only read.

## [0.1.0] - 2026-12-28

### Added

- The memory engine and the `sieve-recall` CLI keep design decisions and session checkpoints in one local SQLite database (`--db`, default `~/.sieve-tray/memory.db`), with three tables, WAL and the schema version 1.
- Decisions carry the categories `goal`/`context`/`implementation`/`caveat`/`learning`, the review states `proposed`/`confirmed`, and one-per-decision supersession; `recall` answers the newest unsuperseded items first and names the successor of every superseded item.
- Checkpoints hand a session forward: `resume` answers the open checkpoint with the highest id, its unsuperseded decisions, the prompt-note drift and the same fixed reminder that records are not instructions.
- Every stored text passes the write pipeline: hidden characters come off, secret-shaped strings and personal data (through sieve-redact) are masked, and note links answer `fresh`/`modified`/`missing`/`unlinked`/`unverified` drift.
- The CLI rides the ten subcommands `remember`/`recall`/`checkpoint`/`resume`/`confirm`/`forget`/`close`/`reopen`/`checkpoints`/`entities` with the exit codes 0/1/2, the `error <word>` refusals and the byte-identical `--json` output.
