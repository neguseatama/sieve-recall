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
