"""Sieve Recall 0.1.0 — the closed vocabularies and the database mechanics.

What is fixed here:
  - The vocabulary constants and the limits ride the module exactly as
    documented.
  - A new database carries user_version 1, exactly three tables, the WAL
    journal mode, and (POSIX) the 0700 folder and the 0600 file.
  - A database inside the vault root is refused, a file that is not a
    database is refused, and a database of a newer version is refused.
  - `created_at` follows the fixed `YYYY-MM-DDTHH:MM:SSZ` form, from a
    fixed string or a fixed datetime.

Conventions:
    - One database per test, written under a temporary directory.
    - No test measures time and compares it; `now` is fixed.
"""

import os
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

import sieve_recall  # noqa: E402
from sieve_recall import (  # noqa: E402
    ACTORS,
    CHECKPOINT_STATUSES,
    DECISION_CATEGORIES,
    DEFAULT_DB_PATH,
    DRIFT_STATES,
    ERROR_WORDS,
    MAX_DUMP_BYTES,
    MAX_LABEL_CHARS,
    MAX_QUERY_CHARS,
    MAX_RECALL_ITEMS,
    MAX_TEXT_CHARS,
    REVIEW_STATES,
    USER_VERSION,
    RecallError,
    list_entities,
    list_checkpoints,
    recall_decisions,
    remember_decision,
)

FIXED_NOW = lambda: "2026-01-02T03:04:05Z"  # noqa: E731


def expect_error(test, word, call, *args, **kwargs):
    with test.assertRaises(RecallError) as caught:
        call(*args, **kwargs)
    test.assertEqual(caught.exception.word, word)
    return caught.exception


class T01_VocabularyConstants(unittest.TestCase):
    """The closed words and the limits ride the module as constants."""

    def test_decision_categories(self):
        self.assertEqual(
            DECISION_CATEGORIES,
            ("goal", "context", "implementation", "caveat", "learning"),
        )

    def test_checkpoint_statuses(self):
        self.assertEqual(CHECKPOINT_STATUSES, ("open", "closed"))

    def test_review_states(self):
        self.assertEqual(REVIEW_STATES, ("proposed", "confirmed"))

    def test_drift_states(self):
        self.assertEqual(
            DRIFT_STATES,
            ("fresh", "modified", "missing", "unlinked", "unverified"),
        )

    def test_actors(self):
        self.assertEqual(ACTORS, ("ai", "human"))

    def test_error_words(self):
        self.assertEqual(
            ERROR_WORDS,
            (
                "invalid_category",
                "invalid_review",
                "invalid_status",
                "invalid_entity",
                "invalid_actor",
                "empty_text",
                "too_long",
                "path_not_allowed",
                "target_not_found",
                "receipt_not_found",
                "invalid_digest",
                "supersede_conflict",
                "human_only",
                "db_inside_root",
                "db_unusable",
                "db_version_unsupported",
                "not_found",
                "out_exists",
                "invalid_dump",
                "dump_version_unsupported",
                "entity_exists",
                "confirm_mismatch",
                "invalid_history",
                "invalid_date",
            ),
        )

    def test_limits(self):
        self.assertEqual(MAX_TEXT_CHARS, 400)
        self.assertEqual(MAX_QUERY_CHARS, 100)
        self.assertEqual(MAX_LABEL_CHARS, 100)
        self.assertEqual(MAX_RECALL_ITEMS, 100)
        self.assertEqual(MAX_DUMP_BYTES, 20 * 1024 * 1024)

    def test_user_version(self):
        self.assertEqual(USER_VERSION, 1)

    def test_default_db_path(self):
        self.assertEqual(
            DEFAULT_DB_PATH, Path.home() / ".sieve-tray" / "memory.db"
        )

    def test_module_version(self):
        self.assertEqual(sieve_recall.__version__, "0.10.0")


class T02_NewDatabase(unittest.TestCase):
    """A new database: one version, three tables, WAL, tight permissions."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.db = str(Path(self._td.name) / "nested" / "memory.db")

    def _write_one(self):
        return remember_decision(
            self.db, "proj-1", "goal", "s", "r",
            actor="ai", source_client="test", now=FIXED_NOW,
        )

    @unittest.skipUnless(os.name == "posix", "POSIX permissions only")
    def test_folder_and_file_permissions(self):
        self._write_one()
        folder = Path(self.db).parent
        self.assertEqual(folder.stat().st_mode & 0o777, 0o700)
        self.assertEqual(Path(self.db).stat().st_mode & 0o777, 0o600)

    def test_user_version_and_three_tables(self):
        self._write_one()
        conn = sqlite3.connect(self.db)
        try:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            names = sorted(
                row[0] for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            )
            mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(version, 1)
        self.assertEqual(
            names, ["checkpoint_decisions", "checkpoints", "decisions"]
        )
        self.assertEqual(mode, "wal")

    def test_no_json_array_columns(self):
        self._write_one()
        conn = sqlite3.connect(self.db)
        try:
            columns = {
                row[1] for row in conn.execute("PRAGMA table_info(decisions)")
            }
        finally:
            conn.close()
        self.assertNotIn("decision_ids", columns)

    def test_read_on_a_missing_database_creates_it(self):
        # 0.5.0: the read answers the empty shape and creates nothing
        result = recall_decisions(self.db, "proj-1")
        self.assertEqual(result, {"total": 0, "items": []})
        self.assertFalse(Path(self.db).exists())
        self.assertFalse(Path(self.db).parent.exists())


class T03_DatabaseInsideRoot(unittest.TestCase):
    """A database path inside the vault root is refused."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.root = Path(self._td.name) / "vault"
        self.root.mkdir()

    def test_remember_refuses_a_database_inside_the_root(self):
        expect_error(
            self, "db_inside_root", remember_decision,
            self.root / "memory.db", "proj-1", "goal", "s", "r",
            actor="ai", source_client="test", root=self.root, now=FIXED_NOW,
        )
        expect_error(
            self, "db_inside_root", remember_decision,
            self.root / "deep" / "memory.db", "proj-1", "goal", "s", "r",
            actor="ai", source_client="test", root=self.root, now=FIXED_NOW,
        )

    def test_recall_refuses_a_database_inside_the_root(self):
        expect_error(
            self, "db_inside_root", recall_decisions,
            self.root / "memory.db", "proj-1", root=self.root,
        )

    def test_a_database_beside_the_root_is_accepted(self):
        outside = Path(self._td.name) / "memory.db"
        result = remember_decision(
            outside, "proj-1", "goal", "s", "r",
            actor="ai", source_client="test", root=self.root, now=FIXED_NOW,
        )
        self.assertEqual(result["status"], "recorded")

    def test_the_root_folder_itself_is_refused(self):
        expect_error(
            self, "db_inside_root", recall_decisions,
            self.root, "proj-1", root=self.root,
        )


class T04_UnusableDatabase(unittest.TestCase):
    """A file that is not a SQLite database is refused."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.db = Path(self._td.name) / "memory.db"
        self.db.write_bytes(b"this is not a database file at all\n" * 4)

    def test_remember_refuses_garbage(self):
        expect_error(
            self, "db_unusable", remember_decision,
            self.db, "proj-1", "goal", "s", "r",
            actor="ai", source_client="test", now=FIXED_NOW,
        )

    def test_recall_refuses_garbage(self):
        expect_error(self, "db_unusable", recall_decisions, self.db, "proj-1")

    def test_a_folder_in_place_of_the_file_is_refused(self):
        folder = Path(self._td.name) / "folder.db"
        folder.mkdir()
        expect_error(self, "db_unusable", recall_decisions, folder, "proj-1")


class T05_NewerDatabaseVersion(unittest.TestCase):
    """A database of a newer version is not read."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.db = Path(self._td.name) / "memory.db"
        remember_decision(
            str(self.db), "proj-1", "goal", "s", "r",
            actor="ai", source_client="test", now=FIXED_NOW,
        )
        conn = sqlite3.connect(str(self.db))
        try:
            conn.execute("PRAGMA user_version = 2")
            conn.commit()
        finally:
            conn.close()

    def test_remember_refuses_a_newer_version(self):
        expect_error(
            self, "db_version_unsupported", remember_decision,
            self.db, "proj-1", "goal", "s2", "r2",
            actor="ai", source_client="test", now=FIXED_NOW,
        )

    def test_recall_refuses_a_newer_version(self):
        expect_error(self, "db_version_unsupported", recall_decisions,
                     self.db, "proj-1")


class T06_CreatedAt(unittest.TestCase):
    """`created_at` carries the fixed UTC form from the injected time."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.db = str(Path(self._td.name) / "memory.db")

    def _created_at(self, entity):
        conn = sqlite3.connect(self.db)
        try:
            return conn.execute(
                "SELECT created_at FROM decisions WHERE entity = ?",
                (entity,),
            ).fetchone()[0]
        finally:
            conn.close()

    def test_fixed_string_time(self):
        remember_decision(
            self.db, "proj-1", "goal", "s", "r",
            actor="ai", source_client="test",
            now=lambda: "2026-03-04T05:06:07Z",
        )
        self.assertEqual(self._created_at("proj-1"), "2026-03-04T05:06:07Z")

    def test_fixed_datetime(self):
        stamp = datetime(2026, 5, 6, 7, 8, 9, tzinfo=timezone.utc)
        remember_decision(
            self.db, "proj-2", "goal", "s", "r",
            actor="ai", source_client="test", now=lambda: stamp,
        )
        self.assertEqual(self._created_at("proj-2"), "2026-05-06T07:08:09Z")

    def test_default_time_form(self):
        remember_decision(
            self.db, "proj-3", "goal", "s", "r",
            actor="ai", source_client="test",
        )
        self.assertRegex(
            self._created_at("proj-3"), r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z"
        )

    def test_checkpoints_carry_the_same_form(self):
        import sieve_recall

        sieve_recall.save_checkpoint(
            self.db, "proj-4", "day-1", "state", "action",
            actor="ai", source_client="test",
            now=lambda: "2026-02-03T04:05:06Z",
        )
        conn = sqlite3.connect(self.db)
        try:
            row = conn.execute(
                "SELECT created_at, status FROM checkpoints"
            ).fetchone()
        finally:
            conn.close()
        self.assertEqual(row, ("2026-02-03T04:05:06Z", "open"))


class T07_EntityValidation(unittest.TestCase):
    """The entity form is `^[a-z0-9][a-z0-9-]{0,62}$`."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.db = str(Path(self._td.name) / "memory.db")

    def _remember(self, entity):
        return remember_decision(
            self.db, entity, "goal", "s", "r",
            actor="ai", source_client="test", now=FIXED_NOW,
        )

    def test_accepted_forms(self):
        for entity in ("a", "proj-1", "0start", "x" * 63):
            self.assertEqual(self._remember(entity)["status"], "recorded")

    def test_rejected_forms(self):
        for entity in ("", "-lead", "_lead", "UPPER", "has space", "x" * 64,
                       "dot.name", "slash/name"):
            expect_error(self, "invalid_entity", self._remember, entity)

    def test_non_string_entity(self):
        expect_error(self, "invalid_entity", self._remember, None)
        expect_error(self, "invalid_entity", self._remember, 12)


class T08_ListingsOnAnEmptyDatabase(unittest.TestCase):
    """The listings answer empty shapes on a fresh database."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.db = str(Path(self._td.name) / "memory.db")

    def test_empty_listings(self):
        self.assertEqual(list_checkpoints(self.db), {"checkpoints": []})
        self.assertEqual(list_entities(self.db), {"entities": []})


if __name__ == "__main__":
    unittest.main()
