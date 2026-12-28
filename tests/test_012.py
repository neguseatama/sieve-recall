"""Sieve Recall 0.1.0 — `remember_decision`: review, supersession, note
links, receipts.

What is fixed here:
  - A write by an AI client stays `proposed`, a write by a human is
    `confirmed`.
  - One decision supersedes one earlier decision of the same entity; a
    second successor, a cross-entity target and a missing target are
    refused.
  - A note link needs the vault root, a plain relative path and an
    existing file; the digest rides the raw file bytes.
  - The receipt folder is checked when `out_dir` rides along; the digest
    accepts 64 hexadecimal digits or nothing.
  - The one-line label fields (source client, session label, pack
    template name) stay within 100 characters without control characters.

Conventions:
    - One database and one vault root per test, under a temporary
      directory.
    - `now` is fixed; no test reads the clock.
"""

import hashlib
import os
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from sieve_recall import (  # noqa: E402
    RecallError,
    recall_decisions,
    remember_decision,
)

FIXED_NOW = lambda: "2026-01-02T03:04:05Z"  # noqa: E731


def expect_error(test, word, call, *args, **kwargs):
    with test.assertRaises(RecallError) as caught:
        call(*args, **kwargs)
    test.assertEqual(caught.exception.word, word)
    return caught.exception


class RememberCase(unittest.TestCase):
    """Shared database and vault root."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.db = str(Path(self._td.name) / "memory.db")
        self.root = Path(self._td.name) / "vault"
        (self.root / "notes").mkdir(parents=True)
        (self.root / "notes" / "plan.md").write_bytes(b"plan body\n")

    def remember(self, entity="proj-1", category="goal", summary="s",
                 reason="r", **kwargs):
        kwargs.setdefault("actor", "ai")
        kwargs.setdefault("source_client", "test")
        kwargs.setdefault("now", FIXED_NOW)
        return remember_decision(self.db, entity, category, summary, reason,
                                 **kwargs)

    def ids(self, **kwargs):
        kwargs.setdefault("entity", "proj-1")
        return [item["id"] for item in
                recall_decisions(self.db, **kwargs)["items"]]


class T01_Review(RememberCase):
    """The actor decides the review state."""

    def test_ai_write_is_proposed(self):
        result = self.remember(actor="ai")
        self.assertEqual(result["review"], "proposed")

    def test_human_write_is_confirmed(self):
        result = self.remember(actor="human")
        self.assertEqual(result["review"], "confirmed")

    def test_result_keys(self):
        result = self.remember()
        self.assertEqual(
            list(result.keys()),
            ["status", "decision_id", "review", "redaction_count",
             "hidden_removed", "note_sha256"],
        )
        self.assertEqual(result["status"], "recorded")


class T02_LabelFields(RememberCase):
    """The one-line fields carry their own limits."""

    def test_source_client_is_required(self):
        expect_error(
            self, "empty_text", remember_decision,
            self.db, "proj-1", "goal", "s", "r",
            actor="ai", source_client="", now=FIXED_NOW,
        )

    def test_source_client_limit(self):
        expect_error(
            self, "too_long", remember_decision,
            self.db, "proj-1", "goal", "s", "r",
            actor="ai", source_client="x" * 101, now=FIXED_NOW,
        )
        result = self.remember(source_client="x" * 100)
        self.assertEqual(result["status"], "recorded")

    def test_source_client_stays_one_line(self):
        for bad in ("two\nlines", "tab\there", "carriage\r", "zero\x00"):
            expect_error(
                self, "too_long", remember_decision,
                self.db, "proj-1", "goal", "s", "r",
                actor="ai", source_client=bad, now=FIXED_NOW,
            )

    def test_category_words(self):
        expect_error(
            self, "invalid_category", remember_decision,
            self.db, "proj-1", "opinion", "s", "r",
            actor="ai", source_client="test", now=FIXED_NOW,
        )
        for category in ("goal", "context", "implementation", "caveat",
                         "learning"):
            result = self.remember(category=category)
            self.assertEqual(result["status"], "recorded")

    def test_actor_words(self):
        expect_error(
            self, "invalid_actor", remember_decision,
            self.db, "proj-1", "goal", "s", "r",
            actor="robot", source_client="test", now=FIXED_NOW,
        )


class T03_Supersede(RememberCase):
    """One decision supersedes one earlier decision of the same entity."""

    def test_chain_of_two(self):
        first = self.remember()
        second = self.remember(summary="s2",
                               supersedes_id=first["decision_id"])
        self.assertEqual(second["status"], "recorded")
        default = recall_decisions(self.db, "proj-1")
        self.assertEqual(default["total"], 1)
        self.assertEqual(default["items"][0]["id"], second["decision_id"])
        everything = recall_decisions(self.db, "proj-1",
                                      include_superseded=True)
        self.assertEqual(everything["total"], 2)
        by_id = {item["id"]: item for item in everything["items"]}
        self.assertIsNone(by_id[first["decision_id"]]["supersedes_id"])
        self.assertEqual(by_id[second["decision_id"]]["supersedes_id"],
                         first["decision_id"])
        self.assertEqual(by_id[first["decision_id"]]["superseded_by"],
                         second["decision_id"])
        self.assertIsNone(by_id[second["decision_id"]]["superseded_by"])

    def test_second_successor_refused(self):
        first = self.remember()
        self.remember(summary="s2", supersedes_id=first["decision_id"])
        expect_error(
            self, "supersede_conflict", self.remember,
            summary="s3", supersedes_id=first["decision_id"],
        )

    def test_cross_entity_target_refused(self):
        first = self.remember(entity="proj-1")
        expect_error(
            self, "supersede_conflict", self.remember,
            entity="proj-2", supersedes_id=first["decision_id"],
        )

    def test_missing_target_refused(self):
        expect_error(self, "target_not_found", self.remember,
                     supersedes_id=99)

    def test_chain_of_three(self):
        first = self.remember()
        second = self.remember(summary="s2",
                               supersedes_id=first["decision_id"])
        third = self.remember(summary="s3",
                              supersedes_id=second["decision_id"])
        everything = recall_decisions(self.db, "proj-1",
                                      include_superseded=True)
        by_id = {item["id"]: item for item in everything["items"]}
        self.assertEqual(by_id[first["decision_id"]]["superseded_by"],
                         second["decision_id"])
        self.assertEqual(by_id[second["decision_id"]]["superseded_by"],
                         third["decision_id"])
        newest = recall_decisions(self.db, "proj-1")["items"]
        self.assertEqual([item["id"] for item in newest],
                         [third["decision_id"]])


class T04_NoteLink(RememberCase):
    """A note link needs the root, a plain path and an existing file."""

    def test_link_records_the_byte_digest(self):
        result = self.remember(root=self.root, note_rel_path="notes/plan.md")
        expected = hashlib.sha256(
            (self.root / "notes" / "plan.md").read_bytes()
        ).hexdigest()
        self.assertEqual(result["note_sha256"], expected)

    def test_link_without_root_refused(self):
        expect_error(self, "path_not_allowed", self.remember,
                     note_rel_path="notes/plan.md")

    def test_missing_file_refused(self):
        expect_error(self, "target_not_found", self.remember,
                     root=self.root, note_rel_path="notes/absent.md")

    def test_empty_link_rides_nothing(self):
        result = self.remember(root=self.root, note_rel_path="")
        self.assertEqual(result["note_sha256"], "")


class T05_PathRules(RememberCase):
    """Only plain relative paths inside the root are accepted."""

    BAD_PATHS = [
        "/etc/outside.md",
        "C:/outside.md",
        "..",
        "notes/../plan.md",
        "notes//plan.md",
        "notes/",
        "notes\\plan.md",
        "notes/plan.md\x00",
    ]

    def test_bad_paths_refused(self):
        for rel in self.BAD_PATHS:
            with self.subTest(rel=rel):
                expect_error(self, "path_not_allowed", self.remember,
                             root=self.root, note_rel_path=rel)

    def test_symlink_element_refused(self):
        try:
            os.symlink(self.root / "notes", self.root / "hop")
        except (NotImplementedError, OSError):
            self.skipTest("symbolic links are not available here")
        expect_error(self, "path_not_allowed", self.remember,
                     root=self.root, note_rel_path="hop/plan.md")

    def test_symlink_final_element_refused(self):
        try:
            os.symlink(self.root / "notes" / "plan.md",
                       self.root / "alias.md")
        except (NotImplementedError, OSError):
            self.skipTest("symbolic links are not available here")
        expect_error(self, "path_not_allowed", self.remember,
                     root=self.root, note_rel_path="alias.md")

    def test_plain_path_accepted(self):
        result = self.remember(root=self.root, note_rel_path="notes/plan.md")
        self.assertEqual(result["status"], "recorded")


class T06_Receipt(RememberCase):
    """The receipt folder and the digest form are checked on write."""

    def setUp(self):
        super().setUp()
        self.out_dir = Path(self._td.name) / "receipts"
        (self.out_dir / "run-1").mkdir(parents=True)

    def test_existing_run_accepted(self):
        result = self.remember(receipt_run_id="run-1", out_dir=self.out_dir)
        self.assertEqual(result["status"], "recorded")

    def test_missing_run_refused(self):
        expect_error(self, "receipt_not_found", self.remember,
                     receipt_run_id="run-9", out_dir=self.out_dir)

    def test_run_without_out_dir_is_stored(self):
        result = self.remember(receipt_run_id="run-1")
        self.assertEqual(result["status"], "recorded")

    def test_digest_forms(self):
        result = self.remember(receipt_digest="a" * 64)
        self.assertEqual(result["status"], "recorded")
        result = self.remember(receipt_digest="")
        self.assertEqual(result["status"], "recorded")
        for bad in ("a" * 63, "g" * 64, "a" * 65, "nothex"):
            expect_error(self, "invalid_digest", self.remember,
                         receipt_digest=bad)

    def test_uppercase_digest_accepted(self):
        result = self.remember(receipt_digest="A" * 64)
        self.assertEqual(result["status"], "recorded")


if __name__ == "__main__":
    unittest.main()
