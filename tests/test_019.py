"""Sieve Recall — the markdown export.

What is fixed here:
  - `export_markdown` writes `index.md`, `decisions/<entity>.md` and
    `checkpoints.md` into a missing or empty folder; a folder with
    content answers `out_exists` and nothing is written, and the
    database file and its folder answer `path_not_allowed`.
  - The per-entity files carry the confirmed decisions in category
    order and the replaced records under the superseded heading at the
    end; `--include-proposed` adds the proposed ones there and nowhere
    else. `checkpoints.md` answers the checkpoints newest first.
  - The export is all-or-nothing: the files are built in a temporary
    folder and renamed into place, so a failure leaves nothing behind.
  - The export only reads: the database bytes are the same before and
    after, and two exports of one database answer the same bytes.
  - Every word of `ERROR_WORDS` is reachable through a real operation,
    including `out_exists`.

Conventions:
    - One database per test, written under a temporary directory.
    - No test measures time and compares it; `now` is fixed.
"""

import hashlib
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from sieve_recall import (  # noqa: E402
    ERROR_WORDS,
    RecallError,
    confirm_decision,
    dump_db,
    export_markdown,
    forget_entity,
    import_dump,
    list_decisions,
    recall_decisions,
    remember_decision,
    rename_entity,
    save_checkpoint,
    set_checkpoint_status,
    prune_db,
    resume_session,
    RESUME_HISTORY_MAX,
)

_SCRIPT = REPO / "sieve_recall.py"
# the repo's own file rides when the tests run inside the checkout,
# the installed wheel rides when the file was copied out for a
# wheel check and the checkout is not there
CLI = ([sys.executable, str(_SCRIPT)] if _SCRIPT.exists()
       else [sys.executable, "-m", "sieve_recall"])

FIXED_NOW = lambda: "2026-01-02T03:04:05Z"  # noqa: E731

GOLDEN_INDEX_JA = (
    "- [app](decisions/app.md) 判断 3 件、チェックポイント 1 件\n"
)

GOLDEN_DECISIONS_APP_JA = (
    "## 確認済みの判断\n"
    "\n"
    "- goal: #2 Keep the parser single-pass — The vault sizes stay small\n"
    "- implementation: #3 Write the parser as one module"
    " — The standard library only rides it (notes/plan.md)\n"
    "\n"
    "## 置き換え済み\n"
    "\n"
    "- goal: #1 Keep the parser single-pass"
    " — The vault sizes stay small (notes/plan.md)\n"
)

GOLDEN_CHECKPOINTS_JA = (
    "- #1 app/m1 open confirmed: Parser and CLI stand"
    " — 次: Write the handoff text\n"
)

GOLDEN_DECISIONS_APP_EN_PROPOSED = (
    "## Confirmed decisions\n"
    "\n"
    "- goal: #2 Keep the parser single-pass — The vault sizes stay small\n"
    "- implementation: #3 Write the parser as one module"
    " — The standard library only rides it (notes/plan.md)\n"
    "\n"
    "## Proposed decisions\n"
    "\n"
    "- caveat: #4 The vault stays outside the database folder"
    " — The sync never carries the database\n"
    "\n"
    "## Superseded\n"
    "\n"
    "- goal: #1 Keep the parser single-pass"
    " — The vault sizes stay small (notes/plan.md)\n"
)

CAVEAT_BODY = "The vault stays outside the database folder"


def run(args, env_extra=None):
    env = dict(os.environ)
    env.pop("PYTHONHASHSEED", None)
    env["PYTHONUTF8"] = "1"
    if env_extra:
        env.update(env_extra)
    return subprocess.run(CLI + [str(a) for a in args], capture_output=True,
                          encoding="utf-8", env=env)


class FixtureCase(unittest.TestCase):
    """One fresh database and one vault root holding the fixture."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.base = Path(self._td.name)
        self.db = str(self.base / "memory.db")
        self.root = self.base / "vault"
        self.root.mkdir()
        (self.root / "notes").mkdir()
        note = self.root / "notes" / "plan.md"
        note.write_bytes(b"plan body\n")
        remember_decision(
            self.db, "app", "goal", "Keep the parser single-pass",
            "The vault sizes stay small",
            actor="human", source_client="test", root=self.root,
            note_rel_path="notes/plan.md", now=FIXED_NOW,
        )
        remember_decision(
            self.db, "app", "goal", "Keep the parser single-pass",
            "The vault sizes stay small",
            actor="human", source_client="test", supersedes_id=1,
            now=FIXED_NOW,
        )
        remember_decision(
            self.db, "app", "implementation", "Write the parser as one module",
            "The standard library only rides it",
            actor="human", source_client="test", root=self.root,
            note_rel_path="notes/plan.md", now=FIXED_NOW,
        )
        remember_decision(
            self.db, "app", "caveat", CAVEAT_BODY,
            "The sync never carries the database",
            actor="ai", source_client="test", now=FIXED_NOW,
        )
        save_checkpoint(
            self.db, "app", "m1", "Parser and CLI stand",
            "Write the handoff text",
            actor="human", source_client="test",
            decision_ids=[1, 2, 3, 4], now=FIXED_NOW,
        )
        note.write_bytes(b"plan body changed\n")


def read_tree(folder):
    """Every file of one exported folder as {relative name: bytes}."""
    tree = {}
    for path in sorted(Path(folder).rglob("*")):
        if path.is_file():
            tree[path.relative_to(folder).as_posix()] = path.read_bytes()
    return tree


class T01_ExportOfTheFixture(FixtureCase):
    """One fixture exports as index, per-entity files and checkpoints."""

    def test_three_files_with_the_fixture_counts(self):
        out = self.base / "out"
        result = export_markdown(self.db, out, root=self.root, lang="ja")
        self.assertEqual(
            result,
            {
                "status": "exported",
                "files": ["index.md", "decisions/app.md", "checkpoints.md"],
                "decisions": 3,
                "checkpoints": 1,
            },
        )
        self.assertEqual(
            sorted(read_tree(out)),
            ["checkpoints.md", "decisions/app.md", "index.md"],
        )

    def test_golden_index_ja(self):
        out = self.base / "out"
        export_markdown(self.db, out, root=self.root, lang="ja")
        self.assertEqual((out / "index.md").read_bytes(),
                         GOLDEN_INDEX_JA.encode("utf-8"))

    def test_golden_decisions_ja(self):
        out = self.base / "out"
        export_markdown(self.db, out, root=self.root, lang="ja")
        self.assertEqual((out / "decisions" / "app.md").read_bytes(),
                         GOLDEN_DECISIONS_APP_JA.encode("utf-8"))

    def test_golden_checkpoints_ja(self):
        out = self.base / "out"
        export_markdown(self.db, out, root=self.root, lang="ja")
        self.assertEqual((out / "checkpoints.md").read_bytes(),
                         GOLDEN_CHECKPOINTS_JA.encode("utf-8"))

    def test_proposed_body_is_nowhere_by_default(self):
        out = self.base / "out"
        export_markdown(self.db, out, root=self.root, lang="ja")
        for name, data in read_tree(out).items():
            self.assertNotIn(CAVEAT_BODY.encode("utf-8"), data, name)

    def test_include_proposed_reaches_only_the_entity_file(self):
        out = self.base / "out"
        result = export_markdown(self.db, out, root=self.root, lang="en",
                                 include_proposed=True)
        self.assertEqual(result["files"],
                         ["index.md", "decisions/app.md", "checkpoints.md"])
        self.assertEqual(
            (out / "decisions" / "app.md").read_bytes(),
            GOLDEN_DECISIONS_APP_EN_PROPOSED.encode("utf-8"),
        )
        for name in ("index.md", "checkpoints.md"):
            self.assertNotIn(CAVEAT_BODY.encode("utf-8"),
                             (out / name).read_bytes(), name)


class T02_OutRules(FixtureCase):
    """The `--out` folder: missing or empty only, never the database."""

    def test_a_folder_with_content_answers_out_exists(self):
        out = self.base / "out"
        out.mkdir()
        (out / "keep.md").write_bytes(b"keep\n")
        with self.assertRaises(RecallError) as caught:
            export_markdown(self.db, out, root=self.root, lang="ja")
        self.assertEqual(caught.exception.word, "out_exists")
        self.assertEqual(sorted(p.name for p in out.iterdir()), ["keep.md"])

    def test_an_empty_folder_is_accepted(self):
        out = self.base / "out"
        out.mkdir()
        result = export_markdown(self.db, out, root=self.root, lang="ja")
        self.assertEqual(result["status"], "exported")
        self.assertEqual(len(read_tree(out)), 3)

    def test_the_database_file_itself_is_refused(self):
        with self.assertRaises(RecallError) as caught:
            export_markdown(self.db, self.db, root=self.root, lang="ja")
        self.assertEqual(caught.exception.word, "path_not_allowed")

    def test_the_folder_holding_the_database_is_refused(self):
        with self.assertRaises(RecallError) as caught:
            export_markdown(self.db, self.base, root=self.root, lang="ja")
        self.assertEqual(caught.exception.word, "path_not_allowed")

    def test_a_file_in_place_of_the_folder_is_refused(self):
        marker = self.base / "marker.txt"
        marker.write_bytes(b"not a folder\n")
        with self.assertRaises(RecallError) as caught:
            export_markdown(self.db, marker, root=self.root, lang="ja")
        self.assertEqual(caught.exception.word, "path_not_allowed")
        self.assertEqual(marker.read_bytes(), b"not a folder\n")

    def test_a_folder_inside_the_root_is_accepted(self):
        out = self.root / "handoff"
        result = export_markdown(self.db, out, root=self.root, lang="ja")
        self.assertEqual(result["status"], "exported")
        self.assertEqual(len(read_tree(out)), 3)

    def test_a_missing_database_is_refused_without_creating_it(self):
        missing = self.base / "nested" / "memory.db"
        with self.assertRaises(RecallError) as caught:
            export_markdown(missing, self.base / "out", lang="ja")
        self.assertEqual(caught.exception.word, "db_unusable")
        self.assertFalse(missing.exists())


class T03_AllOrNothing(FixtureCase):
    """The export writes everything or nothing, and never the database."""

    @unittest.skipUnless(os.name == "posix", "POSIX permissions only")
    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0,
                     "permission checks need a non-root user")
    def test_a_read_only_parent_leaves_nothing_behind(self):
        parent = self.base / "locked"
        parent.mkdir()
        out = parent / "handoff"
        before = sorted(p.name for p in parent.iterdir())
        os.chmod(parent, 0o555)
        try:
            with self.assertRaises(RecallError) as caught:
                export_markdown(self.db, out, root=self.root, lang="ja")
            self.assertEqual(caught.exception.word, "path_not_allowed")
        finally:
            os.chmod(parent, 0o755)
        self.assertEqual(sorted(p.name for p in parent.iterdir()), before)
        self.assertFalse(out.exists())

    def test_two_exports_answer_the_same_bytes(self):
        first = self.base / "out-1"
        second = self.base / "out-2"
        export_markdown(self.db, first, root=self.root, lang="ja")
        export_markdown(self.db, second, root=self.root, lang="ja")
        self.assertEqual(read_tree(first), read_tree(second))

    def test_the_database_bytes_stay_the_same(self):
        before = hashlib.sha256(Path(self.db).read_bytes()).hexdigest()
        export_markdown(self.db, self.base / "out-1", root=self.root,
                        lang="ja")
        export_markdown(self.db, self.base / "out-2", root=self.root,
                        lang="en", include_proposed=True)
        after = hashlib.sha256(Path(self.db).read_bytes()).hexdigest()
        self.assertEqual(before, after)

    def test_a_newer_database_is_refused(self):
        conn = sqlite3.connect(self.db)
        try:
            conn.execute("PRAGMA user_version = 2")
            conn.commit()
        finally:
            conn.close()
        with self.assertRaises(RecallError) as caught:
            export_markdown(self.db, self.base / "out", lang="ja")
        self.assertEqual(caught.exception.word, "db_version_unsupported")
        self.assertFalse((self.base / "out").exists())


class T04_ContentEdges(FixtureCase):
    """The exported files follow the fixed shapes on the edges too."""

    def setUp(self):
        super().setUp()
        save_checkpoint(
            self.db, "app", "m2", "Later state", "Later action",
            actor="human", source_client="test", now=FIXED_NOW,
        )

    def test_checkpoints_come_newest_first(self):
        out = self.base / "out"
        export_markdown(self.db, out, root=self.root, lang="ja")
        lines = (out / "checkpoints.md").read_text("utf-8").splitlines()
        self.assertTrue(lines[0].startswith("- #2 app/m2 open confirmed:"))
        self.assertTrue(lines[1].startswith("- #1 app/m1 open confirmed:"))

    def test_a_checkpoint_only_entity_has_no_decision_file(self):
        save_checkpoint(
            self.db, "web", "w1", "Web state", "Web action",
            actor="human", source_client="test", now=FIXED_NOW,
        )
        out = self.base / "out"
        result = export_markdown(self.db, out, root=self.root, lang="ja")
        self.assertEqual(
            result["files"],
            ["index.md", "decisions/app.md", "checkpoints.md"],
        )
        self.assertFalse((out / "decisions" / "web.md").exists())
        index = (out / "index.md").read_text("utf-8")
        self.assertIn("- web 判断 0 件、チェックポイント 1 件", index)
        self.assertNotIn("[web]", index)

    def test_a_proposed_only_entity_stays_empty_by_default(self):
        remember_decision(
            self.db, "web", "learning", "The web layer waits",
            "The parser comes first",
            actor="ai", source_client="test", now=FIXED_NOW,
        )
        out = self.base / "out"
        export_markdown(self.db, out, root=self.root, lang="ja")
        self.assertEqual((out / "decisions" / "web.md").read_bytes(), b"")
        self.assertIn("[web]", (out / "index.md").read_text("utf-8"))
        export_markdown(self.db, self.base / "out-2", root=self.root,
                        lang="ja", include_proposed=True)
        text = (self.base / "out-2" / "decisions" / "web.md").read_text("utf-8")
        self.assertIn("## 提案中", text)
        self.assertIn("- learning: #5 The web layer waits", text)


class T05_WordReachability(FixtureCase):
    """Every word of `ERROR_WORDS` is reachable through one operation."""

    def setUp(self):
        super().setUp()
        garbage = self.base / "garbage.db"
        garbage.write_bytes(b"not a database\n" * 4)
        newer = self.base / "newer.db"
        remember_decision(
            newer, "app", "goal", "s", "r",
            actor="ai", source_client="test", now=FIXED_NOW,
        )
        conn = sqlite3.connect(str(newer))
        try:
            conn.execute("PRAGMA user_version = 2")
            conn.commit()
        finally:
            conn.close()
        blocked = self.base / "blocked"
        blocked.mkdir()
        (blocked / "keep.md").write_bytes(b"keep\n")
        bad_dump = self.base / "bad-dump.json"
        bad_dump.write_text('{"format": "nope", "version": 1}',
                            encoding="utf-8")
        self.bad_dump = bad_dump
        newer_dump = self.base / "newer-dump.json"
        newer_dump.write_text(
            '{"format": "sieve-recall-dump", "version": 2}',
            encoding="utf-8",
        )
        self.newer_dump = newer_dump
        self.triggers = {
            "invalid_category": lambda: remember_decision(
                self.db, "app", "bogus", "s", "r",
                actor="ai", source_client="test", now=FIXED_NOW),
            "invalid_review": lambda: list_decisions(
                self.db, review="bogus"),
            "invalid_status": lambda: set_checkpoint_status(
                self.db, 999, "bogus", actor="ai"),
            "invalid_entity": lambda: remember_decision(
                self.db, "BAD!", "goal", "s", "r",
                actor="ai", source_client="test", now=FIXED_NOW),
            "invalid_actor": lambda: remember_decision(
                self.db, "app", "goal", "s", "r",
                actor="robot", source_client="test", now=FIXED_NOW),
            "empty_text": lambda: remember_decision(
                self.db, "app", "goal", "\u200b\u2060\ufeff", "r",
                actor="ai", source_client="test", now=FIXED_NOW),
            "too_long": lambda: remember_decision(
                self.db, "app", "goal", "x" * 401, "r",
                actor="ai", source_client="test", now=FIXED_NOW),
            "path_not_allowed": lambda: remember_decision(
                self.db, "app", "goal", "s", "r",
                actor="ai", source_client="test", root=self.root,
                note_rel_path="/abs.md", now=FIXED_NOW),
            "target_not_found": lambda: remember_decision(
                self.db, "app", "goal", "s", "r",
                actor="ai", source_client="test", supersedes_id=999,
                now=FIXED_NOW),
            "receipt_not_found": lambda: remember_decision(
                self.db, "app", "goal", "s", "r",
                actor="ai", source_client="test",
                receipt_run_id="nope", out_dir=self.base, now=FIXED_NOW),
            "invalid_digest": lambda: remember_decision(
                self.db, "app", "goal", "s", "r",
                actor="ai", source_client="test",
                receipt_digest="zz", now=FIXED_NOW),
            "supersede_conflict": self._supersede_twice,
            "human_only": self._confirm_as_ai,
            "db_inside_root": lambda: recall_decisions(
                self.root / "memory.db", "app", root=self.root),
            "db_unusable": lambda: recall_decisions(
                self.base / "garbage.db", "app"),
            "db_version_unsupported": lambda: recall_decisions(
                self.base / "newer.db", "app"),
            "not_found": lambda: confirm_decision(self.db, 999, actor="human"),
            "out_exists": lambda: export_markdown(
                self.db, self.base / "blocked", root=self.root, lang="ja"),
            "invalid_dump": lambda: import_dump(
                self.db, self.bad_dump, actor="human"),
            "dump_version_unsupported": lambda: import_dump(
                self.db, self.newer_dump, actor="human"),
            "invalid_history": self._resume_with_a_bad_depth,
            "invalid_date": self._prune_with_a_bad_date,
            "entity_exists": lambda: rename_entity(
                self.db, "app", "app", actor="human"),
            "confirm_mismatch": lambda: forget_entity(
                self.db, "app", actor="human", confirm="other"),
        }

    def _supersede_twice(self):
        result = remember_decision(
            self.db, "app", "goal", "first", "first reason",
            actor="ai", source_client="test", now=FIXED_NOW,
        )
        remember_decision(
            self.db, "app", "goal", "second", "second reason",
            actor="ai", source_client="test", supersedes_id=result["decision_id"],
            now=FIXED_NOW,
        )
        remember_decision(
            self.db, "app", "goal", "third", "third reason",
            actor="ai", source_client="test", supersedes_id=result["decision_id"],
            now=FIXED_NOW,
        )

    def _confirm_as_ai(self):
        result = remember_decision(
            self.db, "app", "goal", "s", "r",
            actor="ai", source_client="test", now=FIXED_NOW,
        )
        confirm_decision(self.db, result["decision_id"], actor="ai")

    def _resume_with_a_bad_depth(self):
        resume_session(self.db, "app", history=RESUME_HISTORY_MAX + 1)

    def _prune_with_a_bad_date(self):
        prune_db(self.db, before="12/10", actor="human")

    def test_every_word_has_one_trigger(self):
        self.assertEqual(set(self.triggers), set(ERROR_WORDS))

    def test_every_word_is_raised_through_the_trigger(self):
        for word, trigger in sorted(self.triggers.items()):
            with self.assertRaises(RecallError) as caught:
                trigger()
            self.assertEqual(caught.exception.word, word, word)


class T06_CliExport(FixtureCase):
    """`sieve-recall export` rides the CLI with the same words."""

    def test_the_export_answers_the_files_ja(self):
        out = self.base / "out"
        proc = run(["export", "--db", self.db, "--out", out,
                    "--lang", "ja"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(
            proc.stdout,
            "判断 3 件、チェックポイント 1 件を 3 ファイルに書き出し\n"
            "index.md\n"
            "decisions/app.md\n"
            "checkpoints.md\n",
        )
        self.assertEqual((out / "decisions" / "app.md").read_bytes(),
                         GOLDEN_DECISIONS_APP_JA.encode("utf-8"))

    def test_the_json_answer(self):
        import json

        out = self.base / "out"
        proc = run(["export", "--db", self.db, "--out", out, "--json"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(
            json.loads(proc.stdout),
            {
                "status": "exported",
                "files": ["index.md", "decisions/app.md", "checkpoints.md"],
                "decisions": 3,
                "checkpoints": 1,
            },
        )

    def test_a_folder_with_content_answers_error_out_exists(self):
        out = self.base / "out"
        out.mkdir()
        (out / "keep.md").write_bytes(b"keep\n")
        proc = run(["export", "--db", self.db, "--out", out])
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stderr, "error out_exists\n")
        self.assertEqual(sorted(p.name for p in out.iterdir()), ["keep.md"])

    def test_the_database_folder_answers_error_path_not_allowed(self):
        proc = run(["export", "--db", self.db, "--out", self.base])
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stderr, "error path_not_allowed\n")

    def test_include_proposed_rides_the_cli(self):
        out = self.base / "out"
        proc = run(["export", "--db", self.db, "--out", out,
                    "--include-proposed", "--lang", "ja"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        text = (out / "decisions" / "app.md").read_text("utf-8")
        self.assertIn("## 提案中", text)
        self.assertIn(CAVEAT_BODY, text)
        self.assertNotIn(CAVEAT_BODY, (out / "checkpoints.md").read_text("utf-8"))


if __name__ == "__main__":
    unittest.main()
