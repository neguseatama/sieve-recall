"""Tests for Sieve Recall 0.6.0: the diagram renders one entity as
Mermaid text, and every answer the 0.5.0 wheel gave stays byte for byte.

The design fixture rides the documented shape: the four decisions of
`app` (the third replacing the second, the fourth proposed by the AI
client), the checkpoint that carries the third decision, and the one
decision of `lib`.  The documented diagram texts (the flow, the
timeline, the confirmed-only cuts and the limit-2 cuts) ride the
constants below and must answer byte for byte, with the json answers
carrying the counts and the truncated flag.  The byte fixture rides
the ordered CLI steps; the bytes the published 0.5.0 wheel answered
for the same fixture and the same steps ride the `BYTES_050`
constants.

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

try:
    import sieve_notes
except ImportError:
    sieve_notes = None

import sieve_recall as recall
from sieve_recall import (
    DIAGRAM_DEFAULT_LIMIT,
    DIAGRAM_KINDS,
    DIAGRAM_LABEL_CHARS,
    DIAGRAM_LIMIT_MAX,
    ERROR_WORDS,
    RecallError,
    render_diagram_text,
    remember_decision,
    save_checkpoint,
)


def build_design_fixture(db):
    """The documented fixture: the app records, the checkpoint and the
    one lib record."""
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
    save_checkpoint(db, "app", "m1", "状態", "次", actor="human",
                    source_client="test", decision_ids=[3],
                    now="2026-12-06T09:00:00Z")
    remember_decision(db, "lib", "learning", "別の記録", "理由5",
                      actor="human", source_client="test",
                      now="2026-12-05T12:00:00Z")


D_FLOW = """flowchart TD
    d1["#1 goal 目的を決めた"]
    d2["#2 implementation 古い方針"]
    d3["#3 implementation 新しい方針"]
    d4("#4 caveat 注意 引用 括弧")
    c1(["checkpoint #1 m1"])
    d2 --> d3
    d3 -.-> c1
"""

D_TIMELINE = """timeline
    title app
    2026-12-03 : #1 goal 目的を決めた
               : #2 implementation 古い方針
    2026-12-05 : #3 implementation 新しい方針
               : #4 caveat 注意 引用 括弧
    2026-12-06 : checkpoint #1 m1
"""

D_FLOW_CONFIRMED = D_FLOW.replace(
    '    d4("#4 caveat 注意 引用 括弧")\n', "")
D_TIMELINE_CONFIRMED = D_TIMELINE.replace(
    "               : #4 caveat 注意 引用 括弧\n", "")

D_FLOW_LIMIT2 = """flowchart TD
    d3["#3 implementation 新しい方針"]
    d4("#4 caveat 注意 引用 括弧")
    c1(["checkpoint #1 m1"])
    d3 -.-> c1
"""

D_TIMELINE_LIMIT2 = """timeline
    title app
    2026-12-05 : #3 implementation 新しい方針
               : #4 caveat 注意 引用 括弧
    2026-12-06 : checkpoint #1 m1
"""


class FixtureCase(unittest.TestCase):
    """One fresh database holding the design fixture."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.db = str(Path(self._td.name) / "memory.db")
        build_design_fixture(self.db)


def build_labels_fixture(db):
    """The stored texts the label rules are checked against: the first
    line only, the structure characters, the 24-character cap."""
    rows = (
        ("human", "a\n# 見出し"),
        ("human", "あ" * 30),
        ("ai", ":"),
        ("ai", '"'),
        ("human", "あ" * 24),
        ("human", 'x: y"z[1](2){3}<4>|5'),
        ("human", "a\tb\nc"),
        ("human", "あ" * 25),
    )
    for actor, summary in rows:
        remember_decision(db, "lab", "goal", summary, "理由",
                          actor=actor, source_client="test",
                          now="2026-12-03T09:00:00Z")
    save_checkpoint(db, "lab", "m1", "状態", "次", actor="human",
                    source_client="test", now="2026-12-03T09:00:00Z")


def build_order_fixture(db):
    """One day, one hour: three decisions, then the checkpoint at the
    same hour, then a later decision."""
    for index in (1, 2, 3):
        remember_decision(db, "ord", "goal", "要約%d" % index, "理由",
                          actor="human", source_client="test",
                          now="2026-12-03T09:00:00Z")
    save_checkpoint(db, "ord", "m1", "状態", "次", actor="human",
                    source_client="test", now="2026-12-03T09:00:00Z")
    remember_decision(db, "ord", "goal", "後で", "理由",
                      actor="human", source_client="test",
                      now="2026-12-03T10:00:00Z")


def build_edge_fixture(db):
    """One replacement line whose old side is proposed, and one
    checkpoint that carries the proposed decision."""
    remember_decision(db, "edge", "goal", "初め", "理由",
                      actor="human", source_client="test",
                      now="2026-12-01T09:00:00Z")
    remember_decision(db, "edge", "implementation", "提案", "理由",
                      actor="ai", source_client="test",
                      now="2026-12-01T10:00:00Z")
    remember_decision(db, "edge", "goal", "次", "理由",
                      actor="human", source_client="test", supersedes_id=2,
                      now="2026-12-02T09:00:00Z")
    save_checkpoint(db, "edge", "m1", "状態", "次", actor="human",
                    source_client="test", decision_ids=[2],
                    now="2026-12-02T10:00:00Z")


class DiagramVocabularyTest(unittest.TestCase):
    """The closed words stay closed and the diagram limits ride."""

    def test_the_error_words_stay_the_24(self):
        self.assertEqual(
            ERROR_WORDS,
            ("invalid_category", "invalid_review", "invalid_status",
             "invalid_entity", "invalid_actor", "empty_text", "too_long",
             "path_not_allowed", "target_not_found", "receipt_not_found",
             "invalid_digest", "supersede_conflict", "human_only",
             "db_inside_root", "db_unusable", "db_version_unsupported",
             "not_found", "out_exists", "invalid_dump",
             "dump_version_unsupported", "entity_exists",
             "confirm_mismatch", "invalid_history", "invalid_date"))

    def test_the_diagram_constants_ride(self):
        self.assertEqual(DIAGRAM_KINDS, ("flow", "timeline"))
        self.assertEqual(DIAGRAM_DEFAULT_LIMIT, 40)
        self.assertEqual(DIAGRAM_LIMIT_MAX, 100)
        self.assertEqual(DIAGRAM_LABEL_CHARS, 24)


class DesignValueTest(FixtureCase):
    """The documented texts and the json answers."""

    def test_the_flow_answers_the_design_text(self):
        answer = render_diagram_text(self.db, "app", "flow")
        self.assertEqual(answer, {
            "kind": "flow",
            "entity": "app",
            "decisions": 4,
            "checkpoints": 1,
            "edges": 2,
            "truncated": False,
            "text": D_FLOW,
        })

    def test_the_timeline_answers_the_design_text(self):
        answer = render_diagram_text(self.db, "app", "timeline")
        self.assertEqual(answer, {
            "kind": "timeline",
            "entity": "app",
            "decisions": 4,
            "checkpoints": 1,
            "dates": 3,
            "truncated": False,
            "text": D_TIMELINE,
        })

    def test_the_confirmed_only_answers_the_design_texts(self):
        flow = render_diagram_text(self.db, "app", "flow",
                                   confirmed_only=True)
        self.assertEqual(flow, {
            "kind": "flow",
            "entity": "app",
            "decisions": 3,
            "checkpoints": 1,
            "edges": 2,
            "truncated": False,
            "text": D_FLOW_CONFIRMED,
        })
        timeline = render_diagram_text(self.db, "app", "timeline",
                                       confirmed_only=True)
        self.assertEqual(timeline, {
            "kind": "timeline",
            "entity": "app",
            "decisions": 3,
            "checkpoints": 1,
            "dates": 3,
            "truncated": False,
            "text": D_TIMELINE_CONFIRMED,
        })

    def test_the_limit_answers_the_design_texts(self):
        flow = render_diagram_text(self.db, "app", "flow", limit=2)
        self.assertEqual(flow, {
            "kind": "flow",
            "entity": "app",
            "decisions": 2,
            "checkpoints": 1,
            "edges": 1,
            "truncated": True,
            "text": D_FLOW_LIMIT2,
        })
        timeline = render_diagram_text(self.db, "app", "timeline", limit=2)
        self.assertEqual(timeline, {
            "kind": "timeline",
            "entity": "app",
            "decisions": 2,
            "checkpoints": 1,
            "dates": 2,
            "truncated": True,
            "text": D_TIMELINE_LIMIT2,
        })

    def test_the_lib_entity_answers_its_own_records(self):
        answer = render_diagram_text(self.db, "lib", "timeline")
        self.assertEqual(answer["decisions"], 1)
        self.assertEqual(answer["checkpoints"], 0)
        self.assertEqual(answer["dates"], 1)
        self.assertEqual(
            answer["text"],
            "timeline\n"
            "    title lib\n"
            "    2026-12-05 : #5 learning 別の記録\n")


class LabelRuleTest(unittest.TestCase):
    """The label rules: the first line, the structure characters, the
    cap with one ellipsis, and the empty tail."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.db = str(Path(self._td.name) / "memory.db")
        build_labels_fixture(self.db)

    def test_the_flow_labels_follow_the_rules(self):
        lines = render_diagram_text(self.db, "lab", "flow")["text"] \
            .splitlines()
        self.assertEqual(lines[1:], [
            '    d1["#1 goal a"]',
            '    d2["#2 goal ' + "あ" * 24 + "…\"]",
            '    d3("#3 goal")',
            '    d4("#4 goal")',
            '    d5["#5 goal ' + "あ" * 24 + '"]',
            '    d6["#6 goal x y z 1 2 3 4 5"]',
            '    d7["#7 goal a b"]',
            '    d8["#8 goal ' + "あ" * 24 + "…\"]",
            '    c1(["checkpoint #1 m1"])',
        ])
        answer = render_diagram_text(self.db, "lab", "flow")
        self.assertEqual(answer["decisions"], 8)
        self.assertEqual(answer["checkpoints"], 1)

    def test_the_timeline_carries_the_same_labels(self):
        lines = render_diagram_text(self.db, "lab", "timeline")["text"] \
            .splitlines()
        self.assertEqual(lines[2], "    2026-12-03 : #1 goal a")
        self.assertEqual(lines[10], "               : checkpoint #1 m1")


class TimelineOrderTest(unittest.TestCase):
    """The within-day order: the creation time, the decisions before
    the checkpoints, then the id."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.db = str(Path(self._td.name) / "memory.db")
        build_order_fixture(self.db)

    def test_the_same_day_orders_by_time_kind_and_id(self):
        self.assertEqual(
            render_diagram_text(self.db, "ord", "timeline")["text"],
            "timeline\n"
            "    title ord\n"
            "    2026-12-03 : #1 goal 要約1\n"
            "               : #2 goal 要約2\n"
            "               : #3 goal 要約3\n"
            "               : checkpoint #1 m1\n"
            "               : #4 goal 後で\n")
        self.assertEqual(
            render_diagram_text(self.db, "ord", "timeline")["dates"], 1)


class EdgeRuleTest(unittest.TestCase):
    """The edges ride only when both ends ride the answer."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.db = str(Path(self._td.name) / "memory.db")
        build_edge_fixture(self.db)

    def test_the_proposed_old_side_keeps_its_edges(self):
        answer = render_diagram_text(self.db, "edge", "flow")
        self.assertEqual(
            answer["text"],
            "flowchart TD\n"
            '    d1["#1 goal 初め"]\n'
            '    d2("#2 implementation 提案")\n'
            '    d3["#3 goal 次"]\n'
            '    c1(["checkpoint #1 m1"])\n'
            "    d2 --> d3\n"
            "    d2 -.-> c1\n")
        self.assertEqual(answer["edges"], 2)

    def test_the_confirmed_only_drops_the_proposed_ends(self):
        answer = render_diagram_text(self.db, "edge", "flow",
                                     confirmed_only=True)
        self.assertEqual(
            answer["text"],
            "flowchart TD\n"
            '    d1["#1 goal 初め"]\n'
            '    d3["#3 goal 次"]\n'
            '    c1(["checkpoint #1 m1"])\n')
        self.assertEqual(answer["edges"], 0)
        self.assertFalse(answer["truncated"])

    def test_the_limit_keeps_the_edges_inside_the_cut(self):
        answer = render_diagram_text(self.db, "edge", "flow", limit=2)
        self.assertEqual(
            answer["text"],
            "flowchart TD\n"
            '    d2("#2 implementation 提案")\n'
            '    d3["#3 goal 次"]\n'
            '    c1(["checkpoint #1 m1"])\n'
            "    d2 --> d3\n"
            "    d2 -.-> c1\n")
        self.assertEqual(answer["edges"], 2)
        self.assertTrue(answer["truncated"])


class EmptyAndMissingTest(unittest.TestCase):
    """The refusals: `not_found` for the empty answer, `db_unusable`
    for the missing memory, `invalid_history` for the limit, and
    nothing is ever created."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.folder = Path(self._td.name)
        self.missing = str(self.folder / "nx" / "m.db")

    def _empty_db(self):
        db = str(self.folder / "empty.db")
        remember_decision(db, "app", "goal", "提案のみ", "理由",
                          actor="ai", source_client="test",
                          now="2026-12-03T09:00:00Z")
        return db

    def test_the_missing_memory_refuses_and_creates_nothing(self):
        with self.assertRaises(RecallError) as caught:
            render_diagram_text(self.missing, "app", "flow")
        self.assertEqual(caught.exception.word, "db_unusable")
        with self.assertRaises(RecallError) as caught:
            render_diagram_text(self.missing, "app", "timeline")
        self.assertEqual(caught.exception.word, "db_unusable")
        self.assertFalse((self.folder / "nx").exists())

    def test_the_empty_entity_answers_not_found(self):
        db = self._empty_db()
        with self.assertRaises(RecallError) as caught:
            render_diagram_text(db, "nosuch", "flow")
        self.assertEqual(caught.exception.word, "not_found")
        with self.assertRaises(RecallError) as caught:
            render_diagram_text(db, "app", "flow", confirmed_only=True)
        self.assertEqual(caught.exception.word, "not_found")

    def test_the_limit_outside_the_range_refuses(self):
        db = self._empty_db()
        for limit in (0, 101, -1, "x", None):
            with self.assertRaises(RecallError) as caught:
                render_diagram_text(db, "app", "flow", limit=limit)
            self.assertEqual(caught.exception.word, "invalid_history")

    def test_the_kind_is_checked_before_the_database(self):
        with self.assertRaises(ValueError):
            render_diagram_text(self.missing, "app", "wrong")

    def _run(self, *argv):
        return subprocess.run(
            [sys.executable, "-m", "sieve_recall", *argv],
            capture_output=True, env=dict(os.environ))

    def test_the_cli_refusals_ride_the_existing_words(self):
        db = self._empty_db()
        cases = (
            (("diagram", "app", "--kind", "flow", "--db", self.missing),
             2, b"error db_unusable\n"),
            (("diagram", "nosuch", "--kind", "flow", "--db", db),
             2, b"error not_found\n"),
            (("diagram", "app", "--kind", "flow", "--db", db,
              "--confirmed-only"), 2, b"error not_found\n"),
            (("diagram", "app", "--kind", "flow", "--db", db,
              "--limit", "0"), 2, b"error invalid_history\n"),
            (("diagram", "app", "--kind", "flow", "--db", db,
              "--limit", "101"), 2, b"error invalid_history\n"),
            (("diagram", "app", "--db", db), 2,
             b"error invalid_option\n"),
            (("diagram", "app", "--kind", "x", "--db", db), 2,
             b"error invalid_option\n"),
            (("diagram", "app", "--kind", "flow", "--db", db,
              "--limit", "abc"), 2, b"error invalid_option\n"),
            (("diagram", "--kind", "flow", "--db", db), 2,
             b"error invalid_option\n"),
        )
        for argv, code, stderr in cases:
            proc = self._run(*argv)
            self.assertEqual(proc.returncode, code, argv)
            self.assertEqual(proc.stderr, stderr, argv)
            self.assertEqual(proc.stdout, b"", argv)
        self.assertFalse((self.folder / "nx").exists())


class ReadOnlyTest(FixtureCase):
    """The diagram reads only: the database bytes stay, two runs of one
    command answer the same bytes, and `--as ai` changes nothing."""

    def _db_bytes(self):
        return Path(self.db).read_bytes()

    def test_the_library_renders_leave_the_bytes(self):
        before = self._db_bytes()
        for kwargs in ({}, {"confirmed_only": True}, {"limit": 2},
                       {"limit": 1, "confirmed_only": True}):
            render_diagram_text(self.db, "app", "flow", **kwargs)
            render_diagram_text(self.db, "app", "timeline", **kwargs)
        self.assertEqual(self._db_bytes(), before)

    def _cli(self, *argv):
        return subprocess.run(
            [sys.executable, "-m", "sieve_recall", *argv],
            capture_output=True, env=dict(os.environ))

    def test_the_cli_runs_are_byte_identical(self):
        before = self._db_bytes()
        argv = ("diagram", "app", "--kind", "flow", "--db", self.db,
                "--confirmed-only", "--limit", "2")
        first = self._cli(*argv)
        second = self._cli(*argv)
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(first.stdout, second.stdout)
        self.assertEqual(self._db_bytes(), before)

    def test_the_ai_actor_answers_the_same_bytes(self):
        human = self._cli("diagram", "app", "--kind", "flow",
                          "--db", self.db)
        ai = self._cli("diagram", "app", "--kind", "flow",
                       "--db", self.db, "--as", "ai")
        self.assertEqual(human.returncode, 0, human.stderr)
        self.assertEqual(ai.returncode, 0, ai.stderr)
        self.assertEqual(human.stdout, ai.stdout)


class CliAnswerTest(FixtureCase):
    """The CLI answers the library's bytes and the json answer."""

    def _run(self, *argv):
        return subprocess.run(
            [sys.executable, "-m", "sieve_recall", *argv],
            capture_output=True, env=dict(os.environ))

    def test_the_human_output_is_the_text_only(self):
        answer = render_diagram_text(self.db, "app", "flow")
        proc = self._run("diagram", "app", "--kind", "flow",
                         "--db", self.db)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, answer["text"].encode("utf-8"))

    def test_the_json_answer_rides_the_same_dict(self):
        for kind, extra in (("flow", ("--kind", "flow")),
                            ("timeline", ("--kind", "timeline"))):
            proc = self._run("diagram", "app", *extra, "--db", self.db,
                             "--json")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(
                json.loads(proc.stdout.decode("utf-8")),
                render_diagram_text(self.db, "app", kind))

    def test_the_help_names_the_shape(self):
        proc = self._run("diagram", "--help")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        text = proc.stdout.decode("utf-8")
        self.assertIn("--kind flow|timeline", text)
        self.assertIn("--confirmed-only", text)
        self.assertIn("--limit N", text)


def build_bytes_fixture(db):
    """The byte fixture: five decisions (the fifth replacing the first),
    two checkpoints (the second proposed) and no note links."""
    remember_decision(db, "app", "goal", "決めの柱", "理由A",
                      actor="human", source_client="test",
                      now="2026-12-01T09:00:00Z")
    remember_decision(db, "app", "implementation", "単一モジュール", "理由B",
                      actor="ai", source_client="test",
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


# The ordered CLI steps the byte identity rides; the published 0.5.0
# wheel answered the same bytes for the same fixture and the same
# steps (the digests ride `BYTES_050`).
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
)

# The (exit code, stdout digest, stderr digest) triples the published
# 0.5.0 wheel answered for the same fixture and the same ordered steps;
# the digests ride the first 16 hexadecimal digits of the sha256 of the
# UTF-8 bytes.
BYTES_050 = {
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
}


def _digest(data):
    """The first 16 hexadecimal digits of the sha256 of one byte text."""
    return hashlib.sha256(data).hexdigest()[:16]


class ExistingBytesTest(unittest.TestCase):
    """The ordered steps answer the bytes the 0.5.0 wheel answered."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.folder = Path(self._td.name)
        self.db = str(self.folder / "memory.db")
        build_bytes_fixture(self.db)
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
            capture_output=True, env=dict(os.environ))

    def test_the_steps_keep_the_050_bytes(self):
        for key, argv in BYTE_STEPS:
            proc = self._run(argv)
            expected = BYTES_050[key]
            self.assertEqual(
                proc.returncode, expected[0], (key, proc.stderr))
            self.assertEqual(
                _digest(proc.stdout), expected[1],
                (key, proc.stdout[:200]))
            self.assertEqual(
                _digest(proc.stderr), expected[2],
                (key, proc.stderr[:200]))
        # the missing database of the error step created nothing
        self.assertFalse((self.folder / "nx").exists())
        # the dump, the export and the backup landed in their folders
        self.assertTrue((self.folder / "out" / "dump.json").is_file())
        self.assertTrue((self.folder / "handoff" / "index.md").is_file())
        self.assertTrue((self.folder / "out" / "backup.db").is_file())


@unittest.skipUnless(sieve_notes is not None, "sieve-notes not installed")
class NotesRenderTest(unittest.TestCase):
    """The design texts render without findings where sieve-notes
    rides the environment."""

    def test_the_design_texts_render_clean(self):
        cases = (
            (D_FLOW, "0.0 0.0 720.0 292.0", {"nodes": 5, "edges": 2}),
            (D_TIMELINE, "0.0 0.0 686.0 216.0",
             {"periods": 3, "events": 5}),
            (D_FLOW_CONFIRMED, "0.0 0.0 468.0 292.0",
             {"nodes": 4, "edges": 2}),
            (D_TIMELINE_CONFIRMED, "0.0 0.0 686.0 216.0",
             {"periods": 3, "events": 4}),
            (D_FLOW_LIMIT2, "0.0 0.0 514.0 176.0",
             {"nodes": 3, "edges": 1}),
            (D_TIMELINE_LIMIT2, "0.0 0.0 438.0 216.0",
             {"periods": 2, "events": 3}),
        )
        for text, view_box, counts in cases:
            answer = sieve_notes.render_mermaid(text)
            self.assertEqual(answer["errors"], [])
            self.assertEqual(answer["notices"], [])
            for key, value in counts.items():
                self.assertEqual(answer[key], value, text.splitlines()[0])
            self.assertIn('viewBox="%s"' % view_box, answer["svg"])


class WheelTest(unittest.TestCase):
    """The installed wheel answers the diagram values from `python -I`."""

    def test_the_wheel_answers_the_diagram_values(self):
        work = Path(tempfile.mkdtemp(prefix="r06-wheel-"))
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
                vault = Path(tempfile.mkdtemp(prefix="r06-vault-"))
                db = str(vault / "memory.db")
                missing = str(vault / "nx" / "m.db")
                build_design_fixture(db)
                probe = (
                    "import sys, os, subprocess\n"
                    "sys.stdout.reconfigure(encoding='utf-8')\n"
                    "import sieve_recall as r\n"
                    "db = %(db)r\n"
                    "answer = r.render_diagram_text(db, 'app', 'flow')\n"
                    "print(answer['decisions'], answer['checkpoints'],"
                    " answer['edges'], answer['truncated'])\n"
                    "print(answer['text'], end='')\n"
                    "answer_t = r.render_diagram_text(db, 'app',"
                    " 'timeline')\n"
                    "print(answer_t['dates'])\n"
                    "before = open(db, 'rb').read()\n"
                    "proc = subprocess.run([sys.executable, '-m',"
                    " 'sieve_recall', 'diagram', 'app', '--kind',"
                    " 'flow', '--db', db], capture_output=True)\n"
                    "print(proc.returncode,"
                    " proc.stdout == answer['text'].encode('utf-8'))\n"
                    "print(open(db, 'rb').read() == before)\n"
                    "proc2 = subprocess.run([sys.executable, '-m',"
                    " 'sieve_recall', 'diagram', 'app', '--kind',"
                    " 'flow', '--db', %(missing)r],"
                    " capture_output=True)\n"
                    "print(proc2.returncode,"
                    " b'db_unusable' in proc2.stderr,"
                    " os.path.exists(%(missing)r))\n"
                    % {"db": db, "missing": missing}
                )
                run = subprocess.run(
                    [str(py), "-I", "-c", probe],
                    capture_output=True, encoding="utf-8")
                lines = run.stdout.strip().split("\n")
                self.assertEqual(lines[0], "4 1 2 False")
                self.assertEqual(lines[1:-4], D_FLOW.splitlines())
                self.assertEqual(lines[-4], "3")
                self.assertEqual(lines[-3], "0 True")
                self.assertEqual(lines[-2], "True")
                self.assertEqual(lines[-1], "2 True False")
                self.assertEqual(run.returncode, 0, run.stderr)
        finally:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
