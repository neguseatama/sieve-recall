"""Sieve Recall 0.3.0 — `get_decision`, `get_checkpoint` and the `show`
command.

What is fixed here:
  - `get_decision` answers one decision as a list item plus the
    replacement line: `supersedes_id`, `superseded_by`, the `chain`
    (oldest id first, the decision itself inside) and the ids of the
    checkpoints that carry it (`checkpoints`).
  - `get_checkpoint` answers one checkpoint with its `decision_ids`
    (ascending) and the drift of its prompt note
    (`prompt_drift_status`).
  - A missing id answers `not_found`.
  - The CLI answers `show decision ID` and `show checkpoint ID` with
    the same words; an unknown kind answers `invalid_option`.

Conventions:
    - One database and one vault root per test, under a temporary
      directory.
    - `now` is fixed; no test reads the clock.
"""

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
    get_checkpoint,
    get_decision,
    remember_decision,
    save_checkpoint,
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


class ShowCase(unittest.TestCase):
    """Shared database and vault root."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.base = Path(self._td.name)
        self.db = str(self.base / "memory.db")
        self.root = self.base / "vault"
        (self.root / "notes").mkdir(parents=True)
        self.link_note()

    def remember(self, entity="app", category="goal", summary="s",
                 reason="r", **kwargs):
        kwargs.setdefault("actor", "ai")
        kwargs.setdefault("source_client", "test")
        kwargs.setdefault("now", FIXED_NOW)
        return remember_decision(self.db, entity, category, summary, reason,
                                 **kwargs)

    def link_note(self, rel="notes/plan.md", body=b"plan body\n"):
        path = self.root.joinpath(*rel.split("/"))
        path.write_bytes(body)
        return rel


class T01_GetDecision(ShowCase):
    """One decision with its replacement line and its checkpoints."""

    def test_a_standalone_decision_chains_itself(self):
        first = self.remember()
        item = get_decision(self.db, first["decision_id"], root=self.root)
        self.assertEqual(item["id"], first["decision_id"])
        self.assertIsNone(item["supersedes_id"])
        self.assertIsNone(item["superseded_by"])
        self.assertEqual(item["chain"], [first["decision_id"]])
        self.assertEqual(item["checkpoints"], [])

    def test_supersede_and_successor_ride_the_item(self):
        first = self.remember(summary="old")
        second = self.remember(summary="new",
                               supersedes_id=first["decision_id"])
        item = get_decision(self.db, second["decision_id"], root=self.root)
        self.assertEqual(item["supersedes_id"], first["decision_id"])
        self.assertEqual(item["chain"], [first["decision_id"],
                                         second["decision_id"]])
        old = get_decision(self.db, first["decision_id"], root=self.root)
        self.assertEqual(old["superseded_by"], second["decision_id"])
        self.assertEqual(old["chain"], [first["decision_id"],
                                        second["decision_id"]])

    def test_a_long_chain_rides_oldest_first(self):
        first = self.remember(summary="first")
        second = self.remember(summary="second",
                               supersedes_id=first["decision_id"])
        third = self.remember(summary="third",
                              supersedes_id=second["decision_id"])
        for record_id in (first, second, third):
            item = get_decision(self.db, record_id["decision_id"],
                                root=self.root)
            self.assertEqual(
                item["chain"],
                [first["decision_id"], second["decision_id"],
                 third["decision_id"]],
            )

    def test_the_checkpoints_carry_the_decision(self):
        self.remember()
        self.remember(category="caveat")
        save_checkpoint(self.db, "app", "m1", "state", "action",
                        actor="human", source_client="test",
                        decision_ids=[1], now=FIXED_NOW)
        save_checkpoint(self.db, "app", "m2", "state", "action",
                        actor="human", source_client="test",
                        decision_ids=[1, 2], now=FIXED_NOW)
        item = get_decision(self.db, 1, root=self.root)
        self.assertEqual(item["checkpoints"], [1, 2])
        item = get_decision(self.db, 2, root=self.root)
        self.assertEqual(item["checkpoints"], [2])

    def test_the_drift_rides_the_item(self):
        self.remember(root=self.root, note_rel_path="notes/plan.md")
        item = get_decision(self.db, 1, root=self.root)
        self.assertEqual(item["drift_status"], "fresh")
        self.link_note(body=b"changed\n")
        item = get_decision(self.db, 1, root=self.root)
        self.assertEqual(item["drift_status"], "modified")
        item = get_decision(self.db, 1)
        self.assertEqual(item["drift_status"], "unverified")

    def test_the_item_keys_match_the_list_items(self):
        from sieve_recall import list_decisions

        self.remember()
        shown = get_decision(self.db, 1, root=self.root)
        listed = list_decisions(self.db, entity="app", root=self.root)["items"][0]
        self.assertEqual(list(shown.keys()),
                         list(listed.keys()) + ["chain", "checkpoints"])

    def test_a_missing_id_answers_not_found(self):
        expect_error(self, "not_found", get_decision, self.db, 99,
                     root=self.root)


class T02_GetCheckpoint(ShowCase):
    """One checkpoint with its decision ids and its prompt drift."""

    def test_the_checkpoint_carries_its_decisions(self):
        for index in range(5):
            self.remember(summary=f"s{index}")
        save_checkpoint(self.db, "app", "m2", "state", "action",
                        actor="human", source_client="test",
                        decision_ids=[1, 2, 3, 5], now=FIXED_NOW)
        item = get_checkpoint(self.db, 1, root=self.root)
        self.assertEqual(item["decision_ids"], [1, 2, 3, 5])
        self.assertEqual(item["status"], "open")
        self.assertEqual(item["entity"], "app")
        self.assertEqual(item["session_label"], "m2")

    def test_an_empty_checkpoint_carries_no_decisions(self):
        save_checkpoint(self.db, "app", "m1", "state", "action",
                        actor="human", source_client="test", now=FIXED_NOW)
        item = get_checkpoint(self.db, 1, root=self.root)
        self.assertEqual(item["decision_ids"], [])

    def test_the_prompt_drift_rides_the_item(self):
        save_checkpoint(self.db, "app", "m1", "state", "action",
                        actor="human", source_client="test",
                        root=self.root,
                        prompt_note_path="notes/plan.md", now=FIXED_NOW)
        item = get_checkpoint(self.db, 1, root=self.root)
        self.assertEqual(item["prompt_note_path"], "notes/plan.md")
        self.assertEqual(item["prompt_drift_status"], "fresh")
        self.link_note(body=b"changed\n")
        item = get_checkpoint(self.db, 1, root=self.root)
        self.assertEqual(item["prompt_drift_status"], "modified")

    def test_the_prompt_drift_answers_unverified_without_root(self):
        save_checkpoint(self.db, "app", "m1", "state", "action",
                        actor="human", source_client="test",
                        root=self.root,
                        prompt_note_path="notes/plan.md", now=FIXED_NOW)
        item = get_checkpoint(self.db, 1)
        self.assertEqual(item["prompt_drift_status"], "unverified")

    def test_a_checkpoint_without_a_note_is_unlinked(self):
        save_checkpoint(self.db, "app", "m1", "state", "action",
                        actor="human", source_client="test", now=FIXED_NOW)
        item = get_checkpoint(self.db, 1, root=self.root)
        self.assertEqual(item["prompt_note_path"], "")
        self.assertEqual(item["prompt_drift_status"], "unlinked")

    def test_a_missing_id_answers_not_found(self):
        expect_error(self, "not_found", get_checkpoint, self.db, 99,
                     root=self.root)


class T03_CliShow(ShowCase):
    """`sieve-recall show` answers the same words."""

    def test_the_json_answer_of_a_decision(self):
        import json

        self.remember(summary="one", reason="because")
        proc = run(["show", "decision", "1", "--db", self.db,
                    "--root", self.root, "--json"], self.base)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        answer = json.loads(proc.stdout)
        self.assertEqual(answer["id"], 1)
        self.assertEqual(answer["summary"], "one")
        self.assertEqual(answer["chain"], [1])
        self.assertEqual(answer["checkpoints"], [])

    def test_the_json_answer_of_a_checkpoint(self):
        import json

        self.remember()
        save_checkpoint(self.db, "app", "m1", "state", "action",
                        actor="human", source_client="test",
                        decision_ids=[1], now=FIXED_NOW)
        proc = run(["show", "checkpoint", "1", "--db", self.db, "--json"],
                   self.base)
        answer = json.loads(proc.stdout)
        self.assertEqual(answer["decision_ids"], [1])
        self.assertEqual(answer["prompt_drift_status"], "unlinked")

    def test_the_human_answer_of_a_decision(self):
        self.remember(summary="one", reason="because")
        proc = run(["show", "decision", "1", "--db", self.db,
                    "--lang", "ja"], self.base)
        self.assertEqual(
            proc.stdout,
            "判断 1 [app/goal/proposed] drift:unlinked one\n"
            "理由: because\n"
            "chain: #1\n"
            "checkpoints: なし\n",
        )

    def test_the_human_answer_of_a_checkpoint(self):
        self.remember()
        save_checkpoint(self.db, "app", "m1", "Parser stands",
                        "Write the handoff", actor="human",
                        source_client="test", decision_ids=[1],
                        now=FIXED_NOW)
        proc = run(["show", "checkpoint", "1", "--db", self.db,
                    "--lang", "en"], self.base)
        self.assertEqual(
            proc.stdout,
            "checkpoint 1 [app/m1] open confirmed\n"
            "state: Parser stands\n"
            "next: Write the handoff\n"
            "decisions: #1\n",
        )

    def test_a_missing_id_answers_error_not_found(self):
        proc = run(["show", "decision", "99", "--db", self.db], self.base)
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stderr, "error not_found\n")
        proc = run(["show", "checkpoint", "99", "--db", self.db], self.base)
        self.assertEqual(proc.stderr, "error not_found\n")

    def test_an_unknown_kind_answers_invalid_option(self):
        proc = run(["show", "record", "1", "--db", self.db], self.base)
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stderr, "error invalid_option\n")

    def test_a_drifted_decision_answers_the_notice_exit(self):
        self.remember(root=self.root, note_rel_path="notes/plan.md")
        self.link_note(body=b"changed\n")
        proc = run(["show", "decision", "1", "--db", self.db,
                    "--root", self.root], self.base)
        self.assertEqual(proc.returncode, 1)


if __name__ == "__main__":
    unittest.main()
