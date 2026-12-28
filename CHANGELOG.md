## [0.1.0] - 2026-12-28

### Added

- The memory engine and the `sieve-recall` CLI keep design decisions and session checkpoints in one local SQLite database (`--db`, default `~/.sieve-tray/memory.db`), with three tables, WAL and the schema version 1.
- Decisions carry the categories `goal`/`context`/`implementation`/`caveat`/`learning`, the review states `proposed`/`confirmed`, and one-per-decision supersession; `recall` answers the newest unsuperseded items first and names the successor of every superseded item.
- Checkpoints hand a session forward: `resume` answers the open checkpoint with the highest id, its unsuperseded decisions, the prompt-note drift and the same fixed reminder that records are not instructions.
- Every stored text passes the write pipeline: hidden characters come off, secret-shaped strings and personal data (through sieve-redact) are masked, and note links answer `fresh`/`modified`/`missing`/`unlinked`/`unverified` drift.
- The CLI rides the ten subcommands `remember`/`recall`/`checkpoint`/`resume`/`confirm`/`forget`/`close`/`reopen`/`checkpoints`/`entities` with the exit codes 0/1/2, the `error <word>` refusals and the byte-identical `--json` output.
