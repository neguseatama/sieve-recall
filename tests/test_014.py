"""Sieve Recall 0.1.0 — checkpoints, resume and the listings.

What is fixed here:
  - A checkpoint carries the session label, the review state, the state,
    the next action, the prompt note link, the pack template name and the
    receipt fields.
  - `resume_session` answers the open checkpoint with the highest id (of
    one entity, or of one session label), its unsuperseded decisions and
    the fixed reminder text; an entity without checkpoints answers
    `empty`.
  - `close_previous` closes the older open checkpoints of the same
    session label.
  - The decision links stay in their own table and only hold decisions of
    the same entity.
  - `list_checkpoints` rides in descending id order with its filters;
    `list_entities` answers the entity names with their record counts.

Conventions:
    - One database and one vault root per test, under a temporary
      directory.
    - `now` is fixed; no test reads the clock.
"""

import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from sieve_recall import (  # noqa: E402
    RESUME_NOTICE,
    RecallError,
    list_checkpoints,
    list_entities,
    recall_decisions,
    remember_decision,
    resume_session,
    save_checkpoint,
)

FIXED_NOW = lambda: "2026-01-02T03:04:05Z"  # noqa: E731


def expect_error(test, word, call, *args, **kwargs):
    with test.assertRaises(RecallError) as caught:
        call(*args, **kwargs)
    test.assertEqual(caught.exception.word, word)
    return caught.exception


class CheckpointCase(unittest.TestCase):
    """Shared database, vault root and decisions."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.db = str(Path(self._td.name) / "memory.db")
        self.root = Path(self._td.name) / "vault"
        (self.root / "notes").mkdir(parents=True)

    def checkpoint(self, entity="proj-1", label="day-1", state="state",
                   action="action", **kwargs):
        kwargs.setdefault("actor", "ai")
        kwargs.setdefault("source_client", "test")
        kwargs.setdefault("now", FIXED_NOW)
        return save_checkpoint(self.db, entity, label, state, action, **kwargs)

    def decision(self, entity="proj-1", summary="s", **kwargs):
        kwargs.setdefault("actor", "ai")
        kwargs.setdefault("source_client", "test")
        kwargs.setdefault("now", FIXED_NOW)
        return remember_decision(self.db, entity, "goal", summary, "r",
                                 **kwargs)


class T01_SaveShape(CheckpointCase):
    """The save result and the stored fields."""

    def test_result_keys(self):
        result = self.checkpoint()
        self.assertEqual(
            list(result.keys()),
            ["status", "checkpoint_id", "redaction_count", "hidden_removed",
             "prompt_sha256"],
        )
        self.assertEqual(result["status"], "saved")

    def test_review_rides_the_actor(self):
        self.assertEqual(self.checkpoint(actor="ai")["checkpoint_id"], 1)
        self.assertEqual(self.checkpoint(actor="human")["checkpoint_id"], 2)
        listing = list_checkpoints(self.db)
        self.assertEqual([item["review"] for item in listing["checkpoints"]],
                         ["confirmed", "proposed"])

    def test_mask_counts_add_up(self):
        result = self.checkpoint(state="state a@example.com",
                                 action="act 090-1234-5678")
        self.assertEqual(result["redaction_count"], 2)

    def test_pack_template_name_and_receipts_stored(self):
        self.checkpoint(pack_template_name="design",
                        receipt_run_id="run-1",
                        receipt_digest="b" * 64)
        answer = resume_session(self.db, "proj-1")
        checkpoint = answer["checkpoint"]
        self.assertEqual(checkpoint["pack_template_name"], "design")
        self.assertEqual(checkpoint["receipt_run_id"], "run-1")
        self.assertEqual(checkpoint["receipt_digest"], "b" * 64)

    def test_label_rules(self):
        expect_error(self, "empty_text", self.checkpoint, label="  ")
        expect_error(self, "too_long", self.checkpoint, label="x" * 101)
        expect_error(self, "too_long", self.checkpoint, label="a\nb")
        expect_error(self, "too_long", self.checkpoint,
                     pack_template_name="x" * 101)
        expect_error(self, "invalid_entity", self.checkpoint, entity="BAD")
        expect_error(self, "invalid_actor", self.checkpoint, actor="robot")


class T02_Resume(CheckpointCase):
    """Resume answers the checkpoint to continue from."""

    def test_empty_entity(self):
        answer = resume_session(self.db, "proj-1")
        self.assertEqual(answer["status"], "empty")
        self.assertIsNone(answer["checkpoint"])
        self.assertEqual(answer["active_decisions"], [])

    def test_empty_with_a_label(self):
        self.checkpoint(label="day-1")
        answer = resume_session(self.db, "proj-1", "day-9")
        self.assertEqual(answer["status"], "empty")

    def test_highest_open_id_wins(self):
        self.checkpoint(label="day-1", state="first")
        self.checkpoint(label="day-2", state="second")
        answer = resume_session(self.db, "proj-1")
        self.assertEqual(answer["status"], "found")
        self.assertEqual(answer["checkpoint"]["id"], 2)
        self.assertEqual(answer["checkpoint"]["session_label"], "day-2")

    def test_label_picks_its_own_highest_open_id(self):
        self.checkpoint(label="day-1", state="first")
        self.checkpoint(label="day-2", state="second")
        answer = resume_session(self.db, "proj-1", "day-1")
        self.assertEqual(answer["checkpoint"]["id"], 1)
        self.assertEqual(answer["checkpoint"]["current_state"], "first")

    def test_resume_answers_the_found_shape(self):
        self.checkpoint(label="day-1")
        answer = resume_session(self.db, "proj-1")
        self.assertEqual(
            list(answer["checkpoint"].keys()),
            ["id", "session_label", "review", "current_state", "next_action",
             "prompt_note_path", "prompt_drift_status", "pack_template_name",
             "receipt_run_id", "receipt_digest"],
        )
        self.assertEqual(
            list(answer.keys()),
            ["status", "checkpoint", "active_decisions", "notice"],
        )

    def test_close_previous_moves_the_resume_target(self):
        self.checkpoint(label="day-1", state="first")
        self.checkpoint(label="day-1", close_previous=True, state="second")
        answer = resume_session(self.db, "proj-1", "day-1")
        self.assertEqual(answer["status"], "found")
        self.assertEqual(answer["checkpoint"]["current_state"], "second")

    def test_two_open_checkpoints_of_one_label(self):
        self.checkpoint(label="day-1", state="first")
        second = self.checkpoint(label="day-1", state="second")
        answer = resume_session(self.db, "proj-1", "day-1")
        self.assertEqual(answer["checkpoint"]["id"],
                         second["checkpoint_id"])
        answer = resume_session(self.db, "proj-1")
        self.assertEqual(answer["checkpoint"]["id"],
                         second["checkpoint_id"])

    def test_close_previous_closes_only_the_same_label(self):
        self.checkpoint(label="day-1", state="first")
        self.checkpoint(label="day-2", state="second")
        self.checkpoint(label="day-1", close_previous=True, state="third")
        listing = list_checkpoints(self.db)
        statuses = {item["id"]: item["status"] for item in
                    listing["checkpoints"]}
        self.assertEqual(statuses[1], "closed")
        self.assertEqual(statuses[2], "open")
        self.assertEqual(statuses[3], "open")

    def test_the_notice_rides_every_answer(self):
        for answer in (resume_session(self.db, "proj-1"),
                       resume_session(self.db, "nothing-here")):
            self.assertEqual(answer["notice"], RESUME_NOTICE)


class T03_DecisionLinks(CheckpointCase):
    """The links live in their own table and hold same-entity decisions."""

    def test_linked_decisions_ride_resume(self):
        first = self.decision(summary="one")
        second = self.decision(summary="two")
        self.checkpoint(decision_ids=(first["decision_id"],
                                      second["decision_id"]))
        answer = resume_session(self.db, "proj-1")
        self.assertEqual([item["id"] for item in answer["active_decisions"]],
                         [second["decision_id"], first["decision_id"]])

    def test_superseded_decisions_leave_the_active_list(self):
        first = self.decision(summary="one")
        second = self.decision(summary="two",
                               supersedes_id=first["decision_id"])
        self.checkpoint(decision_ids=(first["decision_id"],
                                      second["decision_id"]))
        answer = resume_session(self.db, "proj-1")
        self.assertEqual([item["id"] for item in answer["active_decisions"]],
                         [second["decision_id"]])

    def test_cross_entity_decision_refused(self):
        other = self.decision(entity="proj-2")
        expect_error(self, "target_not_found", self.checkpoint,
                     decision_ids=(other["decision_id"],))

    def test_missing_decision_refused(self):
        expect_error(self, "target_not_found", self.checkpoint,
                     decision_ids=(99,))

    def test_duplicate_ids_stay_one_link(self):
        only = self.decision()
        self.checkpoint(decision_ids=(only["decision_id"],
                                      only["decision_id"]))
        answer = resume_session(self.db, "proj-1")
        self.assertEqual(len(answer["active_decisions"]), 1)


class T04_PromptNoteDrift(CheckpointCase):
    """The prompt note link answers the same drift words."""

    def _with_prompt(self):
        prompt = self.root / "notes" / "prompt.md"
        prompt.write_bytes(b"prompt text\n")
        self.checkpoint(root=self.root, prompt_note_path="notes/prompt.md")
        return prompt

    def test_fresh(self):
        self._with_prompt()
        answer = resume_session(self.db, "proj-1", root=self.root)
        self.assertEqual(answer["checkpoint"]["prompt_drift_status"], "fresh")

    def test_modified(self):
        prompt = self._with_prompt()
        prompt.write_bytes(prompt.read_bytes() + b"extra\n")
        answer = resume_session(self.db, "proj-1", root=self.root)
        self.assertEqual(answer["checkpoint"]["prompt_drift_status"],
                         "modified")

    def test_missing(self):
        prompt = self._with_prompt()
        prompt.unlink()
        answer = resume_session(self.db, "proj-1", root=self.root)
        self.assertEqual(answer["checkpoint"]["prompt_drift_status"],
                         "missing")

    def test_unverified_without_root(self):
        self._with_prompt()
        answer = resume_session(self.db, "proj-1")
        self.assertEqual(answer["checkpoint"]["prompt_drift_status"],
                         "unverified")

    def test_unlinked(self):
        self.checkpoint()
        answer = resume_session(self.db, "proj-1", root=self.root)
        self.assertEqual(answer["checkpoint"]["prompt_drift_status"],
                         "unlinked")

    def test_prompt_path_rules(self):
        expect_error(self, "path_not_allowed", self.checkpoint,
                     prompt_note_path="../outside.md")
        expect_error(self, "target_not_found", self.checkpoint,
                     root=self.root, prompt_note_path="notes/absent.md")


class T05_Listings(CheckpointCase):
    """The listings ride in descending id order with their filters."""

    def test_list_checkpoints_filters(self):
        self.checkpoint(entity="proj-1", label="day-1")
        self.checkpoint(entity="proj-1", label="day-2")
        self.checkpoint(entity="proj-2", label="day-1")
        everything = list_checkpoints(self.db)
        self.assertEqual([item["id"] for item in everything["checkpoints"]],
                         [3, 2, 1])
        one = list_checkpoints(self.db, entity="proj-1")
        self.assertEqual([item["id"] for item in one["checkpoints"]],
                         [2, 1])
        closed = list_checkpoints(self.db, status="closed")
        self.assertEqual(closed["checkpoints"], [])
        expect_error(self, "invalid_entity", list_checkpoints, self.db,
                     entity="BAD")
        expect_error(self, "invalid_status", list_checkpoints, self.db,
                     status="draft")

    def test_list_entities_counts(self):
        self.decision(entity="proj-1")
        self.decision(entity="proj-1")
        self.decision(entity="proj-2")
        self.checkpoint(entity="proj-1")
        result = list_entities(self.db)
        self.assertEqual(
            result["entities"],
            [
                {"entity": "proj-1", "decisions": 2, "checkpoints": 1},
                {"entity": "proj-2", "decisions": 1, "checkpoints": 0},
            ],
        )


if __name__ == "__main__":
    unittest.main()
