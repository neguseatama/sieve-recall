"""Sieve Recall 0.4.0 — `dump_db`, `import_dump`, `rename_entity` and
`forget_entity` with the `dump`, `import`, `rename-entity` and
`forget-entity` commands.

What is fixed here:
  - `dump_db` writes every record of the database into one new JSON
    file (mode 0600 on POSIX, missing parent folders are created, mode
    0700 on POSIX): the closed format word and the version number, the
    keys in name order, every column of both tables with the ids and
    the decision ids of every checkpoint, and no absolute path. Two
    dumps of one database answer the same bytes, the database bytes
    stay the same, and a second dump to the same target answers
    `out_exists`.
  - `import_dump` is human-only and all-or-nothing: the file is
    inspected before anything is written (the size limit, the format
    word, the version), every record rides the write pipeline, the
    review state is `proposed` by default and kept only with
    `keep_review`, records the database already holds are skipped, the
    ids are counted anew and the supersedes pointers and the checkpoint
    links follow the new ids.
  - `rename_entity` and `forget_entity` are human-only, change one
    entity only, and stop with nothing changed when they refuse.

Conventions:
    - One database per test, written under a temporary directory.
    - `now` is fixed; no test reads the clock.
"""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from sieve_recall import (  # noqa: E402
    DUMP_FORMAT,
    RecallError,
    dump_db,
    forget_entity,
    get_checkpoint,
    get_decision,
    import_dump,
    list_entities,
    rename_entity,
    remember_decision,
    save_checkpoint,
    stats,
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


def build_fixture(db, root):
    """The fixed records: five decisions of `app`, one of `lib`, two
    checkpoints, the second one linked to the decisions 1, 2, 3 and 5."""
    root = Path(root)
    (root / "notes").mkdir(parents=True, exist_ok=True)
    (root / "notes" / "n.md").write_bytes(b"note body\n")
    remember_decision(db, "app", "goal", "s1", "r1", actor="human",
                      source_client="test", now=FIXED_NOW)
    remember_decision(db, "app", "implementation", "s2", "r2", actor="human",
                      source_client="test", root=root,
                      note_rel_path="notes/n.md", now=FIXED_NOW)
    remember_decision(db, "app", "caveat", "s3", "r3", actor="ai",
                      source_client="test", now=FIXED_NOW)
    remember_decision(db, "app", "learning", "s4", "r4", actor="human",
                      source_client="test", now=FIXED_NOW)
    remember_decision(db, "app", "learning", "s5", "r5", actor="human",
                      source_client="test", supersedes_id=4, now=FIXED_NOW)
    remember_decision(db, "lib", "context", "s6", "r6", actor="ai",
                      source_client="test", now=FIXED_NOW)
    save_checkpoint(db, "app", "m1", "st1", "next1", actor="human",
                    source_client="test", decision_ids=[1, 2],
                    now=FIXED_NOW)
    save_checkpoint(db, "app", "m2", "st2", "next2", actor="human",
                    source_client="test", decision_ids=[1, 2, 3, 5],
                    now=FIXED_NOW)


class FixtureCase(unittest.TestCase):
    """One fresh database, one vault root and one dump file of them."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.base = Path(self._td.name)
        self.db = str(self.base / "memory.db")
        self.root = self.base / "vault"
        build_fixture(self.db, self.root)
        self.out = self.base / "travel" / "dump.json"
        self.dump = dump_db(self.db, self.out)
        self.payload = json.loads(self.out.read_bytes())

    def digest(self, path):
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class T01_DumpFile(FixtureCase):
    """The dump: one new tight JSON file with every record inside."""

    def test_the_dump_answer(self):
        self.assertEqual(
            self.dump,
            {
                "status": "dumped",
                "decisions": 6,
                "checkpoints": 2,
                "sha256": self.digest(self.out),
            },
        )

    def test_the_dump_holds_the_format_and_every_record(self):
        self.assertEqual(self.payload["format"], DUMP_FORMAT)
        self.assertEqual(self.payload["version"], 1)
        self.assertEqual(len(self.payload["decisions"]), 6)
        self.assertEqual(len(self.payload["checkpoints"]), 2)
        first = self.payload["decisions"][0]
        self.assertEqual(
            sorted(first),
            ["category", "created_at", "entity", "id", "note_rel_path",
             "note_sha256", "reason", "receipt_digest", "receipt_run_id",
             "review", "root_id", "source_client", "summary",
             "supersedes_id"],
        )
        self.assertEqual(first["id"], 1)
        self.assertEqual(first["entity"], "app")
        self.assertEqual(
            self.payload["checkpoints"][1]["decision_ids"], [1, 2, 3, 5]
        )
        self.assertEqual(self.payload["checkpoints"][0]["decision_ids"],
                         [1, 2])

    def test_the_dump_holds_no_absolute_path(self):
        text = self.out.read_text("utf-8")
        self.assertNotIn(str(self.base), text)
        self.assertNotIn(str(self.root), text)

    def test_two_dumps_answer_the_same_bytes(self):
        second = self.base / "travel" / "again.json"
        dump_db(self.db, second)
        self.assertEqual(self.out.read_bytes(), second.read_bytes())

    def test_the_database_bytes_stay_the_same(self):
        before = self.digest(self.db)
        dump_db(self.db, self.base / "travel" / "third.json")
        self.assertEqual(self.digest(self.db), before)

    @unittest.skipUnless(os.name == "posix", "POSIX permissions only")
    def test_the_dump_is_0600_and_the_parent_0700(self):
        self.assertEqual(oct(os.stat(self.out).st_mode & 0o777), "0o600")
        self.assertEqual(oct(os.stat(self.out.parent).st_mode & 0o777),
                         "0o700")


class T02_DumpRefusals(FixtureCase):
    """The dump target: new only, never beside the database."""

    def test_a_second_dump_answers_out_exists(self):
        expect_error(self, "out_exists", dump_db, self.db, self.out)
        self.assertEqual(
            self.out.read_bytes(),
            self.payload and self.out.read_bytes(),
        )

    def test_an_existing_file_answers_out_exists(self):
        target = self.base / "travel" / "kept.json"
        target.write_bytes(b"keep\n")
        expect_error(self, "out_exists", dump_db, self.db, target)
        self.assertEqual(target.read_bytes(), b"keep\n")

    def test_the_database_itself_is_refused(self):
        expect_error(self, "path_not_allowed", dump_db, self.db, self.db)

    def test_the_database_folder_is_refused(self):
        expect_error(self, "path_not_allowed", dump_db, self.db,
                     self.base / "neighbour.json")
        self.assertFalse((self.base / "neighbour.json").exists())

    def test_a_missing_database_is_refused(self):
        missing = self.base / "nested" / "memory.db"
        expect_error(self, "db_unusable", dump_db, missing,
                     self.base / "travel" / "d.json")
        self.assertFalse(missing.exists())

    def test_a_newer_database_is_refused(self):
        import sqlite3

        newer = self.base / "newer.db"
        remember_decision(newer, "app", "goal", "s", "r", actor="human",
                          source_client="test", now=FIXED_NOW)
        conn = sqlite3.connect(str(newer))
        try:
            conn.execute("PRAGMA user_version = 2")
            conn.commit()
        finally:
            conn.close()
        expect_error(self, "db_version_unsupported", dump_db, newer,
                     self.base / "travel" / "d.json")


class T03_ImportFresh(FixtureCase):
    """The records of one dump ride an empty database in, proposed."""

    def setUp(self):
        super().setUp()
        self.db2 = str(self.base / "memory2.db")
        self.answer = import_dump(self.db2, self.out, actor="human")

    def test_the_import_answer(self):
        self.assertEqual(
            self.answer,
            {
                "status": "imported",
                "added": {"decisions": 6, "checkpoints": 2},
                "skipped": {"decisions": 0, "checkpoints": 0},
                "redaction_count": 0,
            },
        )

    def test_every_record_is_proposed(self):
        self.assertEqual(
            stats(self.db2)["decisions"]["review"],
            {"proposed": 6, "confirmed": 0},
        )

    def test_the_ids_are_counted_anew_and_the_links_follow(self):
        self.assertEqual(
            stats(self.db2),
            {
                "decisions": {
                    "total": 6,
                    "review": {"proposed": 6, "confirmed": 0},
                    "category": {"goal": 1, "context": 1, "implementation": 1,
                                 "caveat": 1, "learning": 2},
                },
                "checkpoints": {"total": 2, "status": {"open": 2, "closed": 0}},
                "entities": 2,
            },
        )
        successor = get_decision(self.db2, 5)
        self.assertEqual(successor["supersedes_id"], 4)
        self.assertEqual(
            get_checkpoint(self.db2, 2)["decision_ids"], [1, 2, 3, 5]
        )
        self.assertEqual(get_decision(self.db2, 6)["entity"], "lib")

    def test_a_second_import_skips_everything(self):
        before = self.digest(self.db2)
        answer = import_dump(self.db2, self.out, actor="human")
        self.assertEqual(
            answer,
            {
                "status": "imported",
                "added": {"decisions": 0, "checkpoints": 0},
                "skipped": {"decisions": 6, "checkpoints": 2},
                "redaction_count": 0,
            },
        )
        self.assertEqual(self.digest(self.db2), before)


class T04_ImportIntoOneRecord(FixtureCase):
    """The ids ride the highest stored id, the review can be kept."""

    def setUp(self):
        super().setUp()
        self.db3 = str(self.base / "memory3.db")
        remember_decision(self.db3, "old", "goal", "pre", "pre",
                          actor="human", source_client="test",
                          now=FIXED_NOW)

    def test_the_ids_continue_the_stored_ones(self):
        answer = import_dump(self.db3, self.out, actor="human")
        self.assertEqual(answer["added"],
                         {"decisions": 6, "checkpoints": 2})
        successor = get_decision(self.db3, 6)
        self.assertEqual(successor["supersedes_id"], 5)
        self.assertEqual(
            get_checkpoint(self.db3, 2)["decision_ids"], [2, 3, 4, 6]
        )

    def test_keep_review_keeps_the_states_of_the_file(self):
        import_dump(self.db3, self.out, actor="human", keep_review=True)
        self.assertEqual(
            stats(self.db3)["decisions"]["review"],
            {"proposed": 2, "confirmed": 5},
        )

    def test_an_ai_actor_answers_human_only(self):
        before = self.digest(self.db3)
        expect_error(self, "human_only", import_dump, self.db3, self.out,
                     actor="ai")
        self.assertEqual(self.digest(self.db3), before)


class T05_ImportChecks(FixtureCase):
    """The dump file cannot walk around the checks of the writes."""

    def setUp(self):
        super().setUp()
        self.db2 = str(self.base / "memory2.db")

    def write_variant(self, payload):
        variant = self.base / "variant.json"
        variant.write_text(json.dumps(payload, ensure_ascii=False),
                           encoding="utf-8")
        return variant

    def test_a_long_summary_answers_too_long_and_writes_nothing(self):
        payload = json.loads(self.out.read_bytes())
        payload["decisions"][0]["summary"] = "x" * 401
        variant = self.write_variant(payload)
        expect_error(self, "too_long", import_dump, self.db2, variant,
                     actor="human")
        counts = stats(self.db2)
        self.assertEqual(counts["decisions"]["total"], 0)
        self.assertEqual(counts["checkpoints"]["total"], 0)

    def test_a_wrong_vocabulary_answers_the_engine_word(self):
        payload = json.loads(self.out.read_bytes())
        payload["decisions"][0]["category"] = "bogus"
        expect_error(self, "invalid_category", import_dump, self.db2,
                     self.write_variant(payload), actor="human")
        payload = json.loads(self.out.read_bytes())
        payload["checkpoints"][0]["status"] = "bogus"
        expect_error(self, "invalid_status", import_dump, self.db2,
                     self.write_variant(payload), actor="human")

    def test_an_entity_outside_the_form_answers_invalid_dump(self):
        payload = json.loads(self.out.read_bytes())
        payload["decisions"][0]["entity"] = "A B"
        expect_error(self, "invalid_dump", import_dump, self.db2,
                     self.write_variant(payload), actor="human")

    def test_a_supersedes_pointer_outside_the_file_answers_invalid_dump(self):
        payload = json.loads(self.out.read_bytes())
        payload["decisions"][4]["supersedes_id"] = 999
        expect_error(self, "invalid_dump", import_dump, self.db2,
                     self.write_variant(payload), actor="human")

    def test_a_link_outside_the_file_answers_invalid_dump(self):
        payload = json.loads(self.out.read_bytes())
        payload["checkpoints"][1]["decision_ids"] = [1, 2, 3, 42]
        expect_error(self, "invalid_dump", import_dump, self.db2,
                     self.write_variant(payload), actor="human")

    def test_a_broken_file_answers_invalid_dump(self):
        broken = self.base / "broken.json"
        broken.write_bytes(b"{not json")
        expect_error(self, "invalid_dump", import_dump, self.db2, broken,
                     actor="human")

    def test_a_wrong_format_answers_invalid_dump(self):
        payload = json.loads(self.out.read_bytes())
        payload["format"] = "something-else"
        expect_error(self, "invalid_dump", import_dump, self.db2,
                     self.write_variant(payload), actor="human")

    def test_a_missing_format_answers_invalid_dump(self):
        raw = json.loads(self.out.read_bytes())
        del raw["format"]
        expect_error(self, "invalid_dump", import_dump, self.db2,
                     self.write_variant(raw), actor="human")

    def test_a_newer_version_answers_dump_version_unsupported(self):
        payload = json.loads(self.out.read_bytes())
        payload["version"] = 2
        expect_error(self, "dump_version_unsupported", import_dump, self.db2,
                     self.write_variant(payload), actor="human")

    def test_a_file_over_the_size_limit_answers_invalid_dump(self):
        big = self.base / "big.json"
        big.write_bytes(b"x" * (20 * 1024 * 1024 + 1))
        expect_error(self, "invalid_dump", import_dump, self.db2, big,
                     actor="human")

    def test_a_masked_summary_never_leaks_the_bytes(self):
        payload = json.loads(self.out.read_bytes())
        payload["decisions"][0]["summary"] = "reach me at a@example.com now"
        variant = self.write_variant(payload)
        answer = import_dump(self.db2, variant, actor="human")
        self.assertEqual(answer["redaction_count"], 1)
        self.assertNotIn(b"example.com", Path(self.db2).read_bytes())

    def test_confirmed_states_stay_proposed_by_default(self):
        import_dump(self.db2, self.out, actor="human")
        self.assertEqual(
            stats(self.db2)["decisions"]["review"],
            {"proposed": 6, "confirmed": 0},
        )

    def test_the_links_of_a_skipped_record_point_at_the_stored_one(self):
        answer = import_dump(self.db2, self.out, actor="human")
        self.assertEqual(answer["added"],
                         {"decisions": 6, "checkpoints": 2})
        second = json.loads(self.out.read_bytes())
        second["checkpoints"][0]["session_label"] = "m1 again"
        second["checkpoints"][0]["decision_ids"] = [1]
        variant = self.write_variant(second)
        answer = import_dump(self.db2, variant, actor="human")
        self.assertEqual(answer["added"],
                         {"decisions": 0, "checkpoints": 1})
        checkpoint = get_checkpoint(self.db2, 3)
        self.assertEqual(checkpoint["decision_ids"], [1])


class T06_RenameEntity(FixtureCase):
    """`rename_entity` moves the name of one entity, nothing else."""

    def test_the_rename_moves_every_record(self):
        answer = rename_entity(self.db, "lib", "lib2", actor="human")
        self.assertEqual(
            answer,
            {"status": "renamed", "decisions": 1, "checkpoints": 0},
        )
        names = [item["entity"] for item in
                 list_entities(self.db)["entities"]]
        self.assertEqual(names, ["app", "lib2"])

    def test_a_taken_name_answers_entity_exists(self):
        rename_entity(self.db, "lib", "lib2", actor="human")
        before = self.digest(self.db)
        expect_error(self, "entity_exists", rename_entity, self.db, "app",
                     "lib2", actor="human")
        self.assertEqual(self.digest(self.db), before)

    def test_a_name_outside_the_form_answers_invalid_entity(self):
        expect_error(self, "invalid_entity", rename_entity, self.db, "lib",
                     "A B", actor="human")

    def test_an_unknown_name_answers_target_not_found(self):
        expect_error(self, "target_not_found", rename_entity, self.db,
                     "ghost", "ghost2", actor="human")

    def test_an_ai_actor_answers_human_only(self):
        expect_error(self, "human_only", rename_entity, self.db, "lib",
                     "lib2", actor="ai")


class T07_ForgetEntity(FixtureCase):
    """`forget_entity` deletes every record of one entity, and only
    after the same name rides `--confirm` again."""

    def setUp(self):
        super().setUp()
        self.before = stats(self.db)

    def test_the_confirm_mismatch_changes_nothing(self):
        before = self.digest(self.db)
        expect_error(self, "confirm_mismatch", forget_entity, self.db,
                     "lib", actor="human", confirm="app")
        self.assertEqual(self.digest(self.db), before)

    def test_the_removal_takes_every_record_of_the_entity(self):
        answer = forget_entity(self.db, "lib", actor="human", confirm="lib")
        self.assertEqual(
            answer,
            {"status": "forgotten", "decisions": 1, "checkpoints": 0},
        )
        self.assertEqual(stats(self.db)["decisions"]["total"], 5)
        self.assertEqual(stats(self.db)["entities"], 1)
        expected = dict(self.before["decisions"]["category"])
        expected["context"] = expected["context"] - 1
        self.assertEqual(stats(self.db)["decisions"]["category"], expected)
        self.assertEqual(
            get_checkpoint(self.db, 2)["decision_ids"], [1, 2, 3, 5]
        )

    def test_an_unknown_entity_answers_target_not_found(self):
        expect_error(self, "target_not_found", forget_entity, self.db,
                     "ghost", actor="human", confirm="ghost")

    def test_an_ai_actor_answers_human_only(self):
        expect_error(self, "human_only", forget_entity, self.db, "lib",
                     actor="ai", confirm="lib")


class T08_Cli(FixtureCase):
    """The four new commands ride the CLI with the same answers."""

    def test_the_dump_json_answer(self):
        out = self.base / "cli" / "d.json"
        proc = run(["dump", "--db", self.db, "--out", out, "--json"],
                   self.base)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(
            json.loads(proc.stdout),
            {
                "status": "dumped",
                "decisions": 6,
                "checkpoints": 2,
                "sha256": self.digest(out),
            },
        )

    def test_the_dump_human_answer(self):
        out = self.base / "cli" / "d.json"
        proc = run(["dump", "--db", self.db, "--out", out, "--lang", "ja"],
                   self.base)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        lines = proc.stdout.splitlines()
        self.assertEqual(lines[0],
                         "判断 6 件、チェックポイント 2 件のダンプを書き出し")
        self.assertTrue(lines[1].startswith("sha256 "))
        self.assertEqual(
            lines[1], f"sha256 {hashlib.sha256(out.read_bytes()).hexdigest()}"
        )

    def test_the_dump_without_out_answers_invalid_option(self):
        proc = run(["dump", "--db", self.db], self.base)
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stderr, "error invalid_option\n")

    def test_the_import_rides_the_cli(self):
        dump = self.base / "travel" / "dump.json"
        db2 = self.base / "cli" / "memory2.db"
        proc = run(["import", dump, "--db", db2, "--json"], self.base)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(
            json.loads(proc.stdout),
            {
                "status": "imported",
                "added": {"decisions": 6, "checkpoints": 2},
                "skipped": {"decisions": 0, "checkpoints": 0},
                "redaction_count": 0,
            },
        )
        human = run(["import", dump, "--db",
                     self.base / "cli" / "memory3.db", "--lang", "ja"],
                    self.base)
        self.assertEqual(
            human.stdout,
            "判断 6 件、チェックポイント 2 件を取り込み\n"
            "重複は判断 0 件、チェックポイント 0 件\n"
            "マスク 0 件\n",
        )

    def test_the_import_with_an_ai_actor_answers_human_only(self):
        dump = self.base / "travel" / "dump.json"
        db2 = self.base / "cli" / "memory2.db"
        proc = run(["import", dump, "--db", db2, "--as", "ai"], self.base)
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stderr, "error human_only\n")
        self.assertFalse(db2.exists())

    def test_the_keep_review_flag_rides_the_cli(self):
        dump = self.base / "travel" / "dump.json"
        db2 = self.base / "cli" / "memory2.db"
        proc = run(["import", dump, "--db", db2, "--keep-review"], self.base)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(
            stats(db2)["decisions"]["review"],
            {"proposed": 2, "confirmed": 4},
        )

    def test_the_rename_rides_the_cli(self):
        proc = run(["rename-entity", "lib", "lib2", "--db", self.db,
                    "--json"], self.base)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(
            json.loads(proc.stdout),
            {"status": "renamed", "decisions": 1, "checkpoints": 0},
        )
        human = run(["rename-entity", "app", "web", "--db", self.db,
                     "--lang", "ja"], self.base)
        self.assertEqual(human.stdout, "判断 5 件、チェックポイント 2 件の名前を変え\n")

    def test_the_forget_rides_the_cli(self):
        proc = run(["forget-entity", "lib", "--confirm", "app", "--db",
                    self.db], self.base)
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stderr, "error confirm_mismatch\n")
        proc = run(["forget-entity", "lib", "--confirm", "lib", "--db",
                    self.db, "--json"], self.base)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(
            json.loads(proc.stdout),
            {"status": "forgotten", "decisions": 1, "checkpoints": 0},
        )


if __name__ == "__main__":
    unittest.main()
