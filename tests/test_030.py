"""Tests for Sieve Recall 0.8.0: the `changes` command answers what
was recorded since one point, and every answer the 0.7.0 wheel gave
stays byte for byte.

The fixtures ride the documented shapes: the `fx` fixture (the app
entity with the four decisions - the third replacing the second, the
fourth proposed - and the checkpoint that carries the third, and the
lib entity with one decision) and the `big` fixture (the eight
confirmed decisions, the two proposed ones, and the four open
checkpoints).  The documented changes answers ride the constants below
and must answer byte for byte.  The byte fixture rides the ordered CLI
steps; the bytes the published 0.7.0 wheel answered for the same
fixture and the same steps ride the `BYTES_070` constants.

Conventions:
    - One database per test, written under a temporary directory.
    - No test reads the clock (the `now` values ride the calls).
    - No test writes outside its temporary directory.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

import sieve_recall as recall
from sieve_recall import (
    CHANGES_LIMIT_MAX,
    ERROR_WORDS,
    RecallError,
    changes_since,
    render_changes_md,
    confirm_decision,
    remember_decision,
    save_checkpoint,
)


def build_fx(db):
    """The changes fixture: the app records, the checkpoint that
    carries the third decision, and the one lib record."""
    remember_decision(db, "app", "goal", "目的を決めた", "理由1",
                      actor="human", source_client="test",
                      now="2026-12-03T09:00:00Z")
    remember_decision(db, "app", "implementation", "古い方針", "理由2",
                      actor="human", source_client="test",
                      now="2026-12-03T10:00:00Z")
    remember_decision(db, "app", "implementation", "新しい方針", "理由3",
                      actor="human", source_client="test", supersedes_id=2,
                      now="2026-12-05T09:00:00Z")
    remember_decision(db, "app", "caveat", '注意: "引用" [括弧]', "理由4",
                      actor="ai", source_client="test",
                      now="2026-12-05T11:00:00Z")
    save_checkpoint(db, "app", "m1", "実装中", "検収", actor="human",
                    source_client="test", decision_ids=[3],
                    now="2026-12-06T09:00:00Z")
    remember_decision(db, "lib", "learning", "別の記録", "理由5",
                      actor="human", source_client="test",
                      now="2026-12-05T12:00:00Z")


def build_big(db):
    """The budget fixture: the eight confirmed decisions (the shared
    reason word), the two proposed AI decisions, and the four open
    human checkpoints."""
    specs = [("goal", "目的を決める"), ("context", "前提の整理"),
             ("implementation", "方針A"), ("implementation", "方針B"),
             ("caveat", "注意点1"), ("learning", "学び1"),
             ("implementation", "方針C"), ("goal", "目標2")]
    for i, (cat, summary) in enumerate(specs, 1):
        remember_decision(db, "big", cat, summary, "理由", actor="human",
                          source_client="fixture",
                          now="2026-12-03T%02d:00:00Z" % (8 + i))
    remember_decision(db, "big", "caveat", "提案1", "理由", actor="ai",
                      source_client="fixture",
                      now="2026-12-09T09:00:00Z")
    remember_decision(db, "big", "learning", "提案2", "理由", actor="ai",
                      source_client="fixture",
                      now="2026-12-09T10:00:00Z")
    for i in range(1, 9):
        confirm_decision(db, i, actor="human")
    save_checkpoint(db, "big", "h1", "状態1", "次1", actor="human",
                    source_client="fixture",
                    now="2026-12-04T09:00:00Z")
    save_checkpoint(db, "big", "h2", "状態2", "次2", actor="human",
                    source_client="fixture",
                    now="2026-12-05T09:00:00Z")
    save_checkpoint(db, "big", "h3", "状態3", "次3", actor="human",
                    source_client="fixture",
                    now="2026-12-06T09:00:00Z")
    save_checkpoint(db, "big", "now", "実装中", "検収", actor="human",
                    source_client="fixture", decision_ids=[3, 4, 5],
                    now="2026-12-08T09:00:00Z")


# The documented markdown answer of the C1 call, from the `Since` line
# on (the notice rides before it).
C1_MD = """Since: 2026-12-05

## app

- decision #3 implementation: 新しい方針 [confirmed] 2026-12-05
- decision #4 caveat: 注意: "引用" [括弧] [proposed] 2026-12-05
- checkpoint #1 m1: 実装中 / next: 検収 [confirmed] 2026-12-06

## lib

- decision #5 learning: 別の記録 [confirmed] 2026-12-05
"""

C1_JA = """以降: 2026-12-05

## app

- 判断 #3 implementation: 新しい方針 [確認済み] 2026-12-05
- 判断 #4 caveat: 注意: "引用" [括弧] [提案中] 2026-12-05
- 到達点 #1 m1: 実装中 / 次: 検収 [確認済み] 2026-12-06

## lib

- 判断 #5 learning: 別の記録 [確認済み] 2026-12-05
"""

NO_CHANGES_MD = """Since: 2026-12-07

(no changes)
"""

NO_CHANGES_JA = """以降: 2026-12-07

（変更なし）
"""

C3_MD = """Since: checkpoint #3 (2026-12-06T09:00:00Z)

## big

- checkpoint #4 now: 実装中 / next: 検収 [confirmed] 2026-12-08
- decision #9 caveat: 提案1 [proposed] 2026-12-09
- decision #10 learning: 提案2 [proposed] 2026-12-09
"""


class FixtureCase(unittest.TestCase):
    """One fresh database holding one fixture."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.folder = Path(self._td.name)
        self.db = str(self.folder / "memory.db")


class FxFixtureCase(FixtureCase):
    def setUp(self):
        super().setUp()
        build_fx(self.db)


def _digest(data):
    """The first 16 hexadecimal digits of the sha256 of one byte text."""
    return hashlib.sha256(data).hexdigest()[:16]


class ChangesLibraryTest(FxFixtureCase):
    """The library answers the documented changes values."""

    def test_c1_the_markdown_answers_the_measured_lines(self):
        result = changes_since(self.db, since_date="2026-12-05")
        md = render_changes_md(result, "en")
        self.assertEqual(md.split("\n", 2)[2], C1_MD)
        ja = render_changes_md(result, "ja")
        self.assertEqual(ja.split("\n", 2)[2], C1_JA)

    def test_c1_the_json_answers_the_measured_counts(self):
        result = changes_since(self.db, since_date="2026-12-05")
        self.assertEqual(result["counts"],
                         {"decisions": 3, "checkpoints": 1})
        self.assertEqual([e["entity"] for e in result["entities"]],
                         ["app", "lib"])
        self.assertEqual(result["truncated"], False)
        self.assertEqual(result["since"], {"date": "2026-12-05"})
        app = result["entities"][0]
        self.assertEqual(
            [item["id"] for item in app["decisions"]], [3, 4])
        self.assertEqual(app["checkpoints"][0]["session_label"], "m1")
        self.assertEqual(app["checkpoints"][0]["created_at"],
                         "2026-12-06T09:00:00Z")
        # the decision items ride the same fields the list items do,
        # with the created_at beside them
        self.assertEqual(
            sorted(app["decisions"][0].keys()),
            ["category", "created_at", "drift_status", "entity", "id",
             "note_rel_path", "reason", "receipt_digest", "review",
             "source_client", "summary", "superseded_by",
             "supersedes_id"])

    def test_c2_the_day_after_keeps_only_the_checkpoint(self):
        result = changes_since(self.db, entity="app",
                               since_date="2026-12-06")
        self.assertEqual(result["counts"],
                         {"decisions": 0, "checkpoints": 1})
        self.assertEqual(len(result["entities"]), 1)
        self.assertEqual(result["entities"][0]["checkpoints"][0]["id"], 1)

    def test_c2_the_empty_day_answers_no_changes(self):
        result = changes_since(self.db, entity="app",
                               since_date="2026-12-07")
        self.assertEqual(result["entities"], [])
        self.assertEqual(result["counts"],
                         {"decisions": 0, "checkpoints": 0})
        self.assertEqual(result["truncated"], False)
        md = render_changes_md(result, "en")
        self.assertEqual(md.split("\n", 2)[2], NO_CHANGES_MD)
        ja = render_changes_md(result, "ja")
        self.assertEqual(ja.split("\n", 2)[2], NO_CHANGES_JA)

    def test_c2_the_checkpoint_point_stays_out(self):
        result = changes_since(self.db, entity="app",
                               since_checkpoint=1)
        self.assertEqual(result["since"],
                         {"checkpoint": 1,
                          "created_at": "2026-12-06T09:00:00Z"})
        self.assertEqual(result["entities"], [])
        md = render_changes_md(result, "en")
        self.assertEqual(md.split("\n", 2)[2],
                         "Since: checkpoint #1"
                         " (2026-12-06T09:00:00Z)\n\n(no changes)\n")

    def test_the_point_arguments_are_checked(self):
        for kwargs in ({}, {"since_date": "2026-12-05",
                            "since_checkpoint": 1}):
            with self.assertRaises(ValueError):
                changes_since(self.db, **kwargs)


class BigChangesTest(FixtureCase):
    def setUp(self):
        super().setUp()
        build_big(self.db)

    def test_c3_the_checkpoint_point_answers_the_measured_rows(self):
        result = changes_since(self.db, entity="big",
                               since_checkpoint=3)
        self.assertEqual(result["counts"],
                         {"decisions": 2, "checkpoints": 1})
        self.assertEqual(result["since"],
                         {"checkpoint": 3,
                          "created_at": "2026-12-06T09:00:00Z"})
        md = render_changes_md(result, "en")
        self.assertEqual(md.split("\n", 2)[2], C3_MD)

    def test_c3_the_limit_keeps_the_newest_records(self):
        result = changes_since(self.db, entity="big",
                               since_date="2026-12-03", limit=2)
        self.assertEqual(result["truncated"], True)
        rows = [item for e in result["entities"]
                for item in e["decisions"] + e["checkpoints"]]
        # the rows ride the printed order: the older stamp first
        self.assertEqual([item["id"] for item in rows], [9, 10])
        # the counts name the whole record count, the cap left out
        self.assertEqual(result["counts"],
                         {"decisions": 10, "checkpoints": 4})

    def test_c3_the_plain_since_answers_every_record(self):
        result = changes_since(self.db, since_date="2026-12-03")
        self.assertEqual(result["counts"],
                         {"decisions": 10, "checkpoints": 4})
        self.assertEqual(result["truncated"], False)
        rows = [item for e in result["entities"]
                for item in e["decisions"] + e["checkpoints"]]
        self.assertEqual(len(rows), 14)
        for e in result["entities"]:
            stamps = [item["created_at"] for item in e["decisions"]]
            self.assertEqual(stamps, sorted(stamps))
            stamps = [item["created_at"] for item in e["checkpoints"]]
            self.assertEqual(stamps, sorted(stamps))

    def test_the_limit_range_is_checked(self):
        for limit in (0, CHANGES_LIMIT_MAX + 1):
            with self.assertRaises(RecallError) as caught:
                changes_since(self.db, since_date="2026-12-03",
                              limit=limit)
            self.assertEqual(caught.exception.word, "invalid_history")


class ChangesRefusalTest(FxFixtureCase):
    """The refusals ride the closed words and write nothing."""

    def _run(self, *argv):
        return subprocess.run(
            [sys.executable, "-m", "sieve_recall", *argv],
            capture_output=True, env=dict(os.environ), cwd=str(REPO))

    def test_the_refusals_ride_the_closed_words(self):
        cases = (
            (("changes", "--since", "2026-02-30", "--db", self.db),
             2, b"error invalid_date\n"),
            (("changes", "--since-checkpoint", "99", "--db", self.db),
             2, b"error target_not_found\n"),
            (("changes", "app", "--since", "2026-12-05",
              "--since-checkpoint", "1", "--db", self.db),
             2, b"error invalid_option\n"),
            (("changes", "app", "--db", self.db),
             2, b"error invalid_option\n"),
            (("changes", "--since", "2026-12-05", "--limit", "0",
              "--db", self.db), 2, b"error invalid_history\n"),
            (("changes", "--since", "2026-12-05", "--limit", "201",
              "--db", self.db), 2, b"error invalid_history\n"),
        )
        for argv, code, stderr in cases:
            proc = self._run(*argv)
            self.assertEqual(proc.returncode, code, argv)
            self.assertEqual(proc.stdout, b"", argv)
            self.assertEqual(proc.stderr, stderr, argv)
        self.assertIn("invalid_date", ERROR_WORDS)
        self.assertIn("target_not_found", ERROR_WORDS)
        self.assertIn("invalid_history", ERROR_WORDS)
        self.assertEqual(len(ERROR_WORDS), 24)

    def test_the_missing_db_answers_the_closed_word(self):
        missing = str(self.folder / "nx" / "none.db")
        proc = self._run("changes", "--since", "2026-12-05",
                         "--db", missing)
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stderr, b"error db_unusable\n")
        self.assertFalse((self.folder / "nx").exists())


class ChangesTrimTest(FxFixtureCase):
    """The body lines stay one line and cut at 60 code points."""

    def test_the_long_texts_are_trimmed(self):
        remember_decision(self.db, "app", "goal",
                          "要" * 70 + "\n二行目", "理由6",
                          actor="human", source_client="test",
                          now="2026-12-10T09:00:00Z")
        save_checkpoint(self.db, "app", "m2", "状" * 70, "次" * 70,
                        actor="human", source_client="test",
                        decision_ids=[4],
                        now="2026-12-10T10:00:00Z")
        md = render_changes_md(changes_since(self.db,
                                             since_date="2026-12-07"),
                               "en")
        self.assertIn("- decision #6 goal: " + "要" * 60
                      + "… [confirmed] 2026-12-10", md)
        self.assertIn("- checkpoint #2 m2: " + "状" * 60 + "… / next:"
                      " " + "次" * 60 + "… [confirmed] 2026-12-10", md)
        self.assertNotIn("二行目", md)

    def test_the_same_input_answers_the_same_bytes(self):
        first = render_changes_md(changes_since(self.db,
                                                since_date="2026-12-05"),
                                  "en")
        second = render_changes_md(changes_since(self.db,
                                                 since_date="2026-12-05"),
                                   "en")
        self.assertEqual(first, second)


class ChangesReadOnlyTest(FxFixtureCase):
    """The changes answer reads only."""

    def _run(self, *argv):
        return subprocess.run(
            [sys.executable, "-m", "sieve_recall", *argv],
            capture_output=True, env=dict(os.environ), cwd=str(REPO))

    def test_the_call_keeps_the_db_bytes(self):
        before = Path(self.db).read_bytes()
        for kwargs in ({}, {"limit": 5}, {"entity": "app"}):
            changes_since(self.db, since_date="2026-12-05", **kwargs)
        self.assertEqual(Path(self.db).read_bytes(), before)

    def test_the_cli_runs_are_byte_identical(self):
        before = Path(self.db).read_bytes()
        argv = ("changes", "--since", "2026-12-05", "--format", "md",
                "--lang", "en", "--db", self.db)
        first = self._run(*argv)
        second = self._run(*argv)
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(first.stdout, second.stdout)
        self.assertEqual(Path(self.db).read_bytes(), before)

    def test_the_ai_actor_answers_the_same_bytes(self):
        human = self._run("changes", "--since", "2026-12-05", "--db",
                          self.db)
        ai = self._run("changes", "--since", "2026-12-05", "--as", "ai",
                       "--db", self.db)
        self.assertEqual(human.returncode, 0, human.stderr)
        self.assertEqual(human.stdout, ai.stdout)

    def test_the_cli_answers_the_json_and_the_markdown(self):
        proc = self._run("changes", "--since", "2026-12-05", "--json",
                         "--db", self.db)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        answer = json.loads(proc.stdout.decode("utf-8"))
        self.assertEqual(answer["counts"],
                         {"decisions": 3, "checkpoints": 1})
        plain = self._run("changes", "--since", "2026-12-05", "--db",
                          self.db)
        self.assertEqual(plain.stdout, proc.stdout)
        md = self._run("changes", "--since", "2026-12-05", "--format",
                       "md", "--lang", "en", "--db", self.db)
        self.assertEqual(
            md.stdout,
            render_changes_md(answer, "en").encode("utf-8"))


def _build_bytes_fixture(db):
    """The byte fixture: five decisions (the fifth replacing the
    first), two checkpoints (the second proposed) and no note links."""
    remember_decision(db, "app", "goal", "決めの柱", "理由A",
                      actor="human", source_client="test",
                      now="2026-12-01T09:00:00Z")
    remember_decision(db, "app", "implementation", "単一モジュール",
                      "理由B", actor="ai", source_client="test",
                      now="2026-12-01T10:00:00Z")
    remember_decision(db, "app", "caveat", "DB は外へ", "理由C",
                      actor="human", source_client="test",
                      now="2026-12-02T09:00:00Z")
    remember_decision(db, "lib", "learning", "画面は最小", "理由D",
                      actor="human", source_client="test",
                      now="2026-12-02T10:00:00Z")
    save_checkpoint(db, "app", "m1", "実装中", "検収", actor="human",
                    source_client="test", decision_ids=[1, 3],
                    now="2026-12-03T09:00:00Z")
    save_checkpoint(db, "app", "m2", "設計中", "実装", actor="ai",
                    source_client="test", decision_ids=[2],
                    now="2026-12-03T10:00:00Z")
    remember_decision(db, "app", "goal", "決めの柱を更新", "理由E",
                      actor="human", source_client="test", supersedes_id=1,
                      now="2026-12-04T09:00:00Z")


# The ordered CLI steps the byte identity rides; the published 0.7.0
# wheel answered the same bytes for the same fixture and the same
# steps (the digests ride `BYTES_070`).
BYTE_STEPS = (
    ("recall_app", ("recall", "app", "--lang", "en", "--db", "@DB@")),
    ("recall_lib", ("recall", "lib", "--lang", "ja", "--db", "@DB@")),
    ("list", ("list", "--lang", "en", "--db", "@DB@")),
    ("list_lib", ("list", "--entity", "lib", "--review", "confirmed",
                  "--lang", "en", "--db", "@DB@")),
    ("show_d1", ("show", "decision", "1", "--lang", "en", "--db", "@DB@")),
    ("show_d5", ("show", "decision", "5", "--lang", "en", "--db", "@DB@")),
    ("show_c2", ("show", "checkpoint", "2", "--lang", "en",
                 "--db", "@DB@")),
    ("resume", ("resume", "app", "--lang", "en", "--db", "@DB@")),
    ("resume_m1", ("resume", "app", "m1", "--lang", "ja", "--db", "@DB@")),
    ("resume_md", ("resume", "app", "m2", "--format", "md", "--lang", "en",
                   "--db", "@DB@")),
    ("checkpoints", ("checkpoints", "--lang", "en", "--db", "@DB@")),
    ("checkpoints_open", ("checkpoints", "app", "--status", "open",
                          "--lang", "en", "--db", "@DB@")),
    ("audit", ("audit", "--lang", "en", "--db", "@DB@")),
    ("stats", ("stats", "--lang", "en", "--db", "@DB@")),
    ("entities", ("entities", "--lang", "en", "--db", "@DB@")),
    ("doctor", ("doctor", "--lang", "en", "--db", "@DB@")),
    ("check", ("check", "--lang", "en", "--db", "@DB@")),
    ("json_recall", ("recall", "app", "--json", "--db", "@DB@")),
    ("json_stats", ("stats", "--json", "--db", "@DB@")),
    ("json_show", ("show", "decision", "5", "--json", "--db", "@DB@")),
    ("err_show", ("show", "decision", "99", "--lang", "en",
                  "--db", "@DB@")),
    ("err_recall", ("recall", "nosuch", "--lang", "en", "--db", "@DB@")),
    ("err_category", ("remember", "app", "opinion", "s", "r",
                      "--lang", "en", "--db", "@DB@")),
    ("err_actor", ("confirm", "1", "--as", "ai", "--lang", "en",
                   "--db", "@DB@")),
    ("err_forget", ("forget", "999", "--lang", "en", "--db", "@DB@")),
    ("err_close", ("close", "99", "--lang", "en", "--db", "@DB@")),
    ("err_date", ("prune", "--before", "12/10", "--as", "human",
                  "--lang", "en", "--db", "@DB@")),
    ("err_prune_ai", ("prune", "--before", "2026-12-10", "--as", "ai",
                      "--lang", "en", "--db", "@DB@")),
    ("err_db", ("check", "--lang", "en", "--db", "@MISSING@")),
    ("err_empty", ("remember", "app", "goal", "", "r", "--lang", "en",
                   "--db", "@DB@")),
    ("dump", ("dump", "--out", "@DUMP@", "--lang", "en", "--db", "@DB@")),
    ("import", ("import", "@DUMP@", "--db", "@DB2@", "--as", "human",
                "--lang", "en")),
    ("export", ("export", "--out", "@EXP@", "--lang", "en",
                "--db", "@DB@")),
    ("backup", ("backup", "--out", "@BK@", "--lang", "en",
                "--db", "@DB@")),
    ("prune_dry", ("prune", "--before", "2026-12-10", "--as", "human",
                   "--lang", "en", "--db", "@DB@")),
    ("close_2", ("close", "2", "--as", "human", "--lang", "en",
                 "--db", "@DB@")),
    ("prune_apply", ("prune", "--before", "2026-12-10", "--apply",
                     "--as", "human", "--lang", "en", "--db", "@DB@")),
    ("cli_remember", ("remember", "app", "learning", "学び", "理由F",
                      "--as", "ai", "--lang", "en", "--db", "@DB@")),
    ("cli_checkpoint", ("checkpoint", "app", "m3", "状態3", "次3",
                        "--decision-ids", "5", "--as", "human",
                        "--lang", "en", "--db", "@DB@")),
    ("cli_confirm_d", ("confirm", "6", "--as", "human", "--lang", "en",
                       "--db", "@DB@")),
    ("cli_confirm_c", ("confirm", "1", "--as", "human", "--lang", "en",
                       "--db", "@DB@")),
    ("cli_forget", ("forget", "3", "--as", "human", "--lang", "en",
                    "--db", "@DB@")),
    ("cli_reopen", ("reopen", "1", "--as", "human", "--lang", "en",
                    "--db", "@DB@")),
    ("rename", ("rename-entity", "app", "applong", "--as", "human",
                "--lang", "en", "--db", "@DB@")),
    ("forget_entity", ("forget-entity", "applong", "--confirm", "applong",
                       "--as", "human", "--lang", "en", "--db", "@DB@")),
    ("entities_after", ("entities", "--lang", "en", "--db", "@DB@")),
    ("stats_after", ("stats", "--lang", "en", "--db", "@DB@")),
    ("check_after", ("check", "--lang", "en", "--db", "@DB@")),
    ("resume_budget", ("resume", "app", "m2", "--format", "md", "--lang",
                       "en", "--budget", "402", "--db", "@DB@")),
    ("err_budget_fmt", ("resume", "app", "--format", "json", "--budget",
                        "300", "--lang", "en", "--db", "@DB@")),
    ("overview", ("overview", "--json", "--db", "@DB@")),
    ("overview_md", ("overview", "--format", "md", "--lang", "en",
                     "--db", "@DB@")),
    ("err_changes_both", ("changes", "app", "--since", "2026-12-05",
                          "--since-checkpoint", "1", "--lang", "en",
                          "--db", "@DB@")),
    ("err_changes_neither", ("changes", "app", "--lang", "en",
                             "--db", "@DB@")),
)


# The (exit code, stdout digest, stderr digest) triples the published
# 0.7.0 wheel answered for the same fixture and the same ordered steps;
# the digests ride the first 16 hexadecimal digits of the sha256 of the
# UTF-8 bytes (measured against the PyPI wheel).
BYTES_070 = {
    "recall_app": (0, "9e8f3b4e342f6a87", "e3b0c44298fc1c14"),
    "recall_lib": (0, "85027cb8e18b519e", "e3b0c44298fc1c14"),
    "list": (0, "24ca83464681e09e", "e3b0c44298fc1c14"),
    "list_lib": (0, "607ece081a2a59d2", "e3b0c44298fc1c14"),
    "show_d1": (0, "1faa7769e63efd9f", "e3b0c44298fc1c14"),
    "show_d5": (0, "7d1697b60e367751", "e3b0c44298fc1c14"),
    "show_c2": (0, "0f6d70ad0439ff68", "e3b0c44298fc1c14"),
    "resume": (0, "67281abf6bca82af", "e3b0c44298fc1c14"),
    "resume_m1": (0, "afc3762cac5a3a11", "e3b0c44298fc1c14"),
    "resume_md": (0, "c4af40c05d74678b", "e3b0c44298fc1c14"),
    "checkpoints": (0, "d749519cbf58e79a", "e3b0c44298fc1c14"),
    "checkpoints_open": (0, "d749519cbf58e79a", "e3b0c44298fc1c14"),
    "audit": (0, "1fa11b4ada77ba64", "e3b0c44298fc1c14"),
    "stats": (0, "79280925c299777d", "e3b0c44298fc1c14"),
    "entities": (0, "a3777a53066528b8", "e3b0c44298fc1c14"),
    "doctor": (1, "c9153a16ddbae806", "e3b0c44298fc1c14"),
    "check": (0, "ae5068dcd8530c15", "e3b0c44298fc1c14"),
    "json_recall": (0, "cc35e03646910100", "e3b0c44298fc1c14"),
    "json_stats": (0, "123fda3db21a6a42", "e3b0c44298fc1c14"),
    "json_show": (0, "3d813d1faee639e2", "e3b0c44298fc1c14"),
    "err_show": (2, "e3b0c44298fc1c14", "521fda185d350374"),
    "err_recall": (0, "a5a72348d023a9ae", "e3b0c44298fc1c14"),
    "err_category": (2, "e3b0c44298fc1c14", "8728fe99cff7f16c"),
    "err_actor": (2, "e3b0c44298fc1c14", "61c36efa813ddcec"),
    "err_forget": (2, "e3b0c44298fc1c14", "521fda185d350374"),
    "err_close": (2, "e3b0c44298fc1c14", "521fda185d350374"),
    "err_date": (2, "e3b0c44298fc1c14", "3543ff4ea16e5720"),
    "err_prune_ai": (2, "e3b0c44298fc1c14", "61c36efa813ddcec"),
    "err_db": (2, "e3b0c44298fc1c14", "3dc608cd7152ce58"),
    "err_empty": (2, "e3b0c44298fc1c14", "cb1cae4ef8d362c3"),
    "dump": (0, "5900061dd2c70734", "e3b0c44298fc1c14"),
    "import": (0, "27d4134030aecc17", "e3b0c44298fc1c14"),
    "export": (0, "335272ae1467a140", "e3b0c44298fc1c14"),
    "backup": (0, "5e833ce647081baf", "e3b0c44298fc1c14"),
    "prune_dry": (0, "d4d93c492cc11cc9", "e3b0c44298fc1c14"),
    "close_2": (0, "7fd62941ff99ad7c", "e3b0c44298fc1c14"),
    "prune_apply": (0, "ab3bde8c34bab810", "e3b0c44298fc1c14"),
    "cli_remember": (0, "e3fd47ad5a2bf38f", "e3b0c44298fc1c14"),
    "cli_checkpoint": (0, "fa025ce0526a4ff9", "e3b0c44298fc1c14"),
    "cli_confirm_d": (0, "7c6ac0f337dbc648", "e3b0c44298fc1c14"),
    "cli_confirm_c": (0, "09a980de3c0591b2", "e3b0c44298fc1c14"),
    "cli_forget": (0, "73b9cba0b33392c0", "e3b0c44298fc1c14"),
    "cli_reopen": (0, "234fa1ba993914a6", "e3b0c44298fc1c14"),
    "rename": (0, "9e2ac4d68d43e0ac", "e3b0c44298fc1c14"),
    "forget_entity": (0, "9854bbc563685db3", "e3b0c44298fc1c14"),
    "entities_after": (0, "f3f3f9c55f9925b9", "e3b0c44298fc1c14"),
    "stats_after": (0, "e9fc8e118379d993", "e3b0c44298fc1c14"),
    "check_after": (0, "da70a6a4bc1e04fc", "e3b0c44298fc1c14"),
    "resume_budget": (0, "d54caa6629b475ca", "e3b0c44298fc1c14"),
    "err_budget_fmt": (2, "e3b0c44298fc1c14", "fbd67a1c83cacac3"),
    "overview": (0, "78777f361fa2fdb9", "e3b0c44298fc1c14"),
    "overview_md": (0, "b05ca77a0dca574d", "e3b0c44298fc1c14"),
    "err_changes_both": (2, "e3b0c44298fc1c14", "fbd67a1c83cacac3"),
    "err_changes_neither": (2, "e3b0c44298fc1c14", "fbd67a1c83cacac3"),
}


class ExistingBytesTest(FixtureCase):
    """The ordered steps answer the bytes the 0.7.0 wheel answered."""

    def setUp(self):
        super().setUp()
        _build_bytes_fixture(self.db)
        self.paths = {
            "@DB@": self.db,
            "@DB2@": str(self.folder / "other.db"),
            "@DUMP@": str(self.folder / "out" / "dump.json"),
            "@EXP@": str(self.folder / "handoff"),
            "@BK@": str(self.folder / "out" / "backup.db"),
            "@MISSING@": str(self.folder / "nx" / "m.db"),
        }

    def _run(self, argv):
        return subprocess.run(
            [sys.executable, "-m", "sieve_recall"]
            + [self.paths.get(part, part) for part in argv],
            capture_output=True, env=dict(os.environ), cwd=str(REPO))

    def test_the_steps_keep_the_070_bytes(self):
        for key, argv in BYTE_STEPS:
            proc = self._run(argv)
            expected = BYTES_070[key]
            self.assertEqual(
                proc.returncode, expected[0], (key, proc.stderr))
            self.assertEqual(
                _digest(proc.stdout), expected[1],
                (key, proc.stdout[:200]))
            self.assertEqual(
                _digest(proc.stderr), expected[2],
                (key, proc.stderr[:200]))
        # the missing database of the error steps created nothing
        self.assertFalse((self.folder / "nx").exists())
        # the dump, the export and the backup landed in their folders
        self.assertTrue((self.folder / "out" / "dump.json").is_file())
        self.assertTrue((self.folder / "handoff" / "index.md").is_file())
        self.assertTrue((self.folder / "out" / "backup.db").is_file())


class WheelTest(unittest.TestCase):
    """The installed wheel answers the changes values from `python -I`."""

    def test_the_wheel_answers_the_changes_values(self):
        work = Path(tempfile.mkdtemp(prefix="r08-wheel-"))
        try:
            proc = subprocess.run(
                [sys.executable, "-m", "pip", "wheel", "--no-deps",
                 "--no-build-isolation", "-w", str(work), str(REPO)],
                capture_output=True, encoding="utf-8")
            if proc.returncode != 0:
                self.skipTest("wheel build unavailable")
            wheels = sorted(work.glob("sieve_recall-*.whl"))
            if not wheels:
                self.skipTest("wheel not produced")
            wheel = wheels[0]
            with tempfile.TemporaryDirectory() as vd:
                venv_proc = subprocess.run(
                    [sys.executable, "-m", "venv", vd],
                    capture_output=True, encoding="utf-8")
                if venv_proc.returncode != 0:
                    self.skipTest("venv unavailable")
                py = Path(vd) / "bin" / "python"
                if not py.exists():
                    py = Path(vd) / "Scripts" / "python.exe"
                dep = subprocess.run(
                    [str(py), "-m", "pip", "install", "--quiet",
                     "--disable-pip-version-check", "sieve-redact>=0.14.0"],
                    capture_output=True, encoding="utf-8")
                if dep.returncode != 0:
                    self.skipTest("engine dependency unavailable")
                inst = subprocess.run(
                    [str(py), "-m", "pip", "install", "--no-deps",
                     "--no-index", str(wheel)],
                    capture_output=True, encoding="utf-8")
                if inst.returncode != 0:
                    self.skipTest("pip install failed")
                db = str(work / "memory.db")
                build_fx(db)
                probe = (
                    "import sys, json, subprocess\n"
                    "sys.stdout.reconfigure(encoding='utf-8')\n"
                    "import sieve_recall as r\n"
                    "db = %(db)r\n"
                    "answer = r.changes_since(db, since_date="
                    "'2026-12-05')\n"
                    "print(answer['counts']['decisions'],"
                    " answer['counts']['checkpoints'],"
                    " answer['truncated'])\n"
                    "print([e['entity'] for e in answer['entities']])\n"
                    "md = r.render_changes_md(answer, 'en')\n"
                    "print('- decision #3 implementation: 新しい方針"
                    " [confirmed] 2026-12-05' in md)\n"
                    "before = open(db, 'rb').read()\n"
                    "proc = subprocess.run([sys.executable, '-m',"
                    " 'sieve_recall', 'changes', '--since-checkpoint',"
                    " '1', '--db', db], capture_output=True)\n"
                    "print(proc.returncode,"
                    " b'(no changes)' not in proc.stdout,"
                    " b'db_unusable' not in proc.stderr)\n"
                    "bad = subprocess.run([sys.executable, '-m',"
                    " 'sieve_recall', 'changes', '--since',"
                    " '2026-02-30', '--db', db], capture_output=True)\n"
                    "print(bad.returncode, b'invalid_date' in bad.stderr)\n"
                    "print(open(db, 'rb').read() == before)\n"
                    % {"db": db}
                )
                run = subprocess.run(
                    [str(py), "-I", "-c", probe],
                    capture_output=True, encoding="utf-8")
                lines = run.stdout.strip().split("\n")
                self.assertEqual(lines[0], "3 1 False")
                self.assertEqual(lines[1], "['app', 'lib']")
                self.assertEqual(lines[2], "True")
                self.assertEqual(lines[3], "0 True True")
                self.assertEqual(lines[4], "2 True")
                self.assertEqual(lines[5], "True")
                self.assertEqual(run.returncode, 0, run.stderr)
        finally:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
