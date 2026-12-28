"""Sieve Recall 0.1.0 — the human-only operations.

What is fixed here:
  - `confirm_decision` and `confirm_checkpoint` move a proposed record to
    confirmed; the operations are idempotent and refuse other actors.
  - `forget_decision` deletes the row, the checkpoint links and every
    successor pointer that names it; `forget_checkpoint` deletes the row
    and its links.
  - `set_checkpoint_status` moves a checkpoint between open and closed.
  - Every one of them answers `human_only` unless the actor is human,
    `invalid_actor` for an unknown actor, and `not_found` for a missing
    record.

Conventions:
    - One database per test, written under a temporary directory.
    - `now` is fixed; no test reads the clock.
"""

import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from sieve_recall import (  # noqa: E402
    RecallError,
    list_checkpoints,
    list_entities,
    recall_decisions,
    remember_decision,
    resume_session,
    save_checkpoint,
    confirm_checkpoint,
    confirm_decision,
    forget_checkpoint,
    forget_decision,
    set_checkpoint_status,
)

FIXED_NOW = lambda: "2026-01-02T03:04:05Z"  # noqa: E731


def expect_error(test, word, call, *args, **kwargs):
    with test.assertRaises(RecallError) as caught:
        call(*args, **kwargs)
    test.assertEqual(caught.exception.word, word)
    return caught.exception


class HumanCase(unittest.TestCase):
    """Shared database with one decision and one checkpoint."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.db = str(Path(self._td.name) / "memory.db")
        self.decision = remember_decision(
            self.db, "proj-1", "goal", "s", "r",
            actor="ai", source_client="test", now=FIXED_NOW,
        )
        self.checkpoint = save_checkpoint(
            self.db, "proj-1", "day-1", "state", "action",
            actor="ai", source_client="test", now=FIXED_NOW,
        )
        self.decision_id = self.decision["decision_id"]
        self.checkpoint_id = self.checkpoint["checkpoint_id"]


class T01_ConfirmDecision(HumanCase):
    """A person moves a proposed decision to confirmed."""

    def test_ai_is_refused(self):
        expect_error(self, "human_only", confirm_decision, self.db,
                     self.decision_id)

    def test_unknown_actor_is_refused(self):
        expect_error(self, "invalid_actor", confirm_decision, self.db,
                     self.decision_id, actor="robot")

    def test_human_confirms(self):
        result = confirm_decision(self.db, self.decision_id, actor="human")
        self.assertEqual(
            list(result.keys()),
            ["status", "decision_id", "review"],
        )
        self.assertEqual(result["review"], "confirmed")
        item = recall_decisions(self.db, "proj-1")["items"][0]
        self.assertEqual(item["review"], "confirmed")

    def test_confirm_is_idempotent(self):
        confirm_decision(self.db, self.decision_id, actor="human")
        again = confirm_decision(self.db, self.decision_id, actor="human")
        self.assertEqual(again["review"], "confirmed")
        self.assertEqual(recall_decisions(self.db, "proj-1")["total"], 1)

    def test_missing_id(self):
        expect_error(self, "not_found", confirm_decision, self.db, 99,
                     actor="human")


class T02_ConfirmCheckpoint(HumanCase):
    """A person moves a proposed checkpoint to confirmed."""

    def test_ai_is_refused(self):
        expect_error(self, "human_only", confirm_checkpoint, self.db,
                     self.checkpoint_id)

    def test_human_confirms(self):
        result = confirm_checkpoint(self.db, self.checkpoint_id, actor="human")
        self.assertEqual(
            list(result.keys()),
            ["status", "checkpoint_id", "review"],
        )
        self.assertEqual(result["review"], "confirmed")
        listing = list_checkpoints(self.db)
        self.assertEqual(listing["checkpoints"][0]["review"], "confirmed")

    def test_missing_id(self):
        expect_error(self, "not_found", confirm_checkpoint, self.db, 99,
                     actor="human")


class T03_ForgetDecision(HumanCase):
    """A person deletes one decision and every pointer that names it."""

    def _superseded_pair(self):
        successor = remember_decision(
            self.db, "proj-1", "goal", "s2", "r2",
            actor="ai", source_client="test", now=FIXED_NOW,
            supersedes_id=self.decision_id,
        )
        save_checkpoint(
            self.db, "proj-1", "day-2", "state2", "action2",
            actor="ai", source_client="test", now=FIXED_NOW,
            decision_ids=(self.decision_id, successor["decision_id"]),
        )
        return successor

    def test_ai_is_refused(self):
        expect_error(self, "human_only", forget_decision, self.db,
                     self.decision_id)

    def test_forget_removes_the_row(self):
        result = forget_decision(self.db, self.decision_id, actor="human")
        self.assertEqual(
            list(result.keys()),
            ["status", "decision_id"],
        )
        self.assertEqual(result["status"], "forgotten")
        self.assertEqual(recall_decisions(self.db, "proj-1")["total"], 0)

    def test_forget_clears_the_successor_pointer(self):
        successor = self._superseded_pair()
        forget_decision(self.db, self.decision_id, actor="human")
        everything = recall_decisions(self.db, "proj-1",
                                      include_superseded=True)
        by_id = {item["id"]: item for item in everything["items"]}
        self.assertIsNone(
            by_id[successor["decision_id"]]["supersedes_id"]
        )

    def test_forget_removes_the_checkpoint_links(self):
        save_checkpoint(
            self.db, "proj-1", "day-2", "state2", "action2",
            actor="ai", source_client="test", now=FIXED_NOW,
            decision_ids=(self.decision_id,),
        )
        answer = resume_session(self.db, "proj-1")
        self.assertEqual(len(answer["active_decisions"]), 1)
        forget_decision(self.db, self.decision_id, actor="human")
        answer = resume_session(self.db, "proj-1")
        self.assertEqual(answer["active_decisions"], [])

    def test_missing_id(self):
        expect_error(self, "not_found", forget_decision, self.db, 99,
                     actor="human")

    def test_counts_drop(self):
        self._superseded_pair()
        forget_decision(self.db, self.decision_id, actor="human")
        result = list_entities(self.db)
        self.assertEqual(
            result["entities"],
            [{"entity": "proj-1", "decisions": 1, "checkpoints": 2}],
        )


class T04_ForgetCheckpoint(HumanCase):
    """A person deletes one checkpoint and its links."""

    def test_ai_is_refused(self):
        expect_error(self, "human_only", forget_checkpoint, self.db,
                     self.checkpoint_id)

    def test_forget_removes_the_row_and_the_links(self):
        save_checkpoint(
            self.db, "proj-1", "day-2", "state2", "action2",
            actor="ai", source_client="test", now=FIXED_NOW,
            decision_ids=(self.decision_id,),
        )
        result = forget_checkpoint(self.db, self.checkpoint_id, actor="human")
        self.assertEqual(
            list(result.keys()),
            ["status", "checkpoint_id"],
        )
        self.assertEqual(result["status"], "forgotten")
        remaining = list_checkpoints(self.db)["checkpoints"]
        self.assertEqual([item["id"] for item in remaining], [2])
        answer = resume_session(self.db, "proj-1")
        self.assertEqual([item["id"] for item in answer["active_decisions"]],
                         [self.decision_id])
        self.assertEqual(recall_decisions(self.db, "proj-1")["total"], 1)

    def test_missing_id(self):
        expect_error(self, "not_found", forget_checkpoint, self.db, 99,
                     actor="human")


class T05_SetCheckpointStatus(HumanCase):
    """A person moves a checkpoint between open and closed."""

    def test_ai_is_refused(self):
        expect_error(self, "human_only", set_checkpoint_status, self.db,
                     self.checkpoint_id, "closed")

    def test_close_and_reopen(self):
        result = set_checkpoint_status(self.db, self.checkpoint_id, "closed",
                                       actor="human")
        self.assertEqual(
            list(result.keys()),
            ["status", "checkpoint_id"],
        )
        self.assertEqual(result["status"], "closed")
        listing = list_checkpoints(self.db, status="open")
        self.assertEqual(listing["checkpoints"], [])
        result = set_checkpoint_status(self.db, self.checkpoint_id, "open",
                                       actor="human")
        self.assertEqual(result["status"], "open")
        listing = list_checkpoints(self.db, status="open")
        self.assertEqual(len(listing["checkpoints"]), 1)

    def test_invalid_status(self):
        expect_error(self, "invalid_status", set_checkpoint_status, self.db,
                     self.checkpoint_id, "draft", actor="human")

    def test_missing_id(self):
        expect_error(self, "not_found", set_checkpoint_status, self.db, 99,
                     "closed", actor="human")

    def test_a_closed_label_resumes_empty(self):
        set_checkpoint_status(self.db, self.checkpoint_id, "closed",
                              actor="human")
        answer = resume_session(self.db, "proj-1")
        self.assertEqual(answer["status"], "empty")


if __name__ == "__main__":
    unittest.main()
