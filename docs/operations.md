# Operations

The engine rides one Python module (`sieve_recall`) and one console
command (`sieve-recall`). Both answer the same closed words (see
[vocabulary.md](vocabulary.md)); every library call returns a dict, every
refusal raises `RecallError` with a word, and every CLI run answers with
an exit code.

## Storage

- `--db PATH` names the database file (the library takes `db_path`); the
  default is `~/.sieve-tray/memory.db` (the constant `DEFAULT_DB_PATH`).
  A missing folder (mode 0700) and file (mode 0600, POSIX) are created.
- The database keeps short summaries, relative note paths, SHA-256
  digests and receipt identifiers only; the full text lives in the
  Markdown notes of the vault.
- Connections are short-lived; every connection sets `journal_mode=WAL`,
  `busy_timeout=5000` and `foreign_keys=ON`. The schema version rides
  `PRAGMA user_version` (1 for this version; a newer database answers
  `db_version_unsupported`).
- A database path inside the vault root is refused
  (`db_inside_root`).
- `created_at` answers `YYYY-MM-DDTHH:MM:SSZ` (UTC). The library accepts
  `now`, a function that answers the time, so tests can fix it. "The
  newest" always means the largest id, never the largest time.

## The write pipeline

`summary`, `reason`, `current_state` and `next_action` never enter the
database raw. Every one of them passes:

1. hidden characters come off (zero width spaces, word joiners, soft
   hyphens, bidirectional controls, tag characters; the zero width
   joiner and the variation selectors stay), counted as
   `hidden_removed`;
2. secret-shaped strings are masked with `[REDACTED]` (private key
   blocks, provider tokens of 20 characters or more, JWTs, hexadecimal
   runs of 40 characters or more);
3. personal data is masked through sieve-redact (the six built-in
   detectors, label style), counted into `redaction_count`.

The count of the masks rides every write result; a text that passes its
limit afterwards answers `too_long`, a text that holds nothing answers
`empty_text`, and nothing is written.

## Note links and drift

`--root PATH` names the vault root. A note link is a plain relative path
(POSIX separators, no `..`, no empty element, no backslash, no NUL, no
symbolic link element) that resolves inside the root and names an
existing file. The digest of the note bytes rides the record. Recall,
resume, list and show answer the drift word of every link (`fresh`,
`modified`, `missing`, `unlinked`, `unverified`), and `audit` answers
the drift word of every record of the database in one run. `relink`
rebinds the links of the moved notes (by hand from a path pair, or by
content with `--auto`), and `refresh` accepts one edited note as the
new basis of its records; both are human-only, dry-run by default, and
both answer the audit counts after the planned repair. `where` answers
the records that stand on one note with their drift words (the
replaced decisions included, the same counting the audit runs).

## Library

```python
from sieve_recall import remember_decision, resume_session

answer = remember_decision(
    "./memory.db", "proj-1", "goal",
    "Keep the parser single-pass", "The vault sizes stay small",
    actor="ai", source_client="editor",
    root="./vault", note_rel_path="notes/parser.md",
    now=lambda: "2026-01-02T03:04:05Z",
)
answer = resume_session("./memory.db", "proj-1")
```

| Call | Answer |
| --- | --- |
| `remember_decision(db_path, entity, category, summary, reason, *, actor, source_client, root, note_rel_path, receipt_run_id, receipt_digest, out_dir, supersedes_id, now)` | `{status: recorded, decision_id, review, redaction_count, hidden_removed, note_sha256}` |
| `recall_decisions(db_path, entity, *, query, category, include_superseded, limit, root)` | `{total, items[]}` — every item carries `id`, `category`, `summary`, `reason`, `review`, `note_rel_path`, `drift_status`, `receipt_digest`, `supersedes_id`, `superseded_by` |
| `list_decisions(db_path, *, entity, review, category, query, include_superseded, limit, offset, root)` | `{total, items[]}` — the decisions of every entity in the `LIST_ORDER` order (the descending id); every item carries the recall item fields plus `entity`, `source_client`, `created_at`; `total` counts every match, `limit` and `offset` cut the items only |
| `save_checkpoint(db_path, entity, session_label, current_state, next_action, *, actor, source_client, root, prompt_note_path, pack_template_name, decision_ids, receipt_run_id, receipt_digest, out_dir, close_previous, now)` | `{status: saved, checkpoint_id, redaction_count, hidden_removed, prompt_sha256}` |
| `resume_session(db_path, entity, session_label=None, *, root)` | `{status: found or empty, checkpoint, active_decisions[], notice}` — the checkpoint carries `id`, `session_label`, `review`, `current_state`, `next_action`, `prompt_note_path`, `prompt_drift_status`, `pack_template_name`, `receipt_run_id`, `receipt_digest` |
| `render_resume_md(result, lang, *, budget=None)` | the paste-ready Markdown string of one resume answer; a pure function of the answer and the language. With `budget` (100 to 20000 code points) the text trims to the size the receiving place takes - the notice, the checkpoint and the drift rows always stay, the history and the decision rows leave the tails first, and one `(omitted: ...)` line names what left; a text the required part alone cannot fill raises `too_long` |
| `get_decision(db_path, id, *, root)` | one decision as a list item plus `chain` (the replacement line, oldest id first, the decision itself inside) and `checkpoints` (the ids of the checkpoints that carry it); a missing id raises `not_found` |
| `get_checkpoint(db_path, id, *, root)` | one checkpoint with `decision_ids` (ascending) and `prompt_drift_status`; a missing id raises `not_found` |
| `export_markdown(db_path, out, *, root, include_proposed, lang)` | `{status: exported, files[], decisions, checkpoints}` — the Markdown files written into `out`; `decisions` answers the records the export lists |
| `confirm_decision(db_path, id, *, actor)` / `confirm_checkpoint(db_path, id, *, actor)` | `{status: confirmed, decision_id or checkpoint_id, review}` |
| `confirm_all_proposed(db_path, *, entity, actor)` | `{confirmed, ids: {decisions[], checkpoints[]}}` — every proposed record becomes `confirmed`, narrowed to one entity with `entity` |
| `forget_decision(db_path, id, *, actor)` / `forget_checkpoint(db_path, id, *, actor)` | `{status: forgotten, decision_id or checkpoint_id}` — a physical delete; the successor pointers and the checkpoint links follow |
| `set_checkpoint_status(db_path, id, status, *, actor)` | `{status: open or closed, checkpoint_id}` |
| `list_checkpoints(db_path, entity=None, status=None, *, offset=0)` | `{checkpoints[]}` in descending id order; `offset` skips the newest items |
| `list_entities(db_path)` | `{entities[]}` — the entity names with their record counts |
| `find_records(db_path, text, *, entity=None, kind=None, include_superseded=False, limit=50)` | `{query, total, truncated, items[]}` — the decisions and the checkpoints whose summary, reason, session label, state or next action carries the text (the casefolded substring), with the matched field names in the closed order, the kind, the id, the entity, the category or the status, the review, the title and the creation stamp per item (no body text rides); the items sort by the creation stamp newest first with the decisions before the checkpoints at the same stamp and the larger id first; the replaced decisions stay out unless `include_superseded` keeps them; `total` counts every match before `limit` (1 to 100) cuts the items; read-only, so a missing memory raises `db_unusable` |
| `where_note(db_path, note, *, root)` | `{note, decisions[], checkpoints[], counts}` — every record standing on one note (the replaced decisions included), ascending by id, each with the drift word the note rides now (`missing` included; a note outside the root raises `path_not_allowed`); the counts carry the four drift states of the answered records; read-only, so a missing memory raises `db_unusable` |
| `audit_drift(db_path, *, root)` | `{counts, records, items[]}` — `counts` carries all five drift states, `records` the number of the records (decisions and checkpoints), `items` the linked records ascending by id with `kind` (`decision` or `checkpoint`), `id`, `entity` and `drift_status` |
| `stats(db_path)` | `{decisions: {total, review, category}, checkpoints: {total, status}, entities}` — every vocabulary key rides the answer, also at zero |
| `render_diagram_text(db_path, entity, kind, *, confirmed_only, limit, root)` | `{kind, entity, decisions, checkpoints, edges or dates, truncated, text}` — one entity's records as Mermaid text (`flow` or `timeline`); read-only, so a missing memory answers `db_unusable` and an empty filtered answer answers `not_found` |
| `relink_notes(db_path, *, root, actor, from_path=None, to_path=None, auto=False, apply=False)` | `{mode, moves[], unmatched[], after}` — human-only; `from_path`/`to_path` rebind every record linked to the old path, `auto=True` rebinds every missing link to the one file whose content still matches the recorded basis digest (the walk skips the dot-named folders and the symbolic links) and rides the rest in `unmatched` with their candidate counts; the basis digest stays, so a rebound link answers `fresh` or `modified` by the new note's content; the dry run writes nothing, `apply=True` writes every link at once or nothing; a path outside the root raises `path_not_allowed`, a missing note or an unlinked old path `target_not_found` |
| `refresh_note(db_path, *, root, actor, note, apply=False)` | `{mode, note, decisions[], checkpoints[], after}` — human-only; every record bound to the note whose drift word answers `modified` takes the note's present digest as the basis, the `fresh` ones stay, and an empty answer rides the present counts; the dry run writes nothing, `apply=True` writes every digest at once or nothing |
| `overview_db(db_path, *, limit=100)` | `{entities[], total, truncated}` — one row per entity in the name order with `entity`, `decisions`, `proposed` (the proposed decisions and checkpoints together), `open_checkpoints` and `latest_open` (the id, the session label and the next action of the open checkpoint with the largest id, or `null`); read-only, so a missing memory answers `db_unusable`, and the rows ride the `MAX_RECALL_ITEMS` cap that `truncated` reports |
| `changes_since(db_path, *, entity, since_date, since_checkpoint, limit=100)` | `{since, entities[], counts, truncated}` — the records created since one point (exactly one of `since_date` (`YYYY-MM-DD`, the day's midnight included) and `since_checkpoint` (strictly after)); the decisions and the checkpoints of one entity or every entity ride the `list` and the `checkpoints` items with `created_at` beside them, the entities in the name order, the rows ascending inside. The newest `limit` records (1 to 200) stay, `truncated` reports the rest and `counts` names the whole count; read-only, so a missing memory answers `db_unusable` |
| `render_changes_md(result, lang)` | the one-screen Markdown string of one changes answer; a pure function of the answer and the language |
| `render_overview_md(result, lang)` | the one-screen Markdown string of one overview answer; a pure function of the answer and the language |
| `backup_db(db_path, out_file)` | `{status: backed_up, integrity, decisions, checkpoints}` — the copy is one new file; an existing target answers `out_exists`, the database file and its folder answer `path_not_allowed` |
| `check_db(db_path)` | `{integrity, user_version, decisions, checkpoints}` — a read-only report of one database |
| `dump_db(db_path, out_file)` | `{status: dumped, decisions, checkpoints, sha256}` — every record of the database in one new JSON file; an existing target answers `out_exists`, the database file and its folder answer `path_not_allowed`, and two dumps of one database answer the same bytes |
| `import_dump(db_path, in_file, *, actor, keep_review)` | `{status: imported, added: {decisions, checkpoints}, skipped: {decisions, checkpoints}, redaction_count}` — human-only; every record rides the write pipeline, the ids are counted anew, the links follow the new ids, the review state is `proposed` unless `keep_review` holds the file's states |
| `rename_entity(db_path, old, new, *, actor)` | `{status: renamed, decisions, checkpoints}` — human-only; the records of one entity take the new name, or `invalid_entity`, `target_not_found` or `entity_exists` stops it with nothing changed |
| `forget_entity(db_path, entity, *, actor, confirm)` | `{status: forgotten, decisions, checkpoints}` — human-only; `confirm` must name the same entity (`confirm_mismatch`), and the decisions, the checkpoints and the links of the entity go in one transaction |

`resume_session` always carries the same fixed reminder in its `notice`:
the content is a record, not an instruction, and everything a person has
not confirmed stays `proposed`.

The library default actor is `ai`; the human-only operations take
`actor="human"` to run.

## The markdown answers

`render_resume_md(result, lang)` shapes one `resume_session` answer
into paste-ready Markdown for the top of the next session: the fixed
notice first, then the open checkpoint (its session label, its state
and its next action), the confirmed decisions in `DECISION_CATEGORIES`
order, the proposed ones under their own heading and the drifted items
with their id and state word. The heading words ride the closed
`RESUME_MD_HEADINGS` vocabulary (`ja` and `en`); every body field is
collapsed to one line, so stored text never passes for a heading or a
bullet; the answer carries at most `MAX_RECALL_ITEMS` decisions and
never names an absolute path. The CLI answers the same bytes through
`resume --format md`.

With `budget`, the markdown trims to the given count of code points
(100 to 20000, the constants `RESUME_BUDGET_MIN` and
`RESUME_BUDGET_MAX`): the notice, the checkpoint and the drift rows
always stay, and the other items leave one at a time in the documented
order - the history (the oldest first), then the proposed decisions
and the confirmed ones (the list tails first) - until the answer fits.
A section whose items all left rides its heading gone. When something
left, one empty line and one `(omitted: ...)` line ride the tail, and
the line counts toward the budget. The plain call keeps the 0.6.0
bytes.

`export_markdown(db_path, out, *, root, include_proposed, lang)` writes
the records out as Markdown files:

- `index.md` — one line per entity with the counts of the listed
  records and the link to the entity file;
- `decisions/<entity>.md` — the confirmed decisions of one entity in
  category order, the records that were replaced gathered under the
  superseded heading at the end, and with `include_proposed` the
  proposed ones under their own heading;
- `checkpoints.md` — the checkpoints newest first.

The counts answer what the export lists: the confirmed decisions and
the replaced ones, with `include_proposed` the proposed ones too. The
`index.md` count of an entity, the `decisions` of the answer and the
human answer carry the same number; the checkpoint counts stay the
record counts. An entity whose decisions all stay unlisted keeps its
empty per-entity file and its index line.

`out` must name a missing path or an empty folder; a folder with
content answers `out_exists`, the database file itself and the folder
the database sits in answer `path_not_allowed`, and `out` may sit
inside the vault root. Every file is built in a temporary folder that
is renamed into place at the end, so the export is all-or-nothing, and
the database is only read. The same database answers the same bytes.
The entity names match the entity form, so they ride the file names
unchanged.

## The overview

`overview_db(db_path, *, limit=100)` answers every entity's present
state in one read-only run: one row per entity in the name order, with
the decision count, the proposed backlog (the same counting the doctor
rides), the open checkpoint count and the latest open checkpoint. The
`total` names the whole entity count and `truncated` reports the
`MAX_RECALL_ITEMS` cap. A memory file that does not exist answers
`db_unusable` and is never created. `render_overview_md(result, lang)`
shapes the answer into the one-screen Markdown: the same notice the
resume rides, then one line per entity - the open checkpoint's label
and next action when one is open (`no open checkpoint` when none is),
with the proposed count beside the line. The label and the next action
ride one line each, the whitespace runs collapsed, cut at 40 code
points plus one ellipsis. The CLI answers the same bytes through
`overview` (JSON by default, `--format md` for the Markdown).

## The changes

`changes_since(db_path, *, entity, since_date, since_checkpoint,
limit=100)` answers what was recorded since one point: exactly one of
`since_date` (`YYYY-MM-DD`; the records created at or after that day's
midnight) and `since_checkpoint` (the records created strictly after
that checkpoint, the checkpoint itself out) rides, and `entity`
narrows the answer. The decisions and the checkpoints both ride - the
proposed ones and the replaced ones included - as the `list` and the
`checkpoints` items with `created_at` beside them, the entities in the
name order and the rows ascending inside. The answer keeps the newest
`limit` records (1 to 200, `invalid_history` outside) and `truncated`
reports the rest, while `counts` names the whole record count. A day
outside the calendar answers `invalid_date`, a missing checkpoint
answers `target_not_found`, and a memory file that does not exist
answers `db_unusable`, never created; a point with nothing after it is
no error - the empty answer rides.

`render_changes_md(result, lang)` shapes the answer into the
one-screen Markdown: the same notice the resume rides, then the
`Since` line (`以降` in Japanese; the checkpoint point names the
checkpoint and its creation stamp), then one section per entity with
one line per record, ascending by the stamp (the decision before the
checkpoint at one stamp, then the id). The summary, the state and the
next action ride one line each, the whitespace runs collapsed, cut at
60 code points plus one ellipsis. When nothing changed, one
`(no changes)` line rides in the place of the sections. The CLI
answers the same bytes through `changes` (JSON by default, `--format
md` for the Markdown).

## The diagram text

`render_diagram_text(db_path, entity, kind, *, confirmed_only=False,
limit=40, root=None)` answers one entity's records as Mermaid text,
and the `diagram` command prints it with nothing else on the output.
`--kind flow` answers `flowchart TD`: one node per decision - a
rectangle when confirmed, a rounded box when `proposed` - one stadium
per checkpoint, the replacement lines as solid arrows old to new, and
the checkpoint links as dotted arrows. `--kind timeline` answers the
same labels under their `created_at` dates: the date ascending, inside
a date the creation time with the decisions before the checkpoints and
the id, and the continuation lines aligned under the date. The labels
carry the first line of the stored text: the characters Mermaid reads
as structure (quotes, brackets, braces, angle brackets, pipes, colons)
and the control characters ride as spaces, the whitespace runs
collapse to one space, and a tail past 24 characters answers its first
24 characters plus one ellipsis; an empty tail carries no summary.

The answer is a dict: `kind`, `entity`, `decisions`, `checkpoints`,
then `edges` for a flow or `dates` for a timeline, `truncated` (true
when the limit cut either side) and `text` (one trailing newline).
`--limit N` takes the newest N records of the decisions and the
checkpoints each (1 to 100, default 40) and prints the cut in
ascending id order; `--confirmed-only` keeps the proposed records out.
Only records that ride the answer carry their edges. An entity whose
filtered records are empty answers `not_found`, a limit outside 1–100
answers `invalid_history`, and a memory file that does not exist
answers `db_unusable`. The database rides the read-only connection:
nothing is written and no file or folder is created, and two runs of
one command answer the same bytes.

## CLI

```
sieve-recall remember   ENTITY CATEGORY SUMMARY REASON
                        [--note-rel-path PATH] [--supersedes-id ID]
                        [--receipt-run-id ID] [--receipt-digest DIGEST]
sieve-recall recall     ENTITY [--query TEXT] [--category CATEGORY]
                        [--include-superseded] [--limit N]
sieve-recall list       [--entity ENTITY] [--review proposed|confirmed]
                        [--category CATEGORY] [--query TEXT]
                        [--include-superseded] [--limit N] [--offset N]
sieve-recall show       decision ID | checkpoint ID
sieve-recall checkpoint ENTITY SESSION_LABEL CURRENT_STATE NEXT_ACTION
                        [--prompt-note-path PATH] [--pack-template-name NAME]
                        [--decision-ids 1,2,3] [--receipt-run-id ID]
                        [--receipt-digest DIGEST] [--close-previous]
sieve-recall resume     ENTITY [SESSION_LABEL] [--format json|md]
                        [--budget N] [--history N]
sieve-recall overview   [--format json|md]
sieve-recall changes    [ENTITY] (--since DATE | --since-checkpoint ID)
                        [--limit N] [--format json|md]
sieve-recall diagram    ENTITY --kind flow|timeline [--confirmed-only]
                        [--limit N]
sieve-recall confirm    ID [ID ...] | --all-proposed [--entity ENTITY]
sieve-recall forget     ID
sieve-recall close      ID
sieve-recall reopen     ID
sieve-recall checkpoints [ENTITY] [--status open|closed]
sieve-recall relink     FROM TO | --auto --root PATH [--apply]
sieve-recall refresh    --note PATH --root PATH [--apply]
sieve-recall find       TEXT [--entity ENTITY] [--kind decision|checkpoint]
                        [--include-superseded] [--limit 1-100]
sieve-recall where      NOTE --root PATH
sieve-recall audit      [--root PATH]
sieve-recall stats
sieve-recall entities
sieve-recall export     --out DIR [--include-proposed]
sieve-recall backup     --out FILE
sieve-recall check
sieve-recall dump       --out FILE
sieve-recall import     FILE [--keep-review]
sieve-recall rename-entity OLD NEW
sieve-recall forget-entity ENTITY --confirm ENTITY
```

Common options: `--db PATH`, `--root PATH`, `--out DIR`,
`--as ai|human` (the CLI default is `human`), `--json`, `--lang
ja|en|auto`. `export` takes `--out DIR` as the folder that receives the
files, `backup` takes `--out FILE` as the new file that receives the
copy, and neither takes `--as` or a receipt folder; `check` takes only
the database. `diagram` takes `--kind` (required, `flow` or
`timeline`), `--confirmed-only` and `--limit N` (1 to 100, default
40), reads only, and answers the Mermaid text itself; the `--json`
answer carries the counts and the text. `confirm`, `forget`, `close`
and `reopen` name one or
more decision or checkpoint ids; the decision table is asked first,
then the checkpoint table, and several ids change all records together
or none. The console command writes as a human by default; an AI
client writes through the library (or `--as ai`), and its records stay
`proposed` until a person confirms them.

`backup` copies the database into one new file (mode 0600 on POSIX,
missing parent folders are created) through the SQLite online backup
and answers the integrity word and the record counts of the copy; an
existing target answers `out_exists`, the database file and its folder
answer `path_not_allowed`, and the source is only read. `check`
reports the integrity word, the schema version and the record counts
of one database without writing.

`dump` writes every record of the database into one new JSON file (the
shape rides the closed format word `sieve-recall-dump` and the version
number 1; the keys are sorted, the text is UTF-8 and indented, and the
file carries every column of both tables with the ids and the decision
ids of every checkpoint, and no absolute path). The rules of `backup`
about the target ride the dump too, two dumps of one database answer
the same bytes, and the database is only read.

`import` takes a dump file in: the file is inspected first (the size
limit, the format word, the version), every record then rides the
write pipeline, and all of it goes in or nothing changes. The review
state of every record is `proposed` unless `--keep-review` keeps the
states of the file. A record that the database already holds, matched
by its processed identity fields, is skipped. The ids are counted anew
from the highest ids of the database, the supersedes pointers and the
checkpoint links follow the new ids, and a malformed file answers
`invalid_dump` while a dump of a newer version answers
`dump_version_unsupported`.

`rename-entity` gives one project a new name across its decisions and
checkpoints, and `forget-entity` deletes the decisions, the
checkpoints and the links of one project; both are human-only, both
stop with nothing changed when they refuse, and `forget-entity` takes
`--confirm ENTITY` with the same name again on purpose.

`--json` prints the same dict the library call answers. The output of a
run is deterministic: the same input with the same recorded time answers
the same bytes.
