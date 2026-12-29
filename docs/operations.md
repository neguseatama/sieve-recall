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
existing file. The digest of the note bytes rides the record. Recall and
resume answer the drift word of every link (`fresh`, `modified`,
`missing`, `unlinked`, `unverified`).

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
| `save_checkpoint(db_path, entity, session_label, current_state, next_action, *, actor, source_client, root, prompt_note_path, pack_template_name, decision_ids, receipt_run_id, receipt_digest, out_dir, close_previous, now)` | `{status: saved, checkpoint_id, redaction_count, hidden_removed, prompt_sha256}` |
| `resume_session(db_path, entity, session_label=None, *, root)` | `{status: found or empty, checkpoint, active_decisions[], notice}` — the checkpoint carries `id`, `session_label`, `review`, `current_state`, `next_action`, `prompt_note_path`, `prompt_drift_status`, `pack_template_name`, `receipt_run_id`, `receipt_digest` |
| `render_resume_md(result, lang)` | the paste-ready Markdown string of one resume answer; a pure function of the answer and the language |
| `export_markdown(db_path, out, *, root, include_proposed, lang)` | `{status: exported, files[], decisions, checkpoints}` — the Markdown files written into `out` |
| `confirm_decision(db_path, id, *, actor)` / `confirm_checkpoint(db_path, id, *, actor)` | `{status: confirmed, decision_id or checkpoint_id, review}` |
| `forget_decision(db_path, id, *, actor)` / `forget_checkpoint(db_path, id, *, actor)` | `{status: forgotten, decision_id or checkpoint_id}` — a physical delete; the successor pointers and the checkpoint links follow |
| `set_checkpoint_status(db_path, id, status, *, actor)` | `{status: open or closed, checkpoint_id}` |
| `list_checkpoints(db_path, entity=None, status=None)` | `{checkpoints[]}` in descending id order |
| `list_entities(db_path)` | `{entities[]}` — the entity names with their record counts |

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

`export_markdown(db_path, out, *, root, include_proposed, lang)` writes
the records out as Markdown files:

- `index.md` — one line per entity with the record counts and the link
  to the entity file;
- `decisions/<entity>.md` — the confirmed decisions of one entity in
  category order, the records that were replaced gathered under the
  superseded heading at the end, and with `include_proposed` the
  proposed ones under their own heading;
- `checkpoints.md` — the checkpoints newest first.

`out` must name a missing path or an empty folder; a folder with
content answers `out_exists`, the database file itself and the folder
the database sits in answer `path_not_allowed`, and `out` may sit
inside the vault root. Every file is built in a temporary folder that
is renamed into place at the end, so the export is all-or-nothing, and
the database is only read. The same database answers the same bytes.
The entity names match the entity form, so they ride the file names
unchanged.

## CLI

```
sieve-recall remember   ENTITY CATEGORY SUMMARY REASON
                        [--note-rel-path PATH] [--supersedes-id ID]
                        [--receipt-run-id ID] [--receipt-digest DIGEST]
sieve-recall recall     ENTITY [--query TEXT] [--category CATEGORY]
                        [--include-superseded] [--limit N]
sieve-recall checkpoint ENTITY SESSION_LABEL CURRENT_STATE NEXT_ACTION
                        [--prompt-note-path PATH] [--pack-template-name NAME]
                        [--decision-ids 1,2,3] [--receipt-run-id ID]
                        [--receipt-digest DIGEST] [--close-previous]
sieve-recall resume     ENTITY [SESSION_LABEL] [--format json|md]
sieve-recall confirm    ID
sieve-recall forget     ID
sieve-recall close      ID
sieve-recall reopen     ID
sieve-recall checkpoints [ENTITY] [--status open|closed]
sieve-recall entities
sieve-recall export     --out DIR [--include-proposed]
```

Common options: `--db PATH`, `--root PATH`, `--out DIR`,
`--as ai|human` (the CLI default is `human`), `--json`, `--lang
ja|en|auto`. `export` takes `--out DIR` as the folder that receives the
files, and it takes neither `--as` nor a receipt folder. `confirm`,
`forget`, `close` and `reopen` name one decision or checkpoint id; the
decision table is asked first, then the checkpoint table. The console
command writes as a human by default; an AI client writes through the
library (or `--as ai`), and its records stay `proposed` until a person
confirms them.

`--json` prints the same dict the library call answers. The output of a
run is deterministic: the same input with the same recorded time answers
the same bytes.
