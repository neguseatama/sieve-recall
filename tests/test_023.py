"""Sieve Recall 0.3.0 — `stats`, `confirm_all_proposed` and the confirm
command with several ids.

What is fixed here:
  - `stats` answers the decision total, the review states and the
    categories (every vocabulary key present, also at zero), the
    checkpoint total and statuses, and the number of the entities.
  - `confirm_all_proposed` is a human-only operation that confirms
    every proposed decision and checkpoint at once, optionally narrowed
    to one entity; the answer carries the count and the ids of the
    decisions and the checkpoints apart.
  - `confirm ID ID` confirms several records all-or-nothing: one
    unknown id answers `target_not_found` and nothing changes. The
    single-id answer keeps its bytes.

Conventions:
    - One database and one vault root per test, under a temporary
      directory.
    - `now` is fixed; no test reads the clock.
"""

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
    RecallError,
    confirm_all_proposed,
    list_decisions,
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


class ConfirmCase(unittest.TestCase):
    """One fresh database per test."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.base = Path(self._td.name)
        self.db = str(self.base / "memory.db")

    def remember(self, entity="app", category="goal", summary="s",
                 reason="r", **kwargs):
        kwargs.setdefault("actor", "ai")
        kwargs.setdefault("source_client", "test")
        kwargs.setdefault("now", FIXED_NOW)
        return remember_decision(self.db, entity, category, summary, reason,
                                 **kwargs)

    def checkpoint(self, entity="app", label="m1", **kwargs):
        kwargs.setdefault("actor", "ai")
        kwargs.setdefault("source_client", "test")
        kwargs.setdefault("now", FIXED_NOW)
        return save_checkpoint(self.db, entity, label, "state", "action",
                               **kwargs)


class T01_Stats(ConfirmCase):
    """The counts of the records, every vocabulary key present."""

    def test_an_empty_database(self):
        self.assertEqual(
            stats(self.db),
            {
                "decisions": {
                    "total": 0,
                    "review": {"proposed": 0, "confirmed": 0},
                    "category": {"goal": 0, "context": 0,
                                 "implementation": 0, "caveat": 0,
                                 "learning": 0},
                },
                "checkpoints": {"total": 0,
                                "status": {"open": 0, "closed": 0}},
                "entities": 0,
            },
        )

    def test_the_fixture_counts(self):
        self.remember(category="goal", actor="human")
        self.remember(category="implementation", actor="human")
        self.remember(category="caveat")
        self.remember(category="learning", actor="human")
        self.remember(category="learning", actor="human",
                      supersedes_id=4)
        self.remember(entity="lib", category="goal")
        self.checkpoint(label="m1", actor="human")
        self.checkpoint(label="m2", actor="human")
        self.checkpoint(entity="lib", label="m3", actor="human")
        self.checkpoint(label="m4", actor="human")
        from sieve_recall import set_checkpoint_status

        set_checkpoint_status(self.db, 3, "closed", actor="human")
        self.assertEqual(
            stats(self.db),
            {
                "decisions": {
                    "total": 6,
                    "review": {"proposed": 2, "confirmed": 4},
                    "category": {"goal": 2, "context": 0,
                                 "implementation": 1, "caveat": 1,
                                 "learning": 2},
                },
                "checkpoints": {"total": 4,
                                "status": {"open": 3, "closed": 1}},
                "entities": 2,
            },
        )

    def test_the_cli_json_answer(self):
        self.remember(actor="human")
        proc = run(["stats", "--db", self.db, "--json"], self.base)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        answer = json.loads(proc.stdout)
        self.assertEqual(answer["decisions"]["total"], 1)
        self.assertEqual(answer["entities"], 1)

    def test_the_cli_human_answer(self):
        self.remember(actor="human")
        self.checkpoint(actor="human")
        proc = run(["stats", "--db", self.db, "--lang", "en"], self.base)
        self.assertEqual(
            proc.stdout,
            "decisions 1 (proposed 0, confirmed 1)\n"
            "categories: goal 1, context 0, implementation 0,"
            " caveat 0, learning 0\n"
            "checkpoints 1 (open 1, closed 0)\n"
            "entities 1\n",
        )


class T02_ConfirmAllProposed(ConfirmCase):
    """One human step confirms every proposed record."""

    def test_the_proposed_records_change(self):
        self.remember(category="goal")            # 1 proposed
        self.remember(category="caveat")          # 2 proposed
        self.remember(category="learning", actor="human")  # 3 confirmed
        self.checkpoint(label="m1")               # checkpoint 1 proposed
        result = confirm_all_proposed(self.db, actor="human")
        self.assertEqual(result["confirmed"], 3)
        self.assertEqual(result["ids"],
                         {"decisions": [1, 2], "checkpoints": [1]})
        self.assertEqual(
            list_decisions(self.db, review="proposed")["total"], 0)
        result = confirm_all_proposed(self.db, actor="human")
        self.assertEqual(result["confirmed"], 0)
        self.assertEqual(result["ids"],
                         {"decisions": [], "checkpoints": []})

    def test_the_entity_narrows_the_answer(self):
        self.remember(entity="app")
        self.remember(entity="lib")
        result = confirm_all_proposed(self.db, entity="app", actor="human")
        self.assertEqual(result["confirmed"], 1)
        self.assertEqual(result["ids"],
                         {"decisions": [1], "checkpoints": []})
        self.assertEqual(
            list_decisions(self.db, entity="lib")["items"][0]["review"],
            "proposed",
        )

    def test_the_checkpoints_of_the_entity_change_too(self):
        self.checkpoint(entity="app", label="m1")
        self.checkpoint(entity="lib", label="m2")
        result = confirm_all_proposed(self.db, entity="lib", actor="human")
        self.assertEqual(result["ids"],
                         {"decisions": [], "checkpoints": [2]})

    def test_ai_is_refused(self):
        self.remember()
        expect_error(self, "human_only", confirm_all_proposed, self.db,
                     actor="ai")

    def test_an_invalid_entity_is_refused(self):
        expect_error(self, "invalid_entity", confirm_all_proposed, self.db,
                     entity="BAD", actor="human")


class T03_ConfirmSeveralIds(ConfirmCase):
    """Several ids confirm together or not at all."""

    def test_one_id_keeps_its_answer(self):
        record = self.remember()
        from sieve_recall import confirm_decision

        self.assertEqual(
            confirm_decision(self.db, record["decision_id"], actor="human"),
            {"status": "confirmed", "decision_id": record["decision_id"],
             "review": "confirmed"},
        )

    def test_two_ids_confirm_in_one_step(self):
        self.remember()                 # decision 1
        self.checkpoint(label="m1")     # checkpoint 1
        from sieve_recall import _confirm_ids

        result = _confirm_ids(self.db, [1], actor="human")
        self.assertEqual(result,
                         {"status": "confirmed",
                          "ids": {"decisions": [1], "checkpoints": []}})
        self.assertEqual(
            list_decisions(self.db, review="proposed")["total"], 0)

    def test_a_checkpoint_id_resolves_when_no_decision_holds_it(self):
        self.checkpoint(label="m1")     # checkpoint 1, no decisions
        from sieve_recall import _confirm_ids

        result = _confirm_ids(self.db, [1], actor="human")
        self.assertEqual(result,
                         {"status": "confirmed",
                          "ids": {"decisions": [], "checkpoints": [1]}})

    def test_an_unknown_id_changes_nothing(self):
        self.remember()                 # decision 1 proposed
        from sieve_recall import _confirm_ids

        expect_error(self, "target_not_found", _confirm_ids, self.db,
                     [1, 99], actor="human")
        self.assertEqual(
            list_decisions(self.db, review="proposed")["total"], 1)

    def test_the_checkpoint_table_is_asked_second(self):
        self.remember()                 # decision 1
        self.checkpoint(label="m1")     # checkpoint 1
        from sieve_recall import _confirm_ids

        result = _confirm_ids(self.db, [1], actor="human")
        self.assertEqual(result["ids"],
                         {"decisions": [1], "checkpoints": []})

    def test_ai_is_refused(self):
        self.remember()
        from sieve_recall import _confirm_ids

        expect_error(self, "human_only", _confirm_ids, self.db, [1],
                     actor="ai")


class T04_CliConfirm(ConfirmCase):
    """`sieve-recall confirm` answers the multi and the all-proposed forms."""

    def setUp(self):
        super().setUp()
        self.remember(category="goal")            # decision 1 proposed
        self.remember(entity="lib", category="caveat")  # decision 2 proposed
        self.checkpoint(label="m1")               # checkpoint 1 proposed
        self.checkpoint(label="m2")               # checkpoint 2 proposed
        self.checkpoint(label="m3")               # checkpoint 3 proposed

    def test_all_proposed_answers_the_ids(self):
        proc = run(["confirm", "--all-proposed", "--db", self.db,
                    "--as", "human", "--json"], self.base)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(
            json.loads(proc.stdout),
            {"confirmed": 5,
             "ids": {"decisions": [1, 2], "checkpoints": [1, 2, 3]}},
        )

    def test_all_proposed_with_an_entity(self):
        proc = run(["confirm", "--all-proposed", "--entity", "lib",
                    "--db", self.db, "--as", "human", "--json"], self.base)
        self.assertEqual(
            json.loads(proc.stdout),
            {"confirmed": 1,
             "ids": {"decisions": [2], "checkpoints": []}},
        )

    def test_all_proposed_as_ai_is_refused(self):
        proc = run(["confirm", "--all-proposed", "--db", self.db,
                    "--as", "ai"], self.base)
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stderr, "error human_only\n")

    def test_several_ids_confirm_together(self):
        proc = run(["confirm", "1", "2", "--db", self.db, "--as", "human",
                    "--json"], self.base)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(
            json.loads(proc.stdout),
            {"status": "confirmed",
             "ids": {"decisions": [1, 2], "checkpoints": []}},
        )
        proc = run(["confirm", "1", "3", "--db", self.db, "--as", "human",
                    "--json"], self.base)
        self.assertEqual(
            json.loads(proc.stdout),
            {"status": "confirmed",
             "ids": {"decisions": [1], "checkpoints": [3]}},
        )
        proc = run(["confirm", "3", "--db", self.db, "--as", "human",
                    "--json"], self.base)
        self.assertEqual(
            json.loads(proc.stdout),
            {"status": "confirmed", "checkpoint_id": 3,
             "review": "confirmed"},
        )

    def test_an_unknown_id_changes_nothing(self):
        proc = run(["confirm", "1", "99", "--db", self.db, "--as", "human",
                    "--json"], self.base)
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stderr, "error target_not_found\n")
        answer = json.loads(run(["list", "--db", self.db, "--json"],
                                self.base).stdout)
        self.assertEqual(answer["total"], 2)
        self.assertEqual(
            [item["review"] for item in answer["items"]],
            ["proposed", "proposed"],
        )

    def test_the_single_id_answer_keeps_its_bytes(self):
        proc = run(["confirm", "1", "--db", self.db, "--as", "human",
                    "--lang", "ja"], self.base)
        self.assertEqual(proc.stdout, "判断 1 を confirmed に設定\n")
        proc = run(["confirm", "1", "--db", self.db, "--as", "human",
                    "--json"], self.base)
        self.assertEqual(
            json.loads(proc.stdout),
            {"status": "confirmed", "decision_id": 1,
             "review": "confirmed"},
        )

    def test_no_id_answers_invalid_option(self):
        proc = run(["confirm", "--db", self.db], self.base)
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stderr, "error invalid_option\n")

    def test_ids_with_all_proposed_answers_invalid_option(self):
        proc = run(["confirm", "1", "--all-proposed", "--db", self.db,
                    "--as", "human"], self.base)
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stderr, "error invalid_option\n")

    def test_the_human_answer_of_all_proposed(self):
        proc = run(["confirm", "--all-proposed", "--db", self.db,
                    "--as", "human", "--lang", "ja"], self.base)
        self.assertEqual(
            proc.stdout,
            "判断 2 件、チェックポイント 3 件を confirmed に設定\n"
            "判断 1 を confirmed に設定\n"
            "判断 2 を confirmed に設定\n"
            "チェックポイント 1 を confirmed に設定\n"
            "チェックポイント 2 を confirmed に設定\n"
            "チェックポイント 3 を confirmed に設定\n",
        )

    def test_all_proposed_on_an_empty_database(self):
        db = str(self.base / "empty.db")
        proc = run(["confirm", "--all-proposed", "--db", db,
                    "--as", "human", "--lang", "ja"], self.base)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, "proposed の記録はありません\n")


if __name__ == "__main__":
    unittest.main()
