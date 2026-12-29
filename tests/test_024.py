"""Sieve Recall 0.3.0 — `backup_db`, `check_db` and the `backup` and
`check` commands.

What is fixed here:
  - `backup_db` copies one database into one new file through the
    SQLite online backup (mode 0600 on POSIX, missing parent folders
    are created, mode 0700 on POSIX), runs `PRAGMA integrity_check` on
    the copy and answers the copy's record counts.
  - An existing file at the target answers `out_exists` and nothing is
    written; the database itself and any path in the folder the
    database sits in answer `path_not_allowed`; a failure leaves no
    file behind.
  - The source is only read: its bytes are the same before and after.
  - `check_db` reports the integrity word, the schema version and the
    record counts, read-only.

Conventions:
    - One database per test, written under a temporary directory.
    - `now` is fixed; no test reads the clock.
"""

import hashlib
import json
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
    RecallError,
    backup_db,
    check_db,
    remember_decision,
)

_SCRIPT = REPO / "sieve_recall.py"
# the repo's own file rides when the tests run inside the checkout,
# the installed wheel rides when the file was copied out for a
# wheel check and the checkout is not there
CLI = ([sys.executable, str(_SCRIPT)] if _SCRIPT.exists()
       else [sys.executable, "-m", "sieve_recall"])

FIXED_NOW = lambda: "2026-01-02T03:04:05Z"  # noqa: E731


def expect_error(test, word, call, *args, **kwargs):
    with test.assertRaises(RecallError) as caught:
        call(*args, **kwargs)
    test.assertEqual(caught.exception.word, word)
    return caught.exception


def run(args, cwd):
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    return subprocess.run(CLI + [str(a) for a in args], capture_output=True,
                          encoding="utf-8", cwd=cwd, env=env)


class BackupCase(unittest.TestCase):
    """One fresh database per test."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.base = Path(self._td.name)
        self.db = str(self.base / "memory.db")
        for index in range(3):
            remember_decision(self.db, "app", "goal", f"s{index}", "r",
                              actor="human", source_client="test",
                              now=FIXED_NOW)
        from sieve_recall import save_checkpoint

        save_checkpoint(self.db, "app", "m1", "state", "action",
                        actor="human", source_client="test", now=FIXED_NOW)

    def digest(self, path):
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class T01_BackupFile(BackupCase):
    """The copy is one new tight file with the same records."""

    def test_the_copy_carries_the_counts(self):
        out = self.base / "b" / "m.db"
        result = backup_db(self.db, out)
        self.assertEqual(
            result,
            {"status": "backed_up", "integrity": "ok",
             "decisions": 3, "checkpoints": 1},
        )
        self.assertTrue(out.is_file())

    @unittest.skipUnless(os.name == "posix", "POSIX permissions only")
    def test_the_copy_is_0600_and_the_parent_0700(self):
        out = self.base / "b" / "m.db"
        backup_db(self.db, out)
        self.assertEqual(oct(os.stat(out).st_mode & 0o777), "0o600")
        self.assertEqual(oct(os.stat(out.parent).st_mode & 0o777), "0o700")

    def test_nested_parent_folders_are_created(self):
        out = self.base / "deep" / "nest" / "m.db"
        result = backup_db(self.db, out)
        self.assertEqual(result["status"], "backed_up")
        self.assertTrue(out.is_file())

    def test_the_copy_passes_check_and_holds_the_rows(self):
        out = self.base / "b" / "m.db"
        backup_db(self.db, out)
        self.assertEqual(
            check_db(out),
            {"integrity": "ok", "user_version": 1,
             "decisions": 3, "checkpoints": 1},
        )

    def test_the_source_bytes_stay_the_same(self):
        before = self.digest(self.db)
        backup_db(self.db, self.base / "b" / "m.db")
        backup_db(self.db, self.base / "b2" / "m.db")
        self.assertEqual(self.digest(self.db), before)


class T02_BackupRefusals(BackupCase):
    """The target: new only, never beside the database."""

    def test_an_existing_file_answers_out_exists(self):
        out = self.base / "b" / "m.db"
        out.parent.mkdir()
        out.write_bytes(b"keep\n")
        expect_error(self, "out_exists", backup_db, self.db, out)
        self.assertEqual(out.read_bytes(), b"keep\n")

    def test_an_existing_folder_answers_out_exists(self):
        side = self.base / "side"
        side.mkdir()
        out = side / "b"
        out.mkdir()
        expect_error(self, "out_exists", backup_db, self.db, out)

    def test_the_database_itself_is_refused(self):
        expect_error(self, "path_not_allowed", backup_db, self.db, self.db)

    def test_the_database_folder_is_refused(self):
        expect_error(self, "path_not_allowed", backup_db, self.db,
                     self.base / "copy.db")
        self.assertFalse((self.base / "copy.db").exists())

    def test_a_missing_database_is_refused_without_writing(self):
        missing = self.base / "nested" / "memory.db"
        out = self.base / "b" / "m.db"
        expect_error(self, "db_unusable", backup_db, missing, out)
        self.assertFalse(missing.exists())
        self.assertFalse(out.exists())

    def test_a_garbage_database_is_refused(self):
        garbage = self.base / "garbage.db"
        garbage.write_bytes(b"not a database\n" * 4)
        expect_error(self, "db_unusable", backup_db, garbage,
                     self.base / "b" / "m.db")

    def test_a_newer_database_is_refused(self):
        newer = self.base / "newer.db"
        remember_decision(newer, "app", "goal", "s", "r",
                          actor="human", source_client="test",
                          now=FIXED_NOW)
        conn = sqlite3.connect(str(newer))
        try:
            conn.execute("PRAGMA user_version = 2")
            conn.commit()
        finally:
            conn.close()
        expect_error(self, "db_version_unsupported", backup_db, newer,
                     self.base / "b" / "m.db")

    def test_no_temp_file_is_left_behind(self):
        out = self.base / "b" / "m.db"
        expect_error(self, "db_unusable", backup_db,
                     self.base / "garbage.db", out)
        self.assertFalse(out.parent.exists())


class T03_CheckDb(BackupCase):
    """`check_db` answers the integrity, the version and the counts."""

    def test_a_healthy_database(self):
        self.assertEqual(
            check_db(self.db),
            {"integrity": "ok", "user_version": 1,
             "decisions": 3, "checkpoints": 1},
        )

    def test_check_only_reads(self):
        before = self.digest(self.db)
        check_db(self.db)
        self.assertEqual(self.digest(self.db), before)

    def test_a_missing_database_is_refused_without_creating_it(self):
        missing = self.base / "nested" / "memory.db"
        expect_error(self, "db_unusable", check_db, missing)
        self.assertFalse(missing.exists())

    def test_a_garbage_database_is_refused(self):
        garbage = self.base / "garbage.db"
        garbage.write_bytes(b"not a database\n" * 4)
        expect_error(self, "db_unusable", check_db, garbage)

    def test_a_corrupt_copy_never_answers_ok(self):
        data = bytearray(Path(self.db).read_bytes())
        for index in range(4096, 4096 + 200):
            data[index] = 0xAB
        corrupt = self.base / "corrupt.db"
        corrupt.write_bytes(bytes(data))
        try:
            result = check_db(corrupt)
            self.assertNotEqual(result["integrity"], "ok")
        except RecallError as exc:
            self.assertEqual(exc.word, "db_unusable")


class T04_CliBackupAndCheck(BackupCase):
    """`sieve-recall backup` and `sieve-recall check` ride the CLI."""

    def test_the_backup_json_answer(self):
        out = self.base / "b" / "m.db"
        proc = run(["backup", "--db", self.db, "--out", out, "--json"],
                   self.base)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(
            json.loads(proc.stdout),
            {"status": "backed_up", "integrity": "ok",
             "decisions": 3, "checkpoints": 1},
        )
        self.assertTrue(out.is_file())

    def test_the_backup_human_answer(self):
        out = self.base / "b" / "m.db"
        proc = run(["backup", "--db", self.db, "--out", out,
                    "--lang", "ja"], self.base)
        self.assertEqual(
            proc.stdout,
            "判断 3 件、チェックポイント 1 件のバックアップを書き出し\n"
            "integrity ok\n",
        )

    def test_a_second_backup_answers_out_exists(self):
        out = self.base / "b" / "m.db"
        run(["backup", "--db", self.db, "--out", out], self.base)
        before = self.digest(out)
        proc = run(["backup", "--db", self.db, "--out", out], self.base)
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stderr, "error out_exists\n")
        self.assertEqual(self.digest(out), before)

    def test_the_database_folder_answers_path_not_allowed(self):
        proc = run(["backup", "--db", self.db,
                    "--out", self.base / "copy.db"], self.base)
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stderr, "error path_not_allowed\n")

    def test_the_check_json_answer(self):
        proc = run(["check", "--db", self.db, "--json"], self.base)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(
            json.loads(proc.stdout),
            {"integrity": "ok", "user_version": 1,
             "decisions": 3, "checkpoints": 1},
        )

    def test_the_check_human_answer(self):
        proc = run(["check", "--db", self.db, "--lang", "ja"], self.base)
        self.assertEqual(
            proc.stdout,
            "integrity ok\n"
            "user_version 1、判断 3 件、チェックポイント 1 件\n",
        )

    def test_a_missing_database_answers_db_unusable(self):
        proc = run(["check", "--db", self.base / "missing.db"], self.base)
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stderr, "error db_unusable\n")
        self.assertFalse((self.base / "missing.db").exists())


if __name__ == "__main__":
    unittest.main()
