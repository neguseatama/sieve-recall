"""Tests for Sieve Recall 0.7.0: the resume answers within a budget,
the overview answers every entity's present state on one screen, and
every answer the 0.6.0 wheel gave stays byte for byte.

The budget fixture rides the documented shape: the eight
human-confirmed decisions sharing one reason word, the two proposed AI
decisions, and the four open human checkpoints (`h1`-`h3`, then `now`
carrying decisions 3-5).  The documented budget table rides the
constants below and must answer the measured cuts.  The overview
values ride the `fx` fixture (the app entity with one proposed
decision and one open checkpoint, the lib entity with one confirmed
decision) and the big fixture.  The byte fixture rides the ordered CLI
steps; the bytes the published 0.6.0 wheel answered for the same
fixture and the same steps ride the `BYTES_060` constants.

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
    MAX_RECALL_ITEMS,
    RESUME_BUDGET_MAX,
    RESUME_BUDGET_MIN,
    ERROR_WORDS,
    RecallError,
    overview_db,
    render_overview_md,
    render_resume_md,
    resume_session,
    confirm_decision,
    remember_decision,
    save_checkpoint,
)

BUDGET_MIN = RESUME_BUDGET_MIN
BUDGET_MAX = RESUME_BUDGET_MAX


def build_big(db):
    """The budget fixture: the eight confirmed decisions (the shared
    reason word, the December 3rd hours), the two proposed AI
    decisions, and the four open human checkpoints."""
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


def build_fx(db):
    """The overview fixture: the app entity (four decisions, the fourth
    proposed; the open m1 checkpoint) and the lib entity (one
    confirmed decision)."""
    remember_decision(db, "app", "goal", "目的を決める", "理由1",
                      actor="human", source_client="test",
                      now="2026-12-03T09:00:00Z")
    remember_decision(db, "app", "implementation", "方針", "理由2",
                      actor="human", source_client="test",
                      now="2026-12-03T10:00:00Z")
    remember_decision(db, "app", "implementation", "次の方針", "理由3",
                      actor="human", source_client="test",
                      now="2026-12-04T09:00:00Z")
    remember_decision(db, "app", "caveat", "提案の注意", "理由4",
                      actor="ai", source_client="test",
                      now="2026-12-04T10:00:00Z")
    for i in (1, 2, 3):
        confirm_decision(db, i, actor="human")
    save_checkpoint(db, "app", "m1", "状態", "検収", actor="human",
                    source_client="test", decision_ids=[3],
                    now="2026-12-05T09:00:00Z")
    remember_decision(db, "lib", "learning", "別の記録", "理由5",
                      actor="human", source_client="test",
                      now="2026-12-05T12:00:00Z")


# The documented budget table: the full text rides 402 code points,
# the plain one 326, the Japanese one 366, and the cuts answer the
# measured counts with the documented tail lines.
FULL_CHARS = 402
PLAIN_CHARS = 326
JA_CHARS = 366
BUDGET_TABLE = (
    (401, 382, "(omitted: history 2)"),
    (360, 348, "(omitted: history 3)"),
    (330, 308, "(omitted: history 3, decisions 2)"),
    (320, 308, "(omitted: history 3, decisions 2)"),
    (300, 253, "(omitted: history 3, decisions 3)"),
    (280, 253, "(omitted: history 3, decisions 3)"),
    (260, 253, "(omitted: history 3, decisions 3)"),
)
CONFIRMED_FULL = (
    "- implementation: #4 方針B — 理由\n"
    "- implementation: #3 方針A — 理由\n"
    "- caveat: #5 注意点1 — 理由"
)
CONFIRMED_B330 = "- implementation: #4 方針B — 理由"


class FixtureCase(unittest.TestCase):
    """One fresh database holding one fixture."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.folder = Path(self._td.name)
        self.db = str(self.folder / "memory.db")


class BigFixtureCase(FixtureCase):
    def setUp(self):
        super().setUp()
        build_big(self.db)


def _digest(data):
    """The first 16 hexadecimal digits of the sha256 of one byte text."""
    return hashlib.sha256(data).hexdigest()[:16]


class BudgetLibraryTest(BigFixtureCase):
    """The budgeted markdown answers the measured cuts in this
    process."""

    def _history3(self):
        return resume_session(self.db, "big", history=3)

    def test_the_plain_call_keeps_the_documented_counts(self):
        plain = render_resume_md(resume_session(self.db, "big"), "en")
        self.assertEqual(len(plain), PLAIN_CHARS)
        self.assertIn(CONFIRMED_FULL, plain)
        self.assertNotIn("## History", plain)
        full = render_resume_md(self._history3(), "en")
        self.assertEqual(len(full), FULL_CHARS)
        self.assertIn("- h3: 状態3 / next: 次3", full)
        self.assertIn("- h1: 状態1 / next: 次1", full)

    def test_the_full_budget_keeps_the_plain_bytes(self):
        full = render_resume_md(self._history3(), "en")
        self.assertEqual(
            render_resume_md(self._history3(), "en", budget=FULL_CHARS),
            full)

    def test_the_budget_table_answers_the_measured_cuts(self):
        for budget, chars, tail in BUDGET_TABLE:
            text = render_resume_md(self._history3(), "en",
                                    budget=budget)
            self.assertEqual(len(text), chars, budget)
            self.assertTrue(text.endswith(tail + "\n"), (budget, tail))

    def test_the_omissions_leave_the_tails_first(self):
        text = render_resume_md(self._history3(), "en", budget=330)
        self.assertIn(CONFIRMED_B330, text)
        self.assertNotIn("#3 方針A", text)
        self.assertNotIn("#5 注意点1", text)
        self.assertNotIn("## History", text)
        self.assertTrue(text.endswith(
            "(omitted: history 3, decisions 2)\n"))

    def test_the_required_part_alone_answers_too_long(self):
        with self.assertRaises(RecallError) as caught:
            render_resume_md(self._history3(), "en", budget=240)
        self.assertEqual(caught.exception.word, "too_long")

    def test_the_budget_range_is_checked(self):
        for budget in (BUDGET_MIN - 1, BUDGET_MAX + 1, "abc"):
            with self.assertRaises(ValueError):
                render_resume_md(self._history3(), "en", budget=budget)

    def test_the_budget_grows_toward_the_full_text(self):
        # the smaller budget's lines stay inside the larger one's, and
        # the largest budget answers the full text
        def body(text):
            return set(line for line in text.splitlines()
                       if not line.startswith("(omitted"))
        previous = body(render_resume_md(self._history3(), "en",
                                         budget=240 + 1 + 13))
        for budget, _chars, _tail in sorted(BUDGET_TABLE):
            current = body(render_resume_md(self._history3(), "en",
                                            budget=budget))
            self.assertTrue(previous <= current, budget)
            previous = current
        full = body(render_resume_md(self._history3(), "en"))
        self.assertTrue(previous <= full)

    def test_the_same_input_answers_the_same_bytes(self):
        first = render_resume_md(self._history3(), "en", budget=300)
        second = render_resume_md(self._history3(), "en", budget=300)
        self.assertEqual(first, second)

    def test_the_japanese_answer_rides_the_same_rules(self):
        full = render_resume_md(self._history3(), "ja")
        self.assertEqual(len(full), JA_CHARS)
        self.assertIn("- now: 実装中", full)
        self.assertIn("次: 検収", full)
        self.assertEqual(
            render_resume_md(self._history3(), "ja", budget=JA_CHARS),
            full)
        trimmed = render_resume_md(self._history3(), "ja",
                                   budget=JA_CHARS - 1)
        self.assertTrue(trimmed.endswith("(omitted: history 2)\n"))

    def test_the_library_call_keeps_the_db_bytes(self):
        before = Path(self.db).read_bytes()
        for budget in (402, 401, 330, 260):
            render_resume_md(self._history3(), "en", budget=budget)
        self.assertEqual(Path(self.db).read_bytes(), before)


class BudgetCliTest(BigFixtureCase):
    """The CLI answers the budget table and refuses outside it."""

    def _run(self, *argv):
        return subprocess.run(
            [sys.executable, "-m", "sieve_recall", *argv],
            capture_output=True, env=dict(os.environ), cwd=str(REPO))

    def test_the_cli_answers_the_table_bytes(self):
        full = self._run("resume", "big", "--format", "md", "--lang",
                         "en", "--history", "3", "--db", self.db)
        self.assertEqual(full.returncode, 0, full.stderr)
        self.assertEqual(len(full.stdout.decode("utf-8")), FULL_CHARS)
        budgeted = self._run("resume", "big", "--format", "md", "--lang",
                             "en", "--history", "3", "--budget", "402",
                             "--db", self.db)
        self.assertEqual(budgeted.returncode, 0, budgeted.stderr)
        self.assertEqual(budgeted.stdout, full.stdout)
        for budget, chars, tail in BUDGET_TABLE:
            proc = self._run("resume", "big", "--format", "md", "--lang",
                             "en", "--history", "3", "--budget",
                             str(budget), "--db", self.db)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            text = proc.stdout.decode("utf-8")
            self.assertEqual(len(text), chars, budget)
            self.assertTrue(text.endswith(tail + "\n"), (budget, tail))

    def test_the_refusals_ride_the_closed_words(self):
        long = self._run("resume", "big", "--format", "md", "--lang",
                         "en", "--history", "3", "--budget", "240",
                         "--db", self.db)
        self.assertEqual(long.returncode, 2)
        self.assertEqual(long.stdout, b"")
        self.assertEqual(long.stderr, b"error too_long\n")
        self.assertIn("too_long", ERROR_WORDS)
        for argv, word in (
                (("99",), b"error invalid_option\n"),
                (("%d" % (BUDGET_MAX + 1),), b"error invalid_option\n"),
                (("300", "json"), b"error invalid_option\n")):
            args = ("resume", "big", "--format", "md", "--lang", "en",
                    "--budget", argv[0], "--db", self.db)
            if len(argv) > 1:
                args = ("resume", "big", "--format", argv[1], "--lang",
                        "en", "--budget", argv[0], "--db", self.db)
            proc = self._run(*args)
            self.assertEqual(proc.returncode, 2, argv)
            self.assertEqual(proc.stdout, b"", argv)
            self.assertEqual(proc.stderr, word, argv)

    def test_the_ai_actor_answers_the_same_bytes(self):
        human = self._run("resume", "big", "--format", "md", "--lang",
                          "en", "--history", "3", "--budget", "330",
                          "--db", self.db)
        ai = self._run("resume", "big", "--format", "md", "--lang", "en",
                       "--history", "3", "--budget", "330", "--as", "ai",
                       "--db", self.db)
        self.assertEqual(human.returncode, 0, human.stderr)
        self.assertEqual(human.stdout, ai.stdout)

    def test_the_cli_call_keeps_the_db_bytes(self):
        before = Path(self.db).read_bytes()
        self._run("resume", "big", "--format", "md", "--lang", "en",
                  "--history", "3", "--budget", "300", "--db", self.db)
        self.assertEqual(Path(self.db).read_bytes(), before)


class OverviewTest(FixtureCase):
    """The overview answers the measured rows and reads only."""

    def setUp(self):
        super().setUp()
        build_fx(self.db)

    def test_the_overview_answers_the_measured_rows(self):
        answer = overview_db(self.db)
        self.assertEqual(answer["total"], 2)
        self.assertEqual(answer["truncated"], False)
        self.assertEqual(answer["entities"], [
            {"entity": "app", "decisions": 4, "proposed": 1,
             "open_checkpoints": 1,
             "latest_open": {"id": 1, "session_label": "m1",
                             "next_action": "検収"}},
            {"entity": "lib", "decisions": 1, "proposed": 0,
             "open_checkpoints": 0, "latest_open": None},
        ])
        md = render_overview_md(answer, "en")
        self.assertEqual(
            md.splitlines()[2:], ["## Entities", "",
                                  "- app: m1 / next: 検収 [proposed 1]",
                                  "- lib: no open checkpoint"])
        md_ja = render_overview_md(answer, "ja")
        self.assertIn("## プロジェクト", md_ja)
        self.assertIn("- app: m1 / 次: 検収 [提案中 1]", md_ja)
        self.assertIn("- lib: 開いた到達点なし", md_ja)

    def test_the_big_fixture_answers_the_overview_values(self):
        big_db = str(self.folder / "big.db")
        build_big(big_db)
        answer = overview_db(big_db)
        self.assertEqual(answer["entities"], [
            {"entity": "big", "decisions": 10, "proposed": 2,
             "open_checkpoints": 4,
             "latest_open": {"id": 4, "session_label": "now",
                             "next_action": "検収"}},
        ])
        md = render_overview_md(answer, "en")
        self.assertIn("- big: now / next: 検収 [proposed 2]", md)

    def test_the_label_lines_stay_one_line(self):
        remember_decision(self.db, "wide", "goal", "目標", "理由",
                          actor="human", source_client="test",
                          now="2026-12-06T09:00:00Z")
        long_next = "長" * 50 + "\n" + "第二行"
        save_checkpoint(self.db, "wide", "ラベルも五十文字以上あるときは",
                        "状態", long_next, actor="human",
                        source_client="test",
                        now="2026-12-07T09:00:00Z")
        md = render_overview_md(overview_db(self.db), "en")
        self.assertIn("- wide: ラベルも五十文字以上あるときは / next:"
                      " " + "長" * 40 + "…", md)
        self.assertNotIn("第二行", md)

    def test_the_overview_reads_only(self):
        before = Path(self.db).read_bytes()
        first = overview_db(self.db)
        second = overview_db(self.db)
        self.assertEqual(first, second)
        self.assertEqual(Path(self.db).read_bytes(), before)

    def test_the_missing_db_answers_the_closed_word(self):
        missing = str(self.folder / "nx" / "none.db")
        with self.assertRaises(RecallError) as caught:
            overview_db(missing)
        self.assertEqual(caught.exception.word, "db_unusable")
        self.assertFalse((self.folder / "nx").exists())

    def test_the_cap_reports_the_truncated_flag(self):
        cap_db = str(self.folder / "cap.db")
        for i in range(101):
            entity = "e%03d" % i
            remember_decision(cap_db, entity, "goal", "目標", "理由",
                              actor="human", source_client="test",
                              now="2026-12-06T09:00:00Z")
        answer = overview_db(cap_db)
        self.assertEqual(answer["total"], 101)
        self.assertEqual(answer["truncated"], True)
        self.assertEqual(len(answer["entities"]), MAX_RECALL_ITEMS)
        self.assertEqual(answer["entities"][0]["entity"], "e000")
        self.assertEqual(answer["entities"][-1]["entity"], "e099")

    def test_the_empty_database_answers_the_empty_list(self):
        empty = str(self.folder / "empty.db")
        remember_decision(empty, "gone", "goal", "目標", "理由",
                          actor="human", source_client="test",
                          now="2026-12-06T09:00:00Z")
        import sieve_recall as recall_module
        recall_module.forget_entity(empty, "gone", confirm="gone",
                                    actor="human")
        answer = overview_db(empty)
        self.assertEqual(answer, {"entities": [], "total": 0,
                                  "truncated": False})
        md = render_overview_md(answer, "en")
        self.assertEqual(md.splitlines()[2:], ["## Entities", ""])

    def test_the_cli_answers_the_json_and_the_markdown(self):
        proc = subprocess.run(
            [sys.executable, "-m", "sieve_recall", "overview", "--json",
             "--db", self.db],
            capture_output=True, env=dict(os.environ), cwd=str(REPO))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        answer = json.loads(proc.stdout.decode("utf-8"))
        self.assertEqual(answer["total"], 2)
        plain = subprocess.run(
            [sys.executable, "-m", "sieve_recall", "overview", "--db",
             self.db],
            capture_output=True, env=dict(os.environ), cwd=str(REPO))
        self.assertEqual(plain.stdout, proc.stdout)
        md = subprocess.run(
            [sys.executable, "-m", "sieve_recall", "overview",
             "--format", "md", "--lang", "en", "--db", self.db],
            capture_output=True, env=dict(os.environ), cwd=str(REPO))
        self.assertEqual(md.returncode, 0, md.stderr)
        self.assertEqual(md.stdout,
                         render_overview_md(answer, "en").encode("utf-8"))
        two = subprocess.run(
            [sys.executable, "-m", "sieve_recall", "overview", "--db",
             self.db],
            capture_output=True, env=dict(os.environ), cwd=str(REPO))
        self.assertEqual(plain.stdout, two.stdout)


# The ordered CLI steps the byte identity rides; the published 0.6.0
# wheel answered the same bytes for the same fixture and the same
# steps (the digests ride `BYTES_060`).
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
    ("err_budget_fmt", ("resume", "app", "--format", "json", "--budget",
                        "300", "--lang", "en", "--db", "@DB@")),
    ("err_budget_low", ("resume", "app", "--format", "md", "--budget",
                        "99", "--lang", "en", "--db", "@DB@")),
    ("err_budget_high", ("resume", "app", "--format", "md", "--budget",
                         "20001", "--lang", "en", "--db", "@DB@")),
)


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


# The (exit code, stdout digest, stderr digest) triples the published
# 0.6.0 wheel answered for the same fixture and the same ordered
# steps; the digests ride the first 16 hexadecimal digits of the sha256
# of the UTF-8 bytes (measured against the PyPI wheel).
BYTES_060 = {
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
    "err_budget_fmt": (2, "e3b0c44298fc1c14", "fbd67a1c83cacac3"),
    "err_budget_low": (2, "e3b0c44298fc1c14", "fbd67a1c83cacac3"),
    "err_budget_high": (2, "e3b0c44298fc1c14", "fbd67a1c83cacac3"),
}


class ExistingBytesTest(FixtureCase):
    """The ordered steps answer the bytes the 0.6.0 wheel answered."""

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

    def test_the_steps_keep_the_060_bytes(self):
        for key, argv in BYTE_STEPS:
            proc = self._run(argv)
            expected = BYTES_060[key]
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
    """The installed wheel answers the budget and the overview values
    from `python -I`."""

    def test_the_wheel_answers_the_new_values(self):
        work = Path(tempfile.mkdtemp(prefix="r07-wheel-"))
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
                    "import sys, subprocess\n"
                    "sys.stdout.reconfigure(encoding='utf-8')\n"
                    "import sieve_recall as r\n"
                    "db = %(db)r\n"
                    "answer = r.overview_db(db)\n"
                    "print(answer['total'], answer['truncated'])\n"
                    "row = answer['entities'][0]\n"
                    "print(row['entity'], row['decisions'],"
                    " row['proposed'], row['open_checkpoints'])\n"
                    "print(row['latest_open']['session_label'],"
                    " row['latest_open']['next_action'])\n"
                    "md = r.render_overview_md(answer, 'en')\n"
                    "print('- app: m1 / next: 検収 [proposed 1]' in md)\n"
                    "full = r.render_resume_md(r.resume_session(db,"
                    " 'app', 'm1'), 'en')\n"
                    "cut = r.render_resume_md(r.resume_session(db,"
                    " 'app', 'm1'), 'en', budget=len(full))\n"
                    "print(cut == full)\n"
                    "before = open(db, 'rb').read()\n"
                    "proc = subprocess.run([sys.executable, '-m',"
                    " 'sieve_recall', 'resume', 'app', '--format', 'md',"
                    " '--budget', '99', '--db', db],"
                    " capture_output=True)\n"
                    "print(proc.returncode, proc.stdout == b'',"
                    " b'invalid_option' in proc.stderr)\n"
                    "print(open(db, 'rb').read() == before)\n"
                    % {"db": db}
                )
                run = subprocess.run(
                    [str(py), "-I", "-c", probe],
                    capture_output=True, encoding="utf-8")
                lines = run.stdout.strip().split("\n")
                self.assertEqual(lines[0], "2 False")
                self.assertEqual(lines[1], "app 4 1 1")
                self.assertEqual(lines[2], "m1 検収")
                self.assertEqual(lines[3], "True")
                self.assertEqual(lines[4], "True")
                self.assertEqual(lines[5], "2 True True")
                self.assertEqual(lines[6], "True")
                self.assertEqual(run.returncode, 0, run.stderr)
        finally:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
