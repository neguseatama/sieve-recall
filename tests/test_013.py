"""Sieve Recall 0.1.0 — `recall_decisions`: ordering, limits, search and
drift.

What is fixed here:
  - Items ride in descending id order; `total` counts every match, the
    limit caps the items only.
  - The query is a substring match over summary and reason, ASCII case
    insensitive, with `%`, `_` and `\` as literal characters.
  - `include_superseded` keeps the superseded items and names their
    successors.
  - Drift answers fresh, modified, missing, unlinked and unverified.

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
    MAX_QUERY_CHARS,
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


class RecallCase(unittest.TestCase):
    """Shared database and vault root."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.db = str(Path(self._td.name) / "memory.db")
        self.root = Path(self._td.name) / "vault"
        (self.root / "notes").mkdir(parents=True)

    def remember(self, entity="proj-1", category="goal", summary="s",
                 reason="r", **kwargs):
        kwargs.setdefault("actor", "ai")
        kwargs.setdefault("source_client", "test")
        kwargs.setdefault("now", FIXED_NOW)
        return remember_decision(self.db, entity, category, summary, reason,
                                 **kwargs)

    def link_note(self, rel="notes/plan.md", body=b"plan body\n"):
        path = self.root.joinpath(*rel.split("/"))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
        return rel


class T01_OrderAndTotal(RecallCase):
    """The newest id rides first; total counts every match."""

    def test_descending_ids(self):
        for index in range(5):
            self.remember(summary=f"s{index}")
        result = recall_decisions(self.db, "proj-1")
        self.assertEqual(result["total"], 5)
        self.assertEqual([item["id"] for item in result["items"]],
                         [5, 4, 3, 2, 1])

    def test_entities_stay_separate(self):
        self.remember(entity="proj-1", summary="one")
        self.remember(entity="proj-2", summary="two")
        self.assertEqual(recall_decisions(self.db, "proj-1")["total"], 1)
        self.assertEqual(recall_decisions(self.db, "proj-2")["total"], 1)
        self.assertEqual(recall_decisions(self.db, "proj-9")["total"], 0)

    def test_limit_caps_items_only(self):
        for index in range(5):
            self.remember(summary=f"s{index}")
        result = recall_decisions(self.db, "proj-1", limit=3)
        self.assertEqual(result["total"], 5)
        self.assertEqual([item["id"] for item in result["items"]],
                         [5, 4, 3])

    def test_limit_over_the_cap_is_clamped(self):
        for index in range(5):
            self.remember(summary=f"s{index}")
        result = recall_decisions(self.db, "proj-1", limit=500)
        self.assertEqual(len(result["items"]), 5)

    def test_zero_limit_keeps_the_total(self):
        self.remember()
        result = recall_decisions(self.db, "proj-1", limit=0)
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["items"], [])


class T02_Search(RecallCase):
    """The query matches substrings of summary and reason."""

    def test_percent_is_literal(self):
        self.remember(summary="100% done")
        self.remember(summary="half done")
        self.remember(summary="x%y")
        result = recall_decisions(self.db, "proj-1", query="%")
        self.assertEqual(result["total"], 2)
        self.assertEqual({item["summary"] for item in result["items"]},
                         {"100% done", "x%y"})

    def test_underscore_is_literal(self):
        self.remember(summary="next_action")
        self.remember(summary="nextaction")
        result = recall_decisions(self.db, "proj-1", query="_")
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["items"][0]["summary"], "next_action")

    def test_backslash_is_literal(self):
        self.remember(summary="path C:\\vault\\note.md")
        self.remember(summary="path C:vaultnote.md")
        result = recall_decisions(self.db, "proj-1", query="\\")
        self.assertEqual(result["total"], 1)

    def test_japanese_substring(self):
        self.remember(summary="パーサの判断を記録")
        self.remember(summary="unrelated")
        result = recall_decisions(self.db, "proj-1", query="判断")
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["items"][0]["summary"], "パーサの判断を記録")

    def test_ascii_case_insensitive(self):
        self.remember(summary="Keep The Parser Single-Pass")
        result = recall_decisions(self.db, "proj-1", query="parser")
        self.assertEqual(result["total"], 1)

    def test_query_hits_the_reason_too(self):
        self.remember(summary="plain", reason="because the vault is small")
        result = recall_decisions(self.db, "proj-1", query="small")
        self.assertEqual(result["total"], 1)

    def test_query_over_the_limit_refused(self):
        expect_error(self, "too_long", recall_decisions, self.db, "proj-1",
                     query="x" * (MAX_QUERY_CHARS + 1))
        result = recall_decisions(self.db, "proj-1",
                                  query="x" * MAX_QUERY_CHARS)
        self.assertEqual(result["total"], 0)

    def test_category_filter(self):
        self.remember(category="goal", summary="aim")
        self.remember(category="caveat", summary="risk")
        result = recall_decisions(self.db, "proj-1", category="caveat")
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["items"][0]["summary"], "risk")

    def test_invalid_category_refused(self):
        expect_error(self, "invalid_category", recall_decisions, self.db,
                     "proj-1", category="opinion")

    def test_invalid_entity_refused(self):
        expect_error(self, "invalid_entity", recall_decisions, self.db,
                     "BAD")


class T03_Drift(RecallCase):
    """Drift compares the recorded digest with the note bytes now."""

    def test_fresh(self):
        rel = self.link_note()
        self.remember(root=self.root, note_rel_path=rel)
        result = recall_decisions(self.db, "proj-1", root=self.root)
        self.assertEqual(result["items"][0]["drift_status"], "fresh")

    def test_modified(self):
        rel = self.link_note()
        self.remember(root=self.root, note_rel_path=rel)
        path = self.root.joinpath(*rel.split("/"))
        path.write_bytes(path.read_bytes() + b"one more byte\n")
        result = recall_decisions(self.db, "proj-1", root=self.root)
        self.assertEqual(result["items"][0]["drift_status"], "modified")

    def test_missing(self):
        rel = self.link_note()
        self.remember(root=self.root, note_rel_path=rel)
        (self.root / "notes" / "plan.md").unlink()
        result = recall_decisions(self.db, "proj-1", root=self.root)
        self.assertEqual(result["items"][0]["drift_status"], "missing")

    def test_unlinked(self):
        self.remember()
        result = recall_decisions(self.db, "proj-1", root=self.root)
        self.assertEqual(result["items"][0]["drift_status"], "unlinked")
        result = recall_decisions(self.db, "proj-1")
        self.assertEqual(result["items"][0]["drift_status"], "unlinked")

    def test_unverified_without_root(self):
        rel = self.link_note()
        self.remember(root=self.root, note_rel_path=rel)
        result = recall_decisions(self.db, "proj-1")
        self.assertEqual(result["items"][0]["drift_status"], "unverified")

    def test_unverified_with_another_root(self):
        rel = self.link_note()
        self.remember(root=self.root, note_rel_path=rel)
        other = Path(self._td.name) / "other"
        (other / "notes").mkdir(parents=True)
        result = recall_decisions(self.db, "proj-1", root=other)
        self.assertEqual(result["items"][0]["drift_status"], "unverified")

    def test_unverified_for_a_link_recorded_without_root(self):
        rel = self.link_note()
        # a link is impossible without a root, so the stored pair of an
        # empty root_id and a rel path cannot arise from the API; the
        # drift answer still stays closed: unverified.
        self.remember(root=self.root, note_rel_path=rel)
        import sqlite3
        conn = sqlite3.connect(self.db)
        try:
            conn.execute("UPDATE decisions SET root_id = ''")
            conn.commit()
        finally:
            conn.close()
        result = recall_decisions(self.db, "proj-1", root=self.root)
        self.assertEqual(result["items"][0]["drift_status"], "unverified")

    def test_item_keys(self):
        rel = self.link_note()
        self.remember(root=self.root, note_rel_path=rel)
        item = recall_decisions(self.db, "proj-1", root=self.root)["items"][0]
        self.assertEqual(
            list(item.keys()),
            ["id", "category", "summary", "reason", "review",
             "note_rel_path", "drift_status", "receipt_digest",
             "supersedes_id", "superseded_by"],
        )
        self.assertEqual(item["note_rel_path"], rel)


class T04_SupersededInRecall(RecallCase):
    """Supersession hides the older item until it is asked for."""

    def test_default_hides_the_superseded(self):
        first = self.remember(summary="old choice")
        second = self.remember(summary="new choice",
                               supersedes_id=first["decision_id"])
        result = recall_decisions(self.db, "proj-1")
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["items"][0]["id"], second["decision_id"])
        self.assertIsNone(result["items"][0]["superseded_by"])

    def test_include_superseded_names_the_successor(self):
        first = self.remember(summary="old choice")
        second = self.remember(summary="new choice",
                               supersedes_id=first["decision_id"])
        result = recall_decisions(self.db, "proj-1", include_superseded=True)
        self.assertEqual(result["total"], 2)
        by_id = {item["id"]: item for item in result["items"]}
        self.assertEqual(by_id[first["decision_id"]]["superseded_by"],
                         second["decision_id"])
        self.assertEqual(by_id[first["decision_id"]]["summary"], "old choice")


if __name__ == "__main__":
    unittest.main()
